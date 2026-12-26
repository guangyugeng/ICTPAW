"""Terminate a disposable worker, restart a real Hub queue and exercise version drift."""

import subprocess
import sys
import tempfile
from pathlib import Path

from ..bridge import Pool
from ..registry import defaults, resolve
from ..service import Center
from ..store import Store
from .fixture import sample


def main():
    pins = resolve(defaults())
    with Pool() as pool:
        first = pool.get("sop", pins["sop"])
        first.p.kill()
        first.p.wait()
        assert pool.get("sop", pins["sop"]).p.pid != first.p.pid
        assert pool.call(pins, "sop", steps=["trim"], checkpoint=None)["waiting"]
        changed = {**pins, "sop": dict(pins["sop"], digest="0" * 64)}
        try:
            pool.call(changed, "sop", steps=["trim"], checkpoint=None)
        except ValueError as e:
            assert "mismatch" in str(e)
        else:
            raise AssertionError("Digest mismatch must fail closed")
    print("PASS cold restart and changed digest rejection", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        center = Center(tmp, lambda user: True)
        a = center.submit("author", "admin", "first", sample())
        b = center.submit("author", "admin", "second", sample())
        center.close()
        program = """import os,sys
from evolution.service import Center
from evolution.store import log
c=Center(sys.argv[1],lambda _:True)
task=c.db.claim()
assert task["id"]==sys.argv[2]
with c.db.tx() as conn:
    log(conn,task["id"],"usage",dict(total=7,input=5,output=2,phase="execute"))
os._exit(44)
"""
        child = subprocess.run([sys.executable, "-c", program, tmp, a], check=False)
        assert child.returncode == 44
        fresh = Store(Path(tmp))
        fresh.recover()
        assert fresh.detail(a)["state"] == "interrupted"
        assert fresh.detail(a)["tokens"] == 7
        assert fresh.claim()["id"] == b
        fresh.cancel(b, "admin")
        fresh.recover()
        assert fresh.detail(b)["state"] == "cancelled"
        assert not fresh.claim()
        print(
            "PASS process exit and token preservation, no automatic spending after restart"
        )


if __name__ == "__main__":
    main()
