"""Run from repo root with Playwright venv. No upstream credentials or remote tests."""
import json
import os
import runpy
import shutil
import socket
import sqlite3
import subprocess
import tempfile
from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PLAYWRIGHT_NODEJS_PATH",shutil.which("node") or "node")
URL = "http://127.0.0.1:3000/"


def exercise(browser, out, mode, width):
    name=f"{mode}-{width}"
    context=browser.new_context(locale="zh-CN",reduced_motion="reduce",viewport=dict(width=width,height=930),
                                record_video_dir=str(out),record_video_size=dict(width=width,height=930))
    p=context.new_page()
    p.set_default_timeout(11000)
    errors=[]
    p.on("pageerror",lambda e:errors.append(str(e)))
    p.route("**/*",lambda r:r.continue_() if r.request.url.startswith(URL) else r.abort())
    def choose(case):
        if width==390:
            p.get_by_label("切换案例").select_option(case)
        else:
            button=p.locator('button[data-id="'+case+'"]')
            button.focus()
            p.keyboard.press("Enter")
    def capture(label):
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
        p.screenshot(path=out/f"{name}-{label}.png")
    try:
        p.goto(URL,wait_until="domcontentloaded")
        expect(p.locator(".offline")).to_contain_text("缺少密钥" if mode=="missing" else "本机兼容模型")
        expect(p.locator("article")).to_have_attribute("data-note-id","4927158")
        if mode=="local" and width==1440:
            choose("5625401")
            expect(p.locator('[data-step="T01"][data-outcome="started"]')).to_be_visible()
            choose("5522687")
            expect(p.locator("aside")).to_have_attribute("data-state","DIRECT")
            p.wait_for_timeout(1600)
            expect(p.locator("article")).to_have_attribute("data-note-id","5522687")
        choose("5587611")
        expect(p.locator("aside")).to_have_attribute("data-state","WAIT")
        code="MODEL_KEY_MISSING" if mode=="missing" else "MODEL_INVALID_OUTPUT_EXHAUSTED"
        notice=p.locator(".guard-notice")
        expect(notice).to_contain_text(code)
        button=notice.get_by_role("button",name="查看人工核验草稿")
        button.focus()
        button.evaluate("b=>b.scrollIntoView({block:'center'})")
        capture("notice")
        p.keyboard.press("Enter")
        expect(p.locator(".draft")).to_be_visible()
        expect(p.locator(".draft .refs a").first).to_have_attribute("href","#ref-n1")
        if mode=="local":
            details=p.locator("[data-sheets]")
            details.locator("summary").focus()
            p.keyboard.press("Enter")
            expect(details.locator("section")).to_have_count(2)
            expect(details.locator('section[lang=en]')).to_contain_text("Original pin")
            details.evaluate("d=>d.scrollIntoView({block:'center'})")
        else:
            p.locator(".draft").evaluate("d=>d.scrollIntoView({block:'center'})")
        capture("draft")
        if mode=="local":
            paper=p.locator('.transfer[data-scope=base]')
            paper.get_by_text("生成双语交接单",exact=True).click()
            paper.get_by_text("确认草稿",exact=True).click()
            with p.expect_download() as download:
                paper.get_by_text("Markdown",exact=True).click()
            target=out/f"{name}-confirmed.md"
            download.value.save_as(target)
            md=target.read_text("utf8")
            assert all(x in md for x in ("5587611","WAIT","n1","n2a","n2b","8373690824"))
            # R20 F2: verify both real downloads against the same committed parent.
            from r20_browser import markdown, from_ui
            run, displayed=from_ui(p)
            assert markdown(md)==displayed
            for lang in ("zh","en"):
                if lang=="en":
                    paper.get_by_text("English",exact=True).click()
                    with p.expect_download() as en:
                        paper.get_by_text("Markdown",exact=True).click()
                    path=out/f"{name}-confirmed-en.md"
                    en.value.save_as(path)
                    assert markdown(path.read_text("utf8"))==displayed
                with p.expect_download() as sheet:
                    paper.get_by_text("JSON",exact=True).click()
                path=out/f"{name}-confirmed-{lang}.json"
                sheet.value.save_as(path)
                raw=json.loads(path.read_bytes())
                assert raw["confirmed"] and raw["input_fingerprint"]==displayed["input_fingerprint"]
                assert raw["handoff"]["state"]=="WAIT" and raw["pending_actions"]==["L0","LN","T","R"]
                assert raw["language"]==lang
            print("PASS F2 zh/en Markdown + JSON",name,run,displayed,flush=True)
        choose("CN-01")
        expect(p.locator("aside")).to_have_attribute("data-state","ASK")
        if mode=="missing":
            p.get_by_role("button",name="查看人工核验草稿").click()
        expect(p.locator(".question")).to_be_visible()
        assert not errors,errors
        print("PASS",name,code,"keyboard, bilingual projection or offline draft, restored ASK",flush=True)
    except Exception:
        print("FAIL",name,errors,p.locator('[role=alert]').all_text_contents(),flush=True)
        p.screenshot(path=out/f"{name}-failure.png")
        raise
    finally:
        video=p.video
        context.close()
        Path(video.path()).replace(out/f"{name}.webm")


