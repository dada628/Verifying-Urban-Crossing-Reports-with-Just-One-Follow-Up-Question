"""Repeat the full R11 interaction suite, then check condition expansion and rejected packets."""
from argparse import ArgumentParser
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
from browser_m1 import URL, get
from browser_r11 import run as regress


def run(shots):
    regress(shots)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width":1440,"height":1024}, locale="zh-CN")
        page.set_default_timeout(6500)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: errors.append(req.url) if not req.url.startswith(URL) else None)
        page.goto(URL, wait_until="networkidle")
        cn = page.locator('button[data-id="CN-01"]')
        switch = page.get_by_label("切换案例")
        cn.click()
        rank = page.locator(".ranking")
        rank.locator("summary").click()
        rank.locator(".conditions").click()
        good = get("/CN-01/handoff")
        for row in good["plan"]["ranking"]["scores"][0]["branch_matrix"]:
            item = rank.locator('tr[title="'+row["branch_id"]+'"]')
            for k in ("name","condition","strategy"):
                expect(item).to_contain_text(row[k])
            expect(item).to_contain_text(f'{row["total_cost"]} − {row["remaining_cost"]} = {row["gain"]}')
        for w in (1440,390):
            page.set_viewport_size({"width":w,"height":950})
            assert rank.evaluate("el=>el.scrollWidth<=el.clientWidth && document.documentElement.scrollWidth<=innerWidth")
            rank.screenshot(path=shots/f"conditions-{w}.png",animations="disabled")
        rank.locator("a").first.click()
        expect(page.locator(":target")).to_be_visible()
        print("PASS 7 branch conditions, formulas, evidence target, desktop and mobile")
        url = "**/api/cases/CN-01/handoff"
        for field,value in dict(name="改写",condition="无须观察",strategy="撤销全部",handler="project",
                                question_id="q_date",catalog_id="cat_works_location_1.0",evidence_refs=["o1"],
                                full_actions=["T"],total_cost=0,matrix_version="stale",remaining_cost=2).items():
            switch.select_option("5598799")
            expect(rank).to_have_attribute("data-result","RESPONDER_CAPABILITY_UNKNOWN")
            expect(page.locator(".question, .rank-matrix, .assumption")).to_have_count(0)
            changed = get("/CN-01/handoff")
            changed["plan"]["ranking"]["scores"][0]["branch_matrix"][2][field] = value
            page.route(url, lambda route: route.fulfill(json=changed))
            switch.select_option("CN-01")
            expect(page.locator("main [role=alert]")).to_contain_text("版本不一致")
            expect(page.locator("aside, article, .copy")).to_have_count(0)
            page.unroute(url)
            page.get_by_text("重新读取",exact=True).click()
            expect(page.locator(".question")).to_be_visible()
            expect(rank.locator(".conditions")).to_have_attribute("aria-expanded","false")
            print("PASS rejected",field,"cleared and recovered")
        assert not errors, errors
        browser.close()


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--shots",type=Path,default=Path("artifacts/r12-ui"))
    run(parser.parse_args().shots)
