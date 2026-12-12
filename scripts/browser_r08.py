"""Check the visible chain and exercise F2 only on an isolated export."""
import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from browser_m1 import EXPECTED, FORBIDDEN, URL, get


def run(shots, exported):
    shots.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1480, "height": 1040}, locale="zh-CN",
                                permissions=["clipboard-read", "clipboard-write"])
        page.set_default_timeout(6500)
        errors, requests = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url))
        page.goto(URL, wait_until="networkidle")
        assert not any(x in page.content() for x in FORBIDDEN)
        assert not any("visual-preview" in u or "4927158-B" in u for u in requests)
        assert page.request.get(URL+"api/cases/4927158-B/handoff").status == 404
        print("Chromium", browser.version, "A only, independent B route denied")

        def select(key):
            page.locator(f'button[data-id="{key}"]').click()
            expect(page.locator(f'article[data-note-id="{key}"]')).to_be_visible()

        def check(key, manual=False):
            res = get(f"/{key}/handoff")
            proof, h = res["proof"], res["handoff"]
            assert proof["manual"] is manual and h["state"] == EXPECTED[key]
            expect(page.locator("aside")).to_have_attribute("data-state", h["state"])
            expect(page.locator(".trace")).to_contain_text(res["draft_fingerprint"])
            if not manual:
                page.locator(".proof summary").click()
            links = page.locator(".proof a")
            expect(links).to_have_count(len(proof["links"]))
            for i, ref in enumerate(proof["links"]):
                link = links.nth(i)
                expect(link).to_have_attribute("data-obs", ref["observation_id"])
                expect(link.locator("time")).to_have_attribute("datetime", ref["visible_at_utc"])
                expect(link).to_contain_text(ref["quote"])
                link.click()
                dest = "#ref-" + ref["segment_id"]
                assert page.url.endswith(dest)
                expect(page.locator(dest)).to_contain_text(ref["quote"])
                expect(page.locator(dest+" time")).to_have_attribute("datetime", ref["visible_at_utc"])
            assert not any(x in page.content() for x in FORBIDDEN)
            assert proof["visual_support_refs"] == h["visual_evidence"]
            expect(page.locator(".visual-refs a")).to_have_count(len(h["visual_evidence"]))
            if manual:
                expect(page.locator(".t01 summary")).to_contain_text("有遮挡线索")
                assert res["extraction"]["obstruction_hint"] is True
                assert proof["attempts"] == 2 and h["evidence"] == ["n1","n2a","n2b"]
                page.locator(".copy").click()
                expect(page.locator(".copy")).to_have_text("已复制")
                copied = page.evaluate("navigator.clipboard.readText()")
                assert all(v in copied for v in h["next_actions"] + [h["target"], proof["error"]])
                assert all(r["visible_at_utc"] in copied and r["quote"] in copied for r in proof["links"])
                assert "FAULT_INJECTION" not in copied + page.content()
            page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
            print("PASS", key, h["state"], proof["support_refs"], h["evidence"], proof["distance_m"], proof["error"])
            suffix = "-manual" if manual else ""
            page.screenshot(path=shots/f"{key}{suffix}.png", full_page=True, animations="disabled")
            return res

        a = check("4927158")
        for key in ["5598799","5587611","CN-01","CN-02"]:
            select(key)
            check(key)
        if exported:
            root = exported.resolve()
            assert root.name.startswith("workbench-m1-") and not (root/".git").exists()
            path = root/"fixtures/t01/5587611.json"
            data = path.read_bytes()
            try:
                path.write_bytes(b'{"output":"FAULT_INJECTION"')
                select("5587611")
                expect(page.locator(".guard-notice")).to_contain_text("MODEL_INVALID_OUTPUT_EXHAUSTED")
                expect(page.locator(".draft")).to_have_count(0)
                page.get_by_text("查看人工核验草稿", exact=True).click()
                check("5587611", True)
            finally:
                path.write_bytes(data)
            assert get("/5587611/handoff")["proof"]["manual"] is False
            print("PASS F2 actual broken JSON, copy, original restored")
        route = "**/api/cases/4927158/handoff"
        a["proof"]["support_refs"].pop()
        page.route(route, lambda r: r.fulfill(json=a))
        page.locator('button[data-id="4927158"]').click()
        expect(page.locator("main [role=alert]")).to_contain_text("版本不一致")
        expect(page.locator("article,aside")).to_have_count(0)
        page.unroute(route)
        page.get_by_text("重新读取", exact=True).click()
        expect(page.locator(".proof")).to_be_visible()
        page.set_viewport_size({"width":390,"height":844})
        page.locator(".proof summary").click()
        expect(page.locator(".proof a")).to_have_count(2)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=shots/"mobile.png", full_page=True, animations="disabled")
        assert not errors and all(url.startswith(URL) for url in requests)
        print("PASS broken support rejected, retry, 390px, external=0 page_errors=0")
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots", type=Path, default=Path("artifacts/r08-ui"))
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    run(args.shots, args.export)
