"""Install/uninstall one managed plugin in an already-bound, stopped Runtime."""
import importlib.metadata
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile

from assets import BASE, MODELS, need, digest

PLUGIN = "ictpaw-piccolo"
SOURCES = ("plugin.py", "decisions.py", "plugin.json")


def catalog(path):
    if not path:
        return []
    need(path.stat().st_size <= 10000, "SOP 清单过大")
    rows = json.loads(path.read_bytes())
    need(isinstance(rows, list) and 1 <= len(rows) <= 8, "清单需包含 1 至 8 个候选")
    ids = set()
    for row in rows:
        need(isinstance(row, dict) and set(row) == {"id", "summary"}
             and isinstance(row["id"], str) and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", row["id"])
             and row["id"] not in ids and isinstance(row["summary"], str)
             and 1 <= len(row["summary"].strip()) <= 80 and row["summary"].isprintable(),
             "SOP 需要唯一的安全 ID 和简短描述")
        ids.add(row["id"])
    return rows


def manifest(directory):
    files = set(SOURCES) | {"binding.json"}
    need({p.name for p in directory.iterdir()} - {"__pycache__"} == files,
         "插件目录含有非受管文件或缺少文件")
    need(all((directory/f).is_file() and not (directory/f).is_symlink() for f in files),
         "插件文件无效")
    return {f: digest(directory/f) for f in files}


def update_approval(profile, requested):
    level = profile.get("approval_level", "AUTO")
    if requested:
        need(level in ("AUTO", "JEV"), "保留现有审批等级。请去掉 --tool-review 后重试")
        profile["approval_level"] = "JEV"
    return requested and level != "JEV"


def handle_action(args, hub, records, work, entry, agent, provider, grant, ident, handle):
    # Import explicitly from this CLI's module, never from a Runtime plugin directory.
    from hub import read_registry, atomic, encoded, check_addr, verify_managed
    target = work/"plugins"/PLUGIN
    note = entry/"extension.json"
    need(target.resolve() == target and not target.is_symlink(), "插件路径不能有软链接")
    need(json.loads((entry/"receipt.json").read_bytes())["identity"] == ident,
         "请先核对本机的 Runtime 绑定记录")
    original = agent.read_bytes()
    profile = json.loads(original)
    need(profile.get("id") == args.agent, "配置对应的智能体已改变")

    def unchanged():
        need(read_registry(hub, args.runtime) == records and agent.read_bytes() == original,
             "目标已改变，未覆盖配置")

    if args.action == "detach":
        receipt = json.loads(note.read_bytes())
        need(receipt["identity"] == ident and manifest(target) == receipt["files"],
             "插件被修改，请人工核对后再卸载")
        if receipt["managed_level"]:
            need(profile.get("approval_level") == "JEV", "审批策略已被另行修改，未覆盖")
            if receipt["old_level"] is None:
                profile.pop("approval_level")
            else:
                profile["approval_level"] = receipt["old_level"]
        unchanged()
        # Keep archived third-party files outside plugin discovery on the same filesystem.
        backup = work/(".retired-piccolo-" + secrets.token_hex(8))
        target.rename(backup)
        try:
            if receipt["managed_level"]:
                atomic(agent, encoded(profile))
            note.rename(entry/("extension.retired-"+secrets.token_hex(8)+".json"))
        except BaseException:
            if receipt["managed_level"] and agent.read_bytes() == encoded(profile):
                atomic(agent, original)
            backup.rename(target)
            raise
        print("插件已停用并移出插件目录，已还原本工具修改的审批设置。共享决策模型绑定保留。")
        return

    need(importlib.metadata.version("qwenpaw") == "2.3.1.post1", "仅适配 QwenPaw 2.3.1.post1")
    need(not target.exists() and not note.exists(), "已有同名插件或安装记录，未覆盖")
    need(not (target.parent/".plugin-intents"/(PLUGIN+".json")).exists(), "该插件有显式卸载记录")
    main = work/"config.json"
    need(main.resolve() == main, "配置路径异常")
    if main.exists():
        need(PLUGIN not in json.loads(main.read_bytes()).get("plugins", {}), "已有同名插件配置")
    receipt = json.loads((entry/"receipt.json").read_bytes())
    check_addr(receipt["url"], records[0]["provisioner"])
    slot = profile.get("decision_model") or {}
    need(slot.get("provider_id") == "typesafe" and slot.get("model") in MODELS
         and slot["model"] == json.loads((entry/"agent.installed").read_bytes())["decision_model"]["model"]
         and grant.read_text().strip() == receipt["fingerprint"], "请先绑定并检查当前 Piccolo 授权")
    verify_managed(provider.parents[2], provider, receipt, handle, slot["model"])
    need(not (args.observe and args.tool_review), "观察模式不变更原生审批")
    old_level = profile.get("approval_level")
    managed = update_approval(profile, args.tool_review)
    cfg = dict(agent=args.agent, model=slot["model"], url=receipt["url"],
               fingerprint=receipt["fingerprint"], catalog=catalog(args.sop_catalog),
               confidence=args.confidence, calls=args.max_calls, budget=args.budget,
               observe=args.observe)
    need(.5 < args.confidence <= 1 and 1 <= args.budget <= 360 and 1 <= args.max_calls <= 8,
         "请检查置信度、等待预算和调用次数")
    print("Piccolo", cfg["model"], "观察" if args.observe else "启用",
          "工具审批", profile.get("approval_level", "AUTO"), "SOP 数", len(cfg["catalog"]))
    if args.action == "preview":
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        stage = Path(tmp)/PLUGIN
        stage.mkdir(mode=0o700)
        for name in SOURCES:
            shutil.copyfile(BASE/"extension"/name, stage/name)
        atomic(stage/"binding.json", encoded(cfg))
        info = dict(identity=ident, files=manifest(stage),
                    managed_level=managed, old_level=old_level)
        unchanged()
        need(not os.path.lexists(target), "目标目录出现冲突")
        atomic(note, encoded(info))
        try:
            stage.rename(target)
            if managed:
                atomic(agent, encoded(profile))
        except BaseException:
            if not stage.exists() and target.exists():
                target.rename(stage)
            note.unlink()
            raise
    print("安装完成。启动 Runtime 后检查插件状态并复验。")

