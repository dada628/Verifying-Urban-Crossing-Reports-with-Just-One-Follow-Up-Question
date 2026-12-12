"""Round 09 real UI ledger, clipboard, source anchors and corrupted response checks."""
from argparse import ArgumentParser
from copy import deepcopy
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from browser_m1 import URL, FORBIDDEN, get

CASES = {
    "4927158": ("CONTINUE", "WAIT", None, False),
    "5522687": ("DIRECT", "DIRECT", "LN", False),
    "5625401": ("DIRECT", "DIRECT", "L0", False),
    "5598799": ("CONTINUE", "WAIT", None, False),
    "CN-01": ("CONTINUE", "ASK", None, False),
    "CN-02": ("DIRECT", "DIRECT", "L0", False),
    "5587611": ("OBSTRUCTION", "WAIT", None, True),
    "5587611-drill": ("OBSTRUCTION", "WAIT", None, True),
}


def run(shots):
    shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width":1480, "height":1040}, locale="zh-CN",
                                permissions=["clipboard-read","clipboard-write"])
        page.set_default_timeout(6500)
        errors, requests = [], []
        page.on("pageerror",lambda e: errors.append(str(e)))
        page.on("request",lambda r: requests.append(r.url))
        page.goto(URL,wait_until="networkidle")
        print("Chromium",browser.version)
        assert not any("4927158-B" in url for url in requests)
        for key, (gate,state,direct,high) in CASES.items():
            if key.endswith("-drill"):
                page.get_by_text("查看独立遮挡演练",exact=True).click()
                expect(page.locator(".case-meta")).to_contain_text("SYNTHETIC_DRILL")
            elif key!="4927158":
                page.locator(f'button[data-id="{key}"]').click()
                expect(page.locator(f'article[data-note-id="{key}"]')).to_be_visible()
            view = get("/"+key+"/handoff")
            plan = view["plan"]
            assert not any(x in page.content() for x in FORBIDDEN)
            assert plan["state"]==state and plan["high_obstruction_risk"] is high
            assert plan["input_fingerprint"] == view["input_fingerprint"]
            ledger = page.locator(".ledger")
            expect(ledger).to_have_attribute("data-gate",gate)
            expect(page.locator("aside")).to_have_attribute("data-state",state)
            expect(page.locator(".question")).to_have_count(int(state=="ASK"))
            ids = [direct] if direct else ["L0","LN","T","R"]
            assert [l["action"] for l in plan["lines"]]==ids
            expect(ledger.locator(".unit code")).to_have_text(ids)
            expect(ledger.locator(".unit strong")).to_have_text(["× 1"]*len(ids))
            expect(ledger.locator("h2 b")).to_have_text(str(len(ids)))
            expect(ledger.locator(".risk-links a")).to_have_count(len(plan["risks"]))
            for link in ledger.locator("a").all():
                target = link.get_attribute("href")
                link.click()
                assert page.url.endswith(target)
                expect(page.locator(target)).to_be_visible()
            ledger.locator("summary").click()
            expect(ledger.locator("details")).to_contain_text(plan["config_sha256"])
            expect(ledger.locator("details")).to_contain_text(plan["reason"])
            page.locator(".copy").click()
            expect(page.locator(".copy")).to_have_text("已复制")
            copied = page.evaluate("navigator.clipboard.readText()")
            assert all(x in copied for x in [plan["rule_version"],plan["reason"],f"待核工作量 {len(ids)} 单元"])
            assert copied.count("× 1")==len(ids)
            if key not in ("5522687","5587611"):
                ledger.locator("summary").click()
            page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
            page.screenshot(path=shots/(key+".png"),full_page=True,animations="disabled")
            print("PASS",key,gate,state,ids,len(ids),"risk",high,"links, rules and copy")
        page.set_viewport_size({"width":390,"height":844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=shots/"mobile.png",full_page=True,animations="disabled")
        assert page.request.get(URL+"api/cases/4927158-B/handoff").status == 404
        for mutation, key in [("cost","4927158"),("missing","5587611"),("version","4927158"),
                              ("risk","5587611"),("swap","5522687")]:
            route = f"**/api/cases/{key}/handoff"
            changed = deepcopy(get(f"/{key}/handoff"))
            plan = changed["plan"]
            if mutation=="cost":
                plan["total_cost"] += 1
                plan["lines"][0]["cost"] += 1
            elif mutation=="missing":
                plan["lines"].pop()
                plan["total_cost"] -= 1
            elif mutation=="version":
                plan["rule_version"] = "stale"
            elif mutation=="risk":
                plan["risks"][0]["segment_id"] = "b2"
            else:
                plan["lines"][0]["action"] = "L0"
            page.route(route,lambda r:r.fulfill(json=changed))
            page.get_by_label("切换案例").select_option(key)
            expect(page.locator("main [role=alert]")).to_contain_text("版本不一致")
            expect(page.locator("article,aside")).to_have_count(0)
            page.unroute(route)
            page.get_by_text("重新读取", exact=True).click()
            expect(page.locator(".ledger")).to_be_visible()
            print("PASS",mutation,"rejected and recovered")
        assert not errors and all(url.startswith(URL) for url in requests)
        print("PASS mobile 390px, B denied, external=0 page_errors=0")
        browser.close()


if __name__=="__main__":
    parser = ArgumentParser()
    parser.add_argument("--shots",type=Path,default=Path("artifacts/r09-ui"))
    run(parser.parse_args().shots)
