"""No model, production data, runtime or network needed for these regression tests."""

import io
import json
import tempfile
import unittest
import zipfile
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from evolution.documents.api import ROOT, install
from evolution.documents.library import LOCAL
from evolution.documents.quality import Grid
from evolution.documents.worker import PROFILE, VERSION
from evolution.hub import AdminRoute
from evolution.native import uid
from evolution.service import Center
from evolution.store import Conflict


def pdf():
    out = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=400)
    writer.write(out)
    return out.getvalue()


def at(h, m=0):
    return int(datetime(2026, 12, 28, h, m, tzinfo=LOCAL).timestamp())


def fixture(folder, *, tier="advanced", coverage=1, broken=False):
    request = json.loads((folder / "request.json").read_bytes())
    image = "images/page_0_table_1.webp"
    html = "<table><tr><th>设备</th><th>温度</th></tr><tr><td>A1</td><td>85</td></tr></table>"
    page = {
        "page_idx": 0,
        "blocks": [
            {
                "type": "table",
                "index": 1,
                "content": [
                    dict(
                        type="table_body",
                        image_path=image,
                        content=html,
                        bbox=[0, 0, 1, 1],
                    )
                ],
            }
        ],
    }
    info = dict(
        schema="docvortex.middle",
        schema_version="2.1",
        pages=[page],
        metadata=dict(file_suffix="pdf", producer=dict(name="mineru", version=VERSION)),
        extensions={"mineru": {"tier": tier}},
        is_full_document=True,
    )
    with zipfile.ZipFile(folder / "result.zip", "w") as z:
        for name, body in [
            (
                "receipt",
                dict(
                    request,
                    version=VERSION,
                    backend="test",
                    layout=coverage,
                    recognition=0,
                    seconds=3,
                ),
            ),
            ("middle_json", info),
            ("structured_content", {"pages": [page]}),
            ("pages", [html]),
        ]:
            z.writestr(name + ".json", json.dumps(body))
        z.writestr("markdown.md", html)
        if not broken:
            z.writestr(image, b"fixture")


class Boundary:
    def __init__(self):
        self.auth = NS(verify_token=self.user, get_user=self.user)
        self.gateway = NS(limiter=NS(active={}))
        self.service = NS(list=lambda owner: [self.record(owner)], get=self.record)
        self.generation = "first"
        self.notes = {}
        self.down = False

    @staticmethod
    def user(token):
        if token in ("user", "admin", "other"):
            return NS(
                user_id=token, is_admin=token == "admin", disabled=False, username=token
            )

    def record(self, rid):
        return NS(
            owner_user_id=rid,
            runtime_type="qwenpaw",
            metadata={},
            runtime_id=rid,
            tenant_id="tenant",
            created_at=self.generation,
        )

    def agents(self, rid):
        return [{"id": "default"}, {"id": "other"}]

    def context(self, rid, agent):
        return dict(
            id=uid(rid, "tenant", rid, self.generation, agent),
            owner=rid,
            tenant="tenant",
            agent=agent,
            runtime=rid,
        )

    def call(self, scope, method, path, body=None, **kwargs):
        if self.down:
            raise Conflict("stopped")
        if path == "workspace/running-config":
            return dict(
                memory_manager_backend="remelight",
                reme_light_memory_config=dict(
                    memory_search_enabled=True, digest_dir="digest"
                ),
            )
        if path == "workspace/file-upload":
            name, data, _ = kwargs["files"]["files"]
            return dict(files=[dict(status="uploaded", size=len(data), path=name)])
        if path == "memory/graph":
            return dict(
                nodes=[
                    dict(
                        path="digest/" + k.split("workspace/memory/")[-1],
                        indexed=True,
                        virtual=False,
                    )
                    for k in self.notes
                ]
            )
        assert kwargs["params"] == {"section": "digest"}
        if method == "PUT":
            self.notes[path] = body
            return {"written": True}
        return self.notes.get(path)


class Pipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.center = Center(tmp.name, lambda u: u == "admin")
        self.addCleanup(self.center.close)
        app = FastAPI()
        self.runtime = Boundary()
        app.state.daily = NS(native=self.runtime)
        app.state.auth_service = self.runtime.auth
        app.state.hub_config = NS(
            control_plane=NS(proxy=NS(max_request_size_bytes=72 * 1024**2))
        )
        from fastapi import APIRouter

        api = APIRouter(prefix="/api/hub/evolution", route_class=AdminRoute)

        def admin():
            return self.runtime.user("admin")

        with patch.dict("os.environ", {"ICTPAW_MINERU_EXCHANGE": tmp.name + "/queue"}):
            app.include_router(install(app, api, admin, self.center))
        app.include_router(api)

        @app.post("/api/{path:path}")
        async def proxy(request: Request):
            async with request.form() as form:
                return [
                    [x.filename, (await x.read()).decode("latin1")]
                    for _, x in form.multi_items()
                ]

        self.client = TestClient(
            app, headers={"Authorization": "Bearer admin", "X-Agent-Id": "default"}
        )
        self.lib = app.state.documents
        self.raw = pdf()
        self.signal = self.lib.exchange / "heartbeat"
        self.signal.write_text(PROFILE)
        self.lib.live = lambda ts: self.signal.exists()

    def enqueue(self):
        r = self.client.post(
            ROOT + "/upload?name=test.pdf&agent=default",
            content=self.raw,
            headers={"Content-Type": "application/pdf"},
        )
        self.assertEqual(r.status_code, 202, r.text)
        return r.json()["id"]

    def row(self):
        return self.client.get(ROOT).json()["items"][0]

    def request(self):
        return next(self.lib.exchange.glob("*/request.json")).parent

    def test_gate_and_private_cache(self):
        for path, field in [
            ("console/upload", "file"),
            ("agents/default/workspace/file-upload", "files"),
        ]:
            r = self.client.post(
                "/api/" + path,
                files={field: ("a.dat", self.raw, "application/octet-stream")},
            )
            self.assertEqual(r.status_code, 200, r.text)
            name, content = r.json()[0]
            self.assertTrue(name.endswith(".md"))
            self.assertNotIn("%PDF-", content)
        key = self.enqueue()
        self.assertEqual(self.row()["hits"], 2)
        self.assertEqual(
            self.client.post(
                "/api/console/upload", files={"file": ("a.md", b"ok")}
            ).json(),
            [["a.md", "ok"]],
        )
        self.assertEqual(
            self.client.get(ROOT, headers={"Authorization": ""}).status_code, 401
        )
        self.client.headers["Authorization"] = "Bearer user"
        self.assertEqual(self.client.get(ROOT + "/" + key + "/source").status_code, 404)
        self.assertEqual(
            self.client.post(ROOT + "/" + key + "/cancel").status_code, 404
        )
        self.assertNotEqual(key, self.enqueue())
        self.assertNotEqual(
            key, self.lib.enqueue("admin", "other", "a", self.raw)["id"]
        )
        self.assertEqual(
            self.client.post(
                "/api/console/upload", files={"file": ("test.pdf", b"fake")}
            ).status_code,
            422,
        )

    def test_window_busy_limit_and_cancellation(self):
        key = self.enqueue()
        self.lib.settings("admin", dict(enabled=True, start=1320, end=360, max_docs=1))
        self.lib.tick(at(6))
        self.lib.tick(at(21, 59))
        self.runtime.gateway.limiter.active["live"] = 1
        self.lib.tick(at(22))
        self.assertEqual(self.row()["state"], "queued")
        self.runtime.gateway.limiter.active.clear()
        self.lib.tick(at(22, 1))
        run = self.request()
        self.lib.action("admin", key, "cancel")
        self.assertFalse(run.exists())
        self.lib.action("admin", key, "retry")
        self.lib.tick(at(23))
        self.assertEqual(self.row()["state"], "queued")
        with self.assertRaises(ValueError):
            self.lib.settings("admin", dict(start=1, end=1, enabled=True, max_docs=2))

    def test_invalid_proof_and_no_fallback(self):
        self.enqueue()
        self.lib.tick(at(0))
        fixture(self.request(), tier="basic")
        self.lib.tick(at(0, 1))
        self.assertEqual(
            json.loads((self.request() / "request.json").read_bytes())["mode"], "ocr"
        )
        fixture(self.request(), coverage=0)
        self.lib.tick(at(0, 2))
        self.assertEqual(self.row()["state"], "review")
        self.assertFalse(self.runtime.notes)

    def test_missing_asset(self):
        self.enqueue()
        self.lib.tick(at(0))
        fixture(self.request(), broken=True)
        self.lib.tick(at(0, 1))
        self.assertFalse(self.runtime.notes)
        self.assertEqual(self.row()["attempt"], 2)

    def test_reme_resume_and_evolution(self):
        key = self.enqueue()
        self.lib.tick(at(0))
        fixture(self.request())
        self.runtime.down = True
        self.lib.tick(at(0, 1))
        self.assertEqual(self.row()["state"], "waiting")
        self.runtime.down = False
        self.lib.tick(at(0, 7))
        self.assertEqual(self.row()["state"], "ready")
        self.assertEqual(self.row()["report"]["cells"], 4)
        self.assertEqual(len(self.runtime.notes), 1)
        self.assertIn("原件第 1 页", next(iter(self.runtime.notes.values()))["content"])
        self.assertIn("块 1 · 原表", next(iter(self.runtime.notes.values()))["content"])
        self.assertTrue(self.client.get(ROOT + "/" + key + "/index").json()["indexed"])
        self.assertEqual(self.client.get(ROOT + "/" + key + "/page").status_code, 200)
        self.assertEqual(self.client.get(ROOT + "/" + key + "/bundle").status_code, 200)
        url = "/api/hub/evolution/documents/" + key + "/optimize"
        task = dict(
            request_id="abcdefghijkl",
            confirmed=True,
            training=dict(page=1, excerpt="A1", question="编号", expected="A1"),
            holdout=dict(page=1, excerpt="85", question="温度", expected="85"),
        )
        with (
            patch("evolution.service.resolve", return_value={}),
            patch("evolution.service.identity", return_value={"name": "local"}),
        ):
            reply = self.client.post(url, json=task)
            self.assertEqual(reply.status_code, 202, reply.text)
            job = self.center.db.detail(reply.json()["id"])
            self.assertEqual(job["state"], "queued")
            self.assertEqual(job["spec"]["holdout"][0]["expected"], "85")
            self.assertEqual(reply.json()["id"], self.row()["optimization"])
            task["training"]["excerpt"] = "unverified"
            self.assertEqual(self.client.post(url, json=task).status_code, 422)

    def test_runtime_change(self):
        self.enqueue()
        self.runtime.generation = "replacement"
        self.lib.tick(at(3))
        self.assertEqual(self.row()["state"], "failed")

    def test_mixed_large_upload(self):
        path = "/api/agents/default/workspace/file-upload"
        raw = b"a" * (1024**2 + 7)
        parts = [("files", ("notes.txt", raw)), ("files", ("report.PDF", self.raw))]
        result = self.client.post(path, files=parts)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()[0][1], raw.decode())
        self.assertTrue(result.json()[1][0].endswith(".md"))
        self.assertEqual(
            self.client.post(path, files=parts[:1]).json()[0][1], raw.decode()
        )
        self.client.app.state.hub_config.control_plane.proxy.max_request_size_bytes = (
            512
        )
        self.assertEqual(self.client.post(path, files=parts[:1]).status_code, 413)

    def test_restore_from_cache_and_protect_edits(self):
        key = self.enqueue()
        self.lib.tick(at(0))
        fixture(self.request())
        self.lib.tick(at(0, 1))
        self.runtime.notes.clear()
        self.lib.action("admin", key, "sync")
        self.lib.tick(at(13))
        self.assertEqual(self.row()["state"], "ready")
        self.assertEqual(self.row()["attempt"], 1)
        name = next(iter(self.runtime.notes))
        self.runtime.notes[name] = {"content": "人工修订"}
        self.lib.action("admin", key, "sync")
        self.lib.tick(at(14))
        self.assertEqual(self.row()["state"], "waiting")
        self.assertEqual(self.runtime.notes[name]["content"], "人工修订")

    def test_cell_association(self):
        grid = Grid()
        html = "<table><tr><td>Unit</td><td>Max</td></tr><tr><td>A</td><td>85</td></tr><tr><td>B</td><td>105</td></tr></table>"
        grid.validate(html)
        grid.check_render(
            html, "| Unit | Max |\n| --- | --- |\n| A | 85 |\n| B | 105 |"
        )
        with self.assertRaises(ValueError):
            grid.check_render(
                html, "| Unit | Max |\n| --- | --- |\n| A | 105 |\n| B | 85 |"
            )

    def test_worker_absence_and_recovery(self):
        self.enqueue()
        self.signal.unlink()
        self.lib.tick(at(1))
        self.assertEqual(self.row()["state"], "queued")
        self.signal.write_text(PROFILE)
        self.lib.tick(at(1))
        self.assertEqual(self.row()["state"], "parsing")
        self.lib.tick(at(7))
        self.assertEqual(self.row()["state"], "queued")
        self.assertFalse(list(self.lib.exchange.glob("*/request.json")))

    def test_grid(self):
        self.assertEqual(
            Grid().validate(
                '<tr><td rowspan="2">A</td><td>B</td></tr><tr><td>C</td></tr>'
            ),
            3,
        )
        with self.assertRaises(ValueError):
            Grid().validate("<tr><td>A</td><td>B</td></tr><tr><td>C</td></tr>")
