"""Compare four independently read artifacts from the same completed assessment."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen
from playwright.sync_api import expect
from browser_m1 import URL, FORBIDDEN, EXPECTED

FIELDS=("note_id","cutoff_utc","source_tag","input_fingerprint","draft_fingerprint",
        "state","pending_actions","total_cost","evidence_refs")
TABLES=("review_runs","evidence_runs","action_runs","ranking_runs","t01_runs","t02_runs","t05_runs","assessment_streams")


def save(file, value):
    file.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n","utf8",newline="\n")


def markdown(text):
    lines=text.split("\n")[-10:-1]
    pairs=dict(s.strip().split(" = ",1) for s in lines)
    assert tuple(pairs)==FIELDS
    return pairs


def crosscheck(ports):
    for key in FIELDS:
        values={k:v[key] for k,v in ports.items()}
        assert len(set(values.values()))==1,(key,values)


def from_ui(page):
    trace=page.locator("aside .draft details.trace")
    trace.locator("summary").press("Enter")
    def value(key):
        return trace.locator(f'[data-audit="{key}"]').inner_text()
    actions=page.locator(".unit[data-action]").evaluate_all("xs=>xs.map(x=>x.dataset.action)")
    refs=page.locator(".draft .refs a").all_inner_texts()
    data=dict(note_id=page.locator("article").get_attribute("data-note-id"),cutoff_utc=value("cutoff"),
              source_tag=value("source"),input_fingerprint=value("input"),draft_fingerprint=value("draft"),
              state=page.locator("aside").get_attribute("data-state"),pending_actions=",".join(actions),
              total_cost=page.locator(".ledger h2 b").inner_text(),evidence_refs=",".join(refs))
    run=value("run")
    trace.locator("summary").press("Enter")
    return run,data


def from_db(db,run):
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as con:
        for table in TABLES:
            assert con.execute(f"select count(*) from {table} where run_id=?",(run,)).fetchone()==(1,),table
        fields=con.execute("""select note_id,cutoff_utc,source_tag,input_fingerprint,draft_fingerprint,
               state,total_cost,decision_json,draft_json,events_json,view_json,plan_json,receipt_json,
               ranking_json,proof_json,model_mode from review_runs join evidence_runs using(run_id)
               join action_runs using(run_id) join assessment_streams using(run_id) join t02_runs using(run_id)
               join ranking_runs using(run_id) where run_id=?""",(run,)).fetchone()
    d,h,events,view,plan,receipt,rank,proof=map(json.loads,fields[7:15])
    assert receipt.pop("run_id")==run and receipt==view["t02"]
    assert view["handoff"]==h and view["plan"]==plan and rank==plan["ranking"] and proof==view["proof"]
    assert d["pending_actions"]==proof["pending_actions"] and fields[-1]==view["mode"]
    data=dict(zip(FIELDS[:6],map(str,fields[:6])))
    data.update(total_cost=str(fields[6]),pending_actions=",".join(d["pending_actions"]),
                evidence_refs=",".join(h["evidence"]+h["visual_evidence"]))
    return data,events,view


def from_sse(case,run,file):
    req=Request(URL+"api/cases/"+case+"/stream-assess",headers={"X-Review-Run":run})
    with urlopen(req,timeout=12) as res:
        assert res.headers["X-Review-Replay"]=="1"
        raw=res.read()
    assert not any(x in raw.decode() for x in [*FORBIDDEN,"Cookie","Bearer ","system_prompt","wire_output"])
    file.write_bytes(raw)
    rows=[json.loads(l[6:]) for l in raw.splitlines() if l.startswith(b"data: ")]
    assert len(rows)==12 and [x["seq"] for x in rows]==list(range(1,13))
    assert [e["stage"] for e in rows[1::2]]==["snapshot","T01","T05","gate","rank","T04"]
    end=rows[-1]
    assert end["terminal"] and end["status"]=="completed"
    assert all(x["case_id"]==case and x["run_id"]==run for x in rows)
    assert all(x["input_fingerprint"]==end["input_fingerprint"] and x["cutoff_utc"]==end["cutoff_utc"]
               and x["source"]==end["source"] for x in rows[1:])
    return dict(note_id=end["case_id"].removesuffix("-drill"),cutoff_utc=end["cutoff_utc"],source_tag=end["source"],
                input_fingerprint=end["input_fingerprint"],draft_fingerprint=end["draft_fingerprint"],
                state=end["reason"],pending_actions=",".join(end["actions"]),total_cost=str(end["total_cost"]),
                evidence_refs=",".join(end["evidence_refs"])),rows


def click(parent,label):
    parent.get_by_text(label,exact=True).click()


def download(page,scope,out,db):
    box=page.locator(f'.transfer[data-scope="{scope}"]')
    def post(text):
        with page.expect_response(lambda r:r.url.endswith("/transfer")) as reply:
            click(box,text)
        assert reply.value.ok
        expect(box).to_have_attribute("aria-busy","false")
        return reply.value.json()
    preview=post("生成双语交接单")
    confirmed=preview if preview["zh"]["confirmed"] else post("确认草稿")
    result=[]
    for lang in ("zh","en"):
        if lang=="en":
            click(box,"English")
        sheet=confirmed[lang]
        assert sheet["confirmed"]
        expect(box).to_contain_text(sheet["handoff"]["target"])
        for fmt,button in (("md","Markdown"),("json","JSON")):
            with page.expect_download() as d:
                assert post(button)==confirmed
            path=out/f"{scope}-{lang}.{fmt}"
            d.value.save_as(path)
            raw=path.read_text("utf8")
            if fmt=="md":
                assert raw==confirmed["markdown_"+lang] and "q_date" not in raw
                result.append(markdown(raw))
            else:
                assert json.loads(raw)==sheet
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    click(box,"中文")
    with closing(sqlite3.connect(db)) as con:
        doc=con.execute("""select v.document from transfer_versions v join transfer_exports e
           using(session_id,origin,revision,confirmed) where v.digest=?""",(confirmed["digest"],)).fetchone()
        assert doc and json.loads(doc[0])==confirmed
    assert result[0]==result[1]
    return result[0]


def lock(page):
    disc=page.locator(".disclosure")
    click(disc,"审阅首判")
    disc.locator("textarea").fill("核对标注点及相邻区域")
    click(disc,"保存新版本")
    click(disc,"锁定首判")
    expect(disc.locator(".receipt")).to_be_visible()
    assert not any(x in page.content() for x in FORBIDDEN)
    assert not page.locator(".comparison,.extension-ring").count()


def reveal(page,out,db):
    with page.expect_response(lambda r:r.url.endswith("/reveal")) as event:
        click(page.locator(".disclosure"),"揭晓历史")
    obj=event.value.json()
    a,b=obj["original"],obj["later"]
    expect(page.locator(".extension-ring")).to_be_visible()
    assert obj["diff"]["after_cost"]==obj["diff"]["before_cost"]==4
    assert a["packet"]["review"]["cutoff_utc"]<b["packet"]["review"]["cutoff_utc"]
    assert a["packet"]["review"]["input_fingerprint"]!=b["packet"]["review"]["input_fingerprint"]
    page.locator('.draft .refs a[href="#B-b2"]').press("Enter")
    expect(page.locator("#later-b2")).to_be_focused()
    page.locator(".go-back").press("Space")
    page.screenshot(path=out/"B.png")
    result=download(page,"later",out,db)
    assert result["input_fingerprint"]==b["packet"]["review"]["input_fingerprint"]
    assert result["state"]=="WAIT" and result["cutoff_utc"]==b["packet"]["review"]["cutoff_utc"]
    assert result["evidence_refs"]=="n1,n2,b2,b3a,b3"
    with closing(sqlite3.connect(db)) as con:
        row=con.execute("select document from disclosures where lock_id=?",(obj["receipt"]["lock_id"],)).fetchone()
        assert row and result["input_fingerprint"] in row[0]
    save(out/"diff.json",dict(before=a["packet"]["review"]["input_fingerprint"],after=result,
                               changes=obj["diff"]["changes"],channel="authorized_history"))


def verify_gate(case,v,events):
    gate=v["t02"]["gate"]
    rank=events[9]["ranking"]
    assert not v["t02"]["sent"] and gate["asked_count"]==0
    if case=="5598799":
        assert gate["reason"]=="RESPONDER_CAPABILITY_UNKNOWN"
    if case=="5587611":
        assert gate["reason"]=="HIGH_OBSTRUCTION_RISK"
    if case=="CN-02":
        assert v["vision"]["output"] and all(x["source_level"]=="VISUAL_CANDIDATE" for x in v["vision"]["output"]["visual_cues"])
    if case=="CN-01":
        assert gate["sector"]=="east" and gate["radius_m"]==30
        assert set(v["proof"]["support_refs"])>={"o2","o3"}
    if v["handoff"]["state"]!="ASK":
        assert rank is None and not events[9]["network_calls"] and not events[9]["fixture_calls"]
        return
    assert rank["winner"]==v["handoff"]["question"]["question_id"]=="q_location"
    score=next(s for s in rank["scores"] if s["question_id"]==rank["winner"])
    assert score["min_informative_gain"]==1 and score["fallback_safe"]
    if case=="5598799-drill":
        assert [(q["question_id"],q["min_informative_gain"]) for q in rank["diagnostic"]]==[("q_date",0)]
    for b in score["branch_matrix"]:
        yes=b["tier"]=="INFORMATIVE"
        assert b["gain"]==int(yes) and b["remaining_cost"]==4-int(yes)
        assert b["remaining_actions"]==(["L0","T","R"] if yes else ["L0","LN","T","R"])


def sandbox(page,out):
    flow=page.locator(".flow")
    q=page.locator(".question")
    expect(q).to_have_attribute("data-question","q_location")
    for i in [3,0]:
        q.locator("summary").press("Enter")
        expect(q.locator("p[lang=en]:visible")).to_have_count(i)
        expect(q.locator(".hint:visible")).to_have_count(2)
    def step(label):
        with page.expect_response(lambda r:r.url.endswith("/workflow")) as response:
            click(flow,label)
        w=response.value.json()["steps"]
        state=w[-1]["state"]
        expect(flow).to_have_attribute("data-version",str(state["version"]))
        assert state["asked_count"]==int(state["version"]>=2)
        return w
    facts=[]
    for label,kind,extra in [("准确定位","LOCATED",("错对象","WRONG_OBJECT")),
                             ("完整覆盖未见","BOUNDED_NEGATIVE",("与首报冲突","CONFLICT")),
                             ("脚手架遮挡","PARTIAL",None)]:
        step("新建演练并锁定")
        step("模拟发问一次")
        for i,(btn,expected) in enumerate([(label,kind)]+([extra] if extra else [])):
            click(flow,btn)
            steps=step("追加复核证据" if i else "接收流程答复")
            s=steps[-1]["state"]
            r=steps[-1]["event"]["reply"]["result"]
            assert r["kind"]==expected and not r["in_denominator"] and not r["network_calls"]
            strong=expected in ("LOCATED","BOUNDED_NEGATIVE")
            assert s["total_cost"]==(3 if strong else 4) and not s["question_id"]
            expect(page.locator(".survey")).to_have_attribute("data-pending","L0,T,R" if strong else "L0,LN,T,R")
            if i:
                assert s["withdrawn_action_ids"]==[steps[-2]["state"]["priority_id"]]
                expect(page.locator(".priority-pin")).to_have_count(0)
                click(flow,"生成双语交接单")
                expect(flow.locator(".paper-info")).to_contain_text("WAIT")
            facts.append(dict(kind=expected,fixture_calls=r["fixture_calls"],state=s))
            page.screenshot(path=out/(expected+".png"))
    save(out/"sandbox.json",facts)
