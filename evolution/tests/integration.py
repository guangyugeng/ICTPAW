"""Temporary QwenPaw Hub. Exercise HTTP contracts and the real workers synchronously."""

import io
import json
import os
import secrets
import tempfile
import zipfile
from pathlib import Path

from .fixture import sample


def main():
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(
            QWENPAW_TELEMETRY_DISABLED="true",
            QWENPAW_WORKING_DIR=d + "/work",
            QWENPAW_SECRET_DIR=d + "/secret",
            QWENPAW_HUB_DIR=d + "/hub",
        )
        from fastapi.testclient import TestClient

        from evolution.hub import API, create_app
        from evolution.registry import defaults

        app = create_app(root_dir=Path(d) / "hub")
        auth = app.state.auth_service
        a = auth.initialize_admin("author", secrets.token_urlsafe(20))
        b = auth.create_user(
            username="reviewer", role="admin", password=secrets.token_urlsafe(20)
        )
        member = auth.create_user(username="user", password=secrets.token_urlsafe(20))
        center = app.state.evolution
        client = TestClient(app)

        def request(path="", body=None, code=200, user=a):
            headers = (
                {"Authorization": "Bearer " + auth.create_token(user)} if user else {}
            )
            if body is None:
                r = client.get(API + path, headers=headers)
            else:
                r = client.post(API + path, headers=headers, json=body)
            assert r.status_code == code, (
                path,
                r.status_code,
                r.text[:200] if code != 200 else "unexpected response",
            )
            return (
                r.json() if "json" in r.headers.get("content-type", "") else r.content
            )

        def post(path, body, status=202):
            return request(path, dict(request_id=secrets.token_hex(12), **body), status)

        try:
            assert "/hub/evolution/entry.js" in client.get("/").text
            for path in (
                "/daily",
                "/daily/runtimes",
                "/daily/auto/unknown",
                "/daily/agents/unknown",
                "/daily/turn/unknown",
                "/me",
                "/overview",
                "/components",
                "/costs",
                "/jobs/forbidden",
                "/jobs/forbidden/export",
            ):
                request(path, user=None, code=401)
                request(path, user=member, code=403)
            for path in (
                "/daily/watch",
                "/daily/auto/unknown/cancel",
                "/daily/turn/x/auto",
                "/daily/policies",
                "/daily/policies/x/pause",
                "/daily/sync",
                "/daily/turn/x/label",
                "/daily/turn/x/suggest",
                "/daily/turn/x/evaluate",
                "/daily/revision/x",
                "/jobs",
                "/qualify",
                "/jobs/x/cancel",
                "/jobs/x/retry",
                "/jobs/x/schedule",
                "/jobs/x/review",
                "/assets/x/execute",
                "/assets/x/rollback",
            ):
                request(path, {}, 401, None)
                request(path, {}, 403, member)
            request("/unknown", code=404)
            request("/jobs/unknown", code=404)
            request("/overview?offset=-5", code=422)
            post("/jobs", {"task": {**sample(), "bad": "field"}}, 422)
            post("/jobs", {"task": {**sample(), "title": "x" * 200100}}, 413)
            post("/qualify", {"slots": {**defaults(), "paw": "../q2"}}, 422)
            post("/qualify", {"slots": {**defaults(), "sop": "q2"}}, 422)
            print(
                "PASS admin routes, both Hub entry forms, input and path limits",
                flush=True,
            )
            slots = defaults()
            if os.getenv("EVO_TEST_ALTERNATE"):
                slots.update(json.loads(os.environ["EVO_TEST_ALTERNATE"]))
            target = post("/qualify", {"slots": slots})["id"]
            uri = "/jobs/" + target
            assert center.run_one()
            report = request(uri)
            assert report["state"] == "review", report["message"]
            assert report["result"]["evidence"]["replayed"] == 2
            review = {"accept": True, "note": "verified"}
            request(uri + "/review", review, 409)
            request(uri + "/review", review, user=b)
            assert request("/components")["active"] == slots
            print(
                "PASS independent slots and ARSI qualification, active combo",
                flush=True,
            )
            body = dict(request_id=secrets.token_hex(12), task=sample("skill"))
            key = request("/jobs", body, 202)["id"]
            assert key == request("/jobs", body, 202)["id"]
            request("/jobs", {**body, "task": sample()}, 409)
            request("/assets/@components/rollback", dict(generation=1, note="previous"))
            assert request("/components")["active"] == defaults()
            uri = "/jobs/" + key
            assert request(uri)["pins"]["arsi"]["slot"] == slots["arsi"]
            request(uri + "/export", code=422)
            assert center.run_one()
            t = request(uri)
            assert t["state"] == "review", t["message"]
            assert (
                t["result"]["before"]["steps"] == 3
                and t["result"]["after"]["steps"] == 2
            )
            assert t["result"]["operations"] == 9 and t["result"]["after"]["score"] == 1
            request(uri + "/review", review, 409)
            request(uri + "/review", review, user=b)
            request(uri + "/review", review, 409, b)
            data = request(uri + "/export")
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                assert set(archive.namelist()) == {
                    "asset.json",
                    "text-format/SKILL.md",
                    "text-format/scripts/evolution.batch.json",
                    "etchplan.draft.json",
                }
                assert (
                    len(
                        json.loads(
                            archive.read("text-format/scripts/evolution.batch.json")
                        )["actions"]
                    )
                    == 2
                )
                assert all(
                    b"Charlie" not in archive.read(n) for n in archive.namelist()
                )
            print(
                "PASS pinned in-flight job, native Make Skill, approved export",
                flush=True,
            )
            live = "/assets/text-format/"
            k = post(live + "execute", {"input": "  Hi中国  "})["id"]
            assert center.run_one()
            assert request("/jobs/" + k)["result"]["output"] == "[HI中国]"
            assert request("/jobs/" + k)["result"]["etch"]["verified"]
            pending = post(live + "execute", {"input": "withdraw"})["id"]
            request(live + "rollback", dict(generation=1, note="undo"))
            request(live + "rollback", dict(generation=1, note="stale"), 409)
            assert center.run_one()
            assert request("/jobs/" + pending)["state"] == "failed"
            post(live + "execute", {"input": "withdraw"}, 409)
            request(uri + "/schedule", dict(hour=1, minute=15, enabled=True))
            schedule = request("/overview")["schedules"][0]
            center.tick(schedule["next_run"])
            center.tick(schedule["next_run"])
            assert request("/overview")["counts"]["queued"] == 1
            scheduled = request("/overview")["schedules"][0]["last_job"]
            request("/jobs/" + scheduled + "/cancel", {})
            retry = post("/jobs/" + scheduled + "/retry", {})["id"]
            request("/jobs/" + retry + "/cancel", {})
            assert len(request("/overview?state=cancelled")["jobs"]) == 2
            assert request("/costs")["assets"][0]["executions"] == 1
            print(
                "PASS rollback invalidates queued execution, scheduling, retry, cancellation",
                flush=True,
            )
        finally:
            center.close()
            client.close()


if __name__ == "__main__":
    main()
