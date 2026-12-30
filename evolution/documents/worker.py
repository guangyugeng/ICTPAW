"""Single offline MinerU worker. Only the exchange directory is shared with Hub."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path

VERSION = "4.5.6"
PROFILE = "advanced-v1"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    os.replace(tmp.name, path)


@contextmanager
def measured_inference():
    """Count completed image batches, not the requested tier. Pinned sync SDK only.

    This worker never runs concurrent parses. Wrap only its PDF predictor factory
    and restore it even on cancellation. A changed SDK call path fails closed.
    """
    from mineru.backend.analysis.pdf import pipeline

    original = pipeline.get_vlm_predictor
    receipt = dict(layout=0, recognition=0)

    class Counted:
        def __init__(self, inner):
            self.inner = inner

        def __getattr__(self, key):
            return getattr(self.inner, key)

        def batch_two_step_extract(self, images, **kwargs):
            pages = self.inner.batch_two_step_extract(images=images, **kwargs)
            if len(pages) != len(images):
                raise ValueError("Incomplete VLM layout")
            receipt["layout"] += len(pages)
            return pages

        def batch_extract_with_layout(self, images, **kwargs):
            # After joint geometric correction the SDK supplies local layout.
            # Require a full visual pass for those pages as well.
            visual = self.inner.batch_two_step_extract(
                images=images, image_analysis=True
            )
            if len(visual) != len(images):
                raise ValueError("Incomplete VLM review")
            pages = self.inner.batch_extract_with_layout(images=images, **kwargs)
            if len(pages) != len(images):
                raise ValueError("Incomplete VLM recognition")
            receipt["recognition"] += len(pages)
            return pages

    def factory(*args, **kwargs):
        predictor, backend = original(*args, **kwargs)
        receipt["backend"] = backend
        return Counted(predictor), backend

    pipeline.get_vlm_predictor = factory
    try:
        yield receipt
    finally:
        pipeline.get_vlm_predictor = original


def parse_pdf(source, folder, mode):
    os.environ.update(
        MINERU_TELEMETRY_DISABLED="1", HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_OFFLINE="1"
    )
    import onnxruntime as ort

    ort.disable_telemetry_events()
    from mineru.config import get_config
    from mineru.parser import parse
    from mineru.parser.writer import FileBasedDataWriter

    config = get_config()
    if version("mineru") != VERSION or config.model.source != "local":
        raise ValueError("Check offline model source and pinned version")
    if config.model.vlm.server_url or any(
        config.llm_aided.features.model_dump().values()
    ):
        raise ValueError("Only local models supported by this offline worker")
    if mode not in ("auto", "ocr"):
        raise ValueError("Unsupported text source")
    with measured_inference() as receipt:
        result = parse(
            source,
            tier="advanced",
            ocr_mode=mode,
            image_analysis=True,
            page_range="all",
        )
    if (
        result.pagination_plan_json
        or len(result.pages) != receipt["layout"] + receipt["recognition"]
    ):
        raise ValueError("Cannot verify original page coverage")
    result.save(FileBasedDataWriter(str(folder)))
    # Default Markdown merges continuation rows. Also render each source page
    # independently for precise citations and rechecking multi-page tables.
    from mineru.parser import ParseResult

    exported = ParseResult.from_json((folder / "middle_json.json").read_text())
    pages = []
    for page in exported.pages:
        single = exported.middle_json.model_copy(
            update={"pages": [page], "is_full_document": False}
        )
        pages.append(ParseResult(single).markdown(add_markers=True))
    (folder / "pages.json").write_text(json.dumps(pages, ensure_ascii=False))
    return receipt


def process(folder, request):
    source = folder / "source.pdf"
    if request["profile"] != PROFILE or sha(source) != request["sha"]:
        raise ValueError("Stale PDF")
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as scratch:
        output = Path(scratch)
        proof = parse_pdf(source, output, request["mode"])
        proof.update(
            sha=request["sha"],
            profile=PROFILE,
            version=VERSION,
            mode=request["mode"],
            seconds=round(time.monotonic() - started, 2),
        )
        with zipfile.ZipFile(
            folder / "pending.zip", "w", compression=zipfile.ZIP_DEFLATED
        ) as z:
            z.writestr("receipt.json", json.dumps(proof))
            for file in output.rglob("*"):
                if file.is_file():
                    z.write(file, file.relative_to(output).as_posix())
        if (folder / "request.json").exists():
            os.replace(folder / "pending.zip", folder / "result.zip")


def run_child(root, folder):
    # Fresh process group per lease. Release CPU/GPU model memory at night end
    # and propagate cancellation to any engine subprocesses.
    command = [
        sys.executable,
        "-B",
        str(Path(__file__).resolve()),
        str(root),
        "--job",
        folder.name,
    ]
    with subprocess.Popen(command, start_new_session=True) as child:
        try:
            while child.poll() is None:
                if not (folder / "request.json").is_file():
                    return
                atomic(root / "heartbeat", PROFILE.encode())
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
            if child.returncode or not (folder / "result.zip").is_file():
                raise RuntimeError("Parser exited without verified output")
        finally:
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def poll(root):
    atomic(root / "heartbeat", PROFILE.encode())
    for path in sorted(root.glob("*/request.json")):
        folder = path.parent
        if not re.fullmatch("[0-9a-f]{32}", folder.name) or folder.is_symlink():
            continue
        if any((folder / name).exists() for name in ("result.zip", "error")):
            continue
        try:
            request = json.loads(path.read_bytes())
            if time.time() >= request["until"]:
                continue
            atomic(folder / "started", b"1")
            run_child(root, folder)
        except Exception as exc:
            # Avoid logging document text or internal paths in the shared status.
            if path.exists():
                print("MinerU:", folder.name, type(exc).__name__, flush=True)
                try:
                    atomic(folder / "error", type(exc).__name__.encode())
                except FileNotFoundError:
                    pass
        return


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("exchange", type=Path)
    ap.add_argument("--job", help=argparse.SUPPRESS)
    args = ap.parse_args()
    os.umask(0o077)
    os.environ.update(
        MINERU_MODEL_SOURCE="local", HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"
    )
    args.exchange.mkdir(exist_ok=True, parents=True)
    if args.job is not None:
        if not re.fullmatch("[0-9a-f]{32}", args.job):
            raise SystemExit(2)
        folder = args.exchange / args.job
        try:
            process(folder, json.loads((folder / "request.json").read_bytes()))
        except Exception as exc:
            print("MinerU parser:", type(exc).__name__, flush=True)
            raise SystemExit(1) from None
        raise SystemExit(0)

    # Drain the active process group even when the service manager sends TERM.
    def terminate_worker(signum, frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, terminate_worker)
    with (args.exchange / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            while True:
                poll(args.exchange)
                time.sleep(2)
        finally:
            (args.exchange / "heartbeat").unlink(missing_ok=True)
