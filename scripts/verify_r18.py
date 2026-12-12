"""Real HTTP, SQLite and Chromium. No remote calls. Output always belongs to the current run."""
import json
import sqlite3
from pathlib import Path
from time import perf_counter
from argparse import ArgumentParser
from contextlib import closing
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from uuid import uuid4

from verify_r17 import local_server, ROOT, URL, expect, sync_playwright, FORBIDDEN
from browser_m1 import EXPECTED

CASES = dict(EXPECTED, **{"5598799-drill":"ASK", "5587611-drill":"WAIT"})
TABLES = ["review_runs","evidence_runs","action_runs","ranking_runs","t01_runs","t02_runs","t05_runs","assessment_streams"]


def save(path, data):
    path.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding="utf8")


def read_stream(base,case,folder):
    url = base+"api/cases/"+case+"/stream-assess"
    run = uuid4().hex
    rows,arrival,raw=[],[],bytearray()
    start=perf_counter()
    with urlopen(Request(url,headers={"X-Review-Run":run}),timeout=15) as r:
        assert r.headers.get_content_type()=="text/event-stream" and "no-store" in r.headers["Cache-Control"]
        assert r.headers.get("X-Accel-Buffering")=="no" and r.headers["X-Review-Run"]==run
        while line:=r.readline():
            raw.extend(line)
            if line.startswith(b"data: "):
                arrival.append(round(1000*(perf_counter()-start),3))
                rows.append(json.loads(line[6:]))
    prefix=folder/(case+("-proxy" if base==URL else "-direct"))
    prefix.with_suffix(".sse").write_bytes(raw)
    assert len(rows)==12 and [e["seq"] for e in rows]==list(range(1,13))
    assert arrival[-1]-arrival[0] > sum(e['elapsed_ms'] for e in rows[3::2])*0.5 and rows[-1]["reason"]==CASES[case]
    assert all(e["terminal"]==(i==11) and e["case_id"]==case and e["run_id"]==run and
               not e["network_calls"] for i,e in enumerate(rows))
    assert not any(x in raw.decode() for x in [*FORBIDDEN,"system_prompt","api_key","Cookie","Bearer ","wire_output"])
    assert [e["stage"] for e in rows[1::2]]==["snapshot","T01","T05","gate","rank","T04"]
    with urlopen(Request(url,headers={"Last-Event-ID":run+":5"})) as r:
        assert r.headers["X-Review-Replay"]=="1"
        assert [json.loads(l[6:]) for l in r if l.startswith(b"data: ")]==rows[5:]
    with urlopen(Request(url.replace("stream-assess","handoff"),headers={"X-Review-Run":run})) as r:
        view=json.load(r)
    with closing(sqlite3.connect(ROOT/"backend/audit.sqlite3")) as db:
        for table in TABLES:
            assert db.execute("select count(*) from "+table+" where run_id=?",(run,)).fetchone()==(1,)
        ev,body=db.execute("select events_json,view_json from assessment_streams where run_id=?",(run,)).fetchone()
        assert json.loads(ev)==rows and json.loads(body)==view
        data=db.execute("select state,input_fingerprint,draft_fingerprint,fixture_calls,network_calls,ranking_json "
                        "from review_runs join t02_runs using(run_id) join ranking_runs using(run_id) where run_id=?",(run,)).fetchone()
        assert data[:5]==(CASES[case],rows[-1]["input_fingerprint"],rows[-1]["draft_fingerprint"],rows[9]["fixture_calls"],0)
        assert json.loads(data[5])==view["plan"]["ranking"]
    assert rows[9]["fixture_calls"]==int(CASES[case]=="ASK")
    rank=rows[9]["ranking"]
    if CASES[case]=="ASK":
        assert rank["winner"]=="q_location" and len(rank["scores"])==1
        assert rank["scores"][0]["min_informative_gain"]==1 and not view["t02"]["sent"]
        if case=="5598799-drill":
            assert [(q["question_id"],q["min_informative_gain"]) for q in rank["diagnostic"]]==[("q_date",0)]
        for q in rank["scores"]+rank["diagnostic"]:
            assert q["fallback_safe"]
            for b in q["branch_matrix"]:
                expected=int(b["tier"]=="INFORMATIVE" and q["question_id"]=="q_location")
                assert b["remaining_cost"]==4-expected and b["gain"]==expected
                assert b["remaining_actions"]==(["L0","T","R"] if expected else ["L0","LN","T","R"])
    else:
        assert not rank and not view["plan"]["ranking"]["scores"]
    end=rows[1::2]
    print("PASS",prefix.name,CASES[case],end[3]["reason"],"first/last ms",arrival[0],arrival[-1],"calls", [e["fixture_calls"] for e in end])
    return dict(run=run,arrival_ms=arrival,steps_ms=[e["elapsed_ms"] for e in end],
                reasons=[e["reason"] for e in end],fixture_calls=[e["fixture_calls"] for e in end],
                actions=end[-1]["actions"],network_calls=0,sha=end[-1]["input_fingerprint"])


