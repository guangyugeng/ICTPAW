"""Private Python SOPs in the existing SOP database, separate from trusted Batch tools."""

import base64
import hashlib
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool

from evolution.native import uid
from evolution.slots import encode
from evolution.store import check, Conflict, Missing
from .base import member
from .flow_assets import summarize, text, MIN_TOKENS
from .personal import Workspaces, one
from .python_box import OpenBox, attachments
from .python_extract import (
    digest,
    proposals,
    match,
    validate_params,
    validate_source,
    check_pattern,
)
from .sopkit.store import audit, reviewable

SCHEMA = """
CREATE TABLE IF NOT EXISTS py_versions(
 id TEXT PRIMARY KEY,owner TEXT NOT NULL, username TEXT, scope TEXT NOT NULL, agent TEXT,
 family TEXT, version INTEGER, origin TEXT, name TEXT, code TEXT, pattern TEXT,
 sample TEXT, schema TEXT, expected TEXT, source_tokens INTEGER, flow TEXT, image TEXT,
 status TEXT, enabled INTEGER DEFAULT 0, rev INTEGER DEFAULT 1, tested TEXT, note TEXT, created REAL,
 UNIQUE(owner,scope,origin), UNIQUE(owner,scope,family,version));
CREATE INDEX IF NOT EXISTS py_active ON py_versions(owner,agent,enabled);
CREATE TABLE IF NOT EXISTS py_runs(
 id TEXT PRIMARY KEY,owner TEXT, asset TEXT, mode TEXT, session TEXT, request TEXT,
 signature TEXT, status TEXT, started REAL, finished REAL, result TEXT, files TEXT,
 UNIQUE(owner,request));
CREATE INDEX IF NOT EXISTS py_log ON py_runs(owner,started);
CREATE TABLE IF NOT EXISTS py_peers(id TEXT PRIMARY KEY, login TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS py_shares(id TEXT PRIMARY KEY,asset TEXT,publisher TEXT,
 recipient TEXT,label TEXT,created REAL,revoked REAL);
CREATE UNIQUE INDEX IF NOT EXISTS py_live ON py_shares(asset,recipient) WHERE revoked IS NULL;
"""
DIR = Path(__file__).parent / "web"


def fingerprint(a):
    return hashlib.sha256(
        encode(
            [
                a[k]
                for k in (
                    "scope",
                    "code",
                    "pattern",
                    "sample",
                    "schema",
                    "expected",
                    "image",
                )
            ]
        ).encode()
    ).hexdigest()


def mine(c, u, key):
    return one(c, "SELECT * FROM py_versions WHERE id=? AND owner=?", key, u.user_id)


def revision(a, b):
    check(type(b.get("rev")) is int and a["rev"] == b["rev"], "版本已变化，请刷新")


def view(a, private):
    keys = [
        "id",
        "name",
        "version",
        "code",
        "pattern",
        "image",
        "username",
        "status",
        "rev",
        "note",
        "created",
    ]
    if private:
        keys += ["agent", "flow", "family", "source_tokens", "enabled"]
    v = {k: a[k] for k in keys}
    v["schema"] = json.loads(a["schema"])
    if private:
        v["sample"] = json.loads(a["sample"])
    v["verified"] = a["tested"] == fingerprint(a)
    v["extracted"] = bool(a["expected"])
    return v


