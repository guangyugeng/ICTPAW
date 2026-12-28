"""Pre-register the entire set, alternate order, never retry by score."""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cases import cases, messages
from live import MODEL, now, receipt, sha


def grade(answer, expected):
    try:
        parsed = json.loads(answer)
        if type(parsed) != list or len(parsed) != len(expected) or any(type(v) != str for v in parsed):
            raise ValueError()
    except (TypeError, ValueError):
        return [False] * len(expected)
    return [a == b for a, b in zip(parsed, expected)]


def benchmark(invoke, base, dest, build=cases, modes=None):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    tests = build(base)
    frozen = [
        {
            **{k: v for k, v in t.items() if k not in ("full", "selected")},
            **{m + "Hash": sha(t[m]) for m in ("full", "selected")},
        }
        for t in tests
    ]
    spec = dest / "protocol.json"
    if spec.exists():
        assert json.loads(spec.read_text()) == frozen, "protocol mismatch"
    else:
        spec.write_text(json.dumps(frozen, ensure_ascii=False, indent=2))
    journal = dest / "usage.jsonl"
    done = set()
    if journal.exists():
        for line in journal.read_text().splitlines():
            x = json.loads(line)
            done.add((x["case"], x["mode"]))
    lock = threading.Lock()

    def one(it):
        i, t = it
        for mode in modes or (["full", "selected"] if i % 2 == 0 else ["selected", "full"]):
            if (t["id"], mode) in done:
                continue
            q = dict(
                model=MODEL,
                temperature=0,
                thinking=dict(type="disabled"),
                max_tokens=384,
                messages=messages(t, mode),
            )
            before = time.monotonic()
            try:
                ans = invoke(q)
                info = receipt(ans, q, before, "document")
                value = ans["choices"][0]["message"]["content"]
                correct = grade(value, t["gold"]) if info["finish"] == "stop" else [False] * len(t["gold"])
                row = dict(
                    case=t["id"],
                    mode=mode,
                    **info,
                    response=value,
                    correct=sum(correct),
                    fields=len(correct),
                    misses=[j + 1 for j, v in enumerate(correct) if not v],
                )
                with lock, journal.open("a") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except Exception as e:
                with lock, (dest / "network-errors.jsonl").open("a") as f:
                    f.write(
                        json.dumps(dict(utc=now(), case=t["id"], mode=mode, error=type(e).__name__)) + "\n"
                    )
                raise

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(one, enumerate(tests)))
