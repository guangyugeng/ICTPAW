"""Personal runtime endpoint. Never transfer disallowed scripts or skill folders."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from fastapi import APIRouter, HTTPException

router = APIRouter()
MAX_DOC = 65536
MAX_SCAN = 2 * 1024 * 1024
NAME = re.compile(r"[\w.-]{1,128}")


def read_regular(path, limit):
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("not a file")
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file too large")
    return data


def discover(workspaces, manifest, root_for):
    from .engine import validate

    documents, errors = [], []
    size = 0
    for workspace in workspaces:
        base = Path(workspace["workspace_dir"])
        root = root_for(base)
        if not root.is_dir() or root.is_symlink():
            continue
        for name, info in manifest(base).get("skills", {}).items():
            if not isinstance(info, dict) or info.get("enabled") is not True:
                continue
            if not NAME.fullmatch(name) or name in (".", ".."):
                continue
            skill = root / name
            scripts = skill / "scripts"
            if skill.is_symlink() or scripts.is_symlink() or not scripts.is_dir():
                continue
            for file in sorted(scripts.glob("*.batch.json")):
                try:
                    if not NAME.fullmatch(file.name):
                        raise ValueError("invalid filename")
                    raw = read_regular(file, MAX_DOC)
                    instructions = read_regular(skill / "SKILL.md", 262144)
                    doc = json.loads(raw)
                    if isinstance(doc, list):
                        doc = {"actions": doc}
                    try:
                        validate(doc)
                    except ValueError as invalid:
                        errors.append(f"{name}/{file.name} {str(invalid)[:140]}")
                        continue
                    documents.append(
                        dict(
                            agent=workspace["agent_id"],
                            skill=name,
                            file=file.name,
                            instructions=hashlib.sha256(instructions).hexdigest(),
                            batch=doc,
                        )
                    )
                    size += len(raw)
                    if size > MAX_SCAN or len(documents) > 100:
                        raise HTTPException(413, "已超出每次扫描上限，请拆分工作区")
                except (OSError, ValueError, RecursionError):
                    errors.append(f"{name}/{file.name} 文件损坏、链接或过大")
    return {"items": documents, "errors": errors[:50]}


@router.get("/sop-sources")
def scan():
    if not os.getenv("QWENPAW_RUNTIME_INTERNAL_TOKEN"):
        raise HTTPException(404, "仅供 Hub 受管运行环境使用")
    from ..agents.skill_system.registry import list_workspaces
    from ..agents.skill_system.store import (
        get_workspace_skills_dir,
        read_skill_manifest,
    )

    return discover(list_workspaces(), read_skill_manifest, get_workspace_skills_dir)
