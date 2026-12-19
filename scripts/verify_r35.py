"""Loopback only. Run serially after build with the repository's browser venv."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
from contextlib import closing

from r20 import DEV, URL, services, sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.append(str(ROOT/"backend/.venv/Lib/site-packages") if os.name=="nt"
                else str(next((ROOT/"backend/.venv/lib").glob("python*/site-packages"))))
from backend.tests.custom_provider import provider,raster


def check(browser, db, out, width, server):
    out.mkdir()
    size=dict(width=width,height=920 if width>500 else 844)
    ctx=browser.new_context(viewport=size, record_video_dir=out,record_video_size=size,
        has_touch=width==390, reduced_motion="reduce",locale="zh-CN")
    p=ctx.new_page()
    p.set_default_timeout(7500)
    L=p.locator
    errors=[]
    p.on("pageerror",lambda e:errors.append(str(e)))
    p.route("https://**/*",lambda r:r.abort())
    p.add_init_script("""const old=window.fetch.bind(window);window.fetch=async(...args)=>{
        const res=await old(...args);
        if(res.url.endsWith('/api/custom/review'))window.frames35=res.clone().text();
        return res}""")
    try:
        p.goto(URL,wait_until="domcontentloaded")
        L('article[data-note-id="CN-01"]').wait_for()
        L(".try-reply").wait_for()
        for mode,faults,expected in [("local",[],["T01","T05"]),("manual",["bad","bad"],["T01","T01"]),
                                     ("text_only",["normal","level"],["T01","T05"]),("offline",[],[])]:
            if mode=="local":
                L("[data-go=new]").click()
            else:
                L(".edit-live button").first.click()
            L("[data-example=works]").click()
            L("input[type=file]").set_input_files(dict(name="synthetic.jpg",mimeType="image/jpeg",buffer=raster()))
            L(".photo-fields input[type=date]").fill("2026-12-09")
            L(".photo-fields input[type=checkbox]").check()
            assert not L("[data-consent=model]").is_checked()
            if mode!="offline":
                L("[data-consent=model]").check()
            before=len(server.hits)
            server.faults=faults.copy()
            L("button[type=submit]").click()
            L(".live-draft").wait_for()
            banner=L(".model-record")
            expect(banner).to_have_attribute("data-mode",mode)
            assert L(".mode-indicator").inner_text().strip()==banner.locator("b").inner_text()
            if faults:
                banner.locator("button").click()
                expect(L(".live-draft")).to_be_focused()
            frames=[json.loads(x[6:]) for x in p.evaluate("window.frames35").strip().split("\n\n")]
            assert [f["seq"] for f in frames]==list(range(7))
            receipt=frames[-1]["data"]["receipt"]
            with closing(sqlite3.connect(db.with_name(db.name+".custom.sqlite3"))) as c:
                assert receipt==json.loads(c.execute("SELECT receipt FROM custom_runs WHERE id=?",(receipt["run"],)).fetchone()[0])
            assert server.hits[before:]==expected==[a["task"] for a in receipt["model"]["attempts"]]
            assert receipt["model"]==frames[3]["data"]["model"] and receipt["state"]=="WAIT"
            assert receipt["actions"]==["L0","LN","T","R"] and receipt["calls"]==0
            with p.expect_download() as download:
                p.get_by_role("button",name="导出 Markdown",exact=True).click()
            sheet=Path(download.value.path()).read_text("utf8")
            assert sheet==frames[-1]["data"]["zh"]["markdown"] and "base64" not in sheet
            assert not errors and p.evaluate("document.documentElement.scrollWidth<=innerWidth")
            (out/f"{mode}.json").write_text(json.dumps(receipt,indent=2),encoding="utf8")
            banner.scroll_into_view_if_needed()
            p.screenshot(path=out/f"{mode}.png",full_page=True)
            print("PASS",width,mode,expected,receipt["model"]["reason"],flush=True)
    except Exception:
        p.screenshot(path=out/"failure.png",full_page=True)
        raise
    finally:
        vid=p.video
        ctx.close()
        Path(vid.path()).rename(out/"review.webm")


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    args.out.mkdir(parents=True)
    with provider() as server:
        for k in list(os.environ):
            if k.startswith("OPENAI_"):
                del os.environ[k]
        os.environ.update(server.config)
        DEV["ENV"].update({k:v for k,v in server.config.items() if k.startswith("CROSSING_")})
        with services("online") as db,sync_playwright() as pw:
            browser=pw.chromium.launch()
            print("Chromium",browser.version,flush=True)
            for width in (1440,1280,390):
                check(browser,db,args.out/str(width),width,server)
            browser.close()
        print("loopback",server.hits)
