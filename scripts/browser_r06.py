"""Round 06 checks on a running production workbench. Never requests the locked archive."""
import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

from browser_m1 import URL, EXPECTED, FORBIDDEN, get


def run(shots):
    shots.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        print("Chromium", browser.version)
        page = browser.new_page(viewport={"width": 1480, "height": 1060}, locale="zh-CN")
        errors, requests = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url))
        page.goto(URL, wait_until="networkidle")
        for key in EXPECTED:
            if key != "4927158":
                page.locator(f'button[data-id="{key}"]').click()
            article = page.locator(f'article[data-note-id="{key}"]')
            expect(article).to_be_visible()
            expect(page.locator("aside")).to_have_attribute("data-state", EXPECTED[key])
            payload = get(f"/{key}/handoff")
            text = payload["extraction"]
            assert payload["mode"] == "offline_replay"
            assert str(text["note_id"]) == key and text["cutoff_utc"] == payload["handoff"]["cutoff_utc"]
            panel = article.locator(".t01")
            panel.locator("summary").click()
            expect(panel.locator("p")).to_be_visible()
            assert not any(marker in page.content() for marker in FORBIDDEN)
            expect(panel.locator("[data-kind]")).to_have_count(len(text["observations"]))
            assert text["obstruction_hint"] == (key == "5587611")
            if key in ("4927158", "CN-01", "5587611", "5598799"):
                page.screenshot(path=shots / f"{key}.png", full_page=True)
            for index, obs in enumerate(text["observations"]):
                row = panel.locator("[data-kind]").nth(index)
                expect(row).to_have_attribute("data-kind", obs["kind"])
                if obs["kind"] == "NOTE_STATUS_EVENT":
                    expect(row).to_contain_text("仅供回放")
                for i, ref in enumerate(obs["refs"]):
                    link = row.locator("a").nth(i)
                    target = "#ref-" + ref["segment_id"]
                    expect(link).to_have_attribute("href", target)
                    expect(link.locator("q")).to_have_text(ref["quote"])
                    source = article.locator(target)
                    assert ref["quote"] in source.locator("blockquote").text_content()
                    assert link.locator("time").get_attribute("datetime") == source.locator("time").get_attribute("datetime")
                    link.click()
                    assert page.url.endswith(target)
            print("PASS", key, len(text["observations"]), "observations, exact links and UTC", EXPECTED[key])
        bad = get("/4927158/handoff")
        bad["extraction"]["observations"][0]["refs"][0]["quote"] = "island definitely removed forever"
        route = "**/api/cases/4927158/handoff"
        page.route(route, lambda r: r.fulfill(json=bad))
        page.locator('button[data-id="4927158"]').click()
        expect(page.locator("main [role=alert]")).to_contain_text("版本不一致")
        expect(page.locator("article,aside")).to_have_count(0)
        page.unroute(route)
        page.get_by_text("重新读取", exact=True).click()
        expect(page.locator('article[data-note-id="4927158"]')).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator(".t01 summary").click()
        expect(page.locator(".t01 p")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=shots / "mobile.png", full_page=True)
        assert not errors and all(url.startswith(URL) for url in requests)
        print("PASS same-key forged quote rejected, stale draft removed, retry restored A, mobile, external=0 page_errors=0")
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots", type=Path, default=Path("artifacts/r06"))
    run(parser.parse_args().shots)
