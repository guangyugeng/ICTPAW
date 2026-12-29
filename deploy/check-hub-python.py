"""Verify the Hub venv before starting Local. Optional offline install-time relink."""

import argparse
import os
import subprocess
import sys
import uuid
from pathlib import Path


def check(home, interpreter=None):
    home = Path(home).resolve(strict=True)
    exe = home / "bin/python"
    cfg = dict(
        line.split(" = ", 1)
        for line in (home / "pyvenv.cfg").read_text().splitlines()
        if " = " in line
    )
    if not (home / "bin").resolve().is_relative_to(home):
        raise ValueError("venv bin must be inside the installation")
    if not exe.is_symlink() and not exe.is_file():
        raise ValueError("venv/bin/python is missing, rebuild the offline environment")
    base = Path(interpreter or exe).resolve(strict=True)
    if interpreter and not Path(interpreter).is_absolute():
        raise ValueError("set an absolute trusted Python path")
    # QwenPaw mounts the resolved base and venv read-only, then replaces /tmp.
    if any(
        str(p).startswith(("/tmp/", "/workspace/", "/secrets/", "/backups/"))
        for p in (home, base)
    ):
        raise ValueError("install the venv and Python outside the Local sandbox mount points")
    probe = subprocess.check_output(
        [
            str(base),
            "-I",
            "-B",
            "-c",
            "import sys;print('%s.%s'%sys.version_info[:2]);print(sys.base_prefix)",
        ],
        text=True,
        timeout=12,
    ).splitlines()
    if probe[0] != "3.11" or (cfg.get("version_info") or cfg.get("version", "")).split(".")[
        :2
    ] != ["3", "11"]:
        raise ValueError("Hub slot q2 requires a matching Python 3.11 venv")
    if Path(cfg["home"]).resolve() != base.parent or not base.is_relative_to(
        Path(probe[1]).resolve()
    ):
        raise ValueError("base Python differs from pyvenv.cfg, rebuild from offline media")
    if exe.is_symlink() and os.readlink(exe) != str(base):
        if not interpreter:
            raise ValueError("indirect interpreter link, run check-hub-python.py with --relink")
        old = os.readlink(exe)
        link = exe.with_name(".hub-python-" + uuid.uuid4().hex)
        try:
            link.symlink_to(base)
            os.replace(link, exe)
            try:
                verify(exe, home)
            except BaseException:
                link.symlink_to(old)
                os.replace(link, exe)
                raise
        finally:
            link.unlink(missing_ok=True)
        return
    verify(exe, home)


def verify(exe, home):
    subprocess.run(
        [
            str(exe),
            "-I",
            "-B",
            "-c",
            "import sys, pathlib, importlib.util; "
            "sys.exit(0 if pathlib.Path(sys.prefix).resolve()==pathlib.Path(sys.argv[1]) "
            "and importlib.util.find_spec('qwenpaw') else 1)",
            str(home),
        ],
        timeout=15,
        check=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("venv")
    parser.add_argument("--relink", metavar="TRUSTED_PYTHON311")
    args = parser.parse_args()
    try:
        check(args.venv, args.relink)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(
            "Hub Python preflight failed: %s. Check pyvenv.cfg and offline installation." % exc
        )
    print("Hub Python preflight OK")
