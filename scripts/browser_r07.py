"""Exercise T05 through production UI. Only mutate the isolated export, never the working tree."""
import argparse
from hashlib import sha256
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from browser_m1 import URL, FORBIDDEN, get


def run(shots, exported):
    shots.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1480, "height": 1100}, locale="zh-CN",
                                permissions=["clipboard-read", "clipboard-write"])
        page.set_default_timeout(6500)
        errors, requests = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url))
        page.goto(URL, wait_until="networkidle")
        assert not any(x in page.content() for x in FORBIDDEN)
        assert not any("visual-preview" in url for url in requests)
        print("Chromium", browser.version, "A no prefetch or later evidence")

        def select(key):
            page.locator(f'button[data-id="{key}"]').click()
            expect(page.locator(f'article[data-note-id="{key}"]')).to_be_visible()

        def check(key, source, status, state):
            result = get(f"/{key}/handoff")
            v = result["vision"]
            assert v["source_tag"] == source and v["input_fingerprint"] == result["input_fingerprint"]
            assert v["status"] == status and result["handoff"]["state"] == state
            expect(page.locator(".case-meta")).to_contain_text(source)
            expect(page.locator(".vision")).to_have_attribute("data-visual", status)
            expect(page.locator("aside")).to_have_attribute("data-state", state)
            expect(page.locator(".trace")).to_contain_text(result["draft_fingerprint"])
            if status == "verified":
                image = page.locator(".vision img")
                expect(image).to_be_visible()
                page.wait_for_function("document.querySelector('.vision img')?.naturalWidth === 960")
                url = image.get_attribute("src")
                response = page.request.get(URL.rstrip("/") + url)
                assert response.ok and sha256(response.body()).hexdigest() == v["image_sha256"]
                expect(page.locator(".visual-refs a")).to_have_count(1)
                expect(page.locator("#cue-v1")).to_contain_text(v["output"]["visual_cues"][0]["summary"])
                page.locator(".visual-refs a").click()
                assert page.url.endswith("#cue-v1")
                page.locator(".copy").click()
                expect(page.locator(".copy")).to_have_text("已复制")
                copied = page.evaluate("navigator.clipboard.readText()")
                assert source in copied and "视觉候选" in copied
                assert ("现场注意事项" in copied) == v["visual_obstruction_signal"]
            else:
                expect(page.locator(".visual-refs,.vision img")).to_have_count(0)
                if status == "unavailable":
                    expect(page.locator(".fallback")).to_have_text("图片暂不可用，已切换纯文本核验")
            assert not any(x in page.content() for x in FORBIDDEN)
            print("PASS", key, source, status, state, v["reason"], v["visual_obstruction_signal"])
            page.screenshot(path=shots / f"{key}-{status}.png", full_page=True)
            return result

        check("4927158", "OSM_BENCHMARK", "unavailable", "WAIT")
        select("CN-01")
        check("CN-01", "DOMAIN_EXTENSION_DEMO", "absent", "ASK")
        select("5587611")
        baseline = check("5587611", "OSM_BENCHMARK", "unavailable", "WAIT")
        page.get_by_text("查看独立遮挡演练", exact=True).click()
        demo = check("5587611-drill", "SYNTHETIC_DRILL", "verified", "WAIT")
        assert baseline["input_fingerprint"] != demo["input_fingerprint"]
        assert baseline["handoff"]["next_actions"] == demo["handoff"]["next_actions"]
        assert demo["vision"]["visual_obstruction_signal"]
        page.get_by_text("返回公开原案", exact=True).click()
        expect(page.locator(".case-meta")).to_contain_text("OSM_BENCHMARK")
        expect(page.locator(".visual-refs,.vision img")).to_have_count(0)
        select("CN-02")
        cn = check("CN-02", "DOMAIN_EXTENSION_DEMO", "verified", "DIRECT")
        assert not cn["vision"]["visual_obstruction_signal"]
        for key in ("5587611", "5587611-drill", "CN-01", "4927158-B"):
            assert page.request.get(URL + "api/cases/" + key + "/visual-preview/" +
                                    cn["vision"]["image_sha256"]).status == 404
        print("PASS 4 wrong preview paths denied")
        if exported:
            root = exported.resolve()
            assert root.name.startswith("workbench-m1-") and not (root/".git").exists()
            original = root / "fixtures/t05/cn02.png"
            saved = original.with_suffix(".missing")
            assert not saved.exists() and original.is_file()
            original.rename(saved)
            try:
                select("CN-01")
                select("CN-02")
                failed = check("CN-02", "DOMAIN_EXTENSION_DEMO", "unavailable", "DIRECT")
                for field in ("evidence", "next_actions", "state"):
                    assert failed["handoff"][field] == cn["handoff"][field]
            finally:
                saved.rename(original)
            print("PASS removed real PNG in isolated export, kept text, restored PNG")
        route = "**/api/cases/CN-02/handoff"
        cn["vision"]["output"]["visual_cues"][0]["attachment_url"] = "fixtures/t05/scaffold.png"
        page.route(route, lambda r: r.fulfill(json=cn))
        select("CN-01")
        page.locator('button[data-id="CN-02"]').click()
        expect(page.locator("main [role=alert]")).to_contain_text("版本不一致")
        expect(page.locator("article,aside")).to_have_count(0)
        page.unroute(route)
        page.get_by_text("重新读取", exact=True).click()
        expect(page.locator(".vision img")).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=shots / "mobile.png", full_page=True)
        assert not errors and all(url.startswith(URL) for url in requests)
        print("PASS swapped image blocked, retry, mobile, external=0 page_errors=0")
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots", type=Path, default=Path("artifacts/r07-ui"))
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    run(args.shots, args.export)
