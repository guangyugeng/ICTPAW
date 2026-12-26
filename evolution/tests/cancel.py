"""Interrupt a pending adapter bootstrap, then check the next real job."""

import tempfile
import time

from ..service import Center
from .fixture import sample


def wait_state(db, key, expected, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        job = db.detail(key)
        if job["state"] == expected:
            return job
        if job["state"] in ("failed", "interrupted"):
            raise AssertionError(job["message"])
        time.sleep(0.1)
    raise TimeoutError(expected)


def main():
    with tempfile.TemporaryDirectory() as root:
        center = Center(root, lambda _: True)
        try:
            key = center.submit("admin", "a", "original", sample())
            center.start()
            wait_state(center.db, key, "running", 30)
            start = time.monotonic()
            center.db.cancel(key, "admin")
            wait_state(center.db, key, "cancelled", 20)
            print("PASS cancelled in", round(time.monotonic() - start, 2), flush=True)
            new = center.retry("admin", "a", "new-run", key)
            assert wait_state(center.db, new, "review", 240)["parent"] == key
            assert center.db.detail(key)["state"] == "cancelled"
            print("PASS retry following cancellation", flush=True)
        finally:
            center.close()


if __name__ == "__main__":
    main()