def http(folder):
    # Close the direct TCP response as soon as the first event arrives, before the remaining pulls.
    run=uuid4().hex
    url="http://127.0.0.1:8000/api/cases/CN-01/stream-assess"
    with urlopen(Request(url,headers={"X-Review-Run":run}),timeout=8) as r:
        assert r.readline().decode().strip()=="id: "+run+":1"
    records={case:read_stream(URL,case,folder) for case in CASES}
    records["direct"]=read_stream("http://127.0.0.1:8000/","5598799-drill",folder)
    for suffix,code in [("4927158-B/stream-assess",404),("4927158/stream-assess?cutoff=B",400)]:
        try:
            urlopen(URL+"api/cases/"+suffix)
            raise AssertionError("unexpected access")
        except HTTPError as e:
            assert e.code==code
    save(folder/"http.json",records)
    with closing(sqlite3.connect(ROOT/"backend/audit.sqlite3")) as db:
        assert db.execute("select count(*) from review_runs where run_id=?",(run,)).fetchone()==(0,)
        print("PASS TCP reader closed after first id; no audit for",run)
        assert not db.execute("pragma foreign_key_check").fetchall()
        assert db.execute("pragma integrity_check").fetchone()==("ok",)
    print("PASS SQLite 7+1, idempotent reconnect, scope boundaries")


