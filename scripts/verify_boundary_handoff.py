"""Replay the same report locally with an exact offset, an open bound and a failed request."""
import argparse
import json
import os
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3

from playwright.sync_api import expect, sync_playwright
from verify_field_fallback import local_build

ROOT=Path(__file__).resolve().parents[1]
POINT="斑马线偏离路口，离原标注点30米"
ALL=["L0","LN","T","R"]


def exercise(b,db,url,out,w):
    d=out/str(w)
    d.mkdir()
    size=dict(width=w,height=844 if w<500 else 940)
    ctx=b.new_context(locale="zh-CN",reduced_motion="reduce",viewport=size,
        has_touch=w<500,service_workers="block",record_video_dir=d,record_video_size=size)
    errors=[]
    ctx.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url) else r.abort())
    p=ctx.new_page()
    p.on("pageerror",lambda err:errors.append(str(err)))
    p.set_default_timeout(11000)
    p.add_init_script("""const f=window.fetch.bind(window);window.fetch=async(...args)=>{
        const res=await f(...args);
        if(res.url.endsWith('/api/custom/review'))window.customRecord=res.clone().text();
        return res}""")
    result=[]
    try:
        p.goto(url,wait_until="domcontentloaded")
        L=p.locator
        L(".try-reply").wait_for()
        L(".why-link").click()
        why=L(".reason-sheet")
        expect(why).to_contain_text("演练另有到场记录")
        expect(why).to_contain_text("标注点以东30 米内")
        expect(why).to_contain_text("只凭留言")
        p.screenshot(path=d/"eligibility.png")
        p.keyboard.press("Escape")
        expect(why).to_have_count(0)
        L("[data-go=new]").click()
        for label,raw,pending,mode in [
            ("exact",POINT+"。",["LN"],"offline"),
            ("beyond",POINT+"以外。",ALL,"offline"),
            ("failed",POINT+"。",ALL,"manual")]:
            if result:
                L(".edit-live button").first.click()
            L("[data-example=works]").click()
            L(".intake textarea").fill(raw)
            consent=L("[data-consent=model]")
            assert not consent.is_checked()
            if mode=="manual":
                consent.check()
            p.evaluate("window.customRecord=null")
            L(".intake button[type=submit]").click()
            L(".live-draft").wait_for()
            banner=L(".model-record")
            expect(banner).to_have_attribute("data-mode",mode)
            frames=[json.loads(line[6:]) for line in p.evaluate("window.customRecord").splitlines()
                    if line.startswith("data: ")]
            assert [f["seq"] for f in frames]==list(range(7)) and frames[-1]["stage"]=="T04"
            rec=frames[-1]["data"]["receipt"]
            state="WAIT" if pending==ALL else "DIRECT"
            assert rec["state"]==state and rec["actions"]==pending and rec["total_cost"]==len(pending)
            assert rec["calls"]==0 and rec.get("asked_count",0)==0
            assert frames[4]["data"]["asked_count"]==0 and not frames[5]["data"]["matrix"]
            calls=[m["task"] for m in rec["model"]["attempts"]]
            assert calls==(["T01","T01"] if mode=="manual" else [])
            with closing(sqlite3.connect(db.with_name(db.name+".custom.sqlite3"))) as cx:
                s,data=cx.execute("select status,receipt from custom_runs where id=?",(rec["run"],)).fetchone()
            assert s=="finished" and json.loads(data)==rec
            if mode=="manual":
                assert frames[2]["data"]["manual"]
                assert rec["model"]["reason"]=="MODEL_INVALID_OUTPUT_EXHAUSTED"
                opener=banner.get_by_role("button",name="查看人工核验草稿")
            else:
                opener=p.get_by_role("button",name="查看现场核验单",exact=True)
            opener.focus()
            p.screenshot(path=d/(label+"-entry.png"))
            opener.tap() if w<500 else opener.press("Enter")
            expect(L(".sheet-preview")).to_be_visible()
            expect(L(".sheet-preview")).to_contain_text(raw)
            for item in frames[-1]["data"]["zh"]["tasks"]:
                expect(L(".sheet-preview")).to_contain_text(item["text"])
            if "LN" in pending:
                expect(L(".sheet-preview")).to_contain_text("先复核坐标")
            assert not errors and p.evaluate("document.documentElement.scrollWidth<=innerWidth")
            p.screenshot(path=d/(label+"-draft.png"))
            with p.expect_download() as download:
                L(".sheet-preview .primary-live").click()
            saved=Path(download.value.path()).read_text("utf-8")
            assert saved==frames[-1]["data"]["zh"]["markdown"] and raw in saved
            L(".sheet-preview").get_by_role("button",name="关闭预览").click()
            expect(L(".sheet-preview")).to_have_count(0)
            result.append(dict(width=w,scenario=label,report=raw,mode=mode,state=state,tasks=pending,
                calls=calls,reason=rec["model"]["reason"],gate=rec["gate"],db_match=True,export_match=True))
            print("PASS",w,label,state,pending,calls,flush=True)
        return result
    except Exception:
        p.screenshot(path=d/"failure.png",full_page=True)
        raise
    finally:
        video=p.video
        ctx.close()
        Path(video.path()).rename(d/"actions.webm")


if __name__=="__main__":
    if not __debug__: raise RuntimeError("Assertions required")
    os.environ.setdefault("PLAYWRIGHT_NODEJS_PATH",shutil.which("node") or "node")
    ap=argparse.ArgumentParser()
    ap.add_argument("out",type=Path)
    out=ap.parse_args().out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    with local_build(ROOT,out,"intake") as (db,url), sync_playwright() as pw:
        b=pw.chromium.launch()
        trace=[item for w in (1440,1280,390) for item in exercise(b,db,url,out,w)]
        b.close()
    wire=json.loads((out/"local-requests.json").read_text("utf8"))
    assert wire==["T01"]*6 and wire==[task for item in trace for task in item["calls"]]
    (out/"receipt.json").write_text(json.dumps(trace,ensure_ascii=False,indent=2),"utf-8")
    print("PASS 9 handoffs; 6 local T01 HTTP; 0 T02; no remote calls.")
