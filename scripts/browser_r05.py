"""Check the production site over same-origin HTTP using an isolated browser context."""
import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from browser_m1 import EXPECTED, FORBIDDEN, URL


def run(shots):
    shots.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1480, "height": 1040}, locale="zh-CN")
        print("Chromium", browser.version)
        page = ctx.new_page()
        errors, requests, responses = [], [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url))
        page.on("response", lambda r: responses.append(r))
        page.goto(URL, wait_until="networkidle")
        for r in responses:
            if r.request.resource_type in ("document", "script", "fetch", "xhr"):
                assert not any(x.encode() in r.body() for x in FORBIDDEN)
        assert not any("/api/cases/" in url for url in requests)
        print("PASS shell", len(responses), "responses; no later evidence markers or case prefetch")

        def select(note):
            with page.expect_response(f"**/api/cases/{note}/snapshot") as sr, \
                    page.expect_response(f"**/api/cases/{note}/handoff") as dr:
                page.locator(f'button[data-id="{note}"]').click()
            return sr.value, dr.value

        for n in ("CN-01", "CN-02", "5587611", "5598799", "5625401", "5522687", "4927158"):
            a, b = select(n)
            assert a.ok and b.ok
            current, draft = a.json(), b.json()
            s, h = current["snapshot"], draft["handoff"]
            assert s["source_tag"] == current["source_tag"] == draft["source_tag"]
            assert current["cache_key"] == draft["cache_key"]
            assert s["input_fingerprint"] == draft["input_fingerprint"]
            assert str(s["note_id"]) == str(h["note_id"]) == n and h["state"] == EXPECTED[n]
            assert s["cutoff_utc"] == h["cutoff_utc"]
            view = page.locator(f'article[data-note-id="{n}"]')
            expect(view).to_be_visible()
            assert view.locator("blockquote").all_text_contents() == [r["text"] for r in s["allowed_segments"]]
            expect(page.locator("aside")).to_have_attribute("data-state", h["state"])
            expect(page.locator(".trace")).to_contain_text(current["cache_key"])
            assert not any(x in page.content() for x in FORBIDDEN)
            if n == "4927158":
                for name, resp in [("snapshot", a), ("handoff", b)]:
                    body = resp.body()
                    hits = {m: body.count(m.encode()) for m in
                            ("Cringle Street", "Moat Street", "NE", "road work", "temporary pedestrian paths", "reopened")}
                    print(name, hits)
                    assert not any(hits.values())
                    (shots / f"A.http-{name}.json").write_bytes(body)
                page.locator(".trace summary").click()
                page.locator(".leaflet-container").wait_for()
                page.screenshot(path=shots / "A.png", full_page=True)
            print("PASS", n, s["cutoff_utc"], current["source_tag"], h["state"], current["cache_key"])

        for suffix in ("snapshot", "handoff"):
            for n in ("4927158-B", "CN-01-reply", "4694596"):
                resp = ctx.request.get(f"{URL}api/cases/{n}/{suffix}")
                assert resp.status == 404 and resp.json()["detail"] == "CASE_NOT_FOUND"
        for suffix, content in [("snapshot", current), ("handoff", draft)]:
            resp = ctx.request.get(f"{URL}api/cases/4927158/{suffix}?cutoff_utc=2026-09-23T17:57:24Z&view=history")
            assert resp.ok and resp.json() == content
        print("PASS 6 hidden path requests rejected; later cutoff and history query cannot advance A")

        route = "**/api/cases/4927158/handoff"
        page.route(route, lambda r: r.fulfill(json={**draft, "cache_key": "sha256:"+"0"*64}))
        select("4927158")
        expect(page.locator("main [role=alert]")).to_contain_text("版本不一致")
        expect(page.locator("article,aside")).to_have_count(0)
        page.screenshot(path=shots / "mismatch.png", full_page=True)
        page.unroute(route)
        page.get_by_text("重新读取", exact=True).click()
        expect(page.locator(".trace")).to_contain_text(current["cache_key"])
        assert not errors and all(u.startswith(URL) for u in requests)
        print("PASS mismatched key blocked, old view removed, retry restored A, external=0 page_errors=0")
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots", type=Path, default=Path("artifacts/r05"))
    run(parser.parse_args().shots)
