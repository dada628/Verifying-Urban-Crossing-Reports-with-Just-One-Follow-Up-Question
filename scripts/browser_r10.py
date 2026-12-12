"""Real Chromium. Exercise toggle, replay audit, paired hints and tampered HTTP responses."""
from argparse import ArgumentParser
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from browser_m1 import URL, FORBIDDEN, get


def run(shots):
    shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width":1480, "height":1050}, locale="zh-CN",
                                permissions=["clipboard-read","clipboard-write"])
        page.set_default_timeout(6500)
        errors, requests = [], []
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda r: requests.append(r.url))
        page.goto(URL,wait_until="networkidle")
        print("Chromium",browser.version)
        assert not any("drill" in url or "-B/" in url for url in requests)
        for key in ("4927158","5598799","5598799-drill","5598799","CN-01","5587611","5522687","5625401","CN-02"):
            if key.endswith("-drill"):
                page.get_by_text("查看合格观察者演练",exact=True).click()
            elif key=="5598799" and page.locator(".case-meta").inner_text().endswith("SYNTHETIC_DRILL"):
                page.get_by_text("返回公开原案",exact=True).click()
            elif key!="4927158":
                page.locator(f'button[data-id="{key}"]').click()
            view=get("/"+key+"/handoff")
            r=view["t02"]
            eligible=key in ("5598799-drill","CN-01")
            expect(page.locator(".case-meta")).to_contain_text(view["source_tag"])
            gate=page.locator(".qualification")
            expect(gate).to_have_attribute("data-reason",r["gate"]["reason"])
            expect(gate).to_contain_text("已发问 0 / 1")
            expect(gate).to_contain_text(f"离线生成 {int(eligible)} 次")
            expect(page.locator("aside")).to_have_attribute("data-state",view["handoff"]["state"])
            expect(page.locator(".question")).to_have_count(int(eligible))
            assert not any(value in page.content() for value in FORBIDDEN)
            if eligible:
                q,=r["candidates"]
                expect(gate.locator("a")).to_have_text(q["evidence_refs"])
                for link in gate.locator("a").all():
                    link.click()
                    assert page.url.endswith(link.get_attribute("href"))
                page.locator(".question summary").click()
                page.locator(".copy").click()
                expect(page.locator(".copy")).to_have_text("已复制")
                text=page.evaluate("navigator.clipboard.readText()")
                for line in ("未发送",q["zh"],q["en"],*q["input_hints_zh"],*q["input_hints_en"]):
                    expect(page.locator(".question")).to_contain_text(line)
                    assert text.count(line)==1
                assert view["plan"]["total_cost"]==4
            page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
            page.screenshot(path=shots/(key+".png"),full_page=True,animations="disabled")
            if key=="CN-01":
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                page.screenshot(path=shots/"mobile.png",full_page=True,animations="disabled")
                page.set_viewport_size({"width":1480,"height":1050})
            print("PASS", key,r["gate"]["reason"],"fixture",r["fixture_calls"],"sent",r["sent"])
        for field in ("gate","hints","budget","refs","branch"):
            route="**/api/cases/CN-01/handoff"
            changed=get("/CN-01/handoff")
            r=changed["t02"]
            q=r["candidates"][0]
            if field=="gate":
                r["gate"]["input_fingerprint"]=get("/5598799/handoff")["input_fingerprint"]
            elif field=="hints":
                q["input_hints_en"][0]="Also send a photo."
                changed["handoff"]["question"]["input_hints_en"][0]=q["input_hints_en"][0]
            elif field=="budget":
                r["gate"]["asked_count"]=1
            elif field=="refs":
                q["evidence_refs"]=["o1"]
            else:
                q["fallback_branches"].remove("PARTIAL")
            page.route(route,lambda route:route.fulfill(json=changed))
            page.locator('button[data-id="CN-01"]').click()
            expect(page.locator("main [role=alert]")).to_contain_text("版本不一致")
            expect(page.locator("aside,article")).to_have_count(0)
            page.unroute(route)
            page.get_by_text("重新读取",exact=True).click()
            expect(page.locator(".question")).to_be_visible()
            print("PASS rejected",field,"and recovered")
        assert not errors and all(url.startswith(URL) for url in requests)
        print("PASS mobile, zero page errors, zero external requests")
        browser.close()


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--shots",type=Path,default=Path("artifacts/r10-ui"))
    run(parser.parse_args().shots)
