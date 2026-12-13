"""Single-process end-to-end runner. Quarantines credentials, temporary DB and browser."""
import argparse
import sqlite3
from collections import Counter
from contextlib import contextmanager, closing
import json
from datetime import datetime
import os
from pathlib import Path
import random
import runpy
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import traceback
from urllib.parse import urlsplit

from r20_browser import (save, EXPECTED, URL, from_ui, from_db, from_sse, download, crosscheck,
                         lock, reveal, verify_gate, sandbox, click, expect)
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
os.environ.setdefault("PLAYWRIGHT_NODEJS_PATH",shutil.which("node") or "node")
DEV=runpy.run_path(str(ROOT/"scripts/dev"))
CASES=dict(EXPECTED,**{"5598799-drill":"ASK"})
EMPTY="""run_id cutoff_utc input_fingerprint draft_fingerprint rule_version actual_state reason_codes
pending_actions total_cost asked_count question_id branch_matrix evidence_refs elapsed_ms sqlite_consistency
sse_consistency export_consistency""".split()


def preflight():
    required=["OPENAI_API_KEY","OPENAI_BASE_URL","OPENAI_MODEL","OPENAI_VISION_MODEL"]
    missing=[x for x in required if not os.getenv(x,"").strip()]
    ep=urlsplit(os.getenv("OPENAI_BASE_URL",""))
    if ep.scheme!="https" or not ep.hostname or ep.username or ep.query or ep.fragment or ep.hostname in (
            "127.0.0.1","::1","localhost","example.invalid") or ep.hostname.endswith(".invalid"):
        missing.append("REMOTE_HTTPS_ENDPOINT")
    return dict(status="BLOCKED" if missing else "CONFIGURED",missing=missing,
                provider=ep.hostname if not missing else None,
                text_model_id=os.getenv("OPENAI_MODEL") if not missing else None,
                vision_model_id=os.getenv("OPENAI_VISION_MODEL") if not missing else None,
                structure=os.getenv("CROSSING_JSON_MODE","json_object"))


def sample(seed):
    pools=[[x for x in EXPECTED if x.startswith("CN-")==cn] for cn in (False,True)]
    rng=random.Random(seed)
    return dict(seed=seed,pools=pools,algorithm="Python random.Random(seed), choice in listed order per stratum",
                selected=[rng.choice(p) for p in pools])


def require_ports():
    for port in (3000,8000):
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1",port))==0:
                raise SystemExit(f"Port {port} busy; run workbench suites serially")


@contextmanager
def services(mode):
    require_ports()
    with TemporaryDirectory() as temp:
        db=Path(temp)/"audit.sqlite"
        env=dict(DEV["ENV"],CROSSING_MODEL_MODE=mode)
        if mode=="online":
            env.update({k:v for k,v in os.environ.items() if k.startswith("OPENAI_")})
        code=("from pathlib import Path;import sys,uvicorn;from backend import main;"
              "main.DATABASE=Path(sys.argv[1]);"
              "uvicorn.run(main.app,host='127.0.0.1',port=8000,log_level='warning',access_log=False)")
        api=subprocess.Popen([DEV["PY"],"-c",code,db],env=env)
        front=None
        try:
            DEV["ready"](api,"http://127.0.0.1:8000/api/health")
            front=DEV["launch"]([shutil.which("node"),DEV["NEXT"],"start","--hostname","127.0.0.1",
                                 "--port","3000"],ROOT/"frontend")
            for _ in range(100):
                try:
                    with socket.create_connection(("127.0.0.1",3000),timeout=.2):
                        break
                except OSError:
                    time.sleep(.15)
            yield db
        finally:
            for proc in (front,api):
                if proc and proc.poll() is None:
                    proc.terminate()
                    proc.wait(10)


def receipt(case,mode,cfg):
    note=case.removesuffix("-drill")
    tag="SYNTHETIC_DRILL" if case!=note else "DOMAIN_EXTENSION_DEMO" if note.startswith("CN-") else "OSM_BENCHMARK"
    return dict(dict.fromkeys(EMPTY),test_id=f"{mode}-{case}",case_id=case,note_id=note,source_tag=tag,
        mode_requested=mode,mode_effective=None,expected_state=CASES[case],status="BLOCKED",
        model_provider=cfg["provider"] if mode=="online" else None,
        text_model_id=cfg["text_model_id"] if mode=="online" else None,
        vision_model_id=cfg["vision_model_id"] if mode=="online" else None,
        fixture_calls=0,network_calls=0,repair_calls=0,fallback_reason=[],assertions=[],failure_diff=[])


