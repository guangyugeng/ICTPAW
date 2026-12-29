"""Minimal offline adapters with a source manifest, no services or network fetches."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .registry import defaults
from .slots import ROOT, encode
from .store import Conflict, check

HERE = Path(__file__).resolve().parent
UP = HERE / "upstream"
PINS = json.loads((UP / "sources.json").read_text())


def versions():
    return {key: d["commit"] for key, d in PINS.items()}


def verify(key):
    source = PINS[key]
    for file, expected in source["files"].items():
        path = UP / key / file
        check(
            path.is_file()
            and hashlib.sha256(path.read_bytes()).hexdigest() == expected["sha256"],
            "上游源码与锁定版本不符，请恢复完整发布包",
        )


def node():
    explicit = os.getenv("ICTPAW_NODE")
    if explicit:
        return explicit
    slot = ROOT / defaults()["arsi"] / "slot.json"
    if slot.exists():
        return json.loads(slot.read_text())["node"]
    return shutil.which("node") or "node"


def invoke(key, command, data):
    try:
        verify(key)
        env = {
            k: os.environ[k]
            for k in ("PATH", "LANG", "LC_ALL", "TMPDIR", "LD_LIBRARY_PATH")
            if k in os.environ
        }
        result = subprocess.run(
            command,
            input=encode(data).encode(),
            capture_output=True,
            timeout=25,
            env=env,
            cwd=HERE,
            check=True,
        )
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise Conflict(
            f"{key} 离线适配器不可用，请运行 python -m evolution.partners 自检"
        ) from exc


def insight(turn, contract=None):
    snapshot = {
        k: turn[k]
        for k in ("id", "question", "answer", "status", "error", "tools", "start", "end")
    }
    policy = None
    if contract:
        from .daily import status_predicate
        policy = {k: contract[k] for k in ("must", "avoid")}
        policy["satisfied"] = bool(status_predicate(turn["answer"], policy["must"], policy["avoid"]))
    return invoke(
        "agent-insight",
        [node(), "--no-warnings", str(HERE / "insight.mjs")],
        [dict(turn=snapshot, contract=policy)],
    )[0]


def team(op, **data):
    return invoke(
        "teamEvolver",
        [sys.executable, "-I", "-B", "-X", "utf8", str(HERE / "team_worker.py")],
        dict(op=op, **data),
    )


def bundle(name, spec, instruction):
    result = team("build", name=name, spec={"title": spec["title"]}, instruction=instruction)
    check(
        result["static"]["passed"] and result["static"]["enabled"], "TeamEvolver 拦截了技能文件"
    )
    return result


def compare(rows, spec, judge):
    return team(
        "compare",
        rows=rows,
        manifest=dict(
            model=spec["model"],
            existing=spec["existing"],
            temperature=0,
            max_tokens=320,
            judge=judge,
            tools=False,
        ),
    )


def health():
    sample = dict(
        id="probe",
        question="q",
        answer="a",
        tools=[],
        start=1,
        end=2,
        status="completed",
        error="",
    )
    report = insight(sample, dict(must="b", avoid="c"))
    check(report["eligible"], "Agent Insight 自检失败")
    skill = bundle("hub-probe", dict(title="test"), "hello")
    row = dict(
        must="b",
        avoid="c",
        base=dict(text="a", tokens=1, ok=False),
        candidate=dict(text="b", tokens=1, ok=True),
    )
    game = compare(
        [dict(row, question=q) for q in ("q1", "q2")], dict(model="self-test", existing=[]), {}
    )
    check(game["passed"], "TeamEvolver 自检失败")
    return dict(
        versions=versions(),
        analyzer=report["analyzer"],
        skill_tree=skill["tree"],
        replay=game["winner"],
    )


if __name__ == "__main__":
    print(encode(health()))
