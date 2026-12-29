"""Private stdin pipe to the pinned TeamEvolver skill and replay modules."""

import hashlib
import json
import sys
from pathlib import Path


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def build(data):
    from team_skills.candidates.static_checks import validate_candidate_bundle
    from team_skills.library.bundle import (
        attach_bundle_payload,
        bundle_tree_sha256,
        candidate_skill_bundle,
        diff_skill_bundles,
    )
    from team_skills.library.render import build_skill_md

    spec = data["spec"]
    skill = {"name": data["name"], "description": spec["title"], "content": data["instruction"]}
    text = build_skill_md(skill)
    only = {"SKILL.md": text.encode()}
    diff = diff_skill_bundles({}, only)
    payload = attach_bundle_payload(
        skill,
        only,
        file_changes=[{"path": "SKILL.md", "operation": "upsert"}],
        preserve_entrypoint=True,
    )
    assert candidate_skill_bundle(payload) == only
    report = validate_candidate_bundle(payload)
    return dict(
        content=text, tree=bundle_tree_sha256(only), static=report, changes=diff.get("files", [])
    )


def compare(data):
    from team_replay.comparison import compare_replay_pair, summarize_comparisons
    from team_replay.metrics import compare_efficiency
    from team_replay.policy import (
        normalize_case_checklist,
        normalize_checklist_report,
        select_replay_cases,
    )

    outputs = []
    reports = []
    rows = data["rows"]
    for label, i in select_replay_cases([{"case_id": str(i + 1)} for i in range(len(rows))]):
        r = rows[i]
        branches, checks = {}, {}
        expected = [dict(id="required", text=r["must"], kind="output")]
        if r["avoid"]:
            expected.append(
                dict(id="forbidden", text=r["avoid"], kind="output", polarity="must_not")
            )
        checklist = normalize_case_checklist({"checks": expected})
        for branch, version in (("baseline", "base"), ("candidate", "candidate")):
            answer = r[version]
            text = answer["text"]
            items = [
                dict(
                    id="required",
                    satisfied=bool(answer["ok"]),
                    evidence=text,
                )
            ]
            if r["avoid"]:
                items.append(
                    dict(
                        id="forbidden",
                        satisfied=not answer["forbidden"]
                        if "forbidden" in answer
                        else r["avoid"] not in text,
                        evidence=text,
                    )
                )
            info = dict(judge="OpenJudge+ICTPAW", items=items)
            rep = normalize_checklist_report(
                {"checklist_report": info}, expected_checklist=checklist
            )
            checks[branch] = rep
            branches[branch] = dict(
                ok=bool(text),
                status="completed" if rep["all_satisfied"] else "checklist_incomplete",
                interaction_turns=1,
                tool_call_count=0,
                total_tokens=answer.get("tokens"),
                api_calls=1,
                execution_manifest_hash=fingerprint(data["manifest"]),
                context_input_hash=fingerprint([r["question"], checklist]),
            )
        eff = compare_efficiency(branches["baseline"], branches["candidate"], checklists=checks)
        result = compare_replay_pair(
            branches, checks, eff, runtime_type="qwenpaw-hub", method="full_ab"
        )
        outputs.append((label, dict(comparison=result)))
        reports.append(
            dict(
                case=label,
                winner=result["winner"],
                basis=result["basis"],
                baseline=checks["baseline"]["all_satisfied"],
                candidate=checks["candidate"]["all_satisfied"],
                tokens=eff["dimensions"]["total_tokens"],
                context=branches["candidate"]["context_input_hash"],
            )
        )
    summary = summarize_comparisons(outputs)
    return dict(
        winner=summary["winner"],
        basis=summary["basis"],
        cases=reports,
        manifest=fingerprint(data["manifest"]),
        passed=len(reports) >= 2
        and summary["winner"] == "candidate"
        and all(r["candidate"] for r in reports),
    )


if __name__ == "__main__":
    # Namespace packages intentionally avoid initialization of the upstream web stacks.
    sys.path.insert(0, str(Path(__file__).resolve().parent / "upstream" / "teamEvolver"))
    data = json.load(sys.stdin)
    result = {"build": build, "compare": compare}[data["op"]](data)
    print(json.dumps(result, ensure_ascii=False))
