"""Read-only export of a stopped legacy installation to a fresh platform directory."""

import argparse
import json
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from evolution.documents.library import SCHEMA as PDF
from evolution.documents.worker import sha
from evolution.store import check

from .scheduler import DEFAULTS, validate
from .scheduler import SCHEMA as POOL


def clone(source, target):
    target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (
        closing(
            sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
        ) as old,
        closing(sqlite3.connect(target)) as new,
    ):
        old.backup(new)
        check(
            new.execute("PRAGMA integrity_check").fetchone()[0] == "ok",
            "数据库校验失败",
        )


def split(hub, dest):
    hub = hub.resolve()
    dest = dest.resolve()
    check(not dest.exists() and not dest.is_relative_to(hub), "使用 Hub 目录外的新路径")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp) / "state"
        root.mkdir(mode=0o700)
        db = root / "evolution/evolution.db"
        clone(hub / "evolution/evolution.db", db)
        sop = hub / "sop/workflows.sqlite3"
        if sop.is_file():
            clone(sop, root / "workflows/sop/workflows.sqlite3")
        with closing(sqlite3.connect(db)) as c:
            c.row_factory = sqlite3.Row
            check(
                not c.execute(
                    "SELECT 1 FROM jobs WHERE state IN ('running','cancelling')"
                ).fetchone(),
                "先等待评测退出",
            )
            if c.execute(
                "SELECT 1 FROM sqlite_master WHERE name='pdf_jobs'"
            ).fetchone():
                check(
                    not c.execute(
                        "SELECT 1 FROM pdf_jobs WHERE state IN ('parsing','publishing')"
                    ).fetchone(),
                    "先等待解析与发布结束",
                )
                for name in ("documents", "scheduler", "knowledge"):
                    (root / name).mkdir(mode=0o700)
                with (
                    closing(sqlite3.connect(root / "documents/documents.db")) as d,
                    closing(sqlite3.connect(root / "scheduler/scheduler.db")) as pool,
                    closing(sqlite3.connect(root / "knowledge/knowledge.db")) as k,
                ):
                    d.executescript(
                        PDF
                        + "CREATE TABLE audit(seq INTEGER PRIMARY KEY,actor TEXT,action TEXT,ref TEXT,note TEXT,at INTEGER);"
                    )
                    k.execute(
                        "CREATE TABLE entries(id TEXT PRIMARY KEY,owner TEXT,scope TEXT,published TEXT,sha TEXT,updated INTEGER,pages INTEGER,delivered INTEGER)"
                    )
                    pool.executescript(POOL)
                    p = dict(c.execute("SELECT * FROM pdf_policy").fetchone())
                    p.pop("id")
                    # A legacy document-only switch must not opt in other services.
                    p["enabled"] = False
                    pool.execute(
                        "INSERT INTO config VALUES (1,?)",
                        (json.dumps(validate(DEFAULTS | p)),),
                    )
                    for row in c.execute("SELECT * FROM pdf_starts"):
                        pool.execute(
                            "INSERT INTO leases VALUES (?,'documents',?,?,?,?,0,0,'done')",
                            (
                                row["run"],
                                row["run"],
                                row["started"],
                                row["started"],
                                row["started"],
                            ),
                        )
                    for row in c.execute("SELECT * FROM pdf_jobs"):
                        key = row["id"]
                        check(re.fullmatch("[a-f0-9]{32}", key), "文档标识无效")
                        src = hub / "evolution/pdf" / key
                        target = root / "documents/pdf" / key
                        target.mkdir(parents=True, mode=0o700)
                        for file, expected in [
                            ("source.pdf", row["sha"]),
                            ("result.zip", row["output_sha"]),
                        ]:
                            if not expected:
                                continue
                            path = src / file
                            check(
                                not path.is_symlink()
                                and path.resolve().is_relative_to(hub),
                                "原件路径异常",
                            )
                            shutil.copyfile(path, target / file)
                            check(
                                sha(target / file) == expected, "原件或缓存摘要不一致"
                            )
                        d.execute(
                            "INSERT INTO pdf_jobs VALUES("
                            + ",".join("?" * len(row))
                            + ")",
                            tuple(row),
                        )
                        if row["published"]:
                            k.execute(
                                "INSERT INTO entries VALUES(?,?,?,?,?,?,?,0)",
                                (
                                    key,
                                    row["owner"],
                                    row["scope"],
                                    row["published"],
                                    row["output_sha"],
                                    row["updated"],
                                    row["pages"],
                                ),
                            )
                    d.executemany(
                        "INSERT INTO audit VALUES(?,?,?,?,?,?)",
                        c.execute("SELECT * FROM audit WHERE action LIKE 'pdf.%'"),
                    )
                    d.commit()
                    pool.commit()
                    k.commit()
                c.executescript(
                    "DELETE FROM audit WHERE action LIKE 'pdf.%'; DROP TABLE pdf_jobs; DROP TABLE pdf_starts; DROP TABLE pdf_policy; VACUUM;"
                )
        check(not dest.exists(), "目标目录已存在")
        root.rename(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hub", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    split(args.hub, args.output)
