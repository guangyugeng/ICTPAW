"""Use a temporary Hub store and its real component slots. No production data or schedule."""

import argparse
import io
import json
import tempfile
import zipfile
from pathlib import Path

from evolution.hub import package
from evolution.service import Center
from evolution.store import Conflict
from fixtures import HOME, WEB


def check(center, case):
    spec, trial = case["task"], case["trial"]
    name = spec["name"]
    assert trial["input"] not in {r["input"] for r in spec["training"] + spec["holdout"]}
    print("START", name, flush=True)
    key = center.submit("author", "学员", "submit-" + name, spec)
    assert center.run_one()
    task = center.db.detail(key)
    result = task["result"] or {}
    summary = dict(
        name=name,
        state=task["state"],
        tokens=task["tokens"],
        before=result.get("before"),
        after=result.get("after"),
        reasons=result.get("reasons"),
        model=(task["model"] or {}).get("name"),
    )
    print(summary, task["message"][:100] if task["message"] else "", flush=True)
    assert task["state"] in ("blocked", "review")
    summary["scores"] = []
    for event in task["events"]:
        d = event["data"]
        if event["type"] == "measurement":
            summary["scores"].append(
                dict(
                    split=d["split"],
                    version=d["version"],
                    tokens=d["tokens"],
                    matched=sum(v["passed"] for v in d["rows"]),
                    total=len(d["rows"]),
                    failures=[
                        dict(index=i + 1, expected=v["expected"], actual=v["actual"][:60])
                        for i, v in enumerate(d["rows"])
                        if not v["passed"]
                    ],
                )
            )
        if event["type"] == "etch":
            summary["replayed"] = d.get("replayed", 0)
        if event["type"] == "skill":
            summary["batch"] = d["batch"]
    if name.endswith("-stop"):
        assert task["state"] == "blocked" and summary["after"]["score"] == 0
    elif spec["kind"] != "prompt":
        assert task["state"] == "review" and summary["after"]["steps"] == 2 and summary["replayed"] == 4
    if task["state"] != "review":
        return summary
    try:
        center.review(key, "author", True, "校验自审拒绝")
    except Conflict:
        summary["selfApprovalDenied"] = True
    else:
        raise AssertionError("self approval")
    center.review(key, "reviewer", True, "已核对训练、留出、候选和异常样本，仅在隔离环境内试用")
    with zipfile.ZipFile(io.BytesIO(package(center.db.detail(key)).body)) as z:
        assert z.testzip() is None and "asset.json" in z.namelist()
        summary["export"] = sorted(z.namelist())
    uid = center.run_asset("author", "学员", "trial-" + name, name, trial["input"])
    assert center.run_one()
    live = center.db.detail(uid)
    assert live["state"] == "completed"
    summary["trial"] = dict(
        tokens=live["tokens"],
        matched=trial["expected"] == live["result"]["output"],
        actual=live["result"]["output"],
        replayed=(live["result"].get("etch") or {}).get("verified", False),
    )
    center.db.rollback("reviewer", name, 1, "演练结束，撤回测试版本")
    try:
        center.run_asset("author", "学员", "after-" + name, name, "已经撤回")
    except Conflict:
        summary["rollbackVerified"] = True
    else:
        raise AssertionError("withdrawn version")
    print("TRIAL", name, summary["trial"]["matched"], flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model", action="store_true", help="Also call the configured, metered intranet model"
    )
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not __debug__ or args.output.exists():
        raise SystemExit("Use a new output path and keep assertions enabled")
    data = json.loads((WEB / "office-data.js").read_text().split("=", 1)[1].strip()[:-1])
    report = []
    with tempfile.TemporaryDirectory() as folder:
        center = Center(folder, lambda _: True)
        try:
            for kind in ["sop", "stop", "skill"] + (["prompt", "repair"] if args.model else []):
                for key, group in data["lessons"].items():
                    case = group[kind]
                    assert case["task"] == json.loads(
                        (HOME / "templates" / key / (kind + ".json")).read_text()
                    )
                    report.append(check(center, case))
                    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            total = sum(x["tokens"] + x.get("trial", {}).get("tokens", 0) for x in report)
            assert total == sum(x["total"] for x in center.db.costs()["series"])
            print("PASS", len(report), "jobs", total, "tokens")
        finally:
            center.close()


if __name__ == "__main__":
    main()
