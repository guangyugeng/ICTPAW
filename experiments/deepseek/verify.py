"""Offline reconciliation of response content, provider counters, center ledger and outcomes."""

import argparse
import json
from collections import Counter
from pathlib import Path

from live import MODEL, sha
from paired import grade

HERE = Path(__file__).resolve().parent
FIELD = HERE.parent / "field/out"


def get(path):
    return json.loads(path.read_text(encoding="utf-8"))


def log(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def totals(rows):
    def count(k):
        return sum(r["usage"][k] for r in rows)

    return dict(
        calls=len(rows),
        input=count("prompt_tokens"),
        output=count("completion_tokens"),
        cache_hit=count("prompt_cache_hit_tokens"),
        total=count("total_tokens"),
    )


def check_center(base, receipts):
    out = base / "out"
    assert sorted((base / "log/status.txt").read_text().splitlines()) == sorted(
        x + " 0" for x in "prompts repair bounded short control replace_model".split()
    )
    ledger = [v for p in (out / "costs").glob("*.json") for v in get(p)["series"]]
    for key in ("input", "output", "total"):
        assert sum(x[key] for x in ledger) == totals(receipts)[key], key
    recorded, live_usage, trials, jobs = [], [], [], {}
    for path in sorted((out / "jobs").glob("*.json")):
        key, job = path.stem, get(path)
        assert job["tokens"] == sum(x["total"] for x in job["usage"])
        recorded.extend(job["usage"])
        splits = {"training": set(), "holdout": set()}
        for m in job["measurements"]:
            rows = m["rows"]
            assert m["tokens"] == sum(r["tokens"] for r in rows)
            assert all(r["passed"] == (r["actual"] == r["expected"]) for r in rows)
            assert m["score"] == sum(r["passed"] for r in rows) / len(rows)
            splits[m["split"]].update(r["inputSHA256"] for r in rows)
        assert not splits["training"] & splits["holdout"]
        release = out / "live" / path.name
        runs = []
        if release.exists():
            entry = get(release)
            assert all(
                entry[f]
                for f in (
                    "exported",
                    "selfApprovalDenied",
                    "independentTestAccount",
                    "rollback",
                    "withdrawnBlocked",
                )
            )
            assert job["state"] == "review"
            if job["kind"] == "skill":
                assert job["batch"][0]["mode"] == "native-batch"
                assert job["batch"][0]["verified"] == len(splits["holdout"])
            runs = entry["runs"]
            for r in runs:
                assert r["ok"] and r["expected"] == r["actual"]
                assert r["sha"] not in splits["training"] | splits["holdout"]
                if r["tokens"]:
                    live_usage.append(r["tokens"])
            trials.extend(runs)
        result = job.get("result") or {}
        jobs[key] = dict(
            state=job["state"],
            tokens=job["tokens"],
            trials=len(runs),
            before=result.get("before"),
            after=result.get("after"),
        )
    assert len(jobs) == 19 and jobs["ordering-regression"]["state"] == "blocked"
    assert jobs["budget-stop"]["state"] == "failed" and jobs["budget-stop"]["tokens"] == 0
    assert len(trials) == len({v["id"] for v in trials})
    assert sum(x["live"] for x in ledger) == sum(live_usage)
    assert (
        sum(x["proposals"] for x in ledger)
        == totals([r for r in receipts if r["phase"] == "propose"])["total"]
    )
    assert Counter(x["total"] for x in recorded) + Counter(live_usage) == Counter(
        x["usage"]["total_tokens"] for x in receipts
    )
    assert sorted(x["total"] for x in recorded if x["phase"] == "propose") == sorted(
        x["usage"]["total_tokens"] for x in receipts if x["phase"] == "propose"
    )
    batch = get(out / "batch-verification.json")
    reference = get(FIELD / "batch-verification.json")
    keys = ("group", "key", "index", "score", "hash")
    assert len(batch) == 316
    assert [tuple(v[k] for k in keys) for v in batch] == [tuple(v[k] for k in keys) for v in reference]
    for v in batch:
        assert v["source"] == get(out / "assets" / (v["group"] + "-skill") / "asset.json")["source"]
    return dict(
        **totals(receipts),
        jobs=jobs,
        proposals=sum(v["proposals"] for v in ledger),
        live_tokens=sum(live_usage),
        trials=len(trials),
        replayed=sum(r["replayed"] for r in trials),
        releases=sum(bool(v["trials"]) for v in jobs.values()),
        batch=len(batch),
    )


def evaluate(root, sources=None):
    assert __debug__, "Run Python without -O"
    center_log = log(root / "current/log/usage.jsonl")
    assert all(r.get("phase") in ("center", "propose") for r in center_log)
    center = check_center(root / "current", center_log)
    docs, full, compact, follow, tasks, parts = [], {}, {}, {}, {}, {}
    if sources:
        from cases import cases, messages
        from supplement import archive, followup

        build = dict(docs=cases, archive=archive, followup=followup)
    for folder, count, fields in [("docs", 43, 524), ("archive", 5, 99), ("followup", 3, 22)]:
        path = root / folder
        assert not (path / "network-errors.jsonl").exists()
        protocol = get(path / "protocol.json")
        by_id = {t["id"]: t for t in protocol}
        assert len(by_id) == len(protocol) == count and sum(len(t["gold"]) for t in protocol) == fields
        if sources:
            original = {t["id"]: t for t in build[folder](sources)}
            assert set(original) == set(by_id)
            for key, t in original.items():
                frozen = {k: v for k, v in t.items() if k not in ("full", "selected")}
                assert by_id[key] == dict(frozen, fullHash=sha(t["full"]), selectedHash=sha(t["selected"]))
        if folder != "followup":
            assert set(tasks).isdisjoint(by_id)
            tasks.update(by_id)
        else:
            for k, t in by_id.items():
                assert tasks[k]["gold"] == t["gold"] and t["selectedHash"] == tasks[k]["selectedHash"]
        rows = log(path / "usage.jsonl")
        modes = ["selected"] if folder == "followup" else ["full", "selected"]
        assert Counter((v["case"], v["mode"]) for v in rows) == Counter((k, m) for k in by_id for m in modes)
        for r in rows:
            key, mode = r["case"], r["mode"]
            meta = by_id[key]
            if sources:
                prompt = json.dumps(messages(original[key], mode), ensure_ascii=False, separators=(",", ":"))
                assert sha(prompt) == r["inputHash"]
            assert r["phase"] == "document" and sha(r["response"]) == r["answerHash"]
            bits = (
                grade(r["response"], meta["gold"]) if r["finish"] == "stop" else [False] * len(meta["gold"])
            )
            assert len(bits) == r["fields"] and sum(bits) == r["correct"]
            assert [i + 1 for i, ok in enumerate(bits) if not ok] == r["misses"]
            target = follow if folder == "followup" else full if mode == "full" else compact
            target[key] = r
        docs.extend(rows)
        parts[folder] = list(by_id)
    every = docs + center_log
    assert len({x["requestHash"] for x in every}) == len(every)
    assert len({x["inputHash"] for x in docs}) == len(docs)
    for r in every:
        u = r["usage"]
        assert r["model"] == MODEL and u["prompt_tokens"] + u["completion_tokens"] == u["total_tokens"]
        assert u["prompt_cache_hit_tokens"] + u["prompt_cache_miss_tokens"] == u["prompt_tokens"]
        assert all(
            type(u[k]) is int and u[k] >= 0
            for k in (
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "prompt_cache_hit_tokens",
                "prompt_cache_miss_tokens",
            )
        )
    both = [k for k in tasks if not full[k]["misses"] and not compact[k]["misses"]]

    def section(keys):
        def total(index):
            rows = [index[k] for k in keys if k in index]
            return dict(**totals(rows), correct=sum(v["correct"] for v in rows))

        a, b, c = map(total, (full, compact, follow))
        return dict(
            pairs=len(keys),
            fields=sum(len(tasks[k]["gold"]) for k in keys),
            full=a,
            selected=b,
            retry=c,
            saved=a["total"] - b["total"] - c["total"],
            final=sum(follow.get(k, compact[k])["correct"] for k in keys),
        )

    scope = section(tasks)
    baseline = scope["full"]["total"]
    cost = scope["selected"]["total"] + scope["retry"]["total"] + center["total"]
    assert baseline + cost == totals(every)["total"]
    safe_base = section(both)["full"]["total"]
    fail = [k for k in tasks if k not in both]
    return dict(
        model=MODEL,
        combined=totals(every),
        center=center,
        documents=scope,
        by_group={
            g: section([k for k, t in tasks.items() if t["group"] == g])
            for g in sorted({t["group"] for t in tasks.values()})
        },
        primary=section(parts["docs"]),
        supplement=section(parts["archive"]),
        primary_net=section(parts["docs"])["saved"] - center["total"],
        baseline=baseline,
        optimized=cost,
        net=baseline - cost,
        percentage=round(100 * (baseline - cost) / baseline, 2),
        strict=dict(excluded=fail, pairs=len(both), baseline=safe_base, net=safe_base - cost),
        outstanding={k: follow.get(k, v)["misses"] for k, v in compact.items() if follow.get(k, v)["misses"]},
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--root", type=Path, default=HERE)
    cli.add_argument(
        "--sources", type=Path, help="optional offline source folder containing input/ and work.json"
    )
    cli.add_argument("--write", action="store_true", help="write a summary for a new run")
    args = cli.parse_args()
    if not __debug__:
        raise SystemExit("Run Python without -O")
    result = evaluate(args.root, args.sources)
    out = args.root / "summary.json"
    if args.write:
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    else:
        assert get(out) == result, "recorded summary differs"
    print("PASS", result["combined"]["calls"], "calls", result["combined"]["total"], "total tokens")
    print("Net", result["net"], "strict", result["strict"]["net"], "pending", result["outstanding"])
