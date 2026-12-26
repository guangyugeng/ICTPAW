"""Parallel clients, a single durable dispatcher, and real approved plan replays."""

import argparse
import os
import resource
import time
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory

from evolution.service import Center
from evolution.tests.fixture import sample


def wait_for(center, key, target):
    limit = time.monotonic() + 360
    while time.monotonic() < limit:
        data = center.db.detail(key)
        if data["state"] == target:
            return data
        if data["state"] not in {"queued", "running"}:
            raise AssertionError((data["state"], data["message"]))
        time.sleep(0.1)
    raise TimeoutError(target)


def main(groups):
    with TemporaryDirectory() as d:
        center = Center(d, lambda _: True)
        center.start()
        started = time.monotonic()
        try:
            key = center.submit("one", "author", "create", sample())
            wait_for(center, key, "review")
            center.review(key, "two", True, "qualification")

            def submit(i):
                return center.run_asset(
                    "one", "author", f"request-{i}", "text-format", f"  中文 ab-{i} "
                )

            def process(i):
                item = wait_for(center, submit(i), "completed")
                assert item["result"]["output"] == f"[中文 AB-{i}]"
                assert item["result"]["etch"]["verified"]

            with ThreadPoolExecutor(max_workers=8) as executor:
                for group in range(groups):
                    index = range(12 * group, 12 * (group + 1))
                    ids = list(
                        executor.map(submit, [i for i in index for _ in range(3)])
                    )
                    assert len(set(ids)) == 12
                    list(executor.map(process, index))
                    overview = center.db.overview()
                    counts = overview["counts"]
                    assert counts == {"approved": 1, "completed": 12 * (group + 1)}, (
                        counts
                    )
                    assert len(overview["audit"]) <= 100
                    assert not overview["totals"]["tokens"]
                    usage = center.db.costs()
                    assert usage["assets"][0]["executions"] == 12 * (group + 1)
                    print(
                        "PASS",
                        group + 1,
                        counts["completed"],
                        "live assets",
                        round(time.monotonic() - started, 2),
                        "rss_kib",
                        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                        "fds",
                        len(os.listdir("/proc/self/fd")),
                        flush=True,
                    )
            ids = []
            for skip in range(0, groups * 12, 50):
                ids.extend(
                    t["id"] for t in center.db.overview(skip, "completed")["jobs"]
                )
            assert len(set(ids)) == len(ids) == groups * 12
            print(
                "TOTAL", len(ids), "executions", len(ids) * 4, "submissions", flush=True
            )
        finally:
            center.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groups", type=int, default=6)
    args = parser.parse_args()
    main(args.groups)