def run(out, ui_only=False, reuse_build=False):
    os.chdir(ROOT)
    out.mkdir(exist_ok=True,parents=True)
    for port in (8000,3000):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1",port))==0:
                raise SystemExit(f"Port {port} busy. Stop local workbench before isolated replay.")
    dev=runpy.run_path(str(ROOT/"scripts/dev"))
    node=shutil.which("node")
    if not ui_only:
        dev["run"](dev["PY"],"-m","scripts.sync_contracts","--check")
        dev["run"](dev["PY"],"-m","pytest","-q","-s","backend/tests/test_adapter.py","backend/tests/test_stream.py")
    if not reuse_build:
        dev["run"](node,dev["NEXT"],"build",cwd=ROOT/"frontend")
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as temp:
        browser=pw.chromium.launch()
        for mode in ("local","missing"):
            db=Path(temp)/(mode+".sqlite")
            counts=out/(mode+"-receiver.json")
            api=subprocess.Popen([dev["PY"],"-m","backend.tests.compatible_server",db,mode,counts],
                                   env=dev["ENV"],stdin=subprocess.PIPE)
            front=None
            try:
                dev["ready"](api,"http://127.0.0.1:8000/api/health")
                front=dev["launch"]([node,dev["NEXT"],"start","--hostname","127.0.0.1","--port","3000"],ROOT/"frontend")
                dev["ready"](front,URL)
                for width in (1440,1280,390):
                    exercise(browser,out,mode,width)
            finally:
                if front:
                    front.terminate()
                    front.wait(10)
                api.communicate(input=b"stop\n",timeout=15)
            with closing(sqlite3.connect(db)) as con:
                rows=con.execute("select case_id,events_json,view_json from assessment_streams").fetchall()
                assert not any(case=="5625401" for case,_,_ in rows)
                hits=json.loads(counts.read_text())
                if mode=="missing":
                    assert hits==[]
                else:
                    assert sum(h["note"]==5625401 for h in hits)==1
                assert len(hits)==sum(r["network_calls"] for _,events,_ in rows for r in json.loads(events))+int(mode=="local")
                assert all(con.execute("select count(*) from "+t+"_runs").fetchone()[0]==len(rows)
                           for t in ("review","evidence","action","ranking","t01","t02","t05"))
                print("PASS",mode,len(hits),"HTTP requests",len(rows),"commits, cancelled drafts 0",flush=True)
                events,view=next((events,view) for case,events,view in rows if case=="5587611")
                (out/(mode+"-5587611.json")).write_text(json.dumps(dict(events=json.loads(events),view=json.loads(view)),
                    ensure_ascii=False,indent=2),"utf8")
        browser.close()


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    ap=ArgumentParser()
    ap.add_argument("--out",type=Path,default=ROOT/"artifacts/r19")
    ap.add_argument("--ui-only",action="store_true")
    ap.add_argument("--reuse-build",action="store_true")
    args=ap.parse_args()
    run(args.out.resolve(),args.ui_only,args.reuse_build)
