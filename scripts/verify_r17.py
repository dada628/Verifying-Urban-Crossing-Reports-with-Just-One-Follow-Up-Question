"""R17 regression against the local workbench. All third-party requests intercepted."""
import json,os,shutil
from argparse import ArgumentParser
from pathlib import Path
from urllib.parse import urlsplit
from copy import deepcopy
from contextlib import contextmanager
import runpy,socket
from urllib.request import urlopen

from check_r17 import verify,ROOT
from browser_m1 import URL,FORBIDDEN,get
from browser_r13 import samples
from playwright.sync_api import sync_playwright,expect

os.environ.setdefault("PLAYWRIGHT_NODEJS_PATH",shutil.which("node") or "node")


@contextmanager
def local_server():
    """Use the active local stack or start owned processes with the project's locked dependencies."""
    try:
        with socket.create_connection(("127.0.0.1",3000),timeout=1):
            available=True
    except OSError:
        available=False
    if available:
        with urlopen("http://127.0.0.1:8000/api/health",timeout=3) as response:
            assert response.status==200
        print("Using existing workbench")
        yield
        return
    dev=runpy.run_path(str(ROOT/"scripts/dev"))
    node=shutil.which("node")
    dev["run"](node,dev["NEXT"],"build",cwd=ROOT/"frontend")
    children=[]
    try:
        children.append(dev["launch"]([dev["PY"],"-m","uvicorn","backend.main:app","--host","127.0.0.1","--port","8000"],ROOT))
        dev["ready"](children[-1],"http://127.0.0.1:8000/api/health")
        children.append(dev["launch"]([node,dev["NEXT"],"start","--hostname","127.0.0.1","--port","3000"],ROOT/"frontend"))
        dev["ready"](children[-1],URL)
        yield
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=10)


