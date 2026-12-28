"""Re-run the fixed public corpus. No paid inference unless --live is explicitly set."""

import argparse
import getpass
import hashlib
import json
import os
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

from live import MODEL, center
from paired import benchmark
from supplement import extra
from verify import FIELD, HERE, evaluate, get

PUBLIC_DATASET = "e3161e8496f15f46596c47c345f6d8d4aaf264385226b1dfd3199b884cb23be3"
ROOT = HERE.parents[1]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def transport(key):
    guard = threading.Lock()
    totals = [0, 0]

    def invoke(payload):
        if (
            payload["model"] != MODEL
            or payload["thinking"] != {"type": "disabled"}
            or not 0 < payload["max_tokens"] <= 384
        ):
            raise ValueError("invalid request")
        with guard:
            # Stop dispatching after the limit; concurrent calls already in flight may finish.
            if totals[0] >= 360 or totals[1] >= 400000:
                raise ValueError("benchmark limit")
            totals[0] += 1
        req = urllib.request.Request(
            "https://api.deepseek.com/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode(),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.build_opener(NoRedirect).open(req, timeout=115) as resp:
                data = json.load(resp)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"DeepSeek HTTP {exc.code}") from None
        except Exception as exc:
            raise RuntimeError("DeepSeek " + type(exc).__name__) from None
        with guard:
            totals[1] += data["usage"]["total_tokens"]
        return data

    return invoke


def preflight(src):
    if hashlib.sha256((src / "work.json").read_bytes()).hexdigest() != PUBLIC_DATASET:
        raise ValueError("Only the frozen public fixtures are accepted")
    for name in ("req", "diff", "rules", "votes", "sources", "revisions"):
        if get(FIELD / (name + ".json")) != get(src / "out" / (name + ".json")):
            raise ValueError("Source differs: " + name)
    # Regenerate the 99 requests locally, including the follow-ups, and verify prompt hashes.
    result = evaluate(HERE, src)
    print("Preflight OK, archived requests", result["combined"]["calls"])


def deterministic(src, dest):
    wd = dest / "current"
    (wd / "log").mkdir(parents=True)
    (wd / "out").mkdir()
    shutil.copytree(FIELD.parent / "src", wd / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(src / "work.json", wd / "work.json")
    for name in ("req", "diff", "rules", "votes"):
        shutil.copyfile(FIELD / (name + ".json"), wd / "out" / (name + ".json"))
    for task in ("skills", "all_rows"):
        with (wd / "log" / (task + ".txt")).open("w") as stream:
            subprocess.run(
                [os.environ["HUB_PY"], "-B", "-u", str(wd / "src" / (task + ".py"))],
                cwd=wd,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                check=True,
                timeout=1000,
            )


def main():
    if not __debug__:
        raise SystemExit("Do not disable validation with -O")
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--dest", type=Path, help="A new, private output directory")
    parser.add_argument(
        "--live", action="store_true", help="Send fixed public inputs to the paid DeepSeek API"
    )
    parser.add_argument(
        "--local-only", action="store_true", help="Run Hub deterministic tests without a model"
    )
    args = parser.parse_args()
    os.umask(0o077)
    secret = os.environ.pop("DEEPSEEK_API_KEY", None)
    src = args.sources.resolve()
    preflight(src)
    if not (args.live or args.local_only):
        return
    if args.live and args.local_only:
        parser.error("Choose only one run mode")
    if not args.dest:
        parser.error("--dest is required for a fresh run")
    dest = args.dest.resolve()
    if ROOT in dest.parents and HERE.parent / ".runs" not in dest.parents:
        parser.error("Use a fresh directory under experiments/.runs/ or outside the repository")
    for name in ["HUB_PY", "BRIDGE_SLOTS"]:
        os.environ[name] = os.path.abspath(os.environ[name])
    os.environ.update(
        PYTHONPATH=str(ROOT),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        PIP_NO_INDEX="1",
        UV_OFFLINE="1",
        HF_HUB_OFFLINE="1",
        QWENPAW_TELEMETRY_DISABLED="true",
    )
    dest.mkdir(parents=True, exist_ok=False)
    deterministic(src, dest)
    print("Deterministic Hub suite passed")
    if args.local_only:
        return
    key = (secret or getpass.getpass("DeepSeek API key (hidden): ")).strip()
    if not key:
        raise SystemExit("Empty key")
    invoke = transport(key)
    center(invoke, dest / "current")
    benchmark(invoke, src, dest / "docs")
    extra(invoke, src, dest)
    result = evaluate(dest, src)
    (dest / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("New run, net tokens", result["net"], "strict", result["strict"]["net"])


if __name__ == "__main__":
    main()
