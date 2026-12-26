#!/usr/bin/env python3
"""Offline installer for a stopped QwenPaw 2.3.1.post1 virtualenv or checkout."""

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import shutil
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
HASHES = {
    "agents/skills/make-skill-zh/references/run-batch.md": "3a4b6cf873f46ee49b96ed8c8f7a385897dfbc4f3d97405d13d200dddd2b36f5",
    "agents/skills/make-skill-en/references/run-batch.md": "cf86e154b0feb2408c90f23fe59d74b27fe77472b80007fe3b751c06433ad1aa",
    "agents/tools/__init__.py": "d9a49f25531b5aa25c32e4be2e42af37bcf777c0e6f81e1cc7a8a80da1252ab9",
    "hub/control_app.py": "9cc818656e90032a9469952bd5ade38dc3f55b311e2feb8d42beea7aca49d9b5",
    "app/_app.py": "eb163ea41f7725bdb78c2d10c29afd7a107062e759c407cf193402d348756130",
    "agents/tools/run_tool_batch.py": "8bc5e658afb25a196f029e670f94c7cc01933d261790a1df31307c8c2141d4e1",
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def once(src, needle, rep):
    if src.count(needle) != 1:
        raise SystemExit("不兼容的上游入口，请检查版本")
    return src.replace(needle, rep)


def patched(root):
    hub = (root / "hub/control_app.py").read_text()
    hub = once(
        hub,
        "    mount_platform_routes(\n",
        """    from ..sop_center.hub import mount as mount_sop
    sop_center = mount_sop(
        app, runtime_service, hub_auth, credential_vault,
        runtime_url, proxy_transport, require_user,
    )

    mount_platform_routes(
""",
    )
    hub = once(
        hub,
        "        platform_watch = asyncio.create_task(platform_connections.watch())",
        "        platform_watch = asyncio.create_task(platform_connections.watch())\n"
        "        sop_watch = asyncio.create_task(sop_center.watch())",
    )
    hub = once(
        hub,
        "            platform_watch.cancel()",
        "            sop_watch.cancel()\n            await asyncio.gather(sop_watch, return_exceptions=True)\n"
        "            platform_watch.cancel()",
    )
    # Hub only. The standalone user runtime continues to serve its own Console unchanged.
    hub = once(
        hub,
        """            return FileResponse(
                index_file,
                headers={""",
        """            html = await run_in_threadpool(index_file.read_text, encoding="utf-8")
            return Response(
                html.replace("</body>", '<script defer src="/hub/sop/entry.js"></script></body>'),
                media_type="text/html",
                headers={""",
    )
    runtime = (root / "app/_app.py").read_text()
    runtime = once(
        runtime,
        'app.include_router(api_router, prefix="/api")',
        'app.include_router(api_router, prefix="/api")\n'
        "from ..sop_center.sources import router as sop_sources_router\n"
        'app.include_router(sop_sources_router, prefix="/api")',
    )
    result = {"hub/control_app.py": hub, "app/_app.py": runtime}
    result["agents/tools/__init__.py"] = once(
        (root / "agents/tools/__init__.py").read_text(),
        "from .run_tool_batch import run_tool_batch",
        "from .sop_data import sop_filter, sop_reconcile, sop_report  # noqa: E402\nfrom .run_tool_batch import run_tool_batch",
    )
    result["agents/tools/sop_data.py"] = (
        HERE / "qwenpaw/agents/tools/sop_data.py"
    ).read_text()
    for language in ("zh", "en"):
        name = f"agents/skills/make-skill-{language}/references/run-batch.md"
        result[name] = (
            (root / name).read_text()
            + "\n\n"
            + (HERE / f"make-skill-{language}.md").read_text()
        )
    for file in (HERE / "qwenpaw/sop_center").iterdir():
        if file.suffix in (".html", ".js", ".css", ".py"):
            result["sop_center/" + file.name] = file.read_text()
    for name, content in result.items():
        if name.endswith(".py"):
            compile(content, name, "exec")
    return result


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        os.fchmod(f.fileno(), 0o644)
    os.replace(f.name, path)


def restore(root, backup, files):
    for name in files:
        if (backup / name).exists():
            atomic(root / name, (backup / name).read_bytes())
        else:
            (root / name).unlink(missing_ok=True)
    cache = root / "sop_center/__pycache__"
    if cache.is_dir():
        for pyc in cache.glob("*.pyc"):
            pyc.unlink()
        if not list(cache.iterdir()):
            cache.rmdir()
    target = root / "sop_center"
    if target.exists() and not list(target.iterdir()):
        target.rmdir()
    shutil.rmtree(backup)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--root", type=Path, help="pristine src/qwenpaw or installed qwenpaw directory"
    )
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = (
        args.root or Path(importlib.util.find_spec("qwenpaw").origin).parent
    ).resolve()
    backup = root / ".pre-sop-v1"
    receipt = backup / "installed.json"
    if receipt.exists():
        installed = json.loads(receipt.read_text())
        for name, h in installed.items():
            if digest(root / name) != h:
                raise SystemExit("安装后的文件已有修改，已停止覆盖 " + name)
        if args.rollback:
            restore(root, backup, installed)
            print("已恢复原入口，运行数据库保留")
        else:
            print("已安装，文件摘要一致")
        return
    if (
        args.rollback
        or (root / "agents/tools/sop_data.py").exists()
        or backup.exists()
        or (root / "sop_center").exists()
    ):
        raise SystemExit("备份或目录状态不匹配，未改动")
    for name, h in HASHES.items():
        if digest(root / name) != h:
            raise SystemExit("上游文件不匹配，未改动 " + name)
    if not args.root:
        for pkg, ver in (("agentscope", "2.0.10"), ("qwenpaw", "2.3.1.post1")):
            if importlib.metadata.version(pkg) != ver:
                raise SystemExit("版本不匹配 " + pkg)
    data = patched(root)
    if args.check:
        print("预检通过", root)
        return
    backup.mkdir(mode=0o700)
    for name in data:
        if (root / name).exists():
            (backup / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(root / name, backup / name)
    try:
        for name, content in data.items():
            atomic(root / name, content.encode())
        atomic(
            receipt, json.dumps({name: digest(root / name) for name in data}).encode()
        )
    except BaseException:
        restore(root, backup, data)
        raise
    print("SOP 已安装", root, "/hub/sop")


if __name__ == "__main__":
    main()