def exercise(page,row,folder,db,width):
    case=row["case_id"]
    note=row["note_id"]
    checks=row["assertions"]
    row["stage"]="UI"
    start=time.perf_counter()
    if note!="4927158":
        if width==390:
            page.get_by_label("切换案例").select_option(note)
        else:
            page.locator(f'button[data-id="{note}"]').press("Enter")
    expect(page.locator("article")).to_have_attribute("data-note-id",note)
    if case!=note:
        click(page,"查看合格观察者演练")
        expect(page.locator(".question")).to_have_attribute("data-question","q_location")
    expect(page.locator("aside .pipeline [data-step]")).to_have_count(6)
    expect(page.locator(".survey")).to_have_attribute("data-map","ready")
    row["ui_ready_ms"]=round((time.perf_counter()-start)*1000,2)
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=folder/"desk.png",animations="disabled")
    if page.get_by_text("查看人工核验草稿",exact=True).count():
        click(page,"查看人工核验草稿")
    run,ui=from_ui(page)
    row.update(run_id=run,actual_state=ui["state"],input_fingerprint=ui["input_fingerprint"],
               draft_fingerprint=ui["draft_fingerprint"],cutoff_utc=ui["cutoff_utc"])
    row["stage"]="SQLite"
    data,stored,v=from_db(db,run)
    row["sqlite_consistency"]=data==ui
    row["stage"]="SSE"
    trace,events=from_sse(case,run,folder/"stream.sse")
    assert events==stored
    row["sse_consistency"]=trace==ui
    plan=v["plan"]
    q=v["handoff"]["question"]
    row.update(mode_effective=events[0]["adapter"],rule_version=plan["rule_version"],reason_codes=v["handoff"]["reason_codes"],
        pending_actions=events[-1]["actions"],total_cost=plan["total_cost"],asked_count=v["t02"]["gate"]["asked_count"],
        question_id=q["question_id"] if q else None,branch_matrix=events[9]["ranking"],
        evidence_refs=events[-1]["evidence_refs"],fixture_calls=sum(e["fixture_calls"] for e in events),
        network_calls=sum(e["network_calls"] for e in events),
        repair_calls=sum(int(a["repair"]) for e in events for a in e["attempts"]),
        fallback_reason=[e["fallback"] for e in events if e["fallback"]],
        elapsed_ms=round(sum(e["elapsed_ms"] for e in events),3),
        gate=v["t02"]["gate"]["reason"],visual=v["vision"]["reason"],
        stages=[dict(stage=e["stage"],status=e["status"],fixture=e["fixture_calls"],network=e["network_calls"],
                     ms=e["elapsed_ms"]) for e in events[1::2]])
    checks.extend(["six stages","8 SQLite receipts","cursor replay"])
    assert row["mode_effective"]==row["mode_requested"]
    assert row["source_tag"]==trace["source_tag"]
    if row["mode_requested"]=="offline":
        assert not row["network_calls"]
    else:
        assert events[3]["network_calls"] and not row["fixture_calls"]
        if v["proof"]["manual"] or (case=="CN-02" and (not events[5]["network_calls"] or not v["vision"]["output"])):
            row["degraded"]=True
    assert ui["state"]==row["expected_state"],(ui["state"],row["expected_state"])
    row["stage"]="rules"
    verify_gate(case,v,events)
    assert plan["total_cost"]==(1 if ui["state"]=="DIRECT" else 4)
    expect(page.locator(".survey")).to_have_attribute("data-pending",ui["pending_actions"])
    if case=="CN-01":
        expect(page.locator(".survey")).to_have_attribute("data-sector","east")
    checks.extend(["map actions","gate","state","budget","branch safety"])
    row["stage"]="export"
    dual=case=="4927158"
    if dual and row["mode_requested"]=="online":
        # Live A uses the submitted SSE parent. The separate R15 seal records historical replay.
        md=download(page,"base",folder,db)
        lock(page)
        historic=download(page,"locked",folder,db)
        assert historic["input_fingerprint"]==ui["input_fingerprint"]
    else:
        if dual:
            lock(page)
        md=download(page,"locked" if dual else "base",folder,db)
    ports=dict(ui=ui,sqlite=data,sse=trace,markdown=md)
    save(folder/"ports.json",ports)
    row["ports"]=ports
    row["export_consistency"]=md==ui
    crosscheck(ports)
    checks.append("4 sources x 9 fields, zh/en downloads")
    if dual:
        row["stage"]="reveal"
        reveal(page,folder,db)
        checks.append("authorized B diff, jump and downloads")
    if q:
        row["stage"]="sandbox"
        sandbox(page,folder)
        checks.append("reply withdrawal 4-3-4")
    row.update(stage="done",status="DEGRADED" if row.get("degraded") else "PASS")
    print(row["status"],case,width,row["run_id"],row["actual_state"],row["total_cost"],flush=True)