class PythonSOP(Workspaces):
    def __init__(self, center, box=None):
        self.db = center.db
        self.native = center.service
        self.box = box or OpenBox()
        with self.tx() as c:
            c.executescript(SCHEMA)
            # Never replay an interrupted job automatically.
            c.execute(
                "UPDATE py_runs SET status='interrupted',finished=? WHERE status='running'",
                (time.time(),),
            )

    @contextmanager
    def tx(self, write=True):
        with self.db.tx(write) as c:
            c.row_factory = sqlite3.Row
            yield c

    def insert(self, c, user, scope, spec, name, base=None):
        key = uuid4().hex
        family = base["family"] if base else key
        version = 1
        if base:
            check(base["scope"] == scope["id"], "工作区已变化")
            version = (
                c.execute(
                    "SELECT max(version) FROM py_versions WHERE family=?", (family,)
                ).fetchone()[0]
                + 1
            )
        c.execute(
            """INSERT INTO py_versions(id,owner,username,scope,agent,family,version,origin,name,code,
                 pattern,sample,schema,expected,source_tokens,flow,image,status,created)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'draft',?)""",
            (
                key,
                user.user_id,
                user.username,
                scope["id"],
                scope["agent"],
                family,
                version,
                spec.get("ref"),
                name,
                spec["code"],
                spec["pattern"],
                encode(spec["sample"]),
                encode(spec["schema"]),
                spec.get("expected"),
                spec.get("tokens"),
                spec.get("flow"),
                self.box.image,
                time.time(),
            ),
        )
        audit(c, user, user.user_id, key, "Python SOP 建稿", spec.get("tool", "手动"))
        return key

    def capture(self, user, b):
        scope = self.workspace(user, b["agent"])
        choices = self.chats(scope)
        if b.get("session"):
            choices = [
                x
                for x in choices
                if x.get("session_id") == b["session"]
                and x.get("channel", "console") == "console"
            ]
        if b.get("chat"):
            choices = [x for x in choices if x["id"] == b["chat"]]
        offset = b.get("offset", 0)
        check(type(offset) is int and 0 <= offset <= 100000, "分页无效")
        created = eligible = skipped = 0
        for chat in choices[offset : offset + 12]:
            try:
                history = self.native.history(scope, chat)
                info, rows = summarize(self.native, scope, chat, history)
                if not info["eligible"]:
                    continue
                eligible += 1
                candidates = list(proposals(info, rows, history))
                with self.tx() as c:
                    count = 0
                    for spec in candidates:
                        if count >= 24:
                            break
                        if c.execute(
                            "SELECT 1 FROM py_versions WHERE owner=? AND scope=? AND origin=?",
                            (user.user_id, scope["id"], spec["ref"]),
                        ).fetchone():
                            continue
                        title = spec["pattern"] or "Python · " + spec["tool"]
                        self.insert(c, user, scope, spec, title.replace("\n", " ")[:70])
                        count += 1
                        created += 1
            except (
                Conflict,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                RecursionError,
            ):
                skipped += 1
        return dict(
            created=created,
            eligible=eligible,
            skipped=skipped,
            more=len(choices) > offset + 12,
        )

    def save(self, user, b):
        scope = self.workspace(user, b["agent"])
        source = b["code"].strip()
        validate_source(source)
        name = text(b["name"], 70)
        check("\n" not in name, "请使用单行名称")
        sample = b["sample"]
        schema = validate_params(sample)
        pattern = b.get("pattern", "").strip()
        check_pattern(pattern, schema)
        with self.tx() as c:
            base = mine(c, user, b["base"]) if b.get("base") else None
            if base:
                revision(base, b)
            spec = dict(code=source, pattern=pattern, sample=sample, schema=schema)
            if base and base["expected"] and base["sample"] == encode(sample):
                spec.update(
                    expected=base["expected"],
                    tokens=base["source_tokens"],
                    flow=base["flow"],
                )
            return dict(id=self.insert(c, user, scope, spec, name, base))

    def overview(self, user):
        owner = user.user_id
        with self.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO py_peers VALUES(?,?)", (owner, user.username)
            )
            assets = [
                view(r, True)
                for r in c.execute(
                    "SELECT * FROM py_versions WHERE owner=? ORDER BY created DESC",
                    (owner,),
                )
            ]
            review = (
                [
                    view(r, False)
                    for r in c.execute(
                        "SELECT * FROM py_versions WHERE owner<>? AND status IN ('pending','approved') ORDER BY created DESC",
                        (owner,),
                    )
                ]
                if user.is_admin
                else []
            )
            runs = [
                dict(r)
                for r in c.execute(
                    """SELECT r.id,r.mode,r.started,r.finished,r.status,r.asset,v.name,v.version,
              substr(r.result,1,240) preview FROM py_runs r JOIN py_versions v ON r.asset=v.id WHERE r.owner=? ORDER BY started DESC LIMIT 100""",
                    (owner,),
                )
            ]
            shared = [
                dict(r)
                for r in c.execute(
                    """SELECT s.id,v.name,v.code,v.schema,v.pattern,v.version FROM py_shares s JOIN py_versions v ON v.id=s.asset
                WHERE s.revoked IS NULL AND v.status='approved' AND v.owner<>? AND s.recipient IN ('*',?) ORDER BY s.created DESC""",
                    (owner, owner),
                )
            ]
            sent = [
                dict(r)
                for r in c.execute(
                    """SELECT s.id,v.name,s.label,s.revoked FROM py_shares s JOIN py_versions v ON v.id=s.asset
                WHERE v.owner=? OR s.publisher=? OR ? ORDER BY s.created DESC""",
                    (owner, owner, user.is_admin),
                )
            ]
        return dict(
            user=user.username,
            admin=user.is_admin,
            assets=assets,
            review=review,
            runs=runs,
            shared=shared,
            sent=sent,
            ready=self.box.ready(),
            image=self.box.image,
            minimum=MIN_TOKENS,
        )

    def change(self, user, key, action, b):
        with self.tx() as c:
            a = one(
                c,
                "SELECT * FROM py_versions WHERE id=? AND (owner=? OR (? AND status IN ('pending','approved')))",
                key,
                user.user_id,
                user.is_admin,
            )
            revision(a, b)
            owner = a["owner"] == user.user_id
            state = a["status"]
            enabled = a["enabled"]
            note = ""
            if action == "submit":
                check(
                    owner
                    and state == "draft"
                    and a["tested"] == fingerprint(a)
                    and b.get("confirmed") is True,
                    "请回放并确认结果，提交后管理员可查看代码和匹配句",
                )
                check(a["image"] == self.box.image, "镜像已变化，请创建新版本")
                check(
                    not c.execute(
                        "SELECT 1 FROM py_runs WHERE asset=? AND status='running'",
                        (key,),
                    ).fetchone(),
                    "请等待回放完成",
                )
                state = "pending"
            elif action in ("approve", "reject"):
                reviewable(a, user)
                check(state == "pending", "版本未提交")
                note = text(b["note"], 180)
                if action == "approve":
                    check(
                        a["tested"] == fingerprint(a) and self.box.image == a["image"],
                        "回放或镜像已变化",
                    )
                state = "approved" if action == "approve" else "rejected"
            elif action in ("enable", "disable"):
                check(owner and state == "approved", "请使用本人已审批的版本")
                enabled = int(action == "enable")
                if enabled:
                    check(
                        self.box.image == a["image"]
                        and a["pattern"]
                        and a["tested"] == fingerprint(a)
                        and b.get("confirmed") is True,
                        "请先批准有效匹配句并确认自动复用",
                    )
                    c.execute(
                        "UPDATE py_versions SET enabled=0,rev=rev+1 WHERE family=? AND enabled=1",
                        (a["family"],),
                    )
            elif action == "revoke":
                check(state == "approved" and (owner or user.is_admin), "该版本未启用")
                state = "revoked"
                enabled = 0
                c.execute(
                    "UPDATE py_shares SET revoked=? WHERE asset=? AND revoked IS NULL",
                    (time.time(), key),
                )
            elif action == "discard":
                check(
                    owner and state in ("draft", "rejected", "pending"),
                    "只能丢弃个人草稿或撤回提交",
                )
                state = "discarded"
                c.execute(
                    "UPDATE py_versions SET code='',sample='{}',schema='{}',pattern='',name='已丢弃',expected=NULL WHERE id=?",
                    (key,),
                )
            else:
                raise Missing("操作不存在")
            c.execute(
                "UPDATE py_versions SET status=?,enabled=?,rev=rev+1,note=? WHERE id=?",
                (state, enabled, note, key),
            )
            audit(c, user, a["owner"], key, "Python SOP " + action, note)
        return dict(ok=True)

    def distribute(self, user, key, action, b):
        scope = self.workspace(user, b["agent"]) if action == "copy" else None
        with self.tx() as c:
            if action == "publish":
                a = one(
                    c,
                    "SELECT * FROM py_versions WHERE id=? AND (owner=? OR ?)",
                    key,
                    user.user_id,
                    user.is_admin,
                )
                revision(a, b)
                check(
                    a["status"] == "approved" and b.get("confirmed") is True,
                    "需要确认已审批的代码与匹配句已脱敏",
                )
                label = text(b["recipient"], 64)
                if label == "*":
                    check(b.get("all") is True, "请确认全员发布")
                    target = "*"
                else:
                    target = one(c, "SELECT id FROM py_peers WHERE login=?", label)[
                        "id"
                    ]
                check(target != a["owner"], "请选择其他成员")
                check(
                    c.execute(
                        "INSERT OR IGNORE INTO py_shares VALUES(?,?,?,?,?,?,NULL)",
                        (uuid4().hex, key, user.user_id, target, label, time.time()),
                    ).rowcount,
                    "已发布，请先撤回",
                )
            else:
                a = one(
                    c,
                    """SELECT v.*,s.publisher,s.recipient FROM py_shares s JOIN py_versions v ON v.id=s.asset
                      WHERE s.id=? AND s.revoked IS NULL AND v.status='approved'""",
                    key,
                )
                if action == "withdraw":
                    check(
                        user.is_admin or user.user_id in (a["owner"], a["publisher"]),
                        "无撤回权限",
                    )
                    c.execute(
                        "UPDATE py_shares SET revoked=? WHERE id=?", (time.time(), key)
                    )
                elif action == "copy":
                    check(
                        a["owner"] != user.user_id
                        and a["recipient"] in ("*", user.user_id),
                        "无领取权限",
                    )
                    ref = uid("copy", key, scope["id"])
                    check(
                        not c.execute(
                            "SELECT 1 FROM py_versions WHERE origin=?", (ref,)
                        ).fetchone(),
                        "已经领取过该版本",
                    )
                    sample = b["sample"]
                    schema = validate_params(sample, json.loads(a["schema"]))
                    self.insert(
                        c,
                        user,
                        scope,
                        dict(
                            ref=ref,
                            code=a["code"],
                            sample=sample,
                            schema=schema,
                            pattern=a["pattern"],
                        ),
                        a["name"],
                    )
                else:
                    raise Missing("无此操作")
            audit(c, user, a["owner"], key, "Python SOP " + action)
        return dict(ok=True)

    def find(self, user, b):
        # Avoid calling the Runtime for ordinary chat when the user has no active match.
        with self.tx(False) as c:
            items = list(
                c.execute(
                    """SELECT id,rev,scope,pattern,schema FROM py_versions
                WHERE owner=? AND agent=? AND status='approved' AND enabled=1""",
                    (user.user_id, b["agent"]),
                )
            )
        candidates = []
        for a in items:
            values = match(a["pattern"], json.loads(a["schema"]), b["question"])
            if values is not None:
                candidates.append((a, values))
        if not candidates:
            return
        scope = self.workspace(user, b["agent"])
        hits = [(a, values) for a, values in candidates if a["scope"] == scope["id"]]
        if len(hits) == 1:
            item, args = hits[0]
            return dict(key=item["id"], rev=item["rev"], params=args)

    def reserve(self, user, key, mode, b):
        with self.tx(False) as c:
            a = mine(c, user, key)
        scope = self.workspace(user, a["agent"])
        check(scope["id"] == a["scope"], "原工作区已变化")
        files = attachments(b.get("files", {}))
        args = json.loads(a["sample"]) if mode == "test" else b["params"]
        validate_params(args, json.loads(a["schema"]))
        request = b["request"]
        check(
            isinstance(request, str)
            and re.fullmatch(r"[a-zA-Z0-9_-]{12,100}", request),
            "运行标识无效",
        )
        session = b.get("session", "") if mode == "chat" else ""
        sig = uid(key, mode, args, files, session)
        with self.tx() as c:
            a = mine(c, user, key)
            check(
                a["image"] == self.box.image and self.box.ready(),
                "请配置 OpenSandbox，镜像变更需新建版本并复验",
            )
            if mode == "test":
                check(a["status"] == "draft", "仅草稿可回放")
                check(
                    not (a["pattern"] and files),
                    "自动复用必须通过无附件回放。如需附件，请清空匹配句另存手动版本",
                )
            else:
                check(
                    a["status"] == "approved" and a["tested"] == fingerprint(a),
                    "审批失效",
                )
                check(
                    mode == "manual" or (mode == "chat" and a["enabled"]),
                    "未启用自动复用",
                )
            old = c.execute(
                "SELECT * FROM py_runs WHERE owner=? AND request=?",
                (user.user_id, request),
            ).fetchone()
            if old:
                check(
                    old["signature"] == sig and old["status"] == "completed",
                    "运行标识已使用，请查看记录",
                )
                return (
                    a,
                    args,
                    files,
                    old["id"],
                    dict(id=old["id"], stdout=old["result"], reused=True),
                )
            revision(a, b)
            check(
                not c.execute(
                    "SELECT id FROM py_runs WHERE owner=? AND status='running'",
                    (user.user_id,),
                ).fetchone(),
                "本人另有沙箱任务运行中",
            )
            rid = uuid4().hex
            c.execute(
                "INSERT INTO py_runs VALUES(?,?,?,?,?,?,?, 'running', ?,NULL,NULL,NULL)",
                (rid, user.user_id, key, mode, uid(session), request, sig, time.time()),
            )
            audit(c, user, user.user_id, rid, "Python SOP 开始 " + mode, key)
        return a, args, files, rid, None

    async def execute(self, user, key, mode, b):
        a, args, files, rid, existing = await run_in_threadpool(
            self.reserve, user, key, mode, b
        )
        if existing:
            return existing
        try:
            result = await self.box.run(a["code"], args, files)
            output = result["stdout"]
            if mode == "test" and a["expected"]:
                check(
                    digest(output) == a["expected"], "回放输出与原执行结果不同，未通过"
                )
            with self.tx() as c:
                current = mine(c, user, key)
                revision(current, b)
                if mode == "test":
                    c.execute(
                        "UPDATE py_versions SET tested=?,rev=rev+1 WHERE id=?",
                        (fingerprint(a), key),
                    )
                c.execute(
                    "UPDATE py_runs SET status='completed',finished=?,result=?,files=? WHERE id=?",
                    (time.time(), output, encode(result["files"]), rid),
                )
                audit(c, user, user.user_id, rid, "Python SOP 完成", key)
            return dict(id=rid, stdout=output, files=list(result["files"]), tokens=0)
        except BaseException as exc:
            with self.tx() as c:
                c.execute(
                    "UPDATE py_runs SET status='failed',finished=?,result=? WHERE id=?",
                    (
                        time.time(),
                        str(exc)[:140] if isinstance(exc, Conflict) else "执行中断",
                        rid,
                    ),
                )
                if mode == "test":
                    c.execute(
                        "UPDATE py_versions SET tested=NULL,rev=rev+1 WHERE id=? AND status='draft'",
                        (key,),
                    )
                if mode == "chat":
                    c.execute(
                        "UPDATE py_versions SET enabled=0,rev=rev+1 WHERE id=? AND enabled=1",
                        (key,),
                    )
                audit(c, user, user.user_id, rid, "Python SOP 失败", key)
            raise

    def result(self, user, key):
        with self.tx(False) as c:
            return one(
                c,
                "SELECT id,status,result,files,mode,started,finished FROM py_runs WHERE owner=? AND id=?",
                user.user_id,
                key,
            )