def exercise(browser,width,folder):
    p=browser.new_page(viewport=dict(width=width,height=980),locale="zh-CN",
        reduced_motion="reduce" if width==390 else "no-preference",permissions=["clipboard-read","clipboard-write"])
    p.set_default_timeout(12500)
    calls,errors,street,seen,checks=[],[],[],[],[]
    p.on("pageerror",lambda e:errors.append(str(e)))
    p.on("response",lambda r:seen.append(r))
    def intercept(r):
        url=r.request.url
        if url.startswith(URL):
            r.continue_()
        else:
            street.append(r.request)
            r.abort()
    p.route("**/*",intercept)
    def ok(test):
        print("PASS",width,test,flush=True)
        checks.append(test)
    def shot(name,box=None):
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),name
        if box is None:
            p.evaluate("window.scrollTo(0,0)")
            box=p
        box.screenshot(path=folder/f"{name}-{width}.png",animations="disabled")
    desk=p.locator(".survey")
    disc=p.locator(".disclosure")
    def ready(sector="around"):
        expect(desk).to_have_attribute("data-map","ready")
        expect(desk).to_have_attribute("data-sector",sector)
        expect(desk.locator(".origin-pin")).to_be_visible()
        expect(desk.locator(".nearby-ring")).to_be_visible()
    def click(box,title):
        box.get_by_text(title,exact=True).click()
    def switch(case):
        if width==390:
            p.get_by_label("切换案例").select_option(case)
        else:
            p.locator('button[data-id="'+case+'"]').click()
    def active(label):
        return p.evaluate("s=>document.activeElement.matches(s)",label)
    def keyboard(selector,key="Enter",back=False):
        for _ in range(85):
            if active(selector):
                print("KEY",selector,p.evaluate("document.activeElement.textContent.slice(0,30)"),key,flush=True)
                p.keyboard.press(key)
                return
            p.keyboard.press("Shift+Tab" if back else "Tab")
        raise AssertionError((selector,p.evaluate("document.activeElement.outerHTML.slice(0,120)")))
    def safe(stage):
        data=[p.content(),p.locator("body").aria_snapshot(),
              p.evaluate("JSON.stringify([localStorage,sessionStorage,history.state])"),
              p.evaluate("async()=>JSON.stringify(await Promise.all((await caches.keys()).map(async k=>(await (await caches.open(k)).keys()).map(r=>r.url))))")]
        for r in list(seen):
            if r.request.resource_type in ("document","script","fetch","xhr"):
                data.extend([r.url,r.text()])
        for marker in [*FORBIDDEN,"NE of the junctions","road work","#B-b2"]:
            assert not any(marker in doc for doc in data),(stage,marker)
        assert not street and not p.locator(".extension-ring,.comparison,[data-scope=later]").count()
        assert not any(r.url.endswith("/reveal") for r in seen)
        assert p.locator("article blockquote").count()==2
        ok(f"{stage} scoped DOM/AX/storage/cache keys and {len(seen)} responses clean")
    def jump(source,selector,stamp=None):
        source.click()
        dest=p.locator(selector)
        expect(dest).to_be_focused()
        expect(dest).to_have_attribute("data-selected","true")
        if stamp:
            expect(dest.locator("time")).to_have_attribute("datetime",stamp)
        expect(dest).to_be_in_viewport()
        click(p,"↩ 返回草稿")
        expect(source).to_be_focused()
    p.goto(URL,wait_until="networkidle")
    ready()
    safe("A")
    shot("01-initial")
    shot("02-map",desk)
    original=p.locator("article blockquote").all_text_contents()
    p.get_by_label("显示中文观察摘要").check()
    expect(p.locator(".gloss").first).to_be_visible()
    assert original==p.locator("article blockquote").all_text_contents()
    p.get_by_label("显示中文观察摘要").uncheck()
    p.reload(wait_until="networkidle")
    ready()
    assert not disc.get_by_text("揭晓历史",exact=True).count()
    p.keyboard.press("Tab")
    assert active(".skip")
    p.keyboard.press("Enter")
    keyboard(".review-entry")
    keyboard(".seal-actions button:first-child","Space")
    expect(disc.locator("textarea")).to_be_visible()
    keyboard(".seal-actions button:first-child","Enter")
    expect(disc.locator(".receipt")).to_be_visible()
    first=disc.locator(".receipt code").first.inner_text()
    keyboard(".disclosure textarea","End",True)
    p.keyboard.insert_text("核")
    expect(disc.locator(".receipt")).to_have_count(0)
    keyboard(".seal-actions button:first-child","Space")
    expect(disc.get_by_text("锁定首判",exact=True)).to_be_enabled()
    keyboard(".seal-actions button:first-child","Enter")
    expect(disc.locator(".receipt")).to_be_visible()
    proof=disc.locator(".receipt code").all_text_contents()
    assert len(proof)==3 and first!=proof[0] and all("sha256:" in q for q in proof[1:])
    safe("relocked")
    shot("03-receipt",disc)
    with p.expect_response(lambda r:r.url.endswith("/reveal")) as event:
        keyboard(".seal-actions button:first-child","Enter")
    result=event.value.json()
    assert result["receipt"]["lock_id"]==proof[0]
    ready("expanded")
    expect(desk.locator(".extension-ring")).to_be_visible()
    expect(p.locator(".context")).to_be_focused()
    p.wait_for_timeout(720)
    expect(p.locator(".revealed-target")).to_have_text(result["later"]["draft"]["handoff"]["target"])
    assert p.locator(".delta [data-change=extend]").count()==1
    assert p.locator(".delta [data-change=add]").count()>0
    assert result["diff"]["after_cost"]==result["diff"]["before_cost"]==4
    assert len([x for x in seen if x.url.endswith("/reveal")])==1
    shot("04-revealed")
    shot("05-sector",desk)
    shot("06-diff",disc.locator(".comparison"))
    keyboard('.draft .refs a[href="#B-b2"]')
    expect(p.locator("#later-b2")).to_be_focused()
    keyboard(".go-back","Space",True)
    expect(p.locator('.draft .refs a[href="#B-b2"]')).to_be_focused()
    ok("Tab Enter Space Shift+Tab edit relock reveal + authorized NE sector and diff + return")
    for name,target in [("A-n1","ref-n1"),("B-n1","later-n1"),("B-b2","later-b2"),("B-b3a","later-b3a"),("B-b3","later-b3")]:
        obj=result["original" if name.startswith("A") else "later"]
        stamp=next(x["visible_at_utc"] for x in obj["packet"]["review"]["allowed_segments"] if x["segment_id"]==name[2:])
        jump(disc.locator('a[href="#'+name+'"]').first,"#"+target,stamp)
    expect(p.locator("#later-b1")).to_contain_text("仅时间线事件")
    assert not p.locator("#later-b1 .observation").count()
    box=disc.locator(".transfer[data-scope=later]")
    click(box,"生成双语交接单")
    link=box.locator('a[href="#task-later-b2"]')
    link.click()
    expect(p.locator("#later-b2")).to_be_focused()
    expect(p.locator("#later-b2")).to_contain_text("o4")
    shot("07-citation",p.locator("#panel-0"))
    click(p,"↩ 返回草稿")
    expect(link).to_be_focused()
    click(box,"精简重开条件")
    expect(box).to_have_attribute("data-revision","2")
    click(box,"确认草稿")
    expect(box).to_have_attribute("data-confirmed","true")
    click(box,"English")
    for btn,ext in [("JSON","json"),("Markdown","md")]:
        with p.expect_download() as download:
            click(box,btn)
        name=download.value.suggested_filename
        assert name==f"crossing-4927158-later-en-v2.{ext}"
        file=folder/f"{width}-{name}"
        download.value.save_as(file)
        assert "Cringle Street" in file.read_text("utf8")
    ok("five scope-bound jumps, B transfer, return focus, edit and bilingual downloads")
    click(desk,"在线街道图 ↗")
    expect(desk).to_have_attribute("data-source","svg")
    assert street
    for req in street:
        u=urlsplit(req.url)
        assert u.hostname=="tile.openstreetmap.org" and not u.query and not req.post_data
        assert not set(req.all_headers()).intersection(["cookie","authorization"])
    shot("08-offline",desk)
    expect(desk.locator("svg.schematic")).to_be_visible()
    click(desk,"回到报错点")
    click(desk,"本地网格")
    ready("expanded")
    ok(f"{len(street)} anonymous tile attempts blocked before network, SVG then grid")
    disc.locator("textarea").fill("核验")
    expect(p.locator(".extension-ring,.comparison")).to_have_count(0)
    assert "Cringle Street" not in p.content()
    switch("5598799")
    click(p,"查看合格观察者演练")
    flow=p.locator(".flow")
    expect(flow).to_be_visible()
    ready()
    expect(p.locator(".question")).to_be_visible()
    shot("09-ask")
    shot("09-question",p.locator(".question"))
    click(flow,"新建演练并锁定")
    click(flow,"模拟发问一次")
    flow.locator("textarea").fill(samples[0])
    click(flow,"接收流程答复")
    expect(desk).to_have_attribute("data-pending","L0,T,R")
    expect(desk.locator(".priority-pin")).to_be_visible()
    expect(p.locator(".current-plan")).to_contain_text("成本 3")
    shot("10-located")
    flow.locator("textarea").fill("现场确认是相邻另一处设施")
    click(flow,"追加复核证据")
    expect(flow).to_have_attribute("data-phase","WAIT")
    expect(desk).to_have_attribute("data-pending","L0,LN,T,R")
    expect(desk.locator(".priority-pin")).to_have_count(0)
    expect(p.locator(".current-plan")).to_contain_text("成本 4")
    expect(p.locator(".question")).to_have_count(0)
    shot("11-restored")
    shot("11-withdrawal",flow)
    ok("4 -> 3 -> 4, priority removed; no second question")
    switch("5587611")
    expect(p.locator(".ledger")).to_have_attribute("data-gate","OBSTRUCTION")
    ready()
    shot("12-works")
    switch("CN-01")
    ready("east")
    expect(p.locator("#ref-n1 .observation span")).to_have_count(3)
    shot("13-east")
    switch("CN-02")
    expect(p.locator(".vision img")).to_be_visible()
    ready()
    shot("14-image")
    shot("14-cue",p.locator(".visual-card"))
    p.locator("#tab-1").press("ArrowLeft")
    expect(p.locator("#tab-0")).to_be_focused()
    jump(p.locator(".visual-refs a"),"#cue-v1")
    expect(p.locator(".preview")).to_contain_text("VISUAL_CANDIDATE")
    expect(p.locator("aside")).to_have_attribute("data-state","DIRECT")
    ok("works, eastern range, three observation refs, visual candidate + keyboard tab switch")
    if width==1440:
        faults(p,desk,switch,ok)
    assert not errors,errors
    assert not [r for r in seen if not r.url.startswith(URL)]
    for r in seen:
        u=urlsplit(r.url)
        calls.append(dict(path=u.path,method=r.request.method,status=r.status,kind=r.request.resource_type))
    trace=dict(width=width,checks=checks,errors=errors,chromium=browser.version,traffic=calls,
        blocked=[r.url for r in street],external_sent=0,model_live=0,lock_id=proof[0],digest=result["digest"])
    (folder/f"traffic-{width}.json").write_text(json.dumps(trace,ensure_ascii=False,indent=2)+"\n","utf8",newline="\n")
    p.close()


