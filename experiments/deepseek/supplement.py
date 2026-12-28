"""Separate follow-ups. Never replace or edit the initial data or its scores."""

import hashlib
import html
import json
import re
from pathlib import Path

from cases import cases
from paired import benchmark


def archive(base):
    base = Path(base)
    gold = json.loads((base / "out/revisions.json").read_text())
    raw = (base / "input/old.htm").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == gold["sha256"]

    def clean(cell):
        return " ".join(html.unescape(re.sub("<[^>]*>", "", cell)).split())

    rows = [
        [clean(x) for x in re.findall("<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        for tr in re.findall("<tr[^>]*>(.*?)</tr>", raw.decode("utf8", "replace"), re.S | re.I)
    ]
    rows = [r for r in rows if len(r) >= 3 and re.fullmatch(r"\d{3}", r[1])]
    lookup = {x["id"][4:]: x["C"] for x in gold["rows"] if x["C"]}
    assert len(rows) == len({r[1] for r in rows}) == len(lookup) == 99
    tests = []
    for i in range(0, len(rows), 20):
        group = rows[i : i + 20]
        ids = [r[1] for r in group]

        def table(limit, group=group):
            return "\n".join(" | ".join(r[:limit]) for r in group)

        tests.append(
            dict(
                id=f"C{i // 20 + 1:02}",
                group="需求管理",
                doc="old",
                span=[i + 1, i + len(group)],
                title="旧版需求基线回查",
                kind="archive",
                full=table(None),
                selected=table(2),
                question="根据旧版附录 C，第一列是段号，第二列是 SWE 编号。请按以下编号顺序返回对应的段号，保留小数点。编号："
                + "，".join(ids),
                gold=[lookup[k] for k in ids],
            )
        )
    return tests


def followup(base):
    # Address output-format failures, without sending earlier outputs or labels.
    clarifications = {
        "G08": "返回六个纯数字页码，省略字母 P 和括号。",
        "P14": "八个答案均只填阿拉伯数字，条号也转换成纯数字，省略第和条。",
        "M04": "输出扁平数组，长度严格为 8。位置 1 到 7 每格只取该行 For 栏，位置 8 才取 Total 栏的值一次。禁止交替填写。",
    }
    return [
        dict(t, question=t["question"] + "\n" + clarifications[t["id"]])
        for t in cases(base)
        if t["id"] in clarifications
    ]


def extra(invoke, base, output):
    benchmark(invoke, base, Path(output) / "followup", followup, ["selected"])
    benchmark(invoke, base, Path(output) / "archive", archive)
