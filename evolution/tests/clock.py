"""Wait for one real minute boundary in a private temporary test database."""

import tempfile
import time
from datetime import datetime, timedelta

from evolution.service import ZONE, Center
from evolution.tests.fixture import sample


def main():
    with tempfile.TemporaryDirectory() as root:
        center = Center(root, lambda _: True)
        try:
            key = center.submit("admin", "test", "source", sample())
            center.db.cancel(key, "admin")
            due = (datetime.now(ZONE) + timedelta(seconds=75)).replace(
                second=0, microsecond=0
            )
            center.schedule("admin", "test", key, due.hour, due.minute, True)
            center.start()
            print("waiting for", due.isoformat(), flush=True)
            run = None
            while time.time() < due.timestamp() + 300:
                data = center.db.overview()
                run = data["schedules"][0]["last_job"]
                if run:
                    child = center.db.detail(run)
                    assert child["parent"] == key
                    assert due.timestamp() <= child["created"] <= due.timestamp() + 12
                    if child["state"] not in ("queued", "running"):
                        assert child["state"] == "review", child["message"]
                        assert len(data["jobs"]) == 2
                        print(
                            "PASS dispatch lag",
                            int(child["created"] - due.timestamp()),
                            "seconds, one run, awaiting review",
                        )
                        return
                time.sleep(1)
            raise TimeoutError("scheduled job did not complete")
        finally:
            center.close()


if __name__ == "__main__":
    main()