def stale_transfer(page,folder):
    def select(note):
        page.locator(f'button[data-id="{note}"]').press("Enter")
        expect(page.locator("article")).to_have_attribute("data-note-id",note)
        expect(page.locator("aside .pipeline [data-step]")).to_have_count(6)
    select("CN-02")
    path="**/CN-02/transfer"
    held=[]
    page.route(path,lambda r:held.append(r),times=1)
    with page.expect_request(path):
        click(page.locator('.transfer[data-scope="base"]'),"生成双语交接单")
    expect(page.locator('.transfer[data-scope="base"]')).to_have_attribute("aria-busy","true")
    with page.expect_event("requestfailed",predicate=lambda r:r.url.endswith("/CN-02/transfer")) as cancelled:
        select("5522687")
    held[0].abort()
    expect(page.locator(".paper-info")).to_have_count(0)
    assert from_ui(page)[1]["note_id"]=="5522687"
    page.reload(wait_until="domcontentloaded")
    expect(page.locator("article")).to_have_attribute("data-note-id","4927158")
    expect(page.locator("aside .pipeline [data-step]")).to_have_count(6)
    expect(page.locator(".paper-info")).to_have_count(0)
    save(folder/"stale.json",dict(pending="CN-02",cancel=cancelled.value.failure,
        newer="5522687",reload=from_ui(page)[1],old_papers=0))


def browser_run(browser,db,mode,cases,width,out,cfg):
    folder=out/f"{mode}-{width}"
    folder.mkdir()
    ctx=browser.new_context(viewport=dict(width=width,height=940),locale="zh-CN",reduced_motion="reduce",
        record_video_dir=str(folder),record_video_size=dict(width=width,height=940))
    page=ctx.new_page()
    page.set_default_timeout(14000)
    network=Counter()
    errors=[]
    page.on("pageerror",lambda e:errors.append(type(e).__name__))
    def route(r):
        path=r.request.url
        if path.startswith(URL):
            if "/visual-preview/" in path:
                network["image_preview"]+=1
            return r.continue_()
        network["tile_blocked" if "tile" in path else "external_blocked"]+=1
        r.abort()
    page.route("**/*",route)
    rows=[]
    try:
        opened=time.perf_counter()
        page.goto(URL,wait_until="domcontentloaded",timeout=30000)
        first_ms=round((time.perf_counter()-opened)*1000,2)
        for case in cases:
            work=folder/case
            work.mkdir()
            row=receipt(case,mode,cfg)
            rows.append(row)
            row.update(width=width,first_dom_ms=first_ms)
            try:
                exercise(page,row,work,db,width)
                if case==cases[-1] and len(cases)>1 and width==1440 and mode=="offline":
                    row["stage"]="transfer cancellation and refresh"
                    stale_transfer(page,folder)
                    row["assertions"].append(row["stage"])
                    row["stage"]="done"
                assert not errors,errors
            except Exception as exc:
                row.update(status="FAIL",failure_diff=[type(exc).__name__,str(exc)[:600] if mode=="offline" else row["stage"]])
                print("FAIL",case,width,row["stage"],row["failure_diff"],flush=True)
                if mode=="offline":
                    traceback.print_exc(limit=3)
                page.screenshot(path=work/"failure.png")
            save(work/"receipt.json",row)
    finally:
        video=page.video
        ctx.close()
        Path(video.path()).replace(folder/"interaction.webm")
        with closing(sqlite3.connect(db)) as con:
            records=con.execute("select events_json from assessment_streams").fetchall()
            assert con.execute("pragma integrity_check").fetchone()==("ok",)
        save(folder/"network.json",dict(network,remote_tiles_sent=0,commits_cumulative=len(records),
            fixture_calls_cumulative=sum(e["fixture_calls"] for r in records for e in json.loads(r[0])),
            network_calls_cumulative=sum(e["network_calls"] for r in records for e in json.loads(r[0]))))
    return rows