def ui(browser,width,folder):
    size={"width":width,"height":940}
    ctx=browser.new_context(viewport=size,record_video_dir=folder,record_video_size=size,
                            locale="zh-CN",reduced_motion="reduce" if width==390 else "no-preference",
                            permissions=["clipboard-read","clipboard-write"])
    p=ctx.new_page()
    video=p.video
    p.set_default_timeout(9000)
    recent,errors,foreign,flows=[],[],[],[]
    def proxy(route):
        if not route.request.url.startswith(URL):
            foreign.append(route.request.url)
            route.abort()
        else:
            route.continue_()
    p.route("**/*",proxy)
    p.on("pageerror",lambda e:errors.append(str(e)))
    p.on("request",lambda r:recent.append(r.url))
    flow=p.locator(".flow")
    pipe=p.locator("aside .pipeline")
    def click(label):
        flow.get_by_text(label,exact=True).click()
    def shot(name,box=None):
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),name
        (box or p).screenshot(path=folder/f"{width}-{name}.png",animations="disabled")
    def switch(case):
        if width==390:
            p.get_by_label("切换案例").select_option(case)
        else:
            p.locator('button[data-id="'+case+'"]').click()
        expect(p.locator('article[data-note-id="'+case+'"]')).to_be_visible()
    def step(label):
        with p.expect_response(lambda r:r.url.endswith("/workflow") and r.request.method=="POST") as pending:
            click(label)
        w=pending.value.json()
        s=w["steps"][-1]["state"]
        expect(flow).to_have_attribute("data-version",str(s["version"]))
        assert s["asked_count"]==int(s["version"]>=2)
        return w
    def answer(label,kind,supp=False):
        if label:
            click(label)
        assert flow.locator("textarea").input_value()
        w=step("追加复核证据" if supp else "接收流程答复")
        t=w["steps"][-1]
        r=t["event"]["reply"]["result"]
        assert r["kind"]==kind and not r["in_denominator"] and r["network_calls"]==0,(kind,r["kind"])
        strong=kind in ["LOCATED","BOUNDED_NEGATIVE"]
        state=t["state"]
        assert state["total_cost"]==(3 if strong else 4) and not state["question_id"]
        expect(p.locator(".survey")).to_have_attribute("data-pending","L0,T,R" if strong else "L0,LN,T,R")
        expect(p.locator(".current-plan")).to_contain_text("成本 "+str(state["total_cost"]))
        expect(p.locator(".question")).to_have_count(0)
        if supp:
            assert state["withdrawn_action_ids"]==[w["steps"][-2]["state"]["priority_id"]]
            expect(flow.locator(".guard-result")).to_contain_text(state["withdrawn_action_ids"][0])
            expect(p.locator(".priority-pin")).to_have_count(0)
            expect(flow.locator(".restore")).to_be_visible()
        flows.append(dict(id=state["workflow_id"],case=state["note_id"],source=r["exclusion"],kind=kind,
                          fixture=r["fixture_calls"],cost=state["total_cost"],withdrawn=state["withdrawn_action_ids"],
                          pending=state["pending_actions"],used=state["asked_count"],hash=t["state_hash"]))
        print("PASS",width,state["note_id"],kind,state["total_cost"],state["withdrawn_action_ids"])
    try:
        p.goto(URL,wait_until="networkidle")
        assert not any("samples" in x or "reveal" in x for x in recent)
        expect(pipe.locator("[data-step]")).to_have_count(6)
        for case in ["5598799","CN-01"]:
            switch(case)
            if case=="5598799":
                expect(pipe).to_contain_text("RESPONDER_CAPABILITY_UNKNOWN")
                p.get_by_text("查看合格观察者演练",exact=True).click()
            q=p.locator(".question")
            expect(q).to_have_attribute("data-question","q_location")
            expect(pipe.locator("[data-step]")).to_have_count(6)
            expect(pipe).to_contain_text("ELIGIBLE")
            p.evaluate("window.scrollTo(0,0)")
            shot(case+"-desk")
            shot(case+"-pipeline",pipe)
            summary=pipe.locator("summary")
            summary.press("Enter")
            expect(pipe.locator(".gates")).not_to_be_visible()
            summary.press("Space")
            link=pipe.locator('[data-step="T01"] a').first
            link.press("Enter")
            expect(p.locator(".go-back")).to_be_visible()
            p.locator(".go-back").press("Space")
            expect(link).to_be_focused()
            for lang in ["zh","en","zh"]:
                if lang=="en" or q.locator("p[lang=en]:visible").count():
                    q.locator("summary").press("Enter")
                expect(q.locator("p[lang=en]:visible")).to_have_count(3 if lang=="en" else 0)
                expect(q.locator(".hint:visible")).to_have_count(2)
                expect(q).to_have_attribute("data-question","q_location")
                shot(case+"-"+lang,q)
            click("生成双语交接单")
            expect(flow.locator(".task-question")).to_be_visible()
            flow.locator(".language").first.click()
            expect(q.locator("p[lang=en]:visible")).to_have_count(3)
            expect(flow.locator(".task-question b")).to_have_text(q.locator("p[lang=en]").first.inner_text())
            q.locator("summary").press("Enter")
            expect(flow.locator(".task-question b")).to_have_text(q.locator("p:not([lang])").first.inner_text())
            pipe.locator("button").click()
            expect(p.locator('.rank-matrix[data-id="q_location"]')).to_be_visible()
            p.locator(".conditions").first.click()
            shot(case+"-matrix",p.locator(".ranking"))
            p.locator(".copy").click()
            expect(p.locator(".copy")).to_have_text("已复制")
            assert "q_date" not in p.evaluate("navigator.clipboard.readText()")
            for label,kind in [("准确定位","LOCATED"),("完整覆盖未见","BOUNDED_NEGATIVE"),("脚手架遮挡","PARTIAL"),(None,"WEAK_NEGATIVE")]:
                step("新建演练并锁定")
                step("模拟发问一次")
                expect(flow.locator(".choices")).to_be_visible()
                if not label:
                    flow.locator("textarea").fill("没找到")
                answer(label,kind)
                if kind=="LOCATED":
                    expect(p.locator(".priority-pin")).to_be_visible()
                    shot(case+"-point",p.locator(".survey"))
                    answer("错对象","WRONG_OBJECT",True)
                    shot(case+"-restore",flow)
                    click("生成双语交接单")
                    expect(flow.locator(".paper-info")).to_contain_text("WAIT")
                    expect(flow.locator(".task-question")).to_have_count(0)
                if kind=="BOUNDED_NEGATIVE":
                    answer("与首报冲突","CONFLICT",True)
                if kind=="PARTIAL":
                    shot(case+"-partial",flow)
        switch("5587611")
        expect(pipe).to_contain_text("HIGH_OBSTRUCTION_RISK")
        shot("blocked",pipe)
        switch("CN-02")
        expect(pipe).to_contain_text("VISUAL_CANDIDATE")
        expect(p.locator("aside")).to_have_attribute("data-state","DIRECT")
        if width==1440:
            faults(p,switch)
        assert not errors and not foreign,(errors,foreign)
        audit_drills(flows)
        save(folder/f"{width}-flows.json",flows)
    except Exception:
        p.screenshot(path=folder/f"{width}-failure.png")
        raise
    finally:
        ctx.close()
        Path(video.path()).rename(folder/f"{width}-{uuid4().hex[:6]}.webm")


