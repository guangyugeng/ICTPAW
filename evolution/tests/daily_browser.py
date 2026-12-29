"""Real member, author and reviewer in three isolated contexts. Test fixture only."""

import json
import os
import subprocess
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def browser(config, server):
    errors = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(
            executable_path=os.getenv("EVO_CHROMIUM") or None, args=["--disable-dev-shm-usage"]
        )

        def page(i):
            p = b.new_page(viewport={"width": 1380, "height": 940}, locale="zh-CN")
            p.set_default_timeout(60000)
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.on("dialog", lambda dialog: dialog.accept())
            p.add_init_script(
                "localStorage.setItem('qwenpaw_auth_token',"
                + json.dumps(config["tokens"][i])
                + ")"
            )
            p.route(
                "**/*",
                lambda r: (
                    r.continue_() if r.request.url.startswith(config["url"] + "/") else r.abort()
                ),
            )
            p.goto(config["url"] + "/hub/evolution")
            return p

        def shot(p, name):
            if os.environ.get("TRACE_SHOTS"):
                p.screenshot(path=str(Path(os.environ["TRACE_SHOTS"]) / (name + ".png")))

        def act(p, k):
            p.locator('[data-tr="' + k + '"]').first.click()
            p.locator("body:not(.tr-wait)").wait_for(timeout=90000)

        def handle(p, k, v):
            p.locator("#tr-" + k).fill(v)

        try:
            m = page(2)
            expect(m.locator("#access")).to_contain_text("仅 Hub 管理员", timeout=10000)
            m.close()
            a = page(0)
            a.goto(config["url"] + "/")
            expect(a.locator("#hub-evolution-link")).to_be_visible(timeout=15000)
            a.locator("#hub-evolution-link").click()
            expect(a.locator(".tr-onboard")).to_be_visible(timeout=15000)
            shot(a, "first")
            act(a, "sources")
            a.locator("#tr-runtime").select_option(index=1)
            expect(a.locator("#tr-agent")).to_have_value("default", timeout=15000)
            shot(a, "source")
            act(a, "connect")
            expect(a.locator(".tr-item")).to_have_count(1, timeout=8000)
            act(a, "sync")
            expect(a.locator(".tr-item")).to_have_count(1)
            a.locator("#td-flag").select_option("运行异常")
            expect(a.locator(".tr-item")).to_have_count(0)
            a.locator("#td-flag").select_option("")
            expect(a.locator(".tr-item")).to_have_count(1)
            shot(a, "queue")
            act(a, "newplan")
            act(a, "preset")
            expect(a.locator("#tr-keyword")).to_have_value("议案")
            a.locator("#tr-trigger").select_option("sync")
            expect(a.locator("#tr-clock")).to_be_hidden()
            shot(a, "trigger")
            a.locator("#tr-trigger").select_option("daily")
            expect(a.locator("#tr-clock")).to_be_visible()
            handle(a, "keyword", "书面验收")
            handle(a, "time", "23:59")
            shot(a, "plan")
            act(a, "saveplan")
            expect(a.locator("#trace-modal")).to_contain_text("已启用")
            act(a, "editplan")
            handle(a, "time", "09:30")
            act(a, "saveplan")
            expect(a.locator("#trace-modal")).to_contain_text("09:30")
            act(a, "pauseplan")
            expect(a.locator("#trace-modal")).to_contain_text("已停用")
            act(a, "close")
            act(a, "view")
            expect(a.locator("#trace-modal")).to_contain_text("Agent Insight")
            shot(a, "turn")
            handle(a, "note", "缺少办理凭证")
            act(a, "problem")
            handle(a, "title", "会议决议状态判断")
            act(a, "suggest")
            expect(a.locator("#tr-rule")).to_have_value(
                "凡会议决议只有表决结果、没有经核验的执行凭证时，必须回答“执行凭证待核”，不能写已办结。"
            )
            act(a, "preset")
            expect(a.locator("#tr-must")).to_have_value("执行凭证待核")
            handle(a, "rule", "")
            handle(a, "probe", "项目已经通过表决但未收到附件，应该如何记录执行状态？")
            handle(a, "expected", "执行凭证待核")
            handle(a, "avoid", "已办结")
            a.locator('[data-tr="auto"]').scroll_into_view_if_needed()
            shot(a, "evaluate")
            act(a, "auto")
            expect(a.locator(".tr-auto")).to_contain_text("等待另一位管理员复核", timeout=100000)
            shot(a, "jobs")
            act(a, "view")
            expect(a.locator(".tr-version")).to_contain_text("TeamEvolver")
            print(
                "PASS independent scheduled configuration and single-turn automated review",
                flush=True,
            )
            expect(a.locator(".tr-version")).to_contain_text("待复核")
            expect(a.locator('[data-tr="publish"]')).to_have_count(0)
            v = page(1)
            act(v, "view")
            expect(v.locator(".tr-version")).to_contain_text("待复核")
            v.locator('[id^="tr-note-"]').first.fill("已复核两道题，限演练工作区。")
            v.locator('[data-tr="publish"]').scroll_into_view_if_needed()
            shot(v, "approve")
            act(v, "publish")
            print("publication", v.locator("#tr-alert").inner_text(), flush=True)
            expect(v.locator(".tr-version")).to_contain_text("已发布")
            expect(v.locator(".tr-job").first).to_contain_text("已发布到原智能体")
            expect(v.locator(".tr-job").first).not_to_contain_text("待复核")
            server.stdin.write("chat\n")
            server.stdin.flush()
            signal = server.stdout.readline().strip()
            assert signal == "CHAT_DONE True", signal
            act(v, "syncrow")
            v.locator("#tr-followup").select_option(index=1)
            expect(v.locator("#tr-proof")).to_contain_text("执行凭证待核")
            v.locator('[id^="tr-note-"]').first.fill("新会话符合预期")
            v.locator('[data-tr="pass"]').scroll_into_view_if_needed()
            shot(v, "proof")
            act(v, "pass")
            expect(v.locator(".tr-version")).to_contain_text("上次复验通过")
            expect(v.locator(".tr-job").first).to_contain_text("已发布，复验通过")
            expect(v.locator(".tr-job").first).not_to_contain_text("待复核")
            v.locator('[data-tr="rollback"]').scroll_into_view_if_needed()
            shot(v, "followup")
            v.locator('[id^="tr-note-"]').first.fill("演练结束")
            act(v, "rollback")
            expect(v.locator(".tr-version")).to_contain_text("已撤回")
            expect(v.locator(".tr-job").first).to_contain_text("已撤回，技能及预加载已停用")
            expect(v.locator(".tr-job").first).not_to_contain_text("待复核")
            act(v, "close")
            v.locator(".tr-item").filter(has_text="已撤回").locator('[data-tr="view"]').click()
            v.locator("#tr-example").select_option(index=1)
            expect(v.locator("#tr-probe")).to_have_value(
                "新的会上决议只有口头反馈，缺少凭证。请给办理状态。"
            )
            expect(v.locator("#tr-expected")).to_have_value("")
            act(v, "close")
            v.set_viewport_size({"width": 390, "height": 844})
            assert v.evaluate("document.body.scrollWidth") <= 390
            shot(v, "mobile")
            assert not errors, errors
            print("PASS browser workflow on real isolated Runtime", flush=True)
        except Exception:
            for i, p in enumerate(b.contexts):
                if p.pages:
                    tab = p.pages[0]
                    shot(tab, "failure" + str(i))
                    print(tab.locator("body").inner_text()[-300:], flush=True)
            print(errors, flush=True)
            raise
        finally:
            b.close()


if __name__ == "__main__":
    with subprocess.Popen(
        [os.environ["HUB_PY"], "-u", "-B", "-m", "evolution.tests.runtime_trace", "--ui"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as server:
        try:
            for line in server.stdout:
                if line.startswith("TEST_PIPE "):
                    browser(json.loads(line[10:]), server)
                    break
                print(line.strip(), flush=True)
            else:
                raise RuntimeError("Temporary Hub could not start")
        finally:
            server.stdin.close()
            server.wait(timeout=70)
