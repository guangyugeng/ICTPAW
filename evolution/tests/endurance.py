"""Real adapters + an operator-supplied local chat model. No mocks or Hub writes.

Run with python -m evolution.tests.endurance --seconds 9000 --matrix .
Exercise cold and warm upgrades, held-out regressions, approval and live dispatch.
"""

import argparse
import itertools
import json
import os
import resource
import tempfile
import time

from evolution.registry import defaults
from evolution.service import Center
from evolution.tests.fixture import prompt, sample


def workload(index):
    case = sample("skill" if index % 4 == 0 else "sop")
    for row in case["training"] + case["holdout"]:
        row["input"] = f" {index:04}-" + row["input"]
        row["expected"] = "[" + row["input"].strip().upper() + "]"
    if index % 3 == 1:
        # A lowercase-only training split would allow dropping upper().
        # Force that proposal, then test the independent acceptance gate.
        case["base"]["steps"] = ["trim", "upper", "label"]
        case["candidates"] = [dict(steps=["trim", "label"], prompt="conditional")]
        case["rounds"] = 1
        for row in case["training"]:
            row["input"] = row["input"].upper()
        case["etch_required"] = False
    return case


def run(seconds, matrix):
    start = time.monotonic()
    config = defaults()
    names = [list(config.values())]
    if matrix:
        names = [
            list(xs) + [config["arsi"]]
            for xs in itertools.product(
                ("q2", "q1"), ("s2", "s1"), ("j2", "j1"), ("e2", "e1")
            )
        ]
    i = 0
    while i < len(names) or time.monotonic() - start < seconds:
        slots = names[i % len(names)]
        os.environ["EVO_SLOTS"] = ",".join(slots)
        tick = time.monotonic()
        with tempfile.TemporaryDirectory() as d:
            worker = Center(d, lambda _: True)
            record = {"index": i, "slots": slots}
            try:

                def perform(key):
                    assert worker.run_one()
                    item = worker.db.detail(key)
                    assert item["state"] in ("review", "blocked", "completed"), (
                        item["state"],
                        item["message"],
                    )
                    return item

                task = workload(i)
                key = worker.submit("admin-a", "a", "compute", task)
                assert key == worker.submit("admin-a", "a", "compute", task)
                item = perform(key)
                record["case"] = task["kind"]
                record["gate"] = item["state"]
                if i % 3 == 1:
                    assert item["state"] == "blocked" and any(
                        "回退" in x for x in item["result"]["reasons"]
                    )
                else:
                    assert (
                        item["state"] == "review"
                        and item["result"]["after"]["steps"] == 2
                    )
                    worker.review(key, "admin-b", True, "test")
                    active = perform(
                        worker.run_asset(
                            "admin-a", "a", "check", task["name"], " biz-国 " + str(i)
                        )
                    )
                    assert active["result"]["output"] == "[BIZ-国 " + str(i) + "]"
                    worker.db.rollback("admin-a", task["name"], 1, "test")
                case = prompt()
                case["base"]["prompt"] = "\n".join(
                    [
                        case["candidates"][0]["prompt"]
                        if case["candidates"]
                        else case["base"]["prompt"].splitlines()[0]
                    ]
                    * (2 + i % 5)
                )
                for n, row in enumerate(case["training"] + case["holdout"]):
                    value = f"{row['input']}-{i:03d}-{n}"
                    row.update(input=value, expected=value)
                trial = perform(worker.submit("admin-a", "a", "prompt", case))
                result = trial["result"]
                record.update(
                    model=trial["state"],
                    spent=trial["tokens"],
                    before=result["before"],
                    after=result["after"],
                    saved=result["saved"],
                )
                assert trial["tokens"] > 0 and trial["tokens"] == result["tokens"]
                if trial["state"] == "review":
                    assert result["after"]["score"] == 1 and result["saved"] > 0
                assert not worker.run_one()
            finally:
                worker.close()
        i += 1
        record.update(
            elapsed=round(time.monotonic() - start, 2),
            duration=round(time.monotonic() - tick, 2),
            rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )
        print(json.dumps(record, ensure_ascii=False), flush=True)
    print(
        json.dumps(dict(done=i, elapsed=round(time.monotonic() - start, 2))), flush=True
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=0)
    parser.add_argument("--matrix", action="store_true")
    args = parser.parse_args()
    run(args.seconds, args.matrix)
