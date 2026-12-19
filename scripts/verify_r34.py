"""Run serially after a production build. Uses an isolated local DB and optional public OSM reads."""
import argparse
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from r20 import URL, expect, services, sync_playwright
from r20_browser import save


def check(browser, db, folder, width, live):
    folder.mkdir()
    size = {"width": width, "height": 940 if width > 500 else 844}
    ctx = browser.new_context(viewport=size, record_video_dir=folder, record_video_size=size,
                              locale="zh-CN", has_touch=width==390, reduced_motion="reduce" if width != 1440 else "no-preference")
    p = ctx.new_page()
    p.set_default_timeout(8500)
    L = p.locator
    errors, requests, tiles, flows, results = [], [], [], [], []
    p.on("pageerror", lambda err: errors.append(str(err)))
    p.on("request", lambda req: requests.append(req.url.split("/api/")[-1]) if "/api/" in req.url else None)

    def watch(response):
        if response.url.startswith("https://tile.openstreetmap.org/") and response.ok:
            tiles.append(response.status)
        if response.url.endswith("/workflow") and response.ok:
            flows.append(response)

    p.on("response", watch)
    if not live:
        p.route("https://**/*", lambda r: r.abort())
    p.add_init_script("""window.clicks=0;
        document.addEventListener('click',e=>{if(e.isTrusted)window.clicks++},true);
        const f=window.fetch.bind(window);
        window.fetch=async(...args)=>{
            const res=await f(...args);
            if(res.url.endsWith('/api/custom/review')) window.review=res.clone().text();
            return res
        }""")

    def now():
        return (time.perf_counter(), p.evaluate("window.clicks"))

    def record(name, start, n, **fields):
        end, clicks = now()
        row = dict(path=name, clicks=clicks-start[1], elapsed_ms=round((end-start[0])*1000), **fields)
        print(width, row, flush=True)
        results.append(row)
        assert row["clicks"] == n, row

    def snap(name, full=False):
        assert not errors, errors
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"), name
        p.screenshot(path=folder/(name+".png"), full_page=full, animations="disabled")

    def state(n):
        expect(L(".patrol button:enabled")).to_have_count(n)
        expect(L("aside .state small")).to_contain_text(str(n))
        expect(L(".survey")).to_have_attribute("data-map", "ready")
        actions = L(".patrol button:enabled").evaluate_all("els=>els.map(x=>x.dataset.action)")
        assert actions == L(".survey").get_attribute("data-pending").split(",")
        assert ("LN" in actions) == (L(".nearby-ring").first.get_attribute("stroke-dasharray") is None)

    def verify_flow(kinds, count):
        f = flows[-1].json()
        steps = f["steps"]
        expected = ["LOCK", "SIMULATE_SEND", "ANSWER"] + (["SUPPLEMENT"] if len(kinds)==2 else [])
        assert [s["event"]["command"]["action"] for s in steps] == expected
        assert [s["event"]["reply"]["result"]["kind"] for s in steps[2:]] == kinds
        assert [s["state"]["asked_count"] for s in steps] == [0]+[1]*(len(steps)-1)
        assert steps[-1]["state"]["total_cost"] == count
        assert steps[-1]["state"]["pending_actions"] == L(".survey").get_attribute("data-pending").split(",")
        uid = f["initial"]["workflow_id"]
        with closing(sqlite3.connect(db)) as con:
            rows = con.execute("SELECT event_json,draft_json FROM workflow_events JOIN workflow_drafts USING(event_id) WHERE workflow_id=? ORDER BY version",(uid,)).fetchall()
            assert [(json.loads(e),json.loads(d)) for e,d in rows]==[(s["event"],s["draft"]) for s in steps]
            assert json.loads(con.execute("SELECT state_json FROM workflow_states WHERE workflow_id=?",(uid,)).fetchone()[0])==steps[-1]["state"]
        save(folder/("-".join(kinds)+".json"),[dict(event=t["event"]["command"]["action"],version=t["state"]["version"],
             asked=t["state"]["asked_count"],reason=t["state"]["reason"],actions=t["state"]["pending_actions"],
             cost=t["state"]["total_cost"],withdrawn=len(t["state"]["withdrawn_action_ids"]),draft=t["draft_hash"]) for t in steps])
        print("PASS",width,kinds,"SQLite matches events, drafts and final state", flush=True)

    def go(case):
        start = now()
        if case == "new":
            L('header [data-go="new"]').click()
            L("dialog[open]").wait_for()
        else:
            L("[data-library]").click()
            L('.atlas-cases button[data-id="'+case+'"]').click()
            L('article[data-note-id="'+case+'"]').wait_for()
        record("enter-"+case, start, 1 if case=="new" else 2)

    def guide():
        L("[data-help]").focus()
        p.keyboard.press("Enter")
        L(".guide").wait_for()

    def button(title):
        return p.get_by_role("button",name=title,exact=True)

    try:
        start = time.perf_counter()
        p.goto(URL,wait_until="domcontentloaded")
        L('article[data-note-id="CN-01"]').wait_for()
        L(".try-reply").wait_for()
        expect(L(".survey")).to_have_attribute("data-sector","east")
        state(4)
        record("initial",(start,0),0)
        snap("home")
        # Timestamp the visible states at paint frequency. The locator's default
        # polling can skip several hundred ms of a correctly rendered pause.
        p.evaluate("""() => {
          window.paintTimes={};
          function tick(t) {
            const row=document.querySelector('.patrol [data-change="paused"],.patrol [data-change="restored"]');
            if (row?.getBoundingClientRect().height) window.paintTimes[row.dataset.change] ??= t;
            if (!window.paintTimes.restored) requestAnimationFrame(tick);
          }
          requestAnimationFrame(tick);
        }""")
        t = now()
        L('[data-scene=reverse]').click()
        p.wait_for_function("() => !!window.paintTimes.paused")
        L('[data-change=paused]').wait_for()
        paused = time.perf_counter()
        state(3)
        snap("paused")
        L('[data-change=restored]').wait_for()
        ms = round(1000*(time.perf_counter()-paused))
        state(4)
        p.wait_for_function("() => !!window.paintTimes.restored")
        paint=p.evaluate("Math.round(window.paintTimes.restored-window.paintTimes.paused)")
        record("reverse",t,1,hold_ms=ms,rendered_ms=paint)
        assert ms >= 1050 and len(flows)==4
        assert paint >= 1200
        verify_flow(["LOCATED","WRONG_OBJECT"],4)
        snap("restored")
        snap("restored-full",True)
        go("4927158")
        assert "东北" not in L("body").inner_text()
        t=now()
        L(".capsule button").click()
        expect(L(".capsule button")).to_have_text("揭晓后续记录")
        assert "东北" not in L("body").inner_text()
        assert not any(x.endswith("/reveal") for x in requests)
        mid=now()
        L(".capsule button").click()
        expect(L(".revealed-target")).to_contain_text("东北")
        expect(L(".survey")).to_have_attribute("data-sector","expanded")
        record("lock-reveal",t,2,lock_ms=round((mid[0]-t[0])*1000))
        ops=[x.split("/")[-1] for x in requests if x.endswith(("/assess","/lock","/reveal"))]
        assert ops==["assess","lock","reveal"],ops
        with closing(sqlite3.connect(db)) as con:
            assert con.execute("select count(*) from disclosures join assessment_locks using(lock_id)").fetchone()[0]>=1
        L(".survey[data-map=ready],.survey[data-map=failed]").wait_for()
        print("PASS",width,ops,"locked before reveal",len(tiles),"street tiles",flush=True)
        snap("revealed")
        snap("revealed-full",True)
        go("CN-25")
        expect(L(".compare-paths button")).to_have_count(3)
        expect(L(".compare-paths [data-winner=true]")).to_have_count(1)
        winner=L(".compare-paths [data-winner=true]").get_attribute("data-candidate")
        assert winner==L(".state[data-question]").get_attribute("data-question")
        print("PASS",width,winner,L(".compare-paths").inner_text().replace("\n"," "),flush=True)
        snap("compare")
        for opt in L(".compare-paths button").all():
            opt.tap() if width==390 else opt.click()
            assert opt.get_attribute("aria-pressed")=="true"
            assert L(".state[data-question]").get_attribute("data-question")==winner
        go("new")
        t=now()
        L("[data-example=works]").click()
        snap("input")
        started=time.perf_counter()
        button("开始核验").click()
        L(".live-draft").wait_for()
        record("example-and-review",t,2,review_ms=round((time.perf_counter()-started)*1000))
        raw=p.evaluate("window.review")
        frames=[json.loads(x[6:]) for x in raw.splitlines() if x]
        assert [r["stage"] for r in frames]==["start","snapshot","T01","T05","gate","rank","T04"]
        result=frames[-1]["data"]
        assert frames[4]["data"]["reason"]=="HIGH_OBSTRUCTION_RISK"
        assert result["receipt"]["input_fingerprint"]==L(".custom-scene article").get_attribute("data-fingerprint")
        with closing(sqlite3.connect(db.with_name(db.name+".custom.sqlite3"))) as con:
            row=con.execute("select receipt from custom_runs where id=?",(frames[0]["run"],)).fetchone()
            assert json.loads(row[0])==result["receipt"]
        # Opening the case library twice adds two real clicks. Work within each case stays unchanged.
        record("four-guide-walk-including-capture",(start,0),13)
        snap("custom",True)
        with p.expect_download() as ev:
            button("导出 Markdown").click()
        ev.value.save_as(folder/"handoff.md")
        assert (folder/"handoff.md").read_text("utf8")==result["zh"]["markdown"]
        print("PASS",width,"custom SSE SQLite Chinese export",flush=True)
        go("new")
        L("[data-example=last]").click()
        expect(L("dialog textarea")).to_have_value(frames[1]["data"]["segments"][0]["text"])
        L("dialog textarea").fill("行人过街点周围有施工围挡，原路口无法看全。")
        button("开始核验").click()
        expect(L(".source-live blockquote")).to_contain_text("无法看全")
        L(".live-draft").wait_for()
        go("new")
        L("[data-example=note]").click()
        expect(L("dialog input").first).to_have_value("5522687")
        snap("note")
        if live:
            button("开始核验").click()
            L(".live-draft,.edit-live[role=alert]").wait_for(timeout=14000)
            if L(".live-draft").count():
                expect(L("article h1")).to_contain_text("5522687")
                expect(L(".source-live blockquote")).to_contain_text("Crossing set back from junction")
                with p.expect_download() as ev:
                    button("导出 Markdown").click()
                ev.value.save_as(folder/"note-handoff.md")
                frames=[json.loads(x[6:]) for x in p.evaluate("window.review").splitlines() if x]
                assert (folder/"note-handoff.md").read_text("utf8")==frames[-1]["data"]["zh"]["markdown"]
                assert frames[1]["data"]["note_id"]==5522687
                L(".survey[data-map=ready],.survey[data-map=failed]").wait_for()
                print("PASS live public note and export",len(tiles),"tiles",flush=True)
            else:
                print("BLOCKED live public note",L(".edit-live[role=alert]").inner_text(),flush=True)
            snap("public-result",True)
        else:
            p.keyboard.press("Escape")
        go("CN-01")
        for key,kinds,count in [("locate",["LOCATED"],3),("blocked",["PARTIAL"],4)]:
            start=now()
            before=len(flows)
            L("[data-scene="+key+"]").click()
            expect(L(".flow")).to_have_attribute("data-phase","PRIORITIZED" if count==3 else "WAIT")
            expect(L(".try-reply")).to_have_attribute("aria-busy","false")
            state(count)
            assert len(flows)==before+3
            record(key,start,1)
            verify_flow(kinds,count)
            snap(key)
        L(".try-reply summary").click()
        L(".try-reply textarea").fill("我没有看到。")
        button("用这条回复新建演练").click()
        expect(L(".try-reply blockquote")).to_have_text("我没有看到。")
        state(4)
        for key in ("L0","LN","T","R"):
            card=L(".patrol [data-action="+key+"]")
            print("checking map",width,key,flush=True)
            p.mouse.move(0,0)
            card.scroll_into_view_if_needed()
            card.hover()
            expect(L(".survey")).to_have_attribute("data-task",key)
            card.focus()
            expect(L(".survey")).to_have_attribute("data-task",key)
            p.keyboard.press("Enter")
            expect(L(".map-tip")).to_be_visible()
            L("[data-map-task="+key+"]").click()
            expect(card).to_be_focused()
            if key=="LN":
                snap("link")
        # A duplicated action must not schedule a second simulated send.
        before=len(flows)
        L("[data-scene=reverse]").evaluate("(b)=>{b.click();b.click()}")
        L("[data-change=paused]").wait_for()
        button("停止").click()
        expect(L(".try-reply")).to_have_attribute("aria-busy","false")
        state(4)
        p.wait_for_timeout(1250)
        assert len(flows)==before+3
        button("读取演练记录").click()
        L("[data-change=paused]").wait_for()
        state(3)
        p.route("**/workflow",lambda r:r.abort(),times=1)
        L("[data-scene=locate]").click()
        expect(L(".try-reply")).to_contain_text("演练已停止")
        state(4)
        L("[data-scene=blocked]").click()
        expect(L(".flow")).to_have_attribute("data-phase","WAIT")
        before=len(flows)
        L("[data-scene=reverse]").click()
        L("[data-change=paused]").wait_for()
        go("CN-25")
        p.wait_for_timeout(1300)
        assert len(flows)==before+3
        expect(L("[data-change=paused]")).to_have_count(0)
        go("CN-01")
        # A delayed sample reply from the old case must be ignored.
        delayed=[]
        p.route("**/samples",lambda r:delayed.append(r),times=1)
        with p.expect_request("**/samples"):
            L("[data-scene=locate]").click()
        go("CN-25")
        delayed[0].continue_()
        p.wait_for_timeout(350)
        assert flows[-1].json()["steps"][-1]["state"]["phase"]=="AWAITING_REPLY"
        assert winner==L(".state[data-question]").get_attribute("data-question")
        go("CN-01")
        L("[data-scene=reverse]").click()
        L("[data-change=paused]").wait_for()
        before=len(flows)
        p.reload(wait_until="networkidle")
        p.wait_for_timeout(1250)
        assert len(flows)==before
        state(4)
        guide()
        L(".guide button").first.focus()
        p.keyboard.press("Enter")
        expect(L(".paths")).to_have_count(0)
        L(".guide-end button").click()
        p.reload(wait_until="networkidle")
        expect(L("[data-view-mode]")).to_have_attribute("data-view-mode","audit")
        button("直观模式").click()
        guide()
        expect(L(".paths")).to_have_count(0)
        L(".guide button").first.focus()
        p.keyboard.press("Space")
        p.keyboard.press("Tab")
        expect(L("[data-go=CN-01]")).to_be_focused()
        p.keyboard.press("Tab")
        p.keyboard.press("Enter")
        L(".capsule").wait_for()
        snap("keyboard")
        # Enter and space control locking, reveal, interactive replies and editable input.
        if width==1280:
            p.reload(wait_until="networkidle")
            L("[data-scene=reverse]").focus()
            p.keyboard.press("Enter")
            L("[data-change=paused]").wait_for()
            L("[data-change=restored]").wait_for()
            state(4)
            guide()
            L('[data-go="4927158"]').focus()
            p.keyboard.press("Enter")
            L(".capsule button").focus()
            p.keyboard.press("Space")
            expect(L(".capsule button")).to_have_text("揭晓后续记录")
            L(".capsule button").focus()
            p.keyboard.press("Enter")
            expect(L(".revealed-target")).to_contain_text("东北")
            guide()
            L("[data-go=CN-25]").focus()
            p.keyboard.press("Enter")
            L(".compare-paths button").last.focus()
            p.keyboard.press("Space")
            expect(L(".compare-paths button").last).to_have_attribute("aria-pressed","true")
            L("[data-go=new]").focus()
            p.keyboard.press("Enter")
            L("[data-example=works]").focus()
            p.keyboard.press("Space")
            button("开始核验").focus()
            p.keyboard.press("Enter")
            L(".live-draft").wait_for()
            print("PASS keyboard activation across four paths",flush=True)
        with closing(sqlite3.connect(db)) as con:
            assert not con.execute("select workflow_id from workflow_events where version=2 group by workflow_id having count(*)>1").fetchall()
        print("PASS",width,"map / keyboard / duplicates / abort / interruption / stale samples / reload / persistence", flush=True)
        assert not errors,errors
    except Exception:
        p.screenshot(path=folder/"failure.png",full_page=True)
        import traceback
        traceback.print_exc(file=__import__("sys").stdout)
        print("PAGE ERRORS",errors,flush=True)
        raise
    finally:
        save(folder/"times.json",results)
        vid=p.video
        ctx.close()
        Path(vid.path()).rename(folder/"walkthrough.webm")


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--live-osm",action="store_true",help="Read public street tiles and note 5522687 only at 1440")
    parser.add_argument("--width",type=int,choices=(1440,1280,390))
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    with services("offline") as db,sync_playwright() as pw:
        browser=pw.chromium.launch()
        print("Chromium",browser.version,flush=True)
        for w in ([args.width] if args.width else (1440,1280,390)):
            check(browser,db,args.out/str(w),w,args.live_osm and w==1440)
        browser.close()
