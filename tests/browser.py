"""Optional Chromium regression against a temporary real Hub, no remote site."""

import os
import secrets
import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def test_browser():
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(
            QWENPAW_WORKING_DIR=d + "/work", QWENPAW_TELEMETRY_DISABLED="true"
        )
        from qwenpaw.hub.control_app import create_hub_app

        app = create_hub_app(root_dir=Path(d) / "hub")
        a = app.state.auth_service
        admin = a.initialize_admin("reviewer", secrets.token_urlsafe(20))
        user = a.create_user(username="maker", password=secrets.token_urlsafe(20))
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        url = "http://127.0.0.1:" + str(sock.getsockname()[1])
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        t.start()
        try:
            for _ in range(150):
                if server.started:
                    break
                time.sleep(0.05)
            with sync_playwright() as p:
                opts = {"headless": True}
                if os.getenv("SOP_CHROMIUM"):
                    opts["executable_path"] = os.environ["SOP_CHROMIUM"]
                browser = p.chromium.launch(**opts)
                errors = []

                def session(account):
                    page = browser.new_page(viewport={"width": 1330, "height": 840})
                    page.set_default_timeout(6000)
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.route(
                        "**/*",
                        lambda r: (
                            r.continue_()
                            if r.request.url.startswith(url + "/")
                            else r.abort()
                        ),
                    )
                    page.add_init_script(
                        "localStorage.setItem('qwenpaw_auth_token','"
                        + a.create_token(account)
                        + "')"
                    )
                    page.goto(url + "/hub/sop")
                    expect(page.locator("#account")).to_contain_text(account.username)
                    return page

                maker = session(user)

                def click(page, name):
                    page.locator('[data-do="' + name + '"]').click()

                def submit(page):
                    page.locator("#submit").click()
                    expect(page.locator("#modal")).not_to_be_visible()

                click(maker, "import")
                maker.locator("#batch").set_input_files(
                    str(ROOT / "examples/release-check/scripts/release.batch.json")
                )
                submit(maker)
                click(maker, "submit")
                maker.locator("input[name=gate]").first.check()
                submit(maker)
                reviewer = session(admin)
                reviewer.locator('[data-tab="queue"]').click()
                click(reviewer, "approve")
                submit(reviewer)
                maker.reload()
                click(maker, "start")
                maker.fill(
                    "#args",
                    '{"released":["P-001","P-002","P-003"],"scheduled":["P-001"]}',
                )
                submit(maker)
                expect(maker.locator("#detail")).to_contain_text("待验收")
                reviewer.reload()
                reviewer.locator('[data-tab="queue"]').click()
                expect(reviewer.locator("#detail")).to_contain_text("P-003")
                click(reviewer, "pass")
                submit(reviewer)
                maker.reload()
                maker.locator('[data-tab="runs"]').click()
                click(maker, "continue")
                expect(maker.locator("#detail")).to_contain_text("已完成")
                with maker.expect_download() as info:
                    click(maker, "save2")
                assert (
                    info.value.path().read_text() == "未排产零件共 2 件\nP-002\nP-003"
                )
                if os.getenv("SOP_SCREEN"):
                    maker.screenshot(path=os.environ["SOP_SCREEN"], full_page=False)
                maker.set_viewport_size({"width": 390, "height": 850})
                assert maker.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth"
                )
                maker.locator('[data-tab="events"]').click()
                expect(maker.locator("#detail")).to_contain_text("验收通过")
                assert not errors, errors
                browser.close()
                print("Browser PASS")
        finally:
            server.should_exit = True
            t.join(5)
            sock.close()


if __name__ == "__main__":
    test_browser()
