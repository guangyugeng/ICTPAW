"""Produce the standalone review page from the verified run, without loading network assets."""

import json
from html import escape

from verify import HERE, evaluate, get, log

result = evaluate(HERE)
assert get(HERE / "summary.json") == result
assert result["net"] == 117842 and result["combined"]["calls"] == 284
panels = []
for folder in ("docs", "archive"):
    cases = get(HERE / folder / "protocol.json")
    rows = {(r["case"], r["mode"]): r for r in log(HERE / folder / "usage.jsonl")}
    retry = {r["case"]: r for r in log(HERE / "followup/usage.jsonl")}
    for case in cases:
        key = case["id"]
        base, selected = rows[key, "full"], rows[key, "selected"]
        last = retry.get(key, selected)
        state = "待人工复核" if last["misses"] else "复测通过" if key in retry else "首轮通过"
        evidence = []
        for label, record in [("全文", base), ("精简", selected), ("复测", retry.get(key))]:
            if record:
                evidence.append(
                    f"<tr><td>{label}</td><td>{record['correct']} / {record['fields']}</td>"
                    f"<td>{record['usage']['total_tokens']:,}</td><td>{escape(record['response'])}</td></tr>"
                )
        span = "–".join(map(str, case["span"]))
        unit = "行" if case["kind"] != "text" else "页"
        panels.append(f"""<details data-g="{case["group"]}" data-st="{state}">
<summary><b>{key}</b> {escape(case["title"])}<span>{state}</span></summary>
<p>{case["doc"]} · 第 {span} {unit}　{escape(case["question"])}</p>
<div class="over"><table class="answers"><thead><tr><th>输入</th><th>匹配</th><th>Token</th><th>原始回答</th></tr></thead>
<tbody>{"".join(evidence)}</tbody></table></div>
<p>首轮评分参考　{escape(" ／ ".join(case["gold"]))}</p></details>""")
group_rows = []
for name in ("需求管理", "制度换版", "会议跟踪"):
    d = result["by_group"][name]
    group_rows.append(f"""<tr><td>{name}</td><td>{d["pairs"]}</td><td>{d["full"]["total"]:,}</td>
<td>{d["selected"]["total"]:,}</td><td>{d["retry"]["total"]:,}</td><td>{d["saved"]:,}</td>
<td>{d["full"]["correct"]} → {d["selected"]["correct"]} → {d["final"]} / {d["fields"]}</td></tr>""")
template = (HERE / "template.html").read_text()
page = template.replace("<!--GROUPS-->", "".join(group_rows)).replace("<!--CASES-->", "\n".join(panels))
(HERE.parent / "index.html").write_text(page)
