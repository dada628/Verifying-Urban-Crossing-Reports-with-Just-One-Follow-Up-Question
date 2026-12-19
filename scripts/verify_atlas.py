"""Production UI checks for the guided map. Locked demo inputs, no external traffic."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from r20 import URL, services, sync_playwright, expect

SCREENS = [(1440, 900), (1280, 720), (390, 844), (1024, 768), (768, 1024), (320, 640)]


def check(browser, out, w, h):
    size = dict(width=w, height=h)
    touch = w <= 900
    film = w in (1440, 390)
    folder = out / str(w)
    folder.mkdir()
    ctx = browser.new_context(viewport=size, locale="zh-CN",
        reduced_motion="no-preference" if w == 1440 else "reduce",
        is_mobile=touch, has_touch=touch,
        **(dict(record_video_dir=folder, record_video_size=size) if film else {}))
    p = ctx.new_page()
    p.set_default_timeout(6500)
    errors, api, remote = [], [], []
    p.on("pageerror", lambda error: errors.append(str(error)))

    def local(route):
        target = urlsplit(route.request.url)
        if target.hostname in ("127.0.0.1", "localhost"):
            if target.path.startswith("/api/"):
                api.append(target.path)
            return route.continue_()
        remote.append(target.hostname)
        route.abort()

    p.route("**/*", local)
    find = p.locator
    area = find(".survey")
    tray = find(".atlas-tray")
    shot_log = {}

    def snap(name):
        assert not errors, errors
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        for box in find("dialog[open]").all():
            assert box.evaluate("e=>e.scrollWidth<=e.clientWidth+1"), (name, box.get_attribute("class"))
            if box.evaluate("e=>e.classList.contains('atlas-sheet')"):
                b=box.bounding_box()
                assert abs(b["x"]+b["width"]/2-w/2)<2 and abs(b["y"]+b["height"]/2-h/2)<2, (name,b)
        shot_log[name] = dict(map=area.bounding_box(), top=p.evaluate("Math.round(scrollY)"))
        p.screenshot(path=folder/(name+".png"), animations="disabled")

    def painted():
        expect(area).to_have_attribute("data-map", "ready")
        p.evaluate("() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))")

    def visible(selector):
        """Clipping, transparent overlays and sticky bars can block nominally visible buttons."""
        return find(selector).evaluate("""el=>{
            let r=el.getBoundingClientRect();
            return r.width>0 && r.height>0 && el.contains(document.elementFromPoint(
                r.left+r.width/2, r.top+r.height/2));
        }""")

    def open_case(key):
        find("[data-library]").click()
        find('.atlas-cases [data-id="'+key+'"]').click()
        find('article[data-note-id="'+key+'"]').wait_for()
        painted()

    def check_labels():
        intersections = p.evaluate("""() => {
            let boxes=[...document.querySelectorAll('.origin-pin,.metro-tag,.near-label,.far-label,.ruler-label,.map-mode,.north,.map-enlarge,.recenter,.leaflet-bar')]
                .filter(e=>getComputedStyle(e).visibility!=='hidden')
                .map(e=>[e.getAttribute("class"),e.getBoundingClientRect()]).filter(([,r])=>r.width>0);
            return boxes.flatMap(([s,a],i)=>boxes.slice(i+1).filter(([,b])=>
                Math.min(a.right,b.right)-Math.max(a.left,b.left)>2 &&
                Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>2).map(([t])=>[s,t]));
        }""")
        assert not intersections, ("map controls intersect", size, intersections)

    def fullscreen():
        find(".map-enlarge").click()
        expect(area).to_have_attribute("data-large", "true")
        painted()
        rect = area.bounding_box()
        assert abs(rect["x"]) < 1 and abs(rect["y"]) < 1 and abs(w-rect["width"]) < 1 and abs(h-rect["height"]) < 1, rect
        assert find(".atlas-top").evaluate("e=>e.inert")
        assert visible(".map-enlarge")
        p.keyboard.press("Escape")
        expect(area).to_have_attribute("data-large", "false")
        painted()
        assert not find(".atlas-top").evaluate("e=>e.inert")

    def paper(name, scope):
        find('.transfer[data-scope="'+scope+'"] .open-paper').click()
        find(".transfer-sheet .paper-head").wait_for()
        snap(name)
        before = api.count(next(x for x in reversed(api) if x.endswith("/transfer")))
        anchor = find(".transfer-sheet .jump a").last
        anchor.click()
        expect(find(".sources-sheet [data-selected=true]")).to_be_visible()
        expect(find(".sources-sheet .go-back")).to_contain_text("返回核验单")
        find(".go-back").click()
        expect(anchor).to_be_focused()
        expect(find(".sources-sheet")).to_have_count(0)
        assert before == api.count(next(x for x in reversed(api) if x.endswith("/transfer")))
        p.keyboard.press("Escape")
        expect(find(".atlas-sheet[open]")).to_have_count(0)
        expect(find('.transfer[data-scope="'+scope+'"] .open-paper')).to_be_focused()

    try:
        p.goto(URL, wait_until="domcontentloaded")
        find(".try-reply").wait_for()
        painted()
        expect(area).to_have_attribute("data-sector", "east")
        expect(find(".atlas-sheet,.pipeline,.audit-summary,.plain-steps,.draft")).to_have_count(0)
        assert not remote, remote
        assert find(".metro-art").evaluate("async x=>{await x.decode();return x.naturalWidth>0}")
        assert "metro-plan.svg" in find(".metro-art").get_attribute("src")
        assert area.bounding_box()["y"] < h/2
        assert visible(".open-paper") and visible(".map-enlarge"), size
        if w in (1440, 1280, 390):
            assert all(visible("[data-scene="+k+"]") for k in ("locate","blocked","reverse"))
        snap("home")
        origin = find(".origin-pin").bounding_box()
        east = find(".nearby-ring").bounding_box()
        assert abs(east["x"] - origin["x"] - origin["width"]/2) <= 2, (east,origin)
        assert east["x"] + east["width"] < area.bounding_box()["width"]
        for tag in (".metro-tag",".near-label",".far-label"):
            expect(find(tag)).to_be_visible()
        check_labels()
        # The skip link must land on a painted element even when the mobile
        # layout flattens the grid. Both native dismissal and the close
        # button must return to their opener, without leaking focus to body.
        p.keyboard.press("Tab")
        expect(find(".skip")).to_be_focused()
        p.keyboard.press("Enter")
        expect(find("#decision")).to_be_focused()
        p.keyboard.press("Tab")
        expect(find(".why-link")).to_be_focused()
        p.keyboard.press("Enter")
        find("dialog[open]").wait_for()
        p.keyboard.press("Escape")
        expect(find(".why-link")).to_be_focused()
        for trigger in ("[data-help]", "[data-library]", ".intake-open"):
            opener = find(trigger)
            opener.focus()
            p.keyboard.press("Enter")
            find("dialog[open] button").first.click()
            expect(opener).to_be_focused()
        p.evaluate("() => {window.scrollTo(0,0);document.getElementById('task-desk').scrollTo(0,0)}")
        painted()
        fullscreen()
        find(".leaflet-control-zoom-in").click()
        assert find(".nearby-ring").bounding_box()["height"] > east["height"]*1.3
        for _ in range(3):
            find(".leaflet-control-zoom-out").click()
        painted()
        check_labels()
        find(".recenter").click()
        assert abs(find(".nearby-ring").bounding_box()["height"] - east["height"]) < 3
        find(".art-mode button").last.click()
        expect(find(".metro-art")).to_have_count(0)
        painted()
        snap("grid")
        find(".art-mode button").first.click()
        find(".metro-art").wait_for()
        painted()
        find(".tray-top button").click()
        expect(tray).to_have_attribute("data-compact","true")
        painted()
        area.scroll_into_view_if_needed()
        ring = find(".nearby-ring").bounding_box()
        x,y = ring["x"]+ring["width"]*.66, ring["y"]+ring["height"]*.66
        (p.touchscreen.tap if touch else p.mouse.click)(x, y)
        expect(tray).to_have_attribute("data-compact","false")
        expect(find(".patrol [data-action=LN]")).to_be_focused()
        expect(area).to_have_attribute("data-task","LN")
        snap("task")
        find(".why-link").click()
        expect(find(".plain-steps ol li")).to_have_count(3)
        snap("why")
        ref = find(".plain-steps a").first
        ref.click()
        expect(find(".sources-sheet section[data-selected=true]")).to_be_visible()
        snap("source")
        p.keyboard.press("Escape")
        expect(ref).to_be_focused()
        p.keyboard.press("Escape")
        expect(find(".atlas-sheet")).to_have_count(0)
        find(".question-help button").click()
        find(".question summary").click()
        expect(find(".question [lang=en]:visible")).to_have_count(3)
        snap("english")
        find(".question summary").click()
        p.keyboard.press("Escape")
        paper("initial-sheet","base")

        find("[data-scene=locate]").click()
        find(".correct-reply").wait_for()
        painted()
        expect(find(".priority-pin")).to_be_visible()
        expect(area).to_have_attribute("data-pending", "L0,T,R")
        snap("located")
        find(".correct-reply").click()
        find("[data-change=restored]").wait_for()
        expect(area).to_have_attribute("data-pending","L0,LN,T,R")
        expect(find(".priority-pin")).to_have_count(0)
        expect(find(".reply-receipt strong")).to_contain_text("4 → 3 → 4")
        snap("restored")
        paper("field-sheet","flow")
        find(".reply-progress button").click()
        expect(find(".reply-receipt")).to_have_count(0)
        find(".reply-progress button").click()
        expect(find(".reply-receipt strong")).to_contain_text("4 → 3 → 4")
        assert sum(x.endswith("/workflow") for x in api)==4
        open_case("4927158")
        expect(find(".extension-ring,.open-paper")).to_have_count(0)
        find(".capsule button").click()
        expect(find(".capsule button")).to_have_text("揭晓后续记录")
        assert not any(x.endswith("/reveal") for x in api)
        expect(find(".extension-ring,.open-paper")).to_have_count(0)
        find(".capsule button").click()
        find(".extension-ring").wait_for()
        painted()
        expect(find(".revealed-target")).to_contain_text("东北")
        assert sum(x.endswith("/reveal") for x in api)==1
        assert len(remote)>0 and set(remote)=={"tile.openstreetmap.org"}, remote
        expect(find(".ruler-label")).to_be_visible()
        check_labels()
        snap("revealed")
        paper("later-sheet","later")
        open_case("CN-25")
        expect(find(".compare-paths [data-winner=true]")).to_have_count(1)
        paper("comparison-sheet","base")
        open_case("CN-02")
        assert "campus-plan.svg" in find(".metro-art").get_attribute("src")
        expect(find(".try-reply,.nearby-ring")).to_have_count(0)
        expect(find(".metro-tag")).to_be_visible()
        check_labels()
        snap("campus")
        find(".atlas-links button").first.click()
        expect(find(".visual-card img")).to_be_visible()
        snap("reference-image")
        p.keyboard.press("Escape")
        find(".intake-open").click()
        find("[data-example=works]").click()
        find(".pair input").first.evaluate("""el=>{
            const transfer=new DataTransfer();transfer.setData("text/plain","31.2345，121.4564")
            el.dispatchEvent(new ClipboardEvent("paste",{clipboardData:transfer,bubbles:true,cancelable:true}))
        }""")
        expect(find(".pair input").last).to_have_value("121.4564")
        assert not find("[data-consent=model]").is_checked()
        find(".intake .primary-live").click()
        find(".live-draft").wait_for()
        painted()
        snap("custom")
        expect(find(".source-live blockquote")).to_have_count(1)
        assert find(".source-live").inner_text().count("斑马线")==1
        fullscreen()
        find(".save-first button").first.click()
        expect(find(".sheet-task")).to_have_count(4)
        snap("export")
        find("[data-pocket=zh]").click()
        expect(find("[data-pocket=zh]")).to_have_attribute("aria-pressed","true")
        snap("field-copy")
        with p.expect_download() as capture:
            find(".sheet-tools .primary-live").click()
        txt = folder / "field.txt"
        capture.value.save_as(txt)
        portable = txt.read_text("utf-8-sig")
        assert portable.count("□ ") == 4 and "走过的范围" in portable
        assert all(part in portable for part in ("31.2345", "121.4564", "未发送", "30 米",
                                                find(".source-live blockquote").inner_text().strip()))
        assert find(".pocket-preview").text_content().replace("\r\n","\n")==portable
        find(".pocket-download button").first.click()
        expect(find(".sheet-task")).to_have_count(4)
        assert all(item.text_content().strip()[3:] in portable for item in find(".sheet-task").all())
        assert not any(label in portable for label in ("sha256:", "RESPONDER_", "CUSTOM_LIVE_INPUT", "VISUAL_CANDIDATE"))
        with p.expect_download() as full:
            find(".sheet-tools .primary-live").click()
        record = folder / "audit.md"
        full.value.save_as(record)
        assert "sha256:" in record.read_text("utf8") and "核验依据与版本" in record.read_text("utf8")
        p.keyboard.press("Escape")
        find(".context button").click()
        find('article[data-note-id="CN-02"]').wait_for()
        p.route("**/metro-plan.svg", lambda r:r.abort())
        open_case("CN-01")
        expect(area).to_have_attribute("data-illustrated","false")
        expect(find(".map-label")).to_contain_text("示意图加载失败")
        expect(area).to_have_attribute("data-pending","L0,LN,T,R")
        expect(find(".nearby-ring")).to_be_visible()
        assert not errors, errors
        print("PASS",size,"east sector, map controls, layers, sheets and source return, 4/3/4, later, custom, fallback",flush=True)
    except Exception:
        p.screenshot(path=folder/"failure.png",animations="disabled")
        print("FAILED",size,"after",list(shot_log),"errors",errors,flush=True)
        raise
    finally:
        (folder/"screens.json").write_text(json.dumps(shot_log,indent=2),"utf8")
        video=p.video
        ctx.close()
        if video:
            Path(video.path()).rename(folder/"interaction.webm")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--width", type=int, nargs="+", choices=[w for w, _ in SCREENS])
    opts=parser.parse_args()
    opts.out.mkdir(parents=True, exist_ok=False)
    with services("offline"), sync_playwright() as pw:
        browser=pw.chromium.launch()
        print("Chromium",browser.version,flush=True)
        for width,height in SCREENS:
            if not opts.width or width in opts.width:
                check(browser,opts.out,width,height)
        browser.close()
