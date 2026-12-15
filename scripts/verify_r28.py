"""Run serially against temporary databases. Opt in explicitly for official OSM and licensed media."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import time


from r20 import services,sync_playwright,URL,expect
from check_r17 import verify

TILES="https://tile.openstreetmap.org/**"
PHOTO="https://upload.wikimedia.org/wikipedia/commons/thumb/b/b3/Colourful_crossing.jpg/960px-Colourful_crossing.jpg"
SHA="90aaeb06656ef244a5730ef91ab63fe0d37670af118e41430f9cd1dfb652185e"
REPORT="路口过街设施旁有施工围挡，临时行人通道遮挡视线。原标注点的斑马线是否移位？"
NOTE="https://www.openstreetmap.org/note/5522687"


def exercise(browser,width,out,db,live,photo):
    screen={"width":width,"height":900 if width==390 else 1000}
    ctx=browser.new_context(viewport=screen,has_touch=width==390,reduced_motion="reduce",
                            record_video_dir=out,record_video_size=screen,locale="zh-CN")
    p=ctx.new_page()
    p.set_default_timeout(8500)
    failures,tiles,events=[],[],[]
    p.on("pageerror",lambda exc:failures.append(exc.stack or str(exc)))
    def watch(r):
        if r.url.startswith("https://tile.openstreetmap.org/") and r.status==200:
            tiles.append(r.status)
        if r.url.endswith("/api/custom/review"):
            events.append(r)
    p.on("response",watch)
    p.add_init_script("""const transport=window.fetch.bind(window);
        window.fetch=async(...args)=>{
          const response=await transport(...args);
          if(response.url.endsWith('/api/custom/review'))
            window.__review=response.clone().text().catch(()=>null);
          return response
        };""")
    def shot(name):
        p.wait_for_timeout(230)
        p.screenshot(path=out/(name+".png"),full_page=True,animations="disabled")
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),name
        assert p.evaluate("Array.from(document.querySelectorAll('dialog[open],.intake-body')).every(el=>el.scrollWidth<=el.clientWidth+1)"),name
    def click(text):
        p.get_by_role("button",name=text,exact=True).click()
    def open_drawer():
        p.locator(".intake-open").click()
        expect(p.locator("dialog")).to_be_visible()
    def ready():
        p.locator('.survey[data-map="ready"]').first.wait_for()
    def check(state,prefix):
        expect(p.locator(".custom-scene aside")).to_have_attribute("data-state",state)
        assert events[-1].ok
        raw=p.evaluate("window.__review")
        frames=[json.loads(x[6:]) for x in raw.splitlines() if x]
        assert [f["seq"] for f in frames]==list(range(7))
        assert [f["stage"] for f in frames]==["start","snapshot","T01","T05","gate","rank","T04"]
        assert len(set(f["run"] for f in frames))==1
        assert all(u["ms"]<=v["ms"] for u,v in zip(frames,frames[1:]))
        result={f["stage"]:f["data"] for f in frames[1:]}
        s,r,last=result["snapshot"],result["rank"],result["T04"]
        run=frames[0]["run"]
        with closing(sqlite3.connect(db.with_name(db.name+".custom.sqlite3"))) as con:
            actual=con.execute("select receipt from custom_runs where id=?",(run,)).fetchone()[0]
            assert json.loads(actual)==last["receipt"] and s["segments"][0]["text"] not in actual
        signed=dict(result,T04={key:last[key] for key in ("zh","en")})
        canonical=json.dumps(signed,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
        assert "sha256:"+hashlib.sha256(canonical).hexdigest()==last["receipt"]["digest"]
        assert p.locator("article").get_attribute("data-fingerprint")==s["input_fingerprint"]
        assert p.locator(".source-live blockquote").text_content()==s["segments"][0]["text"]
        assert p.locator(".live-draft [data-action]").evaluate_all("els=>els.map(e=>e.dataset.action)")==r["actions"]
        assert r["state"]==state and r["total_cost"]==len(r["actions"]) and r["calls"]==0 and not r["matrix"]
        assert last["receipt"]["actions"]==r["actions"] and last["receipt"]["input_fingerprint"]==s["input_fingerprint"]
        for lang,title in [("en","English"),("zh","中文")]:
            click(title)
            with p.expect_download() as download:
                click("导出 Markdown")
            dest=out/f"{prefix}-{lang}.md"
            download.value.save_as(dest)
            assert dest.read_text("utf8")==last[lang]["markdown"]
        with p.expect_download() as download:
            click("JSON")
        dest=out/f"{prefix}.json"
        download.value.save_as(dest)
        assert json.loads(dest.read_bytes())==result
        (out/f"{prefix}.sse").write_bytes(raw.encode("utf8"))
        print("PASS",width,prefix,run,state,r["actions"],s["input_fingerprint"],"SSE UI SQLite zh en JSON",flush=True)
        return result
    def pick_case(case):
        if width==390:
            p.get_by_label("切换案例").select_option(case)
        else:
            p.locator(f'nav [data-id="{case}"]').click()
    def grid():
        click("离线方位网格")
        p.locator('.survey[data-source="grid"][data-map="ready"]').wait_for()
    try:
        if not live:
            p.route("**/*",lambda r:r.continue_() if r.request.url.startswith(("http://127.0.0.1:","data:","blob:")) else r.abort())
        p.goto(URL)
        ready()
        assert not tiles and not p.locator(".extension-ring").count()
        open_drawer()
        p.keyboard.press("Escape")
        expect(p.locator("dialog")).to_have_count(0)
        if live:
            for idx,value in enumerate(("5522687",NOTE)):
                open_drawer()
                click("导入 OSM Note")
                p.locator("dialog input").fill(value)
                started=time.perf_counter()
                click("开始核验")
                result=check("DIRECT","number" if not idx else "url")
                assert result["snapshot"]["note_id"]==5522687
                p.locator('.survey[data-source="osm"][data-map="ready"]').wait_for()
                print("import through export + ready check (ms)",round((time.perf_counter()-started)*1000),
                      "tile timings (ms)",p.evaluate("performance.getEntriesByType('resource').filter(e=>e.name.startsWith('https://tile.openstreetmap.org/')).map(e=>Math.round(e.duration))"))
                assert tiles and p.locator(".osm").is_visible()
                p.evaluate("window.scrollTo(0,0)")
                shot("street"+str(idx))
                print("PASS real OSM",idx,"successful tile responses",len(tiles))
            p.locator('button[data-action="LN"]').click()
            grid()
            expect(p.locator(".survey")).to_have_attribute("data-task","LN")
            shot("grid")
            def interrupted(mode):
                pending=[]
                def block(route):
                    if mode=="stalled":pending.append(route)
                    else:route.abort()
                p.route(TILES,block)
                before=time.perf_counter()
                click("街道底图")
                p.wait_for_function('''()=>document.querySelector('.survey[data-source="svg"] .schematic')?.getBoundingClientRect().width>0''',timeout=2000)
                took=round((time.perf_counter()-before)*1000)
                print("fallback",mode,took,"ms",flush=True)
                assert took<2000
                shot(mode)
                for r in pending:r.abort()
                p.unroute(TILES,block)
                grid()
            interrupted("abort")
            interrupted("stalled")
            click("街道底图")
            p.locator('.survey[data-source="osm"][data-map="ready"]').wait_for()
            expect(p.locator(".survey")).to_have_attribute("data-task","LN")
            ctx.set_offline(True)
            start=time.perf_counter()
            p.locator(".schematic").wait_for(timeout=2000)
            print("PASS browser offline",round((time.perf_counter()-start)*1000),"ms")
            shot("disconnected")
            ctx.set_offline(False)
            grid()
            restart=time.perf_counter()
            click("街道底图")
            p.locator('.survey[data-source="osm"][data-map="ready"]').wait_for()
            print("PASS reconnect",round((time.perf_counter()-restart)*1000),"ms")
            grid()
        open_drawer()
        click("导入 OSM Note")
        p.locator("dialog input").fill("https://example.invalid/note/10")
        click("开始核验")
        expect(p.locator(".custom-scene [role=alert]")).to_contain_text("标准")
        assert not p.locator(".live-draft").count()
        open_drawer()
        p.locator("dialog textarea").fill(REPORT)
        p.locator("input[type=date]").first.fill("2021-09-30")
        y,x=p.locator(".pair input").all()
        y.fill("51.519058")
        x.fill("-0.132775")
        stage=p.locator("dialog .coordinate-map")
        p.locator('dialog .survey[data-map="ready"]').wait_for()
        stage.click(position={"x":100,"y":130})
        assert x.input_value()!="-0.132775"
        y.fill("51.519058")
        x.fill("-0.132775")
        shot("drawer")
        f=p.locator("input[type=file]")
        f.set_input_files({"name":"broken.png","mimeType":"image/png","buffer":b"not an image"})
        p.locator("dialog [role=alert]").wait_for()
        click("取消附件")
        if photo:
            f.set_input_files(photo)
            p.locator(".photo-fields img").wait_for()
            click("移除照片")
            f.set_input_files(photo)
            p.locator(".photo-fields input[type=date]").fill("2021-09-30")
            p.locator(".photo-fields input[type=checkbox]").check()
            shot("photo")
        click("开始核验")
        result=check("WAIT","manual")
        assert result["gate"]["reason"]=="HIGH_OBSTRUCTION_RISK"
        assert result["rank"]["actions"]==["L0","LN","T","R"]
        assert result["T05"]["candidate_count"]==0
        if photo:assert result["snapshot"]["photo"]["sha256"]==SHA
        p.evaluate("window.scrollTo(0,0)")
        shot("manual")
        for action in ("L0","LN","T","R"):
            p.locator('button[data-action="'+action+'"]').click()
            expect(p.locator(".survey")).to_have_attribute("data-task",action)
        click("返回原文 report ↗")
        expect(p.locator("#custom-original")).to_be_focused()
        p.locator(".source-live button").first.click()
        expect(p.locator(".map-label")).to_contain_text("o1")
        click("清除并返回")
        expect(p.locator("article")).to_have_attribute("data-note-id","4927158")
        assert REPORT not in p.content()
        delayed=[]
        p.route("**/api/custom/review",lambda r:delayed.append(r),times=1)
        open_drawer()
        p.locator("dialog textarea").fill("路口斑马线")
        p.locator("input[type=date]").first.fill("2021-09-30")
        p.locator(".pair input").first.fill("31")
        p.locator(".pair input").last.fill("121")
        click("开始核验")
        expect(p.locator(".custom-scene aside")).to_be_visible()
        expect(p.locator(".custom-scene [role=alert]")).to_have_count(0)
        assert delayed
        with p.expect_response(lambda response:response.request.method=="DELETE" and "/api/custom/" in response.url) as removal:
            click("取消核验")
        assert removal.value.ok
        expect(p.locator(".custom-scene [role=alert]")).to_contain_text("已取消")
        delayed.pop().abort()
        p.route("**/api/custom/review",lambda r:delayed.append(r),times=1)
        with p.expect_request("**/api/custom/review"):
            click("重试核验")
        pick_case("CN-02")
        expect(p.locator("article")).to_have_attribute("data-note-id","CN-02")
        assert delayed
        delayed[0].abort()
        assert not p.locator(".custom-scene").count() and not failures,failures
        with closing(sqlite3.connect(db.with_name(db.name+".custom.sqlite3"))) as con:
            assert not con.execute("SELECT COUNT(*) FROM custom_runs WHERE status='finished'").fetchone()[0]
        print("PASS",width,"keyboard, map pick, retry, clear, late switch, no overflow",flush=True)
    except Exception:
        p.screenshot(path=out/"failed.png",full_page=True)
        print("FAILED",width,failures,flush=True)
        raise
    finally:
        ctx.close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--history",action="store_true")
    parser.add_argument("--live-osm",action="store_true")
    parser.add_argument("--photo",type=Path)
    parser.add_argument("--width",type=int,choices=[1440,1280,390])
    arg=parser.parse_args()
    if not __debug__:raise SystemExit("Assertions required")
    arg.out.mkdir(parents=True,exist_ok=False)
    if arg.photo:
        assert hashlib.sha256(arg.photo.read_bytes()).hexdigest()==SHA
    verify()
    with services("offline") as db,sync_playwright() as pw:
        browser=pw.chromium.launch()
        print("Chromium",browser.version,flush=True)
        for w in ([arg.width] if arg.width else [1440,1280,390]):
            folder=arg.out/str(w)
            folder.mkdir()
            exercise(browser,w,folder,db,arg.live_osm and w==1440,arg.photo)
        if arg.history:
            from verify_r17 import exercise as historical
            legacy=arg.out/"history"
            legacy.mkdir()
            for width in (1440,1280,390):
                historical(browser,width,legacy)
        browser.close()


if __name__=="__main__":
    main()