def summarize(rows,mode):
    group=[r for r in rows if r["mode_requested"]==mode and r["case_id"] in EXPECTED]
    counts=Counter(r["status"] for r in group)
    executed=len(group)-counts["BLOCKED"]
    return dict(planned=len(group),executed=executed,passed=counts["PASS"],failed=counts["FAIL"],
                degraded=counts["DEGRADED"],blocked=counts["BLOCKED"],
                pass_rate=counts["PASS"]/executed if executed else None)


def main():
    if not __debug__:
        raise SystemExit("Assertions required")
    ap=argparse.ArgumentParser()
    ap.add_argument("--m5",action="store_true")
    ap.add_argument("--mode",choices=["offline","online","both"],default="both")
    ap.add_argument("--case",choices=CASES)
    ap.add_argument("--width",type=int,choices=[1440,1280,390])
    ap.add_argument("--out",type=Path)
    ap.add_argument("--seed",type=int,default=20261213)
    ap.add_argument("--reuse-build",action="store_true")
    ap.add_argument("--faults",action="store_true")
    ap.add_argument("--git-export",action="store_true")
    ap.add_argument("--history",action="store_true",help="R04–R18 browser tests in the independent export only")
    args=ap.parse_args()
    os.chdir(ROOT)
    out=(args.out or ROOT/"artifacts"/datetime.now().strftime("m5-%Y%m%d-%H%M%S")).resolve()
    out.mkdir(parents=True,exist_ok=False)
    if args.git_export:
        from r20_export import exported
        return exported(out,args)
    if args.history:
        ap.error("--history requires --git-export")
    cfg=preflight()
    draw=sample(args.seed)
    save(out/"preflight.json",cfg)
    save(out/"draw.json",draw)
    cases=[args.case] if args.case else [*CASES]
    modes=["offline","online"] if args.mode=="both" else [args.mode]
    if args.faults:
        require_ports()
        DEV["run"](DEV["PY"],"-X","utf8","-m","scripts.check_r20_conflict")
        DEV["run"](sys.executable,"-X","utf8","scripts/verify_r19.py","--out",out/"faults")
    if not args.reuse_build and ("offline" in modes or cfg["status"]=="CONFIGURED"):
        require_ports()
        DEV["run"](shutil.which("node"),DEV["NEXT"],"build",cwd=ROOT/"frontend")
    rows=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        for mode in modes:
            if mode=="online" and cfg["status"]=="BLOCKED":
                for case in cases:
                    r=receipt(case,mode,cfg)
                    r.update(stage="preflight",failure_diff=cfg["missing"])
                    rows.append(r)
                    print("BLOCKED",mode,case,cfg["missing"])
                continue
            with services(mode) as db:
                widths=[args.width] if args.width else [1440,1280,390]
                for width in widths:
                    batch=browser_run(browser,db,mode,cases,width,out,cfg)
                    if width==widths[0]:
                        rows.extend(batch)
                    else:
                        for row in batch:
                            first=next(r for r in rows if r["test_id"]==row["test_id"])
                            if row["status"]!="PASS":
                                first["status"]="FAIL" if "FAIL" in [row["status"],first["status"]] else "DEGRADED"
                                first["failure_diff"].append([width,row["failure_diff"]])
        browser.close()
    save(out/"matrix.json",rows)
    save(out/"sample.json",dict(draw=draw,records=[{k:r.get(k) for k in (
        "case_id","mode_requested","run_id","input_fingerprint","status","ports")} for r in rows if r["case_id"] in draw["selected"]]))
    totals={m:summarize(rows,m) for m in modes}
    save(out/"summary.json",totals)
    print(totals,flush=True)
    report=["# 第20轮运行回执","","| 模式 | 案例 | 预期 | 实际 | 验收 | 工作量 | 网络请求 |",
            "|---|---|---|---|---|---|---|"]
    for r in rows:
        report.append("| "+" | ".join(str(r[x] if r[x] is not None else "—") for x in
                       ("mode_requested","case_id","expected_state","actual_state","status","total_cost","network_calls"))+" |")
    (out/"report.md").write_text("\n".join(report)+"\n","utf8",newline="\n")
    return 1 if any(r["status"] in ("FAIL","DEGRADED") for r in rows) else 2 if any(r["status"]=="BLOCKED" for r in rows) else 0
