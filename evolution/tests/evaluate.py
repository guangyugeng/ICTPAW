"""Run task files against an isolated temporary center, without approval or publication."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..service import Center
from ..slots import require
from ..spec import needs_model, validate


def evaluate(path, allow_model):
    require(path.stat().st_size <= 200000, "任务文件过大")
    task = validate(json.loads(path.read_text(encoding="utf-8")))
    require(allow_model or not needs_model(task), "真实模型任务需加 --model")
    with TemporaryDirectory() as home:
        center = Center(home, lambda _: True)
        try:
            key = center.submit("test", "offline", "benchmark", task)
            require(center.run_one(), "任务未执行")
            job = center.db.detail(key)
            require(job["state"] in ("review", "blocked"), job["message"])
            result = job["result"]
            checks = []
            for event in job["events"]:
                if event["type"] != "measurement":
                    continue
                data = event["data"]
                rows = data["rows"]
                checks.append(
                    dict(
                        split=data["split"],
                        version=data["version"],
                        passed=sum(r["passed"] for r in rows),
                        count=len(rows),
                        tokens=data["tokens"],
                    )
                )
            require(job["tokens"] == result["tokens"], "任务用量不一致")
            require(
                bool(result["eligible"]) == (job["state"] == "review"), "验收状态不一致"
            )
            return dict(
                name=task["name"],
                state=job["state"],
                selected=result["version"],
                reasons=result["reasons"],
                measurements=checks,
                tokens=job["tokens"],
                saved=result["saved"],
                percent=result["percent"],
                payback=result["payback"],
            )
        finally:
            center.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", type=Path, nargs="+")
    parser.add_argument(
        "--model", action="store_true", help="Permit real model requests"
    )
    args = parser.parse_args()
    for path in args.tasks:
        print(json.dumps(evaluate(path, args.model), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
