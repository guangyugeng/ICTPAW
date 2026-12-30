"""Personal high-usage flows, independent of administrator trace replay."""

import json
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from evolution.hub import API, AdminRoute, SHELL
from evolution.native import segment
from evolution.slots import encode
from evolution.store import Conflict, Missing, audit, check, now

from .base import call, member
from .flow_assets import (
    KINDS,
    LABELS,
    MIN_TOKENS,
    drafts,
    install_native,
    recipe,
    refine,
    summarize,
    text,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS personal_flows(
 id TEXT PRIMARY KEY, owner TEXT, scope TEXT, info TEXT, created INTEGER,
 mode TEXT, cost INTEGER, usage TEXT, sent INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS personal_owner ON personal_flows(owner,created);
CREATE TABLE IF NOT EXISTS personal_assets(
 id TEXT PRIMARY KEY, owner TEXT, scope TEXT, flow TEXT, imported TEXT, kind TEXT,
 title TEXT, body TEXT, route TEXT, created INTEGER, rev INTEGER DEFAULT 1,
 status TEXT DEFAULT 'draft', installed TEXT, applied INTEGER,
 UNIQUE(owner,scope,imported), UNIQUE(flow,kind));
CREATE INDEX IF NOT EXISTS private_owner ON personal_assets(owner,created);
CREATE TABLE IF NOT EXISTS personal_offers(
 asset TEXT PRIMARY KEY, shared_title TEXT, shared_body TEXT);
CREATE TABLE IF NOT EXISTS personal_publications(
 id TEXT PRIMARY KEY, asset TEXT, owner TEXT, publisher TEXT, title TEXT,
 body TEXT, kind TEXT, route TEXT, audience TEXT, label TEXT, created INTEGER, revoked INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS active_share ON personal_publications(asset,audience) WHERE revoked IS NULL;
CREATE TABLE IF NOT EXISTS personal_accounts(id TEXT PRIMARY KEY, username TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS personal_proofs(
 session TEXT PRIMARY KEY, flow TEXT, total INTEGER, at INTEGER, quality INTEGER, note TEXT);
CREATE TABLE IF NOT EXISTS personal_steps(
 asset TEXT PRIMARY KEY, step INTEGER, runs INTEGER);
"""
DIR = Path(__file__).parent / "web"


def one(c, query, *args):
    r = c.execute(query, args).fetchone()
    if not r:
        raise Missing("记录不可见")
    return dict(r)


def verify_revision(row, b):
    check(type(b.get("rev")) is int and row["rev"] == b["rev"], "版本已更新，请刷新")


def asset_of(c, user, key):
    return one(
        c, "SELECT * FROM personal_assets WHERE id=? AND owner=?", key, user.user_id
    )


def insert(c, scope, kind, title, body, route, *, flow=None, imported=None):
    key = uuid4().hex
    c.execute(
        """INSERT INTO personal_assets
        (id,owner,scope,flow,imported,kind,title,body,route,created) VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (
            key,
            scope["owner"],
            encode(scope),
            flow,
            imported,
            kind,
            title,
            body,
            route,
            now(),
        ),
    )
    return key


class Workspaces:
    def workspace(self, user, agent=None):
        rows = self.native.list(user.user_id)
        check(
            len(rows) == 1
            and rows[0].owner_user_id == user.user_id
            and rows[0].state.value == "running",
            "请先打开个人工作区",
        )
        rid = rows[0].runtime_id
        agents = self.native.agents(rid)
        if agent is None:
            return agents
        check(any(a["id"] == segment(agent) for a in agents), "智能体不可用")
        scope = self.native.context(rid, agent)
        check(
            scope["owner"] == user.user_id and scope["runtime"] == rid, "工作区归属异常"
        )
        return scope

    def chats(self, scope):
        chats = self.native.call(
            scope, "GET", "chats", params={"include_app_owned": "false"}
        )
        check(isinstance(chats, list), "会话列表不可用")
        return sorted(chats, key=lambda x: x.get("updated_at") or "", reverse=True)


class Personal(Workspaces):
    def __init__(self, db, native):
        self.db = db
        self.native = native
        with db.tx(False) as c:
            c.executescript(SCHEMA)
        with db.tx() as c:
            c.execute(
                "UPDATE personal_flows SET mode='unknown',cost=NULL WHERE mode='running'"
            )
            c.execute(
                "UPDATE personal_assets SET status='uncertain' WHERE status='writing'"
            )

    def scan(self, user, agent, offset):
        check(0 <= offset <= 100000, "页码无效")
        scope = self.workspace(user, agent)
        chats = self.chats(scope)
        found = []
        missed = 0
        for chat in chats[offset : offset + 12]:
            try:
                info, _ = summarize(self.native, scope, chat)
                found.append(info)
            except (Conflict, ValueError, TypeError, KeyError, AttributeError):
                missed += 1
        return dict(
            items=sorted(found, key=lambda v: -v["tokens"]),
            skipped=missed,
            more=len(chats) > offset + 12,
            offset=offset,
        )

    def selected(self, user, b):
        scope = self.workspace(user, b["agent"])
        chat = next((x for x in self.chats(scope) if x["id"] == b["chat"]), None)
        if not chat:
            raise Missing("会话不存在")
        info, rows = summarize(self.native, scope, chat)
        check(info["fingerprint"] == b["fingerprint"], "会话已变化，请重新扫描")
        return scope, info, rows

    def generate(self, user, b):
        scope, info, rows = self.selected(user, b)
        check(info["eligible"], "该流程累计未达到 10,000 Token")
        flow = info["id"]
        use_model = b.get("refine") is True
        data, route = drafts(info, rows)
        owner = user.user_id
        subject = {"parts": "未排产零件核对", "filter": "表格等值筛选"}.get(
            route, info["topic"][:34]
        )
        with self.db.tx() as c:
            existing = c.execute(
                "SELECT * FROM personal_flows WHERE id=? AND owner=?", (flow, owner)
            ).fetchone()
            if existing:
                check(
                    json.loads(existing["info"])["fingerprint"] == info["fingerprint"],
                    "此会话已有基线，请用新会话复验",
                )
                return dict(id=flow, reused=True)
            c.execute(
                "INSERT INTO personal_flows(id,owner,scope,info,created,mode,cost) VALUES(?,?,?,?,?,?,?)",
                (
                    flow,
                    owner,
                    encode(scope),
                    encode(info),
                    now(),
                    "running" if use_model else "local",
                    None if use_model else 0,
                ),
            )
            for k in KINDS:
                insert(
                    c,
                    scope,
                    k,
                    LABELS[k] + " · " + subject,
                    data[k],
                    route if k == "sop" else "",
                    flow=flow,
                )
            audit(c, owner, "personal.generate", flow)
        if use_model:
            self.polish(owner, flow, info, rows, route)
        return dict(id=flow, reused=False)

    def polish(self, owner, flow, info, rows, route):
        from evolution.model import identity

        try:
            identity()
        except ValueError:
            with self.db.tx() as c:
                c.execute(
                    "UPDATE personal_flows SET mode='unconfigured',cost=0 WHERE id=?",
                    (flow,),
                )
            return

        def record(usage):
            with self.db.tx() as c:
                c.execute(
                    "UPDATE personal_flows SET usage=?,cost=? WHERE id=?",
                    (encode(usage), usage["total"], flow),
                )

        try:
            data = refine(info, rows, record)
        except (ValueError, RuntimeError, TypeError, KeyError, OSError):
            with self.db.tx() as c:
                c.execute(
                    "UPDATE personal_flows SET mode=CASE WHEN cost IS NULL THEN 'unknown' ELSE 'fallback' END WHERE id=?",
                    (flow,),
                )
            return
        with self.db.tx() as c:
            for k in KINDS:
                if k == "sop" and route != "checklist":
                    continue
                c.execute(
                    "UPDATE personal_assets SET body=?,rev=rev+1 WHERE flow=? AND kind=? AND status='draft' AND rev=1",
                    (data[k], flow, k),
                )
            c.execute("UPDATE personal_flows SET mode='model' WHERE id=?", (flow,))
            audit(c, owner, "personal.refine", flow)

    def overview(self, user):
        owner = user.user_id
        with self.db.tx() as c:
            # Resolve a name to a permanent Hub ID when publishing, never at install time.
            c.execute(
                "INSERT OR REPLACE INTO personal_accounts VALUES(?,?)",
                (owner, user.username),
            )
            flows = []
            for row in c.execute(
                "SELECT id,info,mode,cost,created FROM personal_flows WHERE owner=? ORDER BY created DESC",
                (owner,),
            ):
                f = dict(row)
                f["info"] = json.loads(row["info"])
                proofs = [
                    dict(v)
                    for v in c.execute(
                        "SELECT total,at,quality,note,substr(session,1,4)='sop-' AS direct FROM personal_proofs WHERE flow=? ORDER BY at DESC",
                        (row["id"],),
                    )
                ]
                f["proofs"] = proofs
                f["net"] = (
                    sum(
                        (f["info"]["tokens"] if p["quality"] else 0) - p["total"]
                        for p in proofs
                    )
                    - f["cost"]
                    if f["cost"] is not None and proofs
                    else None
                )
                flows.append(f)
            assets = []
            for r in c.execute(
                """SELECT a.*,s.step,s.runs,o.shared_title,o.shared_body FROM personal_assets a
                 LEFT JOIN personal_steps s ON s.asset=a.id LEFT JOIN personal_offers o ON o.asset=a.id
                 WHERE a.owner=? ORDER BY a.created DESC,a.rowid""",
                (owner,),
            ):
                v = dict(r)
                v["agent"] = json.loads(v.pop("scope"))["agent"]
                if v["kind"] == "sop":
                    v["batch"] = recipe(v["route"])
                assets.append(v)
            # Administrators can distribute a new public rendition. Neither private
            # notes nor the original titles and traces are exposed here.
            managed = []
            if user.is_admin:
                managed = [
                    dict(r)
                    for r in c.execute(
                        """SELECT a.id,a.kind,a.rev,a.route,u.username,o.shared_title,o.shared_body,
                    (SELECT b.route FROM personal_assets b WHERE b.flow=a.flow AND b.kind='sop') AS pattern
                    FROM personal_assets a JOIN personal_accounts u ON a.owner=u.id LEFT JOIN personal_offers o ON o.asset=a.id
                    WHERE a.owner<>? AND a.imported IS NULL AND a.status='applied' ORDER BY a.created DESC""",
                        (owner,),
                    )
                ]
            outgoing = [
                dict(r)
                for r in c.execute(
                    """SELECT id,title,kind,label,created,revoked FROM personal_publications
                WHERE owner=? OR publisher=? OR ? ORDER BY created DESC""",
                    (owner, owner, user.is_admin),
                )
            ]
            for item in managed:
                item["template"] = public_template(item)
            catalog = [
                dict(r)
                for r in c.execute(
                    """SELECT id,title,body,kind,route,created FROM personal_publications
                WHERE revoked IS NULL AND (audience=? OR audience='*') AND owner<>? ORDER BY created DESC""",
                    (owner, owner),
                )
            ]
        return dict(
            username=user.username,
            admin=user.is_admin,
            minimum=MIN_TOKENS,
            flows=flows,
            assets=assets,
            catalog=catalog,
            outgoing=outgoing,
            managed=managed,
        )

    def save(self, user, key, b):
        with self.db.tx() as c:
            r = asset_of(c, user, key)
            verify_revision(r, b)
            check(r["status"] == "draft", "只能编辑未启用草稿")
            title = text(b["title"], 70)
            check("\n" not in title, "标题须为单行")
            body = text(b["body"], 1800)
            if r["kind"] == "sop" and r["route"] != "checklist":
                check(body == r["body"], "固定动作不可用自然语言改写")
            c.execute(
                "UPDATE personal_assets SET title=?,body=?,rev=rev+1 WHERE id=?",
                (title, body, key),
            )
            audit(c, user.user_id, "personal.edit", key)
        return {"ok": True}

    def apply(self, user, key, b):
        check(b.get("confirmed") is True, "请核对将写入个人工作区的内容")
        with self.db.tx(False) as c:
            a = asset_of(c, user, key)
        scope = json.loads(a["scope"])
        check(scope == self.workspace(user, scope["agent"]), "工作区已更换")
        if a["status"] == "applied":
            return dict(installed=a["installed"])
        verify_revision(a, b)
        text(a["title"], 70)
        text(a["body"], 1800)
        with self.db.tx() as c:
            check(
                c.execute(
                    """UPDATE personal_assets SET status='writing' WHERE id=? AND rev=?
                AND status IN ('draft','uncertain') AND NOT EXISTS
                (SELECT 1 FROM personal_flows WHERE id=personal_assets.flow AND mode='running')""",
                    (key, a["rev"]),
                ).rowcount,
                "正在生成或应用，请刷新",
            )
        try:
            if a["kind"] == "sop":
                if a["route"] == "checklist":
                    installed = "checklist"
                else:
                    installed = call(
                        "sop",
                        "from-flow",
                        dict(
                            owner=user.user_id,
                            agent=scope["agent"],
                            asset=key,
                            route=a["route"],
                        ),
                        timeout=30,
                    )["version"]
            else:
                installed = install_native(self.native, scope, a)
        except Exception:
            with self.db.tx() as c:
                c.execute(
                    "UPDATE personal_assets SET status='uncertain' WHERE id=?", (key,)
                )
            raise
        with self.db.tx() as c:
            c.execute(
                "UPDATE personal_assets SET status='applied',installed=?,applied=?,rev=rev+1 WHERE id=?",
                (installed, now(), key),
            )
            if installed == "checklist":
                c.execute("INSERT INTO personal_steps VALUES(?,0,0)", (key,))
            audit(c, user.user_id, "personal.apply", key)
        return dict(installed=installed)

    def step(self, user, key, b):
        with self.db.tx() as c:
            row = asset_of(c, user, key)
            check(
                row["installed"] == "checklist" and row["status"] == "applied",
                "流程尚未启用",
            )
            count = len([s for s in row["body"].splitlines() if s.strip()])
            check(
                c.execute(
                    """UPDATE personal_steps SET step=(step+1)%?,runs=runs+(step+1=?)
                WHERE asset=? AND step=? AND runs=?""",
                    (count, count, key, b["step"], b["runs"]),
                ).rowcount,
                "步骤已变化",
            )
            audit(c, user.user_id, "personal.check", key)
        return dict(ok=True)

    def offer(self, user, key, b):
        check(b.get("confirmed") is True, "请确认交给管理员的共享稿")
        with self.db.tx() as c:
            a = asset_of(c, user, key)
            verify_revision(a, b)
            check(
                a["status"] == "applied" and not a["imported"],
                "仅限本人已应用的原创资产",
            )
            if b.get("remove") is True:
                c.execute("DELETE FROM personal_offers WHERE asset=?", (key,))
                action = "personal.cancel_offer"
            else:
                title = text(b["title"], 70)
                body = text(b["body"], 1800)
                check("\n" not in title, "标题须为单行")
                if a["kind"] == "memory":
                    check(
                        body != a["body"].strip() and title != a["title"].strip(),
                        "请另写记忆摘要和标题",
                    )
                if a["kind"] == "sop" and a["route"] != "checklist":
                    body = public_steps(a["route"])
                c.execute(
                    "INSERT OR REPLACE INTO personal_offers VALUES(?,?,?)",
                    (key, title, body),
                )
                action = "personal.offer"
            c.execute("UPDATE personal_assets SET rev=rev+1 WHERE id=?", (key,))
            audit(c, user.user_id, action, key)
        return {"ok": True}

    def publish(self, user, key, b):
        check(b.get("confirmed") is True, "请确认发布范围和脱敏内容")
        title = text(b["title"], 70)
        body = text(b["body"], 1800)
        check("\n" not in title, "标题须为单行")
        with self.db.tx() as c:
            a = one(
                c,
                "SELECT * FROM personal_assets WHERE id=? AND (owner=? OR ?)",
                key,
                user.user_id,
                user.is_admin,
            )
            verify_revision(a, b)
            check(
                not a["imported"] and a["status"] == "applied", "仅发布已应用的原创资产"
            )
            target = b["audience"]
            if target == "*":
                check(b.get("all") is True, "请确认向本 Hub 全体成员发布")
                audience = "*"
                label = "本 Hub 全体成员"
            else:
                dest = one(
                    c,
                    "SELECT * FROM personal_accounts WHERE username=?",
                    text(target, 120),
                )
                audience = dest["id"]
                label = dest["username"]
                check(audience != a["owner"], "请选择其他成员")
            check(
                not c.execute(
                    "SELECT id FROM personal_publications WHERE asset=? AND audience=? AND revoked IS NULL",
                    (key, audience),
                ).fetchone(),
                "此范围已有发布，请先撤回旧版",
            )
            # Deliberately require a separate rendition for private memory.
            if a["kind"] == "memory":
                check(
                    body != a["body"].strip() and title != a["title"].strip(),
                    "请重新编写可共享的记忆摘要和标题",
                )
            if a["kind"] == "sop" and a["route"] != "checklist":
                body = public_steps(a["route"])
            pid = uuid4().hex
            c.execute(
                "INSERT INTO personal_publications VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)",
                (
                    pid,
                    key,
                    a["owner"],
                    user.user_id,
                    title,
                    body,
                    a["kind"],
                    a["route"],
                    audience,
                    label,
                    now(),
                ),
            )
            audit(c, user.user_id, "personal.publish", pid, key)
            return dict(id=pid)

    def revoke(self, user, key):
        with self.db.tx() as c:
            check(
                c.execute(
                    """UPDATE personal_publications SET revoked=? WHERE id=? AND revoked IS NULL
                   AND (owner=? OR publisher=? OR ?)""",
                    (now(), key, user.user_id, user.user_id, user.is_admin),
                ).rowcount,
                "无权限或已撤回",
            )
            audit(c, user.user_id, "personal.withdraw", key)
        return dict(ok=True)

    def adopt(self, user, key, b):
        scope = self.workspace(user, b["agent"])
        with self.db.tx() as c:
            pub = one(
                c,
                "SELECT * FROM personal_publications WHERE id=? AND revoked IS NULL AND (audience=? OR audience='*') AND owner<>?",
                key,
                user.user_id,
                user.user_id,
            )
            old = c.execute(
                "SELECT id FROM personal_assets WHERE owner=? AND scope=? AND imported=?",
                (user.user_id, encode(scope), key),
            ).fetchone()
            if old:
                return dict(id=old[0], reused=True)
            aid = insert(
                c,
                scope,
                pub["kind"],
                pub["title"],
                pub["body"],
                pub["route"],
                imported=key,
            )
            audit(c, user.user_id, "personal.adopt", aid, key)
            return dict(id=aid, reused=False)

    def sop_runs(self, user, key):
        with self.db.tx(False) as c:
            a = one(
                c,
                """SELECT * FROM personal_assets WHERE owner=? AND flow=?
                AND kind='sop' AND route<>'checklist' AND status='applied'""",
                user.user_id,
                key,
            )
            used = {
                v[0]
                for v in c.execute(
                    "SELECT session FROM personal_proofs WHERE flow=?", (key,)
                )
            }
        scope = json.loads(a["scope"])
        check(scope == self.workspace(user, scope["agent"]), "工作区已更换")
        runs = call(
            "sop",
            "flow-runs",
            dict(
                owner=user.user_id,
                agent=scope["agent"],
                asset=a["id"],
                route=a["route"],
                version=a["installed"],
            ),
        )
        return [
            r
            for r in runs
            if r["created"] >= a["applied"] and "sop-" + r["id"] not in used
        ]

    def prove(self, user, key, b):
        check(
            type(b.get("quality")) is bool and b.get("equivalent") is True,
            "需先确认是同类流程并核验结果",
        )
        note = text(b["note"], 200)
        with self.db.tx(False) as c:
            flow = one(
                c,
                "SELECT * FROM personal_flows WHERE id=? AND owner=?",
                key,
                user.user_id,
            )
        if "run" in b:
            check(
                b.get("direct") is True and "chat" not in b,
                "只能关联直接执行的本地 SOP",
            )
            run = next(
                (r for r in self.sop_runs(user, key) if r["id"] == b["run"]), None
            )
            check(run is not None, "没有可核算的运行记录")
            info = dict(id="sop-" + run["id"], start=run["created"], tokens=0)
        else:
            scope, info, _ = self.selected(user, b)
            check(
                scope == json.loads(flow["scope"]) and info["id"] != key,
                "需同一智能体的新会话",
            )
        with self.db.tx() as c:
            start = c.execute(
                "SELECT min(applied) FROM personal_assets WHERE flow=? AND status='applied'",
                (key,),
            ).fetchone()[0]
            check(start and info["start"] >= start, "请选择启用后的新会话")
            check(
                c.execute(
                    "INSERT OR IGNORE INTO personal_proofs VALUES(?,?,?,?,?,?)",
                    (info["id"], key, info["tokens"], now(), b["quality"], note),
                ).rowcount,
                "该会话已核算",
            )
            audit(c, user.user_id, "personal.measure", key, info["id"])
        return {"ok": True}


def public_template(item):
    # Abstract from operational rules only. Never send private memory to other accounts.
    if item["kind"] == "sop":
        return (
            public_steps(item["route"])
            if item["route"] != "checklist"
            else "确认本次输入和预期结果。\n按已核对的流程执行。\n复核产物并记录依据。"
        )
    if item.get("pattern") == "parts":
        return "按本次已发布与已排产零件号计算差集，先去重，再核对未排产数量和编号。优先使用本地 SOP。"
    if item.get("pattern") == "filter":
        return "每次重新确认表格字段和目标值，按字段做本地等值筛选并复核命中行。"
    if item["kind"] == "memory":
        return "仅复用已确认的格式与处理约定，重新核对本次数据和权限。"
    return "先检查可用的本地 SOP。仅在参数、来源版本及权限一致时复用只读结果，保留必要的证据和差异。"


def public_steps(route):
    return {
        "parts": "输入已发布、已排产零件号数组。\n去重并计算未排产差集。\n生成未排产清单。",
        "filter": "输入记录、字段及目标值。\n按字段精确匹配并返回结果。",
    }[route]


def register(app, center, native):
    p = Personal(center.db, native)
    api = APIRouter(prefix=API + "/personal", route_class=AdminRoute)

    @api.get("")
    def overview(user=Depends(member)):
        return p.overview(user)

    @api.get("/agents")
    def agents(user=Depends(member)):
        return p.workspace(user)

    @api.get("/flows")
    def flows(agent: str, offset: int = 0, user=Depends(member)):
        return p.scan(user, agent, offset)

    @api.post("/generate")
    def generate(b: dict, user=Depends(member)):
        return p.generate(user, b)

    @api.post("/assets/{key}/{action}")
    def asset(key: str, action: str, b: dict, user=Depends(member)):
        handlers = {
            "apply": p.apply,
            "edit": p.save,
            "publish": p.publish,
            "offer": p.offer,
            "step": p.step,
        }
        if action not in handlers:
            raise HTTPException(404)
        return handlers[action](user, key, b)

    @api.post("/publications/{key}/withdraw")
    def withdraw(key: str, b: dict, user=Depends(member)):
        return p.revoke(user, key)

    @api.post("/publications/{key}/copy")
    def copy(key: str, b: dict, user=Depends(member)):
        return p.adopt(user, key, b)

    @api.get("/flows/{key}/runs")
    def runs(key: str, user=Depends(member)):
        return p.sop_runs(user, key)

    @api.post("/flows/{key}/verify")
    def verify(key: str, b: dict, user=Depends(member)):
        return p.prove(user, key, b)

    @app.get("/hub/evolution/personal")
    def page():
        return FileResponse(DIR / "personal.html", headers=SHELL)

    @app.get("/hub/evolution/personal/{file}")
    def resource(file: str):
        if file not in ("personal.css", "personal.js"):
            raise HTTPException(404)
        return FileResponse(DIR / file, headers=SHELL)

    app.include_router(api)
