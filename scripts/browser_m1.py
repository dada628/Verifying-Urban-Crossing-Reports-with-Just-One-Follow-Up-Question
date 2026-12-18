"""Real Chromium smoke test. Optional missing-file exercise only in an isolated git export."""
import argparse
import json
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

URL = "http://127.0.0.1:3000/"
FORBIDDEN = ["Cringle Street", "Moat Street", "temporary pedestrian paths", "eventually become",
             "东边被挡住看不清", "绿色施工围挡", "CN-01-reply", "EXPOSED_SCREENING_INDEX", "4927158-B.json"]
EXPECTED = {"4927158": "WAIT", "CN-01": "ASK", "5522687": "DIRECT", "5587611": "WAIT",
            "5598799": "WAIT", "5625401": "DIRECT", "CN-02": "DIRECT"}


def offline_audit(page):
    """Earlier suites require zero external requests, including street tiles introduced in R28."""
    page.add_init_script("""localStorage.setItem('crossing.view','audit');
        Object.defineProperty(navigator,'onLine',{get:()=>false, configurable:true});""")


def get(route):
    with urlopen(URL + "api/cases" + route, timeout=8) as result:
        return json.load(result)


def run(playwright, shots, exported):
    browser = playwright.chromium.launch()
    print("Chromium", browser.version, flush=True)
    ctx = browser.new_context(viewport={"width": 1480, "height": 950}, locale="zh-CN",
                              permissions=["clipboard-read", "clipboard-write"])
    page = ctx.new_page()
    page.set_default_timeout(6500)
    responses, errors, external = [], [], []
    page.on("response", lambda r: responses.append(r))
    page.on("pageerror", lambda e: errors.append(e.stack or str(e)))
    page.on("request", lambda r: external.append(r.url) if not r.url.startswith(URL) else None)
    offline_audit(page)
    page.goto(URL+"?case=4927158", wait_until="networkidle")
    entries = {x["case_id"]: x for x in get("")}
    assert set(entries) == set(EXPECTED)
    initial = list(responses)
    assert not [r.url for r in initial if "/api/cases/" in r.url]
    for r in initial:
        if r.request.resource_type in ("document", "script", "fetch", "xhr"):
            text = r.body().decode("utf-8")
            for marker in FORBIDDEN:
                assert marker not in text, marker
    print("PASS initial", len(initial), "responses, no later or reply markers, no browser prefetch", flush=True)

    def capture(name):
        page.screenshot(path=shots / (name + ".png"), full_page=True, animations="disabled")

    def verify(n):
        entry = entries[n]
        data = get(f"/{n}/snapshot")
        draft = get(f"/{n}/handoff")
        assert draft == get(f"/{n}/handoff")
        s, h = data["snapshot"], draft["handoff"]
        assert entry["source_tag"] == data["source_tag"] == draft["source_tag"] == s["source_tag"]
        assert data["mode"] == draft["mode"] == entry["mode"] == "offline_replay"
        assert h["state"] == EXPECTED[n] and s["input_fingerprint"] == draft["input_fingerprint"]
        assert h["cutoff_utc"] == s["cutoff_utc"] and str(h["note_id"]) == str(s["note_id"]) == n
        article = page.locator(f'article[data-note-id="{n}"]')
        expect(article).to_be_visible()
        expect(article.locator("h1")).to_have_text(entry["title"])
        expect(article.locator(".case-meta")).to_contain_text(entry["source_tag"])
        expect(article.locator(".cut time")).to_have_attribute("datetime", s["cutoff_utc"])
        assert article.locator("blockquote").all_text_contents() == [x["text"] for x in s["allowed_segments"]]
        expect(page.locator("aside")).to_have_attribute("data-state", EXPECTED[n])
        expect(page.locator("ol li")).to_have_count(len(h["next_actions"]))
        for t in [h["target"], h["assignee_role"], h["reopen_when"], *h["completion_checks"],
                  *h["unknowns"], *h["next_actions"], draft["draft_fingerprint"]]:
            expect(page.locator("aside")).to_contain_text(t)
        if h["question"]:
            expect(page.locator(".question")).to_contain_text(h["question"]["zh"])
        # In offline mode public street maps offer a local Leaflet grid after fallback.
        grid = article.get_by_role("button", name="离线方位网格", exact=True)
        if grid.count():
            grid.click()
        expect(page.locator(".leaflet-container")).to_be_visible()
        assert not any(m in page.content() for m in FORBIDDEN)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        print("PASS", n, s["cutoff_utc"], s["source_tag"], h["state"], draft["draft_fingerprint"], flush=True)

    def click(n):
        page.locator(f'button[data-id="{n}"]').click()

    verify("4927158")
    capture("01-A")
    click("CN-01")
    verify("CN-01")
    capture("02-CN-01")
    page.locator(".question summary").click()
    page.locator(".trace summary").click()
    page.locator(".copy").click()
    expect(page.locator(".copy")).to_have_text("已复制")
    assert "#CN-01" in page.evaluate("navigator.clipboard.readText()")
    page.locator(".refs a").first.click()
    assert page.url.endswith("#ref-n1")
    page.locator(".leaflet-control-zoom-in").click()
    page.locator(".leaflet-control-zoom-out").click()
    page.locator(".recenter").click()
    for n in ("4927158", "5522687", "5587611", "5598799", "5625401", "CN-02"):
        click(n)
        verify(n)
    capture("03-CN-02")
    if exported:
        # Refuse any worktree or non-test folder. The original repository remains untouched.
        assert exported.resolve().name.startswith("workbench-m1-") and not (exported / ".git").exists()
        path = exported / "fixtures/cases/domain_extensions/CN-01.json"
        saved = path.with_suffix(".missing")
        assert not saved.exists()
        path.rename(saved)
        try:
            click("CN-01")
            expect(page.locator('main [role="alert"]')).to_contain_text("未找到本地快照")
            expect(page.locator("article,aside")).to_have_count(0)
            capture("04-missing")
        finally:
            saved.rename(path)
        page.get_by_text("重新读取", exact=True).click()
        verify("CN-01")
        print("PASS missing snapshot, no stale draft, real file restored, retry succeeded")
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_label("切换案例").select_option("4927158")
    verify("4927158")
    page.get_by_label("切换案例").select_option("CN-01")
    verify("CN-01")
    page.evaluate("window.scrollTo(0,0)")
    capture("05-mobile")
    # Hold the first response to inspect loading, then let a newer case win.
    waiting = []
    page.route("**/api/cases/4927158/snapshot", lambda route: waiting.append(route))
    page.get_by_label("切换案例").select_option("4927158")
    expect(page.locator("main [role=status]")).to_contain_text("正在读取")
    expect(page.locator("aside")).to_have_count(0)
    page.get_by_label("切换案例").select_option("CN-02")
    expect(page.locator('article[data-note-id="CN-02"]')).to_be_visible()
    assert len(waiting) == 1
    waiting[0].continue_()
    page.unroute("**/api/cases/4927158/snapshot")
    page.wait_for_load_state("networkidle")
    verify("CN-02")
    # Exercise defensive rendering for an empty payload without modifying files.
    empty = get("/CN-01/snapshot")
    empty["snapshot"]["allowed_segments"] = []
    page.route("**/api/cases/CN-01/snapshot", lambda r: r.fulfill(json=empty))
    page.get_by_label("切换案例").select_option("CN-01")
    expect(page.locator("main [role=alert]")).to_contain_text("没有可读原文")
    expect(page.locator("article, aside")).to_have_count(0)
    page.unroute("**/api/cases/CN-01/snapshot")
    page.get_by_text("重新读取", exact=True).click()
    verify("CN-01")
    print("PASS delayed response, switch cancellation, empty data rejected, retry")
    assert not errors and not external, (errors, external)
    print("PASS clipboard, references, zoom, recenter, mobile, external=0 page_errors=0")
    browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots", type=Path, default=Path("artifacts/m1"))
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    args.shots.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        run(pw, args.shots, args.export)
