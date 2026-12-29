"""Drive the real member chat and the two-admin release path with Chromium."""

import json
import os
import re

from playwright.sync_api import expect, sync_playwright


def exercise(cfg, out, receipts, questions, probe, mark, title):
    base = cfg["url"]
    events, errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.getenv("EVO_CHROMIUM") or None, args=["--disable-dev-shm-usage"]
        )

        def page(i, route):
            tab = browser.new_page(
                viewport={"width": 1440, "height": 958},
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                reduced_motion="reduce",
            )
            tab.set_default_timeout(25000)
            tab.on("dialog", lambda d: d.accept())
            tab.on("pageerror", lambda e: errors.append(str(e)[:120]))
            tab.route(
                "**/*",
                lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort(),
            )
            tab.add_init_script("localStorage.setItem('language','zh')")
            tab.add_init_script(
                "localStorage.setItem('qwenpaw_auth_token'," + json.dumps(cfg["tokens"][i]) + ")"
            )

            def note(r):
                if r.request.method == "POST" and (
                    "/evolution/" in r.url or "/console/chat" in r.url
                ):
                    events.append([r.url.removeprefix(base), r.status])

            tab.on("response", note)
            tab.goto(base + route)
            return tab

        def shot(t, name, selector=None, pos="center"):
            if selector:
                t.locator(selector).first.evaluate(
                    "(el,pos)=>el.scrollIntoView({block:pos,behavior:'instant'})", pos
                )
            t.wait_for_timeout(350)
            t.screenshot(path=out / (name + ".png"))
            print("Captured", name, flush=True)

        def click(t, action):
            t.locator('[data-tr="' + action + '"]').first.click()
            t.locator("body:not(.tr-wait)").wait_for(timeout=100000)

        def api(t, path):
            return t.evaluate(
                """async path => {
                const r=await fetch('/api/hub/evolution'+path,{headers:{
                    Authorization:'Bearer '+localStorage.getItem('qwenpaw_auth_token')}})
                if(!r.ok) throw Error('HTTP '+r.status)
                return r.json()
            }""",
                path,
            )

        def chat(i):
            if i:
                m.bring_to_front()
                m.get_by_text(re.compile("^(新建任务|New task)$")).first.click()
                m.wait_for_timeout(1400)
            box = m.locator("textarea[placeholder]").first
            box.fill(questions[i])
            if not i:
                shot(m, "01-question")
            count = len(receipts)
            box.press("Enter")
            for _ in range(140):
                m.wait_for_timeout(500)
                chats = [entry for entry in receipts[count:] if entry["phase"] == "member"]
                if chats:
                    break
            assert len(chats) == 1, "expected one real DeepSeek member receipt"
            receipt = chats[0]
            answer = re.sub(r"[\s*_#`]+", "", receipt["answer"])
            m.wait_for_function(
                """fragment=>document.body.innerText.replace(/[\\s*_#`]+/g, '').includes(fragment)""",
                arg=answer[:22],
                timeout=35000,
            )
            m.wait_for_timeout(2500)
            shot(m, ["02-before", "11-followup", "15-after"][i])
            assert receipt["system_rule"] == (i == 1)
            assert (mark in receipt["answer"]) == (i == 1)
            if i == 1:
                expect(m.locator("body")).to_contain_text(mark)

        try:
            m = page(2, "/chat")
            chat(0)
            a = page(0, "/hub/evolution#daily")
            expect(a.locator(".tr-onboard")).to_be_visible()
            click(a, "sources")
            a.locator("#tr-runtime").select_option(index=1)
            expect(a.locator("#tr-agent")).to_have_value("default")
            shot(a, "03-source")
            click(a, "connect")
            expect(a.locator(".tr-item")).to_have_count(1)
            click(a, "view")
            shot(a, "04-insight", ".tr-evidence")
            click(a, "close")
            click(a, "newplan")
            click(a, "preset")
            for name, val in (("title", title), ("time", "00:00"), ("probe", probe)):
                a.locator("#tr-" + name).fill(val)
            a.locator("#tr-depth").select_option("compare")
            a.locator("#tr-rounds").select_option("3")
            shot(a, "05-plan", '[data-tr="saveplan"]', "end")
            click(a, "saveplan")
            expect(a.locator("#trace-modal")).to_contain_text("已启用")
            click(a, "close")
            click(a, "sync")
            click(a, "sync")
            expect(a.locator(".tr-job")).to_have_count(1)
            a.locator('a[href="#jobs"]').first.click()
            expect(a.locator("main")).to_contain_text("轨迹技能")
            shot(a, "06-queue")
            task_id = api(a, "/overview")["jobs"][0]["id"]
            for _ in range(130):
                task = api(a, "/jobs/" + task_id)
                if task["state"] not in ("queued", "running"):
                    break
                a.wait_for_timeout(1000)
            print("Final state", task["state"], task["message"], flush=True)
            (out / "outcome.json").write_text(
                json.dumps(
                    dict(
                        state=task["state"],
                        result=task["result"],
                        tokens=task["tokens"],
                        events=events,
                    ),
                    ensure_ascii=False,
                    indent=2,
                )
            )
            assert task["state"] == "review" and task["result"]["strategy"] == "arsi"
            assert task["tokens"] == sum(
                x["tokens"] for x in receipts if x["phase"] in ("training", "holdout", "propose")
            )
            assert len(task["result"]["rounds"]) >= 2
            assert [x["phase"] for x in receipts][-2:] == ["holdout", "holdout"]
            assert sum(x["phase"] == "holdout" for x in receipts) == 2
            a.locator("#refresh").click()
            expect(a.locator("tbody")).to_contain_text("待审批")
            a.get_by_role("button", name="详情", exact=True).first.click()
            expect(a.locator(".tr-version")).to_contain_text("ARSI 多轮选优")
            expect(a.locator('[data-tr="publish"]')).to_have_count(0)
            shot(a, "07-rounds", ".tr-version .tr-tuning")
            click(a, "close")
            v = page(1, "/hub/evolution#review")
            expect(v.locator("main")).to_contain_text("轨迹技能")
            shot(v, "08-review")
            v.get_by_role("button", name="复核", exact=True).click()
            v.locator('[id^="tr-note-"]').first.fill(
                "已核对原题、独立新题和目标工作区，限本次测试。"
            )
            shot(v, "09-approve", '[data-tr="publish"]', "end")
            click(v, "publish")
            expect(v.locator(".tr-version")).to_contain_text("已发布")
            assert api(v, "/jobs/" + task_id)["state"] == "live"
            shot(v, "10-live", '[data-tr="rollback"]', "end")
            v.wait_for_timeout(3000)
            chat(1)
            v.bring_to_front()
            click(v, "syncrow")
            v.locator("#tr-followup").select_option(index=1)
            expect(v.locator("#tr-proof")).to_contain_text(mark)
            v.locator('[id^="tr-note-"]').first.fill("新会话已核对状态词，办理状态符合。")
            shot(v, "12-proof", '[data-tr="pass"]', "end")
            click(v, "pass")
            expect(v.locator(".tr-version")).to_contain_text("上次复验通过")
            v.locator('[id^="tr-note-"]').first.fill("演练结束，撤回本次临时技能。")
            shot(v, "13-withdraw", '[data-tr="rollback"]', "end")
            click(v, "rollback")
            expect(v.locator(".tr-version")).to_contain_text("已撤回")
            assert api(v, "/jobs/" + task_id)["state"] == "withdrawn"
            shot(v, "14-withdrawn", ".tr-version", "start")
            click(v, "close")
            v.wait_for_timeout(3000)
            chat(2)
            v.bring_to_front()
            v.locator('a[href="#daily"]').first.click()
            click(v, "plans")
            click(v, "pauseplan")
            expect(v.locator("#trace-modal")).to_contain_text("已停用")
            click(v, "close")
            click(v, "sync")
            v.locator('a[href="#costs"]').first.click()
            expect(v.locator("main")).to_contain_text("Token")
            shot(v, "16-cost")
            v.set_viewport_size({"width": 390, "height": 844})
            v.locator('a[href="#jobs"]').first.click()
            expect(v.locator("main")).to_contain_text("已撤回")
            assert v.evaluate("document.documentElement.scrollWidth") <= 390
            shot(v, "17-mobile")
            v.get_by_role("button", name="详情", exact=True).first.click()
            expect(v.locator(".tr-version")).to_be_visible()
            assert v.locator("#trace-modal").evaluate("el=>el.scrollWidth<=el.clientWidth")
            shot(v, "18-mobile-detail", ".tr-version .tr-tuning")
            assert not errors, errors
            (out / "journey.json").write_text(
                json.dumps(
                    dict(
                        events=events,
                        errors=errors,
                        final_state="withdrawn",
                        control=[r["system_rule"] for r in receipts if r["phase"] == "member"],
                    ),
                    ensure_ascii=False,
                    indent=2,
                )
            )
            print("PASS scheduled Hub chat, ARSI, review, new chat, rollback, mobile", flush=True)
        except BaseException:
            for i, context in enumerate(browser.contexts):
                if context.pages:
                    tab = context.pages[0]
                    shot(tab, "failure-" + str(i))
                    print(tab.locator("body").inner_text()[-320:], flush=True)
            raise
        finally:
            browser.close()
