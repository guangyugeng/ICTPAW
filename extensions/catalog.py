import json
import re
from functools import lru_cache
from pathlib import Path

from evolution.store import check

HERE = Path(__file__).resolve().parent


@lru_cache
def registry():
    data = json.loads((HERE / "modules.json").read_text())
    used = set()
    slots = set()
    for name, entry in data.items():
        check(re.fullmatch("[a-z][a-z0-9_]{1,31}", name), "模块标识无效")
        check(entry.get("href", "#").startswith(("#", "/hub/")), "仅允许本站链接")
        slot = entry["slot"]
        check(
            type(slot) is int and 0 < slot <= 255 and slot not in slots, "端口序号冲突"
        )
        slots.add(slot)
        for route in entry["routes"]:
            check(
                route not in used
                and route.startswith(("/api/hub/", "/api/platform/", "/hub/"))
                and ".." not in route,
                "路由冲突",
            )
            used.add(route)
    return data


def route(path):
    candidates = [
        (len(prefix), name)
        for name, entry in registry().items()
        for prefix in entry["routes"]
        if path == prefix or path.startswith(prefix + "/")
    ]
    return max(candidates)[1] if candidates else None
