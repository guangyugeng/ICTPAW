"""Walk all three native approvals in a disposable loopback Hub. No model requests."""

import csv
import json
import os
import subprocess
import zipfile
from pathlib import Path

from fixtures import HOME, WEB
from playwright.sync_api import expect, sync_playwright


def test(ctx):
    source = json.loads((WEB / "office-data.js").read_text().split("=", 1)[1].strip()[:-1])
    with sync_playwright() as p:
        b = p.chromium.launch(
            executable_path=os.getenv("EVO_CHROMIUM") or None, args=["--disable-dev-shm-usage"]
        )
        errors = []

        def open_page(role):
            page = b.new_page(viewport={"width": 1380, "height": 920}, locale="zh-CN")
            page.set_default_timeout(18000)
            page.route(
                "**/*",
                lambda r: r.continue_() if r.request.url.startswith(ctx["url"] + "/") else r.abort(),
            )
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script(
                "localStorage.setItem('qwenpaw_auth_token'," + json.dumps(ctx["tokens"][role]) + ")"
            )
            page.goto(ctx["url"] + "/hub/evolution")
            return page

        def op(pg, act):
            pg.locator(f'#office [data-op="{act}"]').first.click()

        def click(pg, label):
            pg.get_by_role("button", name=label, exact=True).last.click()

        def submit(pg):
            pg.locator('#modal button[type="submit"]').click()
            expect(pg.locator("#modal")).not_to_be_visible()

        def tab(pg, label):
            pg.locator("#tabs a").filter(has_text=label).click()

        def screen(pg, name):
            if os.getenv("WORKSHOP_QA"):
                pg.screenshot(path=str(Path(os.environ["WORKSHOP_QA"]) / (name + ".png")))

        try:
            member = open_page("member")
            expect(member.locator("#access")).to_contain_text("仅 Hub 管理员")
            expect(member.locator("#office-open")).not_to_be_visible()
            member.close()
            author = open_page("author")
            reviewer = open_page("reviewer")
            expect(author.locator("#status")).to_contain_text("后台已连接")
            expect(reviewer.locator("#account")).to_have_text("reviewer")
            print("PASS access", flush=True)
            for group in ("req", "policy", "vote"):
                info = source["lessons"][group]
                click(author, "办公实训")
                op(author, "case-" + group)
                op(author, "go-1")
                op(author, "chip-0")
                with author.expect_download() as ledger:
                    op(author, "csv")
                with ledger.value.path().open(encoding="utf-8-sig", newline="") as stream:
                    rows = list(csv.reader(stream))
                source_rows = source["ledgers"][group]
                assert len(rows) == len(source_rows)
                assert (
                    rows[0][-9]
                    == {"req": "正文差异", "policy": "受影响的表单或链接", "vote": "办理进展"}[group]
                )
                assert rows[0][-1] == "复核状态"
                for i, row in enumerate(rows):
                    assert row[:-9] == [str(v) for v in source_rows[i]]
                    if i:
                        assert row[-9:] == [""] * 9
                screen(author, "source-" + group)
                if group == "req":
                    author.locator("#okey").select_option("SWE-150")
                    expect(author.locator("#oadvice")).to_contain_text("第 2 章")
                if group == "policy":
                    op(author, "later")
                    expect(author.locator("#oadvice")).to_contain_text("已有 23 项")
                    op(author, "earlier")
                    expect(author.locator("#oadvice")).to_contain_text("已有 17 项")
                if group == "vote":
                    expect(author.locator("#oadvice")).to_contain_text("3 个自然日")
                    author.locator("#odue").fill("")
                    expect(author.locator("#oadvice")).to_contain_text("暂不判定逾期")
                    op(author, "alter")
                    expect(author.locator("#oresult")).to_contain_text("暂停入账")
                    op(author, "resetcount")
                    expect(author.locator("#oresult")).to_contain_text("80.4342%")
                for kind, n in [("skill", 5), ("prompt", 4), ("repair", 4), ("stop", 3), ("sop", 2)]:
                    op(author, "go-" + str(n))
                    if kind == "repair":
                        op(author, "phase-repair")
                    with author.expect_download() as file:
                        op(author, "task")
                    assert json.loads(file.value.path().read_text()) == info[kind]["task"]
                screen(author, "task-" + group)
                op(author, "fill")
                expect(author.locator("#name")).to_have_value(info["sop"]["task"]["name"])
                assert (
                    json.loads(author.locator("#holdout").input_value()) == info["sop"]["task"]["holdout"]
                )
                if group == "policy":
                    click(author, "取消")
                    click(author, "＋ 新建优化")
                    author.locator("#import").set_input_files(
                        str(HOME / "templates" / group / "sop.json")
                    )
                    expect(author.locator("#name")).to_have_value("lab-policy-sop")
                screen(author, "editor-" + group)
                submit(author)
                print("Submitted", group, flush=True)
                expect(author.locator("#details")).to_contain_text("任务已提交复核", timeout=390000)
                expect(author.locator("#details")).to_contain_text("已回放 4 条")
                expect(author.locator('[data-do="approve"]')).to_have_count(0)
                screen(author, "result-" + group)
                click(author, "关闭")
                tab(reviewer, "审批队列")
                click(reviewer, "刷新")
                expect(reviewer.locator("#content")).to_contain_text("lab-" + group + "-sop")
                click(reviewer, "复核")
                click(reviewer, "批准生效")
                reviewer.locator("#note").fill("仅临时试用，核对四条留出与轨迹")
                submit(reviewer)
                expect(reviewer.locator("#details")).to_contain_text("已批准")
                click(reviewer, "关闭")
                tab(reviewer, "生效版本")
                target = reviewer.locator("article").filter(has_text="lab-" + group + "-sop")
                with reviewer.expect_download() as file:
                    target.get_by_role("button", name="导出").click()
                with zipfile.ZipFile(file.value.path()) as z:
                    assert "asset.json" in z.namelist() and "etchplan.draft.json" in z.namelist()
                click(author, "办公实训")
                op(author, "go-6")
                op(author, "run")
                expect(author.locator("#input")).to_have_value(info["sop"]["trial"]["input"])
                submit(author)
                detail = author.locator("#details")
                expect(detail).to_contain_text("已完成", timeout=90000)
                actual = detail.locator("pre").first.text_content()
                assert actual == info["sop"]["trial"]["expected"]
                screen(author, "live-" + group)
                click(author, "关闭")
                click(author, "办公实训")
                author.locator("#ocheck").fill(actual)
                op(author, "compare")
                expect(author.locator("#odiff")).to_contain_text("逐字匹配")
                op(author, "exit")
                target.get_by_role("button", name="回滚").click()
                reviewer.locator("#note").fill("撤回测试版本")
                submit(reviewer)
                expect(target).to_contain_text("已撤回")
                print(
                    "PASS",
                    group,
                    "download, prefill, submit, review, export, trial, output, rollback",
                    flush=True,
                )
            tab(reviewer, "操作记录")
            expect(reviewer.locator("main")).to_contain_text("rollback")
            assert not errors, errors
            print("PASS all", flush=True)
        finally:
            if errors:
                print(errors[:3])
            b.close()


if __name__ == "__main__":
    with subprocess.Popen(
        [os.environ["HUB_PY"], "-B", "-m", "evolution.tests.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as server:
        try:
            for line in server.stdout:
                if line.startswith("TEST_PIPE "):
                    test(json.loads(line[10:]))
                    break
            else:
                raise RuntimeError("Hub not ready")
        finally:
            server.stdin.close()
            server.wait(timeout=55)
