"""No external packages or services. Verify transaction boundaries, races and accounting."""

import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from evolution.engine import Experiment, diagnosis, edits
from evolution.model import Model, target
from evolution.service import ZONE, Center, next_run
from evolution.spec import validate
from evolution.store import Conflict, Store, head, queue
from evolution.tests.fixture import prompt, sample


class Data(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.center = Center(d.name, lambda user: user != "revoked")
        self.addCleanup(self.center.close)
        self.s = self.center.db

    def submit(self, key="first", task=None):
        with self.s.tx() as c:
            return queue(
                c, "optimize", "a", "admin", validate(task or sample()), {}, None, key
            )

    def test_racing_idempotency(self):
        with ThreadPoolExecutor(max_workers=10) as p:
            keys = list(p.map(lambda _: self.submit(), range(40)))
        self.assertEqual(len(set(keys)), 1)
        self.assertEqual(self.s.overview()["counts"], {"queued": 1})
        task = sample()
        task["budget"] = 10
        with self.assertRaises(Conflict):
            self.submit(task=task)
        with ThreadPoolExecutor(max_workers=6) as p:
            items = list(p.map(lambda _: self.s.claim(), range(20)))
        self.assertEqual(sum(bool(i) for i in items), 1)

    def test_cancellation_wins_over_late_result(self):
        k = self.submit()
        self.s.claim()
        self.s.cancel(k, "a")
        self.s.finish(k, "review", dict(eligible=True))
        self.assertEqual(self.s.detail(k)["state"], "cancelled")
        self.assertIsNone(self.s.detail(k)["result"])
        with self.assertRaises(Conflict):
            self.s.review(k, "b", True, "late")
        retry = self.center.retry("a", "admin", "again", k)
        self.s.cancel(retry, "a")
        self.assertIsNone(self.s.claim())

    def test_crash_policy(self):
        key = self.submit()
        self.s.claim()
        queued = self.submit("next")
        fresh = Store(self.s.path.parent)
        fresh.recover()
        self.assertEqual(fresh.detail(key)["state"], "interrupted")
        self.assertEqual(fresh.claim()["id"], queued)

    def test_stale_review_and_rollback(self):
        x = self.submit("x")
        y = self.submit("y")
        for key in (x, y):
            self.s.claim()
            self.s.finish(key, "review", dict(eligible=True, asset=sample()["base"]))
        with self.assertRaises(Conflict):
            self.s.review(x, "a", True, "self")
        self.s.review(x, "b", True, "ok")
        with self.assertRaises(Conflict):
            self.s.review(y, "b", True, "stale")
        self.s.review(y, "b", False, "superseded")
        self.s.rollback("b", "text-format", 1, "undo")
        with self.assertRaises(Conflict):
            self.s.rollback("b", "text-format", 1, "race")
        with self.s.tx(False) as conn:
            self.assertIsNone(head(conn, "text-format")["job"])
        self.s.rollback("b", "text-format", 2, "redo")
        self.assertEqual(self.s.overview()["releases"][0]["job"], x)

    def test_concurrent_reviews(self):
        key = self.submit()
        self.s.claim()
        self.s.finish(key, "review", dict(eligible=True))

        def review(name):
            try:
                self.s.review(key, name, True, "ok")
            except Conflict:
                return 0
            return 1

        with ThreadPoolExecutor(max_workers=4) as p:
            self.assertEqual(sum(p.map(review, ["b", "c", "d", "e"])), 1)
        self.assertEqual(len(self.s.overview()["history"]), 1)

    def test_due_and_skip(self):
        k = self.submit()
        self.s.cancel(k, "a")
        self.center.schedule("a", "admin", k, 2, 0, True)
        due = self.s.overview()["schedules"][0]["next_run"]
        with ThreadPoolExecutor(max_workers=4) as p:
            list(p.map(self.center.tick, [due] * 6))
        self.assertEqual(self.s.overview()["counts"]["queued"], 1)
        self.center.tick(due + 86400)
        self.assertEqual(self.s.overview()["audit"][0]["action"], "schedule.skip")
        self.center.tick(due + 2 * 86400 + 3600)
        self.assertIn("错过", self.s.overview()["audit"][0]["note"])
        self.center.schedule("revoked", "former", k, 1, 10, True)
        self.center.tick(self.s.overview()["schedules"][0]["next_run"])
        self.assertIn("权限", self.s.overview()["audit"][0]["note"])
        self.center.schedule("a", "admin", k, 4, 1, False)
        self.assertFalse(self.s.overview()["schedules"][0]["enabled"])

    def test_zone(self):
        local = datetime(2026, 12, 31, 23, 55, tzinfo=ZONE)
        self.assertEqual(
            datetime.fromtimestamp(next_run(local.timestamp(), 1, 12), ZONE),
            datetime(2027, 1, 1, 1, 12, tzinfo=ZONE),
        )

    def test_spec(self):
        wrong = [
            {"name": "../bad"},
            {"min_score": float("nan")},
            {"rounds": True},
            {"budget": 0},
            {"base": {"steps": ["shell"], "prompt": ""}},
            {"kind": "prompt"},
            {"training": sample()["holdout"]},
            {"holdout": [dict(input=" Alpha ", expected="oops")]},
            {"url": "https://example.invalid"},
            {"training": [{"input": "${steps.1}", "expected": "ok"}]},
        ]
        for update in wrong:
            with self.subTest(update=update), self.assertRaises(ValueError):
                validate({**sample(), **update})
        spec = validate(prompt())
        self.assertIn("model", spec["base"]["steps"])
        self.assertLess(
            len(next(edits(spec["base"], "prompt"))["prompt"]),
            len(spec["base"]["prompt"]),
        )
        self.assertEqual(diagnosis("Ab", "ab"), "大小写")

    def test_training_only(self):
        task = validate({**prompt(), "proposal": "model"})
        exp = Experiment(None, {}, task, lambda *args: None, lambda: None)
        exp.training[0] = {
            "rows": [dict(input="a", expected="b", actual="c", passed=False)]
        }
        seen = []

        def generate(system, body, phase):
            seen.append(json.loads(body))
            return "new", 1

        exp.model = generate
        exp.propose(0)
        self.assertEqual(
            seen[0]["examples"], [dict(input="a", expected="b", actual="c")]
        )
        self.assertNotIn("Orange", json.dumps(seen))

    def test_worker_lock(self):
        self.center.start()
        other = Center(self.s.path.parent, lambda _: True)
        try:
            with self.assertRaises(RuntimeError):
                other.start()
        finally:
            other.close()

    def test_endpoint_control(self):
        for url in [
            "https://example.org",
            "https://8.8.8.8",
            "http://169.254.169.254",
            "http://10.0.0.3",
            "http://x:abc@127.0.0.1",
            "file:///tmp/test",
            "http://[::ffff:8.8.8.8]",
        ]:
            with patch.dict(
                os.environ,
                {"EVO_MODEL_BASE": url, "EVO_MODEL": "test", "EVO_ALLOW_LAN_HTTP": "0"},
            ):
                with self.assertRaises(ValueError):
                    target()

    def test_usage_and_redirect(self):
        calls = []

        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append(body["max_tokens"])
                if len(calls) == 2:
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:1/redir")
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                usage = dict(total_tokens=25, prompt_tokens=20, completion_tokens=5)
                self.wfile.write(
                    json.dumps(
                        dict(
                            usage=usage if len(calls) == 1 else {},
                            choices=[
                                dict(finish_reason="stop", message=dict(content="ok"))
                            ],
                        )
                    ).encode()
                )

        http = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            with patch.dict(
                os.environ,
                dict(
                    EVO_MODEL_BASE=f"http://127.0.0.1:{http.server_port}/v1",
                    EVO_MODEL="local",
                    HTTP_PROXY="http://127.0.0.1:1",
                ),
                clear=True,
            ):
                meter = Model(1000)
                self.assertEqual(meter("x", "y"), ("ok", 25))
                with self.assertRaisesRegex(ValueError, "302"):
                    meter("x", "y")
                with self.assertRaisesRegex(ValueError, "计量"):
                    meter("x", "y")
                with self.assertRaisesRegex(ValueError, "预算"):
                    Model(1)("x", "y")
                self.assertEqual(len(calls), 3)
                self.assertEqual(meter.total, 25)
        finally:
            http.shutdown()
            http.server_close()


if __name__ == "__main__":
    unittest.main()