def register(app, center):
    service = PythonSOP(center)
    app.state.python_sop = service
    api = APIRouter(prefix="/api/hub/sop/python")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        route = request.url.path
        protects = route.startswith(("/api/hub/sop/python", "/internal/v1/python/"))
        if protects and request.method == "POST":
            n = request.headers.get("content-length", "")
            if not n.isdecimal() or len(n) > 8 or int(n) > 6300000:
                return Response(status_code=413)
            if (
                request.headers.get("content-type", "").split(";")[0]
                != "application/json"
            ):
                return Response(status_code=415)
        r = await call_next(request)
        if protects:
            r.headers["cache-control"] = "no-store"
            r.headers["x-content-type-options"] = "nosniff"
        return r

    @app.get("/hub/sop/python")
    def page():
        return FileResponse(
            DIR / "python.html",
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            },
        )

    @app.get("/hub/sop/python/{file}")
    def static(file: str):
        if file not in ("python.css", "python.js"):
            raise HTTPException(404)
        return FileResponse(DIR / file, headers={"Cache-Control": "no-cache"})

    @api.get("")
    def overview(user=Depends(member)):
        return service.overview(user)

    @api.get("/agents")
    def agents(user=Depends(member)):
        return service.workspace(user)

    @api.post("/scan")
    def scan(b: dict, user=Depends(member)):
        return service.capture(user, b)

    @api.post("/save")
    def save(b: dict, user=Depends(member)):
        return service.save(user, b)

    @api.post("/version/{key}/{action}")
    async def version(key: str, action: str, b: dict, user=Depends(member)):
        if action in ("test", "manual"):
            return await service.execute(user, key, action, b)
        method = (
            service.distribute
            if action in ("publish", "withdraw", "copy")
            else service.change
        )
        return await run_in_threadpool(method, user, key, action, b)

    @api.get("/runs/{key}")
    def detail(key: str, user=Depends(member)):
        record = service.result(user, key)
        record["files"] = list(json.loads(record["files"] or "{}"))
        return record

    @api.get("/runs/{key}/file")
    def artifact(key: str, name: str, user=Depends(member)):
        files = json.loads(service.result(user, key)["files"] or "{}")
        if name not in files:
            raise Missing("附件不可见")
        return Response(
            base64.b64decode(files[name], validate=True),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''"
                + quote(name, safe="")
            },
        )

    @app.post("/internal/v1/python/capture")
    def capture(b: dict, user=Depends(member)):
        check(bool(b.get("session")), "会话信息不完整")
        return service.capture(user, b)

    @app.post("/internal/v1/python/find")
    def find(b: dict, user=Depends(member)):
        return service.find(user, b) or {}

    @app.post("/internal/v1/python/invoke")
    async def invoke(b: dict, user=Depends(member)):
        found = await run_in_threadpool(service.find, user, b)
        check(
            found and found["key"] == b["key"] and found["rev"] == b["rev"],
            "匹配规则已变化",
        )
        return await service.execute(user, found["key"], "chat", b | found)

    app.include_router(api)