def faults(p,desk,switch,ok):
    pattern="**/survey-grid.svg"
    p.route(pattern,lambda r:r.abort())
    switch("5522687")
    expect(desk).to_have_attribute("data-source","svg")
    p.unroute(pattern)
    p.get_by_text("重试底图",exact=True).click()
    expect(desk).to_have_attribute("data-map","ready")
    stalled=[]
    p.route(pattern,lambda r:stalled.append(r))
    switch("5625401")
    expect(desk).to_have_attribute("data-source","svg",timeout=8000)
    assert stalled
    for route in stalled:
        route.abort()
    p.unroute(pattern)
    ok("aborted and stalled local tiles, retry")
    for case in ["swap","invalid","future","foreign"]:
        x=deepcopy(get("/4927158/snapshot"))
        s=x["snapshot"]
        if case=="swap":
            s["coordinates"]={k:s["coordinates"][b] for k,b in [("lat","lon"),("lon","lat")]}
        elif case=="invalid":
            s["coordinates"]["lat"]=91
        elif case=="future":
            s["allowed_segments"][-1]["visible_at_utc"]="2099-01-01T00:00:00Z"
        else:
            s["note_id"]=5598799
        p.route("**/api/cases/4927158/snapshot",lambda r:r.fulfill(json=x),times=1)
        switch("4927158")
        expect(p.locator("main [role=alert]")).to_be_visible()
        assert not p.locator("article,aside,.survey").count()
        p.get_by_text("重新读取",exact=True).click()
        expect(desk).to_have_attribute("data-map","ready")
        ok(case+" rejected and recovered")
    p.route("**/visual-preview/*",lambda r:r.abort(),times=1)
    switch("CN-02")
    p.get_by_text("重新读取附件",exact=True).click()
    expect(p.locator(".vision img")).to_be_visible()
    p.add_init_script("delete SVGSVGElement.prototype.createSVGRect")
    p.reload(wait_until="networkidle")
    expect(desk).to_have_attribute("data-source","svg")
    ok("image unavailable retry and missing SVG renderer API fallback")


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    ap=ArgumentParser()
    ap.add_argument("--out",type=Path,default=ROOT/"artifacts/r17")
    ap.add_argument("--width",type=int,choices=[390,1280,1440])
    args=ap.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    verify()
    with local_server(),sync_playwright() as pw:
        browser=pw.chromium.launch()
        try:
            for w in ([args.width] if args.width else [1440,1280,390]):
                exercise(browser,w,args.out)
        except Exception:
            print("FAIL",w,flush=True)
            raise
        finally:
            browser.close()
    print("PASS R17 interaction and geometry suite")
