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
            expect(author.locator("#content")).to_contain_text("从一条真实的 Hub 会话开始")
            tab(author, "优化任务")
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
            if os.environ.get("EVO_TEST_UPGRADE_UI") == "1":
                # Only the judge changes. No extra installations from this test.
                expect(author.locator("#slot-judge")).to_have_value("j2")
                author.locator("#slot-judge").select_option("j1")
                click(author, "验证所选组合")
                submit(author)
                expect(author.locator("#details")).to_contain_text(
                    "任务已提交复核", timeout=320000
                )
                expect(author.locator("#details")).to_contain_text("0.2.4")
                expect(author.locator("#details")).to_contain_text("replayed")
                expect(author.locator('[data-do="approve"]')).to_have_count(0)
                click(author, "关闭")
                expect(author.locator("#slot-judge")).to_have_value("j2")
                tab(reviewer, "审批队列")
                click(reviewer, "复核")
                click(reviewer, "批准生效")
                reviewer.locator("#note").fill("仅切换评分组件")
                submit(reviewer)
                expect(reviewer.locator("#details")).to_contain_text("已批准")
                click(reviewer, "关闭")
                tab(reviewer, "组件管理")
                expect(reviewer.locator("#slot-judge")).to_have_value("j1")
                expect(reviewer.locator("#slot-arsi")).to_have_value("a1")
                snap(reviewer, "switched")
                tab(reviewer, "生效版本")
                row = reviewer.locator("article").filter(has_text="默认组件组合")
                row.get_by_role("button", name="回滚", exact=True).click()
                reviewer.locator("#note").fill("恢复初始组合")
                submit(reviewer)
                tab(reviewer, "组件管理")
                expect(reviewer.locator("#slot-judge")).to_have_value("j2")
                print("single-component switch, approval and rollback PASS", flush=True)
            tab(author, "操作记录")
            expect(author.locator("main")).to_contain_text("rollback")
            if os.environ.get("EVO_TEST_MODEL_UI") == "1":
                tab(author, "优化任务")
                click(author, "＋ 新建优化")
                author.locator("#import").set_input_files(
                    str(Path(__file__).parents[1] / "examples/prompt.json")
                )
                expect(author.locator("#kind")).to_have_value("prompt")
                author.locator("#proposal").select_option("model")
                submit(author)
                expect(author.locator("#details")).to_contain_text(
                    "任务已提交复核", timeout=300000
                )
                expect(author.locator("#details")).to_contain_text("模型改写")
                expect(author.locator("#details")).to_contain_text("提案占")
                snap(author, "model-review")
                click(author, "关闭")
                tab(reviewer, "审批队列")
                click(reviewer, "复核")
                click(reviewer, "批准生效")
                reviewer.locator("#note").fill("复核模型改写和留出集")
                submit(reviewer)
                expect(reviewer.locator("#details")).to_contain_text("已批准")
                click(reviewer, "关闭")
                tab(reviewer, "Token 分析")
                expect(reviewer.locator("main")).to_contain_text("copy-test")
                expect(reviewer.locator("main")).not_to_contain_text("暂无模型计量")
                snap(reviewer, "model-costs")
                print("real-model UI, template import, token costs PASS", flush=True)
            mobile = page_for("reviewer", 390)
            tab(mobile, "优化任务")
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
