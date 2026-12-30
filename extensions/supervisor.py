"""Trusted operator-installed releases only. The UI accepts module/version IDs, never commands."""

import fcntl
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from evolution.store import Conflict, check

from .base import DB, ROOT, RUN, call, now
from .catalog import HERE, registry


class Supervisor:
    def __init__(self):
        if os.getenv("ICTPAW_LOOPBACK_PORT"):
            os.environ["ICTPAW_LINK"] = secrets.token_urlsafe(48)
        self.db = DB(
            "control",
            """CREATE TABLE IF NOT EXISTS modules(
          name TEXT PRIMARY KEY,enabled INTEGER,version TEXT,previous TEXT);
          CREATE TABLE IF NOT EXISTS operations(seq INTEGER PRIMARY KEY,at INTEGER,actor TEXT,module TEXT,action TEXT,version TEXT);""",
        )
        self._bundled = {"bundled": dict(root=str(HERE.parent), python=sys.executable)}
        self._releases = dict(self._bundled)
        self._registry_lock = threading.Lock()
        self._external = set(
            filter(
                None,
                (
                    s.strip()
                    for s in os.getenv("ICTPAW_EXTERNAL_MODULES", "").split(",")
                ),
            )
        )
        check(
            self._external <= registry().keys() and "mineru" not in self._external,
            "未知外部模块",
        )
        check(
            not self._external or not os.getenv("ICTPAW_LOOPBACK_PORT"),
            "独立服务请使用私有 Unix 套接字",
        )
        self.lock = {m: threading.Lock() for m in registry()}
        self.children = {}
        self.next = {}
        self.failures = {}
        self.closed = threading.Event()
        self.external = not os.getenv("ICTPAW_MINERU_PYTHON")
        self.exchange = Path(
            os.getenv("ICTPAW_MINERU_EXCHANGE", ROOT / "documents/pdf/exchange")
        )
        with self.db.tx() as c:
            for name in registry():
                c.execute(
                    "INSERT OR IGNORE INTO modules VALUES(?,1,'bundled',NULL)", (name,)
                )
        self.thread = threading.Thread(target=self.monitor, daemon=True)

    @property
    def releases(self):
        # A root-owned registry can be atomically replaced to add releases while the gateway runs.
        path = os.getenv("ICTPAW_RELEASES")
        if path:
            with self._registry_lock:
                try:
                    new = json.loads(Path(path).read_text())
                    if not isinstance(new, dict):
                        raise ValueError()
                    for tag, spec in new.items():
                        check(
                            tag != "bundled"
                            and re.fullmatch("[a-zA-Z0-9._-]{1,50}", tag)
                            and isinstance(spec, dict)
                            and {"root", "python"}
                            <= spec.keys()
                            <= {"root", "python", "slots", "mineru_python", "models"}
                            and all(Path(v).is_absolute() for v in spec.values())
                            and self._releases.get(tag, spec) == spec,
                            "非法或重复使用的版本号",
                        )
                    self._releases = self._bundled | new
                except (OSError, ValueError, TypeError, Conflict):
                    import logging

                    logging.warning(
                        "Ignoring invalid release registry. Last known versions retained."
                    )
        return self._releases

    def records(self):
        with self.db.tx(False) as c:
            return {
                r["name"]: dict(r)
                for r in c.execute("SELECT * FROM modules")
                if r["name"] in self.lock
            }

    def start(self):
        RUN.mkdir(mode=0o700, parents=True, exist_ok=True)
        check(
            RUN.stat().st_uid == os.getuid() and RUN.stat().st_mode & 0o077 == 0,
            "运行目录必须为本用户私有",
        )
        self.guard = (RUN / "supervisor.lock").open("a")
        fcntl.flock(self.guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.thread.start()

    def is_external(self, name):
        return name in self._external or (name == "mineru" and self.external)

    def healthy(self, name):
        if name == "mineru":
            child = self.children.get(name)
            if not self.external and (not child or child.poll() is not None):
                return False
            try:
                heartbeat = self.exchange / "heartbeat"
                return (
                    abs(now() - heartbeat.stat().st_mtime) < 35
                    and heartbeat.read_bytes() == b"advanced-v1"
                )
            except OSError:
                return False
        try:
            reply = call(name, "health", timeout=0.6)
            child = self.children.get(name)
            return bool(
                (name in self._external or (child and child.pid == reply["pid"]))
                and reply["service"] == name
                and reply["protocol"] == 1
            )
        except (Conflict, KeyError):
            return False

    def spawn(self, name, tag):
        spec = self.releases[tag]
        root = Path(spec["root"])
        if tag != "bundled":
            subprocess.run(
                ["sha256sum", "--strict", "--quiet", "-c", "SHA256SUMS"],
                cwd=root,
                check=True,
                timeout=20,
                stdout=subprocess.DEVNULL,
            )
        env = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "LANG", "HOME", "LC_ALL", "TMPDIR", "SSL_CERT_FILE")
            or k.startswith("ICTPAW_")
        }
        if name != "sop":
            env = {k: v for k, v in env.items() if not k.startswith("ICTPAW_OSB_")}
        if name == "evolution":
            env.update(
                {
                    k: v
                    for k, v in os.environ.items()
                    if k.startswith("EVO_") or k == "BRIDGE_SLOTS"
                }
            )
        if name == "evolution" and spec.get("slots"):
            env["BRIDGE_SLOTS"] = spec["slots"]
        env.update(
            ICTPAW_VERSION=tag,
            HF_HUB_OFFLINE="1",
            QWENPAW_TELEMETRY_DISABLED="true",
            UV_OFFLINE="1",
            PIP_NO_INDEX="1",
            PYTHONNOUSERSITE="1",
        )
        cmd = [spec["python"], "-B", "-m", "extensions.runner", name]
        if name == "mineru":
            env = {k: v for k, v in env.items() if not k.startswith("ICTPAW_")}
            self.exchange.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.exchange.joinpath("heartbeat").unlink(missing_ok=True)
            env.update(
                {
                    k: v
                    for k, v in os.environ.items()
                    if k.startswith(
                        ("MINERU_MODEL_", "MINERU_INTRA_OP_", "OMP_", "OPENBLAS_")
                    )
                }
            )
            env.update(
                MINERU_HOME=str(ROOT / "mineru"),
                MINERU_MODEL_SOURCE="local",
                XDG_CACHE_HOME=str(ROOT / "mineru/cache"),
                MINERU_TELEMETRY_DISABLED="1",
                HF_HUB_DISABLE_TELEMETRY="1",
                DO_NOT_TRACK="1",
            )
            if spec.get("models"):
                env["MINERU_MODEL_BASE_DIR"] = spec["models"]
            cmd = [
                "unshare",
                "-Urn",
                spec.get("mineru_python", os.environ["ICTPAW_MINERU_PYTHON"]),
                "-B",
                str(root / "evolution/documents/worker.py"),
                str(self.exchange),
            ]
        self.children[name] = subprocess.Popen(
            cmd, cwd=root, env=env, start_new_session=True, stdin=subprocess.DEVNULL
        )

    def terminate(self, name):
        child = self.children.get(name)
        if child and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=120)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        self.children.pop(name, None)

    def monitor(self):
        while not self.closed.is_set():
            for name, row in self.records().items():
                if (
                    self.is_external(name)
                    or not row["enabled"]
                    or self.next.get(name, 0) > now()
                ):
                    continue
                if not self.lock[name].acquire(False):
                    continue
                try:
                    child = self.children.get(name)
                    if child is not None and child.poll() is None:
                        continue
                    row = self.records()[name]
                    if not row["enabled"] or self.closed.is_set():
                        continue
                    if child:
                        self.failures[name] = self.failures.get(name, 0) + 1
                    self.next[name] = now() + min(
                        120, 3 * 2 ** min(6, self.failures.get(name, 0))
                    )
                    self.spawn(name, row["version"])
                except Exception:
                    self.failures[name] = self.failures.get(name, 0) + 1
                    self.next[name] = now() + 30
                finally:
                    self.lock[name].release()
            self.closed.wait(2)

    def close(self):
        from concurrent.futures import ThreadPoolExecutor

        self.closed.set()
        self.thread.join(25)
        with ThreadPoolExecutor(max_workers=10) as pool:
            list(pool.map(self.terminate, list(self.children)))
        self.guard.close()

    def describe(self):
        rows = self.records()
        result = []
        for name, entry in registry().items():
            r = rows[name]
            child = self.children.get(name)
            state = (
                "stopped"
                if not self.is_external(name) and not r["enabled"]
                else "running"
                if self.healthy(name)
                else "starting"
                if child and child.poll() is None
                else "offline"
            )
            result.append(
                dict(
                    r,
                    **entry,
                    state=state,
                    external=self.is_external(name),
                    restarts=self.failures.get(name, 0),
                )
            )
        return result

    def command(self, who, name, action, version=None):
        check(
            name in self.lock
            and action in ("start", "stop", "restart", "upgrade", "rollback"),
            "未知模块或操作",
        )
        check(not self.is_external(name), "该服务由外部进程管理器控制")
        check(self.lock[name].acquire(False), "模块正在变更")
        try:
            row = self.records()[name]
            old = row["version"]
            tag = (
                version
                if action == "upgrade"
                else row["previous"]
                if action == "rollback"
                else old
            )
            check(isinstance(tag, str) and tag in self.releases, "请选择已经安装的版本")
            if action in ("upgrade", "rollback"):
                check(old != tag, "版本未变化")
            if action == "start" and row["enabled"] and self.healthy(name):
                return {"ok": True}
            self.terminate(name)
            if action != "stop":
                try:
                    self.spawn(name, tag)
                    for _ in range(160):
                        if self.healthy(name):
                            break
                        if self.children[name].poll() is not None:
                            raise Conflict("新版本启动失败")
                        time.sleep(0.25)
                    else:
                        raise Conflict("健康检查超时")
                except Exception:
                    self.terminate(name)
                    if row["enabled"]:
                        self.spawn(name, old)
                    raise Conflict("启动失败，已恢复原配置，请检查模块日志") from None
            with self.db.tx() as c:
                c.execute(
                    "UPDATE modules SET enabled=?,version=?,previous=? WHERE name=?",
                    (
                        action != "stop",
                        tag,
                        old if old != tag else row["previous"],
                        name,
                    ),
                )
                c.execute(
                    "INSERT INTO operations(at,actor,module,action,version) VALUES(?,?,?,?,?)",
                    (now(), who, name, action, tag),
                )
            return {"ok": True, "version": tag}
        finally:
            self.lock[name].release()
