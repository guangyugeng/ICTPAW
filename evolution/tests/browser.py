"""Exercise a temporary real Hub in Chromium. No connections outside the test origin."""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def run(ctx):
    url = ctx["url"]
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True, executable_path=os.getenv("EVO_CHROMIUM") or None
        )
        errors = []

        def page_for(role, width=1360):
            page = browser.new_page(
                viewport=dict(width=width, height=880), locale="zh-CN"
            )
            page.set_default_timeout(16000)
            page.route(
                "**/*",
                lambda r: (
                    r.continue_() if r.request.url.startswith(url + "/") else r.abort()
                ),
            )
            page.on("pageerror", lambda e: errors.append(str(e)))
            if role:
                page.add_init_script(
                    "localStorage.setItem('qwenpaw_auth_token',"
                    + json.dumps(ctx["tokens"][role])
                    + ")"
                )
            page.goto(url + "/hub/evolution")
            return page

        def snap(page, name):
            if os.environ.get("EVO_SCREENSHOTS"):
                path = Path(os.environ["EVO_SCREENSHOTS"])
                path.mkdir(exist_ok=True, parents=True)
                page.screenshot(path=str(path / (name + ".png")))

        def click(page, text):
            page.get_by_role("button", name=text, exact=True).last.click()

        def tab(page, text):
            page.locator("nav a").filter(has_text=text).click()

        def submit(page):
            page.locator('#modal button[type="submit"]').click()
            expect(page.locator("#modal")).not_to_be_visible()

        try:
            anon = page_for(None)
            expect(anon.locator("#access")).to_contain_text("登录")
            member = page_for("member")
            expect(member.locator("#access")).to_contain_text("仅 Hub 管理员")
            author = page_for("author")
            author.goto(url + "/")
            author.locator("#hub-evolution-link").click()
            expect(author.locator("#account")).to_have_text("author")
            expect(author.locator("#content")).to_contain_text("当前没有任务")
            snap(author, "empty")
            click(author, "＋ 新建优化")
            snap(author, "editor")
            author.locator("#kind").select_option("skill")
            author.locator("#title").fill("文本格式规范化")
            submit(author)
            expect(author.locator("#details")).to_be_visible()
            print("admin routing, role checks, submission PASS", flush=True)
            expect(author.locator("#details")).to_contain_text(
                "任务已提交复核", timeout=320000
            )
            expect(author.locator('[data-do="approve"]')).to_have_count(0)
            expect(author.locator("#details")).to_contain_text("已回放 2 条")
            snap(author, "review")
            click(author, "夜间计划")
            author.locator("#clock").fill("02:45")
            submit(author)
            click(author, "关闭")
            tab(author, "夜间计划")
            expect(author.locator("main")).to_contain_text("02:45")
            click(author, "编辑")
            author.locator("#enabled").uncheck()
            submit(author)
            expect(author.locator("main")).to_contain_text("已停用")
            reviewer = page_for("reviewer")
            tab(reviewer, "审批队列")
            click(reviewer, "复核")
            click(reviewer, "批准生效")
            reviewer.locator("#note").fill("核对留出集、版本和工具序列")
            submit(reviewer)
            expect(reviewer.locator("#details")).to_contain_text("已批准")
            click(reviewer, "关闭")
            tab(reviewer, "生效版本")
            with reviewer.expect_download() as info:
                click(reviewer, "导出")
            assert info.value.suggested_filename.endswith(".zip")
            click(reviewer, "试运行")
            reviewer.locator("#input").fill("  hello world  ")
            submit(reviewer)
            expect(reviewer.locator("#details")).to_contain_text(
                "[HELLO WORLD]", timeout=45000
            )
            click(reviewer, "关闭")
            click(reviewer, "回滚")
            reviewer.locator("#note").fill("验证撤回")
            submit(reviewer)
            expect(reviewer.locator("main")).to_contain_text("已撤回")
            print(
                "schedule, independent review, export, execution, rollback PASS",
                flush=True,
            )
            tab(author, "优化任务")
            expect(author.locator("main")).to_contain_text("已批准")
            snap(author, "jobs")
            tab(author, "Token 分析")
            expect(author.locator("main")).to_contain_text("text-format")
            snap(author, "costs")
            tab(author, "组件管理")
            expect(author.locator("#slot-arsi")).to_have_value("a1")
            snap(author, "components")
            tab(author, "操作记录")
            expect(author.locator("main")).to_contain_text("rollback")
            mobile = page_for("reviewer", 390)
            expect(mobile.locator("#content")).to_contain_text("文本格式规范化")
            assert mobile.evaluate("document.documentElement.scrollWidth<=innerWidth")
            snap(mobile, "mobile")
            click(mobile, "＋ 新建优化")
            assert mobile.locator("#modal").evaluate(
                "el=>el.scrollWidth<=el.clientWidth"
            )
            snap(mobile, "mobile-editor")
            assert not errors, errors
            print("mobile, audit, components PASS", flush=True)
        except BaseException:
            for index, page in enumerate(browser.contexts):
                if page.pages:
                    snap(page.pages[0], "failure" + str(index))
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    command = shlex.split(os.getenv("EVO_TEST_LAUNCH", "")) or [sys.executable]
    with subprocess.Popen(
        [*command, "-m", "evolution.tests.server"],
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as proc:
        try:
            for line in proc.stdout:
                if line.startswith("TEST_PIPE "):
                    run(json.loads(line[10:]))
                    break
            else:
                raise RuntimeError("Server not ready")
        finally:
            proc.stdin.close()
            assert proc.wait(timeout=45) == 0
