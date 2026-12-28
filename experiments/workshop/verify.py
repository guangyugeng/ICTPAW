"""Check asset parity and observed results offline. No Hub or model required."""

import json

from fixtures import HOME, WEB, ledgers, policy, read, repair, req, vote


def verify():
    browser = json.loads((WEB / "office-data.js").read_text().split("=", 1)[1].strip()[:-1])
    assert browser["ledgers"] == ledgers()
    assert browser["sources"] == {
        **{s["id"]: s["url"] for s in read("sources")},
        "old": read("revisions")["url"],
    }
    assert [len(browser["ledgers"][k]) - 1 for k in ("req", "policy", "vote")] == [132, 179, 7]
    results = json.loads((HOME / "results.json").read_text())
    by_name = {row["name"]: row for row in results}
    assert len(results) == len(by_name) == 15
    assert len(list((HOME / "templates").glob("*/*.json"))) == 15
    for key, group in (("req", req()), ("policy", policy()), ("vote", vote())):
        group["repair"] = repair(key, group["prompt"])
        assert browser["lessons"][key] == group
        for kind, case in group.items():
            spec, trial = case["task"], case["trial"]
            assert spec == json.loads((HOME / "templates" / key / (kind + ".json")).read_text())
            assert len(spec["training"]) == 6 and len(spec["holdout"]) == 4
            assert len({x["input"] for x in spec["training"] + spec["holdout"] + [trial]}) == 11
            assert spec["rule"] == "exact" and spec["min_score"] == 1
            row = by_name.pop(spec["name"])
            scores = {(s["split"], s["version"]): s for s in row["scores"]}
            assert len(scores) == len(row["scores"]) == 3 + row["after"]["version"]
            assert 0 <= row["tokens"] == sum(s["tokens"] for s in scores.values()) <= spec["budget"]
            for (split, version), score in scores.items():
                assert version in (0, 1) and split in ("training", "holdout")
                assert score["total"] == len(spec[split]) == score["matched"] + len(score["failures"])
                for failed in score["failures"]:
                    assert 1 <= failed["index"] <= len(spec[split])
                    assert spec[split][failed["index"] - 1]["expected"] == failed["expected"]
            for label in ("before", "after"):
                metric = row[label]
                s = scores["holdout", metric["version"]]
                assert metric["score"] == s["matched"] / s["total"] and metric["tokens"] == s["tokens"]
            if kind in ("sop", "skill"):
                assert row["state"] == "review" and row["selfApprovalDenied"] and row["rollbackVerified"]
                assert row["before"]["steps"] == 3 and row["after"]["steps"] == 2
                assert all(s["matched"] == s["total"] for s in scores.values())
                assert row["trial"]["matched"] and row["trial"]["actual"] == trial["expected"]
                assert row["trial"]["replayed"] and row["replayed"] == 4
                assert "asset.json" in row["export"] and "etchplan.draft.json" in row["export"]
                if kind == "skill":
                    assert row["batch"]["mode"] == "native-batch" and row["batch"]["verified"] == 4
                    assert any(n.endswith("/SKILL.md") for n in row["export"])
            else:
                assert row["state"] == "blocked" and row["reasons"] and "trial" not in row
                if kind == "stop":
                    assert scores["training", 1]["matched"] == 6
                    assert row["before"]["score"] == 1 and row["after"]["score"] == 0
                else:
                    assert row["model"] == "qwen3-1.7b" and row["tokens"] > 0
    assert not by_name
    assert sum(r["tokens"] + r.get("trial", {}).get("tokens", 0) for r in results) == 10618
    print("PASS 318 ledger entries, 15 templates, 6 approvals and rollbacks, 9 blocked, 10618 tokens")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    verify()
