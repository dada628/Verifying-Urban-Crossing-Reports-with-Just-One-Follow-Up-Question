"""Hold the actual local module and tiles; never send requests outside loopback."""
from pathlib import Path
import argparse
import json
import os
import shutil
from time import monotonic
from urllib.parse import urlsplit

os.environ.setdefault("PLAYWRIGHT_NODEJS_PATH",shutil.which("node") or "node")
from playwright.sync_api import sync_playwright,expect
from verify_field_fallback import local_build


def exercise(browser,url,folder,mode,chunk):
    page=browser.new_page(viewport={"width":1280,"height":800},locale="zh-CN",reduced_motion="reduce")
    start=monotonic()
    state={"mode":mode,"events":[]}
    def mark(name):
        state["events"].append([name,round(monotonic()-start,3)])
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    waiting=[]
    target = chunk if mode=="module" else "survey-grid.svg"
    hold=True
    def route(r):
        if not r.request.url.startswith(url):
            return r.abort()
        if hold and urlsplit(r.request.url).path.endswith("/"+target):
            if not waiting:
                mark("held")
            waiting.append(r)
        else:
            r.continue_()
    page.route("**/*",route)
    f=page.locator
    area=f(".survey")
    try:
        page.goto(url,wait_until="domcontentloaded")
        f('article[data-note-id="CN-01"]').wait_for()
        f(".try-reply").wait_for()
        expect(area).to_have_attribute("data-sector","east")
        expect(area).to_have_attribute("data-pending","L0,LN,T,R")
        f(".schematic").wait_for(timeout=5000)
        mark("fallback")
        assert waiting, "expected a held request"
        assert state["events"][-1][1]-state["events"][0][1]<2.0, state
        page.screenshot(path=folder/(mode+"-fallback.png"))
        if mode=="zoom":
            f(".svg-zoom button").first.click()
            mark("user zoom")
        hold=False
        if mode=="switch":
            f("[data-library]").click()
            f('.atlas-cases [data-id="CN-02"]').click()
            f('article[data-note-id="CN-02"]').wait_for()
            mark("new case")
        for request in waiting:
            if mode=="reject":
                request.abort()
            else:
                request.continue_()
        mark("released")
        if mode=="reject":
            expect(area).to_have_attribute("data-map","failed")
            f(".map-key").get_by_role("button",name="重试底图").click()
            mark("manual retry")
        if mode=="zoom":
            expect(area).to_have_attribute("data-map","failed")
            expect(f(".schematic")).to_be_visible()
            f(".map-key").get_by_role("button",name="重试底图").click()
        expect(area).to_have_attribute("data-map","ready",timeout=5000)
        expect(f(".schematic")).to_have_count(0)
        expect(f(".metro-art")).to_be_visible()
        expect(f(".metro-art")).to_have_attribute("src","/campus-plan.svg" if mode=="switch" else "/metro-plan.svg")
        expect(f(".survey .leaflet-map-pane")).to_have_count(1)
        if mode=="switch":
            expect(f("aside")).to_have_attribute("data-state","DIRECT")
            expect(f(".metro-tag")).to_contain_text("高校北门")
        else:
            expect(area).to_have_attribute("data-pending","L0,LN,T,R")
            expect(area).to_have_attribute("data-sector","east")
            expect(f("aside")).to_have_attribute("data-state","ASK")
        assert not errors,errors
        mark("ready")
        state["passed"]=True
        print("PASS",mode,state["events"],flush=True)
    finally:
        state["errors"]=errors
        state["last"]=area.get_attribute("data-map",timeout=3000)
        (folder/(mode+".json")).write_text(json.dumps(state,indent=2),"utf8")
        page.screenshot(path=folder/(mode+"-result.png"))
        page.close()


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
    ap.add_argument("--engine",default="chromium",choices=["chromium","webkit","firefox"])
    ap.add_argument("out",type=Path)
    args=ap.parse_args()
    chunks=list((args.root/"frontend/.next/static/chunks").rglob("*.js"))
    [chunk]=[p.name for p in chunks if b"leaflet-control-zoom" in p.read_bytes()]
    out=args.out.resolve()
    out.mkdir(exist_ok=False,parents=True)
    with local_build(args.root,out,"offline") as (db,url),sync_playwright() as pw:
        browser=getattr(pw,args.engine).launch()
        for mode in ("grid","module","switch","zoom","reject"):
            exercise(browser,url,out,mode,chunk)
        browser.close()
    assert json.loads((out/"local-requests.json").read_text("utf8"))==[]
