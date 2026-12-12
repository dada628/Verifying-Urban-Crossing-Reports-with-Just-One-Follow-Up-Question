"""Chromium T03 sandbox, with actual HTTP requests and deliberately altered response copies."""
from argparse import ArgumentParser
from pathlib import Path
import json
from playwright.sync_api import sync_playwright, expect
from browser_m1 import URL

samples=json.loads((Path(__file__).resolve().parents[1]/"fixtures/t03/samples.json").read_bytes())
kinds=["LOCATED","BOUNDED_NEGATIVE","PARTIAL","WEAK_NEGATIVE","WRONG_OBJECT","DATE_ONLY","NO_REPLY"]


def run(shots):
    shots.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        print("Chromium",browser.version)
        for width in (1480,390):
            page=browser.new_page(viewport={"width":width,"height":950},locale="zh-CN")
            page.set_default_timeout(7500)
            errors=[]
            urls=[]
            page.on("request",lambda req:urls.append(req.url))
            page.on("pageerror",lambda exc:errors.append(str(exc)))
            page.goto(URL,wait_until="networkidle")
            assert not any("reply" in u or "drill" in u for u in urls)

            def choose(case):
                if width==390:
                    page.get_by_label("切换案例").select_option(case)
                else:
                    page.locator('button[data-id="'+case+'"]').click()

            choose("5598799")
            page.get_by_text("查看合格观察者演练",exact=True).click()
            q=page.locator(".question")
            lab=q.locator(".reply-lab")
            result=lab.locator(".reply-result")
            box=lab.locator("textarea")
            submit=lab.get_by_text("解析演练答复",exact=True)
            lab.get_by_text("锁定问句并演练回复",exact=True).click()
            expect(box).to_be_visible()
            lock=lab.locator("[data-lock]").get_attribute("data-lock")
            expect(q.locator(".hint:visible")).to_have_count(2)
            q.locator("summary").click()
            expect(q.locator(".hint:visible")).to_have_count(2)
            expect(q.locator("p[lang=en]:visible")).to_have_count(3)
            expect(q.locator(".hint:not([lang]):visible")).to_have_count(0)
            expect(lab.locator("[data-lock]")).to_have_attribute("data-lock",lock)
            for i,(text,kind) in enumerate(zip(samples,kinds,strict=True)):
                if i==1:
                    q.locator("summary").click()
                    expect(q.locator(".hint:not([lang]):visible")).to_have_count(2)
                if text:
                    box.fill(text)
                    expect(result).to_have_count(0)
                    submit.click()
                else:
                    lab.get_by_text("模拟超时未回",exact=True).click()
                expect(result).to_have_attribute("data-kind",kind)
                expect(result).to_contain_text("正式实答排除")
                expect(result).to_contain_text("当前仍待核 4 项")
                expect(page.locator("aside")).to_have_attribute("data-state","ASK")
                expect(lab.locator("[data-lock]")).to_have_attribute("data-lock",lock)
                if text:
                    expect(result.locator("blockquote")).to_have_text(text)
                    result.locator(".reply-spans a").first.click()
                    expect(result.locator("mark")).to_be_visible()
                if kind=="PARTIAL":
                    result.locator(".reply-spans a").filter(has_text="盲区描述").click()
                    expect(result.locator("mark")).to_contain_text("北侧")
                    page.screenshot(path=shots/f"workbench-{width}.png",full_page=True,animations="disabled")
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                q.screenshot(path=shots/f"H{i+1}-{width}.png",animations="disabled")
                print("PASS",width,kind,"same lock, excluded")
            for field in ("quote","scope","kind","denominator","source"):
                def forge(route):
                    actual=route.fetch().json()
                    r=actual["result"]
                    if field=="quote":
                        r["spans"][0]["quote"]="伪造引文"
                    elif field=="scope":
                        actual["envelope"]["note_id"]="CN-01"
                    elif field=="kind":
                        r["kind"]="LOCATED"
                    elif field=="denominator":
                        r["in_denominator"]=True
                    else:
                        actual["envelope"]["source"]="REAL_THREAD_REPLY"
                    route.fulfill(json=actual)
                url="**/api/cases/*/reply"
                page.route(url,forge)
                box.fill(samples[2])
                submit.click()
                expect(lab.get_by_role("alert")).to_contain_text("无法核实")
                expect(result).to_have_count(0)
                expect(q).to_contain_text("未发送")
                page.unroute(url)
                lab.get_by_text("重新锁定演练问句",exact=True).click()
                expect(box).to_be_visible()
                submit.click()
                expect(result).to_have_attribute("data-kind","PARTIAL")
                print("PASS",width,field,"rejected and recovered")
            choose("5598799")
            expect(q).to_have_count(0)
            expect(page.locator("aside")).to_have_attribute("data-state","WAIT")
            choose("CN-01")
            expect(q).to_contain_text("以东 30 米")
            expect(result).to_have_count(0)
            lab.get_by_text("锁定问句并演练回复",exact=True).click()
            expect(box).to_have_value("")
            box.fill("2026年12月10日，同一路口标注点以东30米内各侧人行道均已检查，无遮挡，没有找到同一处过街点。")
            submit.click()
            expect(result).to_have_attribute("data-kind","BOUNDED_NEGATIVE")
            q.screenshot(path=shots/f"east-{width}.png",animations="disabled")
            assert not errors and all(u.startswith(URL) for u in urls),errors
            print("PASS",width,"switch and CN east, no external requests or JS errors")
            page.close()
        browser.close()


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--shots",type=Path,default=Path("artifacts/r13-browser"))
    run(parser.parse_args().shots)
