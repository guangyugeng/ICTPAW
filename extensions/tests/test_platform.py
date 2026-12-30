"""Offline contract, failure and upgrade regression tests."""

import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from evolution.daily import Daily
from evolution.documents.library import Library
from evolution.service import Center
from evolution.store import Conflict, queue
from evolution.tests.test_documents import Boundary, at, fixture, pdf
from extensions import base, scheduler
from extensions.adapter import Adapter
from extensions.catalog import route
from extensions.evolution import Evaluator
from extensions.gateway import target
from extensions.migrate import split
from extensions.runner import app_for
from extensions.supervisor import Supervisor


class Contracts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for item in (
            patch.object(base, "ROOT", self.root),
            patch.object(scheduler, "RUN", self.root),
            patch.dict(
                os.environ,
                {
                    "ICTPAW_LOOPBACK_PORT": "",
                    "ICTPAW_MINERU_EXCHANGE": str(self.root / "exchange"),
                },
            ),
        ):
            item.start()
            self.addCleanup(item.stop)

    def test_dispatch_starts_paused_and_requires_explicit_opt_in(self):
        pool = scheduler.Pool()
        with patch.object(scheduler, "now", return_value=at(0)):
            with pool.db.tx(False) as c:
                self.assertFalse(pool.state(c, at(0))["window"])
            for module in scheduler.KINDS:
                self.assertIsNone(pool.grant(module, "blocked")["id"])
            self.assertFalse(pool.update("admin", {"max_docs": 8})["enabled"])
            with self.assertRaises(Conflict):
                pool.update("admin", {"enabled": True}, from_documents=True)
            pool = scheduler.Pool()
            with pool.db.tx(False) as c:
                self.assertEqual(
                    c.execute("SELECT count(*) FROM leases").fetchone()[0], 0
                )
                self.assertFalse(pool.settings(c)["enabled"])
            pool.update("admin", {"enabled": True})
            lease = pool.grant("documents", "running")
            self.assertTrue(lease["id"])
            pool.update("admin", {"enabled": False})
            self.assertIsNone(pool.grant("documents", "running")["id"])
            self.assertTrue(pool.settle("documents", "running", "done")["updated"])

    def test_upgrade_pauses_once_and_keeps_old_limits(self):
        old = base.DB("scheduler", scheduler.SCHEMA)
        policy = scheduler.DEFAULTS | dict(
            enabled=True, max_docs=7, start=1290, parallel=3
        )
        with old.tx() as c:
            c.execute("INSERT INTO config VALUES (1,?)", (json.dumps(policy),))
        pool = scheduler.Pool()
        with pool.db.tx(False) as c:
            self.assertEqual(pool.settings(c), policy | dict(enabled=False))
            self.assertEqual(c.execute("SELECT count(*) FROM changes").fetchone()[0], 1)
        pool.update("admin", {"enabled": True})
        reopened = scheduler.Pool()
        with reopened.db.tx(False) as c:
            self.assertEqual(reopened.settings(c), policy)

    def test_pause_does_not_collect_new_scheduled_jobs(self):
        evaluator = Evaluator(self.root / "evaluation", lambda _: True)
        self.addCleanup(evaluator.close)
        daily = Daily(evaluator, Boundary(), can_schedule=evaluator.scheduling_enabled)
        with (
            patch(
                "extensions.evolution.call", return_value={"policy": {"enabled": False}}
            ),
            patch.object(Center, "tick") as tick,
            patch.object(daily.pilot, "schedule") as schedule,
        ):
            evaluator.tick(at(0))
            self.assertEqual(daily.sync()["scheduled"], 0)
            tick.assert_not_called()
            schedule.assert_not_called()

    def test_document_waits_during_disabled_window(self):
        from extensions.documents import Ports

        pool = scheduler.Pool()
        ports = Ports()
        lib = Library(ports, Boundary(), control=ports)
        self.addCleanup(lib.close)
        lib.live = lambda _: True
        key = lib.enqueue("admin", "default", "sample.pdf", pdf())["id"]
        with pool.db.tx(False) as c:
            paused = pool.state(c, at(1))
        with (
            patch("extensions.documents.call", return_value=paused),
            patch.object(ports, "admit") as admit,
        ):
            lib.tick(at(1))
            row = lib.snapshot("admin", True, 0)["items"][0]
            admit.assert_not_called()
        self.assertEqual((row["id"], row["state"], row["attempt"]), (key, "queued", 0))
        self.assertFalse(list(lib.exchange.glob("*/request.json")))

    def test_midnight_and_foreground(self):
        pool = scheduler.Pool()
        pool.update("admin", {"enabled": True})
        with patch.object(scheduler, "now", return_value=at(12)):
            self.assertFalse(pool.grant("documents", "one")["id"])
        with patch.object(scheduler, "now", return_value=at(0)):
            (self.root / "foreground").touch()
            os.utime(self.root / "foreground", (at(0), at(0)))
            self.assertFalse(pool.grant("documents", "one")["id"])
            (self.root / "foreground").unlink()
            granted = pool.grant("documents", "one")
            self.assertTrue(granted["id"])
            self.assertEqual(granted["until"], at(6))
            self.assertEqual(granted, pool.grant("documents", "one"))
            self.assertFalse(pool.grant("sop", "two")["id"])
            pool.settle("documents", "one", "done")
            self.assertFalse(pool.grant("documents", "one")["id"])
            self.assertTrue(pool.grant("sop", "two")["id"])
        with patch.object(scheduler, "now", return_value=at(6)):
            self.assertFalse(pool.grant("knowledge", "three")["id"])

    def test_reservations_and_expiry(self):
        pool = scheduler.Pool()
        pool.update("admin", dict(enabled=True, token_budget=120, parallel=2))
        with patch.object(scheduler, "now", return_value=at(1)):
            self.assertTrue(pool.grant("evolution", "first", 100)["id"])
            self.assertFalse(pool.grant("evolution", "second", 50)["id"])
            pool.settle("evolution", "first", "done", 65)
            self.assertTrue(pool.grant("evolution", "second", 50)["id"])
            self.assertFalse(pool.settle("evolution", "first", "done", 0)["updated"])
        with patch.object(scheduler, "now", return_value=at(1, 3)):
            self.assertTrue(pool.grant("knowledge", "third")["id"])
            with pool.db.tx(False) as c:
                self.assertEqual(pool.state(c, at(1, 3))["tokens"], 115)
                self.assertEqual(
                    c.execute(
                        "SELECT outcome FROM leases WHERE work='second'"
                    ).fetchone()[0],
                    "expired",
                )
            self.assertFalse(pool.grant("evolution", "another", 6)["id"])

    def test_race_and_persistence(self):
        pool = scheduler.Pool()
        pool.update("admin", {"enabled": True, "parallel": 3})
        with (
            patch.object(scheduler, "now", return_value=at(1)),
            ThreadPoolExecutor(max_workers=8) as executor,
        ):
            items = list(
                executor.map(
                    lambda n: pool.grant(list(scheduler.KINDS)[n % 4], str(n)),
                    range(24),
                )
            )
        self.assertEqual(sum(bool(item["id"]) for item in items), 3)
        reopened = scheduler.Pool()
        with reopened.db.tx(False) as c:
            self.assertEqual(reopened.state(c, at(1))["active"], 3)
        with self.assertRaises((ValueError, Conflict)):
            pool.update("admin", dict(start=60, end=60))

    def test_routing(self):
        self.assertEqual(route("/api/hub/evolution/documents/policy"), "documents")
        self.assertEqual(route("/api/hub/evolution/jobs"), "evolution")
        self.assertIsNone(route("/api/hub/evolutionary"))
        for path in (
            "/internal/v1/runtime",
            "/internal%2fv1/verify",
            "/api/hub/evolution/%252e%252e/test",
            "//example.com",
        ):
            with self.assertRaises(HTTPException):
                target({"path": path})

    def test_event_idempotency_and_privacy(self):
        with TestClient(app_for("events")) as client:
            body = dict(kind="documents.parsed", key="123", metrics=dict(pages=2))
            for _ in range(2):
                self.assertTrue(
                    client.post("/internal/v1/append", json=body).is_success
                )
            self.assertEqual(len(client.get("/internal/v1/events").json()), 1)
            self.assertFalse(client.get("/internal/v1/events?after=1").json())
            for data in ({"text": "private"}, {"total": -1}, {"pages": True}):
                self.assertEqual(
                    client.post(
                        "/internal/v1/append", json=body | dict(metrics=data)
                    ).status_code,
                    409,
                )
            self.assertEqual(client.get("/api/platform/events").status_code, 401)

    def test_session_rechecked(self):
        a = Adapter()
        with patch("extensions.adapter.verify", return_value={"user_id": "A"}):
            a.remember("secret")
        with patch("extensions.adapter.verify", return_value={"user_id": "B"}):
            with self.assertRaises(Conflict):
                a.session("A")
        with patch("extensions.adapter.now", return_value=10**11):
            a.sweep()
            with self.assertRaises(HTTPException):
                a.session("A")

    def test_loopback_secret(self):
        with (
            patch.dict(
                os.environ,
                {"ICTPAW_LOOPBACK_PORT": "12300", "ICTPAW_LINK": "test-link"},
            ),
            TestClient(app_for("events")) as client,
        ):
            self.assertEqual(client.get("/internal/v1/health").status_code, 403)
            self.assertEqual(
                client.get(
                    "/internal/v1/health", headers=base.service_headers()
                ).json()["service"],
                "events",
            )

    def test_retry_after_expiry_no_stale_settlement(self):
        pool = scheduler.Pool()
        pool.update("admin", {"enabled": True})
        with patch.object(scheduler, "now", return_value=at(2)):
            first = pool.grant("sop", "retry")
        with patch.object(scheduler, "now", return_value=at(2, 3)):
            second = pool.grant("sop", "retry")
            self.assertTrue(second["id"])
            self.assertNotEqual(first["id"], second["id"])
            self.assertFalse(
                pool.settle("sop", "retry", "done", lease_id=first["id"])["updated"]
            )
            self.assertFalse(pool.grant("knowledge", "another")["id"])
            self.assertTrue(
                pool.settle("sop", "retry", "done", lease_id=second["id"])["updated"]
            )

    def test_offline_actor_and_schedule_do_not_block_manual_work(self):
        def verify(user):
            if user == "expired":
                raise HTTPException(401)
            return True

        evaluator = Evaluator(self.root / "evaluator", verify)
        self.addCleanup(evaluator.close)
        with evaluator.db.tx() as c:

            def put(k, user):
                return queue(
                    c,
                    "optimize",
                    user,
                    user,
                    dict(name=k, title="demo", kind="prompt", budget=250),
                    {},
                    None,
                    k,
                )

            put("first", "expired")
            scheduled = put("schedule/night", "owner")
            manual = put("manual", "owner")
        with (
            patch.object(Center, "run_one", return_value=True) as run,
            patch("extensions.evolution.Lease") as lease,
        ):
            self.assertTrue(evaluator.run_one())
            run.assert_called_once_with(manual)
            lease.assert_not_called()
            with evaluator.db.tx() as c:
                c.execute("UPDATE jobs SET state='completed' WHERE id=?", (manual,))
            with patch.object(evaluator, "scheduling_enabled", return_value=False):
                self.assertFalse(evaluator.run_one())
                lease.assert_not_called()
            lease.return_value.__enter__.return_value = False
            with patch.object(evaluator, "scheduling_enabled", return_value=True):
                self.assertFalse(evaluator.run_one())
            lease.assert_called_once_with("evolution", scheduled, 250)
            self.assertEqual(evaluator.db.detail(scheduled)["state"], "queued")
            run.assert_called_once()

    def test_external_service_and_live_catalog(self):
        path = self.root / "releases.json"
        path.write_text("{}")
        with patch.dict(
            os.environ,
            {"ICTPAW_EXTERNAL_MODULES": "scheduler", "ICTPAW_RELEASES": str(path)},
        ):
            manager = Supervisor()
            self.assertTrue(manager.is_external("scheduler"))
            with self.assertRaises(Conflict):
                manager.command("a", "scheduler", "stop")
            self.assertEqual(list(manager.releases), ["bundled"])
            spec = {"root": "/opt/r2", "python": "/opt/r2/bin/python"}
            path.write_text(json.dumps({"r2": spec}))
            self.assertEqual(manager.releases["r2"], spec)
            path.write_text(json.dumps({"r2": spec | dict(root="relative")}))
            with self.assertLogs(level="WARNING"):
                self.assertEqual(manager.releases["r2"], spec)
            with self.assertRaises(Conflict):
                manager.command("a", "documents", "upgrade", "/tmp/injected")

    def test_new_documents_wait_if_scheduler_unreachable(self):
        from extensions.documents import Ports

        ports = Ports()
        lib = Library(ports, Boundary(), control=ports)
        self.addCleanup(lib.close)
        lib.live = lambda _: True
        key = lib.enqueue("admin", "default", "sample.pdf", pdf())["id"]
        with patch("extensions.documents.call", side_effect=Conflict("offline")):
            lib.tick(at(0))
            row = lib.snapshot("admin", True, 0)["items"][0]
        self.assertEqual((row["id"], row["state"]), (key, "queued"))
        self.assertFalse(list(lib.exchange.glob("*/request.json")))

    def test_stale_mineru_heartbeat_is_not_a_running_process(self):
        with patch.dict(os.environ, {"ICTPAW_MINERU_PYTHON": "/usr/bin/python3"}):
            manager = Supervisor()
            manager.exchange.mkdir(exist_ok=True)
            (manager.exchange / "heartbeat").write_bytes(b"advanced-v1")
            self.assertFalse(manager.healthy("mineru"))

    def test_split(self):
        hub = self.root / "legacy"
        center = Center(hub / "evolution", lambda _: True)
        try:
            lib = Library(center, Boundary())
            lib.live = lambda _: True
            key = lib.enqueue("admin", "default", "test.pdf", pdf())["id"]
            lib.tick(at(0))
            fixture(next(lib.exchange.glob("*/request.json")).parent)
            lib.tick(at(0, 1))
        finally:
            center.close()
        dest = self.root / "separate"
        split(hub, dest)
        with closing(sqlite3.connect(dest / "documents/documents.db")) as db:
            self.assertEqual(
                db.execute("SELECT state FROM pdf_jobs").fetchone()[0], "ready"
            )
            self.assertFalse(
                db.execute("SELECT 1 FROM sqlite_master WHERE name='jobs'").fetchone()
            )
        with closing(sqlite3.connect(dest / "knowledge/knowledge.db")) as db:
            self.assertEqual(db.execute("SELECT id FROM entries").fetchone()[0], key)
        with closing(sqlite3.connect(dest / "evolution/evolution.db")) as db:
            self.assertFalse(
                db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='pdf_jobs'"
                ).fetchone()
            )
        with closing(sqlite3.connect(dest / "scheduler/scheduler.db")) as db:
            self.assertFalse(
                json.loads(db.execute("SELECT body FROM config").fetchone()[0])[
                    "enabled"
                ]
            )
        with closing(sqlite3.connect(hub / "evolution/evolution.db")) as db:
            self.assertEqual(db.execute("SELECT id FROM pdf_jobs").fetchone()[0], key)
        with self.assertRaises(Conflict):
            split(hub, dest)
        (hub / "evolution/pdf" / key / "source.pdf").write_bytes(b"damaged")
        with self.assertRaises(Conflict):
            split(hub, self.root / "corrupt")
        self.assertFalse((self.root / "corrupt").exists())