def audit_drills(flows):
    with closing(sqlite3.connect(ROOT/"backend/audit.sqlite3")) as db:
        for uid in {x["id"] for x in flows}:
            source=[x for x in flows if x["id"]==uid]
            actual=db.execute("""select kind,source,included,fixture_calls,network_calls from workflow_events
                join reply_inputs using(reply_id) join t03_runs using(reply_id)
                join workflow_drafts using(event_id) where workflow_id=? order by version""",(uid,)).fetchall()
            assert actual==[(r["kind"],"INTERACTIVE_DRILL_REPLY",0,r["fixture"],0) for r in source]
            assert db.execute("select state_hash from workflow_states where workflow_id=?",(uid,)).fetchone()==(source[-1]["hash"],)
    print("PASS",len(flows),"T03 excluded + workflow final hashes")


def faults(p,switch):
    pattern="**/CN-01/stream-assess"
    # Split an actual response at every byte, including in multibyte Chinese matrix names.
    p.evaluate("""() => {
      const original=window.fetch;
      window.fetch=async (...args)=>{
        const res=await original(...args);
        if(!String(args[0]).endsWith('/CN-01/stream-assess')) return res;
        window.fetch=original;
        const b=new Uint8Array(await res.arrayBuffer());
        window.splitBytes=b.length;
        let i=0;
        return new Response(new ReadableStream({pull(c){
           if(i===b.length)c.close();else c.enqueue(b.subarray(i,++i));
        }}),{headers:res.headers});
      };
    }""")
    switch("CN-01")
    assert p.evaluate("window.splitBytes")>1000
    print("PASS actual SSE parsed at one-byte UTF-8 boundaries")
    for fault in ["elapsed_ms","seq","run_id","input_fingerprint","gain","missing","extra","invalid"]:
        def corrupt(rt):
            real=rt.fetch()
            frames=real.text().strip().split("\n\n")
            head,data=frames[9].split("data: ")
            row=json.loads(data)
            if fault=="elapsed_ms":
                row[fault]+=100
            elif fault in ["seq","run_id","input_fingerprint"]:
                row[fault]=row["seq"]-1 if fault=="seq" else "0"*32
            elif fault=="extra":
                row["unapproved"]=True
            elif fault!="invalid":
                matrix=row["ranking"]["scores"][0]["branch_matrix"]
                if fault=="gain":
                    matrix[0]["gain"]=99
                else:
                    matrix.pop()
            frames[9]=head+"data: "+("{" if fault=="invalid" else json.dumps(row,ensure_ascii=False))
            rt.fulfill(response=real,body="\n\n".join(frames)+"\n\n")
        p.route(pattern,corrupt,times=1)
        p.locator('button[data-id="CN-01"]').click()
        expect(p.locator("[role=alert]")).to_be_visible()
        expect(p.locator("aside,.question")).to_have_count(0)
        expect(p.locator(".raw-safe")).to_be_visible()
        print("PASS rejected",fault)
    def interrupt(rt):
        real=rt.fetch()
        rt.fulfill(response=real,body="\n\n".join(real.text().split("\n\n")[:4])+"\n\n")
    p.route(pattern,interrupt,times=1)
    switch("CN-01")
    expect(p.locator(".question")).to_be_visible()
    for cancel in [True,False]:
        pending=[]
        p.route(pattern,lambda rt:pending.append(rt),times=1)
        with p.expect_request(pattern):
            p.locator('button[data-id="CN-01"]').click()
        expect(p.locator(".raw-safe")).to_have_count(0)
        with p.expect_request("**/CN-02/snapshot") if not cancel else p.expect_event("requestfailed",predicate=lambda r:r.url.endswith("stream-assess")):
            if cancel:
                p.get_by_text("取消本轮核验",exact=True).click()
            else:
                p.locator('button[data-id="CN-02"]').click()
        if cancel:
            expect(p.locator(".raw-safe")).to_be_visible()
        else:
            expect(p.locator('article[data-note-id="CN-02"]')).to_be_visible()
        assert pending
        pending[0].abort()
    print("PASS reconnect, cancel and switch")


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    ap=ArgumentParser()
    ap.add_argument("--out",type=Path,default=ROOT/"artifacts/r18")
    ap.add_argument("--width",type=int,choices=[390,1280,1440])
    ap.add_argument("--http-only",action="store_true")
    args=ap.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    with local_server():
        http(args.out)
        if not args.http_only:
            with sync_playwright() as pw:
                browser=pw.chromium.launch()
                for width in ([args.width] if args.width else [1440,1280,390]):
                    ui(browser,width,args.out)
                browser.close()
    print("PASS R18")
