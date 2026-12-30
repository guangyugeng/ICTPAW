"""Image-only entrypoint. Not imported by the Hub or any extension."""

import base64
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile


def limit():
    for key, cap in [
        (resource.RLIMIT_CPU, 30),
        (resource.RLIMIT_FSIZE, 8388608),
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_NOFILE, 96),
        (resource.RLIMIT_NPROC, 40),
    ]:
        _, hard = resource.getrlimit(key)
        val = min(cap, hard) if hard >= 0 else cap
        resource.setrlimit(key, (val, val))


def process():
    os.umask(0o077)
    job = json.loads(Path("/tmp/sop-job.json").read_bytes())
    Path("/tmp/sop-job.json").unlink()
    directory = Path(tempfile.mkdtemp(dir="/tmp"))
    os.chdir(directory)
    Path("inputs").mkdir()
    Path("out").mkdir()
    for name, val in job["files"].items():
        if Path(name).name != name or name in (".", ".."):
            raise ValueError()
        (Path("inputs") / name).write_bytes(base64.b64decode(val, validate=True))
    Path("params.json").write_text(json.dumps(job["params"]))
    Path("task.py").write_text(job["source"])
    Path("start.py").write_text("""import json,runpy
from pathlib import Path
runpy.run_path('task.py',run_name='__main__',init_globals=dict(params=json.loads(Path('params.json').read_text()),inputs=Path('inputs'),out=Path('out')))
""")
    with open("output", "xb+") as log:
        result = subprocess.run(
            [sys.executable, "-I", "-B", "start.py"],
            timeout=35,
            env={
                "HOME": str(directory),
                "LANG": "C.UTF-8",
                "PATH": "/opt/sop/venv/bin:/usr/bin:/bin",
                "OPENBLAS_NUM_THREADS": "1",
                "OMP_NUM_THREADS": "1",
                "MPLBACKEND": "Agg",
                "PIP_NO_INDEX": "1",
            },
            preexec_fn=limit,
            stdout=log,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
        if result.returncode:
            return dict(ok=False, error="python")
        log.seek(0)
        raw = log.read(65537)
    if len(raw) > 65536:
        return dict(ok=False, error="oversize")
    files = {}
    remaining = 4194304
    for path in Path("out").iterdir():
        if (
            len(files) >= 8
            or path.is_symlink()
            or not path.is_file()
            or len(path.name) > 100
        ):
            return dict(ok=False, error="oversize")
        with path.open("rb") as fd:
            body = fd.read(remaining + 1)
        remaining -= len(body)
        if remaining < 0:
            return dict(ok=False, error="oversize")
        files[path.name] = base64.b64encode(body).decode()
    return dict(ok=True, stdout=raw.decode(), files=files)


if __name__ == "__main__":
    try:
        if (os.getuid(), os.getgid()) != (10001, 10001):
            raise ValueError()
        answer = process()
    except subprocess.TimeoutExpired:
        answer = dict(ok=False, error="timeout")
    except Exception:
        answer = dict(ok=False, error="python")
    with open("/tmp/sop-answer.json", "x") as dst:
        json.dump(answer, dst, ensure_ascii=False)
