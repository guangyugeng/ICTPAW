"""One SQLite file per Hub, outside all user workspaces. Atomic compare and swap."""

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from fastapi import HTTPException

from .engine import compact, preflight, validate
from .sources import NAME


def require(ok, msg="记录已变化，请刷新", code=409):
    if not ok:
        raise HTTPException(code, msg)


def visible(row, user, owner_only=False):
    require(
        row and (row["owner"] == user.user_id or (user.is_admin and not owner_only)),
        "未找到该记录",
        404,
    )
    return row


def reviewable(row, user):
    require(
        user.is_admin and row["owner"] != user.user_id, "需由非创建者的管理员审批", 403
    )


def audit(db, actor, owner, ref, event, note=""):
    db.execute(
        "INSERT INTO events(actor,owner,ref,event,note,ts) VALUES(?,?,?,?,?,?)",
        (actor.username, owner, ref, event, note, time.time()),
    )


def decode(row):
    return json.loads(row[0]) if row else None


def load(db, table, ref):
    return decode(db.execute(f"SELECT body FROM {table} WHERE id=?", (ref,)).fetchone())


def put(db, table, obj):
    db.execute(f"UPDATE {table} SET body=? WHERE id=?", (compact(obj), obj["id"]))


class Store:
    def __init__(self, root):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.file = root / "workflows.sqlite3"
        with self.tx() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS versions(
              id TEXT PRIMARY KEY, owner TEXT, source TEXT, current INTEGER, body TEXT NOT NULL);
            CREATE UNIQUE INDEX IF NOT EXISTS one_version ON versions(owner,source) WHERE current=1;
            CREATE TABLE IF NOT EXISTS runs(
              id TEXT PRIMARY KEY, owner TEXT, request TEXT, body TEXT NOT NULL, UNIQUE(owner,request));
            CREATE TABLE IF NOT EXISTS events(
              seq INTEGER PRIMARY KEY, actor TEXT, owner TEXT, ref TEXT, event TEXT, note TEXT, ts REAL);
            CREATE INDEX IF NOT EXISTS by_owner ON runs(owner);
            CREATE INDEX IF NOT EXISTS audit_owner ON events(owner,seq);
            """)

    @contextmanager
    def tx(self, write=True):
        db = sqlite3.connect(self.file, timeout=5)
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()

    def sync(self, user, items, manual=False):
        owner = user.user_id
        fresh = {}
        errors = []
        for obj in items:
            try:
                agent, skill, file = (obj[k] for k in ("agent", "skill", "file"))
                if not all(
                    isinstance(x, str) and NAME.fullmatch(x)
                    for x in (agent, skill, file)
                ):
                    raise ValueError("文件或工作区名称无效")
                source = (
                    "upload/" if manual else "runtime/"
                ) + f"{agent}/{skill}/{file}"
                actions, params = validate(obj["batch"])
                digest = hashlib.sha256(
                    compact([obj.get("instructions"), actions]).encode()
                ).hexdigest()
                fresh[source] = dict(
                    owner=owner,
                    username=user.username,
                    name=skill,
                    source=source,
                    actions=actions,
                    params=params,
                    digest=digest,
                )
            except (KeyError, TypeError, ValueError, RecursionError) as exc:
                label = (
                    str(obj.get("skill", ""))[:120] if isinstance(obj, dict) else "?"
                )
                errors.append(f"{label} · {str(exc)[:160]}")
        created = []
        with self.tx() as db:
            old = {
                v["source"]: v
                for (body,) in db.execute(
                    "SELECT body FROM versions WHERE owner=? AND current=1", (owner,)
                )
                if (v := json.loads(body))
            }
            for key, v in old.items():
                if (manual and key not in fresh) or (
                    not manual and key.startswith("upload/")
                ):
                    continue
                if key in fresh and v["digest"] == fresh[key]["digest"]:
                    del fresh[key]
                    continue
                v.update(current=False, rev=v["rev"] + 1)
                db.execute(
                    "UPDATE versions SET current=0,body=? WHERE id=?",
                    (compact(v), v["id"]),
                )
                audit(db, user, owner, v["id"], "版本归档")
            for key, v in fresh.items():
                number = (
                    db.execute(
                        "SELECT COUNT(*) FROM versions WHERE owner=? AND source=?",
                        (owner, key),
                    ).fetchone()[0]
                    + 1
                )
                v.update(
                    id=uuid.uuid4().hex,
                    number=number,
                    current=True,
                    status="draft",
                    rev=1,
                    gates=[],
                    note="",
                    created=time.time(),
                )
                db.execute(
                    "INSERT INTO versions VALUES(?,?,?,1,?)",
                    (v["id"], owner, key, compact(v)),
                )
                audit(db, user, owner, v["id"], "生成草稿", v["digest"])
                created.append(v["id"])
        return dict(created=created, errors=errors[:50])

    def decide(self, user, ref, body):
        with self.tx() as db:
            v = visible(load(db, "versions", ref), user)
            require(v["current"] and body.rev == v["rev"])
            if body.action == "submit":
                visible(v, user, True)
                require(v["status"] in ("draft", "rejected"))
                require(
                    all(1 <= i <= len(v["actions"]) for i in body.gates),
                    "验收位置超出范围",
                    422,
                )
                v.update(status="pending", gates=sorted(set(body.gates)))
            else:
                reviewable(v, user)
                require(
                    v["status"]
                    == ("approved" if body.action == "revoke" else "pending")
                )
                require(
                    body.action == "approve" or body.note.strip(), "请填写原因", 422
                )
                v.update(
                    status="approved" if body.action == "approve" else "rejected",
                    reviewer=user.username,
                )
            v.update(rev=v["rev"] + 1, note=body.note)
            put(db, "versions", v)
            audit(
                db,
                user,
                v["owner"],
                ref,
                {
                    "submit": "提交审批",
                    "approve": "批准发布",
                    "reject": "驳回",
                    "revoke": "撤销发布",
                }[body.action],
                body.note,
            )
            return v

    def create(self, user, ref, body):
        with self.tx() as db:
            v = visible(load(db, "versions", ref), user, True)
            old = decode(
                db.execute(
                    "SELECT body FROM runs WHERE owner=? AND request=?",
                    (user.user_id, body.request),
                ).fetchone()
            )
            if old:
                require(
                    (old["version"], old["args"], old["files"])
                    == (ref, body.args, body.files),
                    "同一请求标识不可复用于不同输入",
                )
                return old
            require(
                v["current"] and v["status"] == "approved" and v["rev"] == body.rev,
                "只能执行当前已批准的版本",
            )
            try:
                preflight(v["actions"], body.args, body.files)
            except (ValueError, RecursionError) as exc:
                raise HTTPException(422, str(exc)[:200]) from exc
            r = dict(
                id=uuid.uuid4().hex,
                owner=user.user_id,
                username=user.username,
                version=ref,
                approval=v["rev"],
                args=body.args,
                files=body.files,
                state=None,
                name=v["name"],
                number=v["number"],
                total=len(v["actions"]),
                status="paused",
                next=v["actions"][0]["tool_name"],
                results=[],
                error="",
                rev=1,
                created=time.time(),
            )
            db.execute(
                "INSERT INTO runs VALUES(?,?,?,?)",
                (r["id"], r["owner"], body.request, compact(r)),
            )
            audit(db, user, r["owner"], r["id"], "创建运行", ref)
            return r

    def fetch(self, user, ref, rev, review=False):
        with self.tx(False) as db:
            r = visible(load(db, "runs", ref), user, not review)
            if review:
                reviewable(r, user)
            require(r["rev"] == rev)
            v = load(db, "versions", r["version"])
            require(
                v["current"]
                and v["status"] == "approved"
                and v["rev"] == r["approval"],
                "版本已变更或撤销，禁止继续",
            )
            return r, v

    def save(self, user, r, action, note=""):
        with self.tx() as db:
            prev = load(db, "runs", r["id"])
            v = load(db, "versions", r["version"])
            require(
                prev["rev"] == r["rev"] and v["current"] and v["rev"] == r["approval"]
            )
            r["rev"] += 1
            put(db, "runs", r)
            audit(db, user, r["owner"], r["id"], action, note)

    def overview(self, user):
        filt, params = (
            ("", ()) if user.is_admin else (" WHERE owner=?", (user.user_id,))
        )
        with self.tx(False) as db:

            def recent(table):
                for (body,) in db.execute(
                    "SELECT body FROM "
                    + table
                    + filt
                    + " ORDER BY rowid DESC LIMIT 250",
                    params,
                ):
                    yield json.loads(body)

            versions = list(recent("versions"))
            active = {
                row[0]: row[1]
                for row in db.execute(
                    "SELECT id,json_extract(body,'$.rev') FROM versions WHERE current=1"
                )
            }
            runs = [
                {
                    k: v
                    for k, v in r.items()
                    if k not in ("args", "files", "state", "results")
                }
                | {
                    "done": len(r["results"]),
                    "available": active.get(r["version"]) == r["approval"],
                }
                for r in recent("runs")
            ]
            events = [
                dict(zip(("actor", "ref", "event", "note", "ts"), row))
                for row in db.execute(
                    "SELECT actor,ref,event,note,ts FROM events"
                    + filt
                    + " ORDER BY seq DESC LIMIT 120",
                    params,
                )
            ]
            return dict(
                me=dict(id=user.user_id, name=user.username, admin=user.is_admin),
                versions=versions,
                runs=runs,
                events=events,
            )

    def detail(self, user, ref):
        with self.tx(False) as db:
            r = visible(load(db, "runs", ref), user)
            v = load(db, "versions", r["version"])
            r["available"] = v["current"] and v["rev"] == r["approval"]
            return r
