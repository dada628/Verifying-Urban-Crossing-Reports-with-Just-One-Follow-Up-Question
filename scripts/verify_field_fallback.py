"""Local, isolated browser check. Reuse a production build and its configured proxy port."""
import argparse
import os
from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile

CHILD = """
from pathlib import Path
from threading import Thread
import os, json, sys, uvicorn
from backend import main
from backend.tests.compatible_server import mock
main.DATABASE=Path(sys.argv[1])
if sys.argv[4]=="intake":
    from backend.tests.custom_provider import provider
    context=provider()
else:
    context=mock(browser=True)
with context as srv:
    if sys.argv[4]=="intake":
        # One two-attempt format failure for each of the three browser widths.
        srv.faults=["bad"]*6
    if sys.argv[4]=="offline":
        os.environ.update(CROSSING_MODEL_MODE="offline_replay")
    else:
        os.environ.update(srv.config)
        if sys.argv[4]=="missing":
            os.environ.pop("OPENAI_API_KEY")
    server=uvicorn.Server(uvicorn.Config(main.app,host="127.0.0.1",port=int(sys.argv[2]),log_level="warning"))
    def serve():
        import asyncio
        # On Windows a proxy closing its idle TCP pool can race a proactor
        # shutdown. Own a selector loop for this local socket-only test.
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(server.serve())
    worker=Thread(target=serve,daemon=True)
    worker.start()
    sys.stdin.readline()
    server.should_exit=True
    worker.join(10)
    assert not worker.is_alive()
    if main.DATABASE.exists():
        assert srv.config["OPENAI_API_KEY"].encode() not in main.DATABASE.read_bytes()
    Path(sys.argv[3]).write_text(json.dumps(srv.hits,indent=2),"utf8")
"""


@contextmanager
def local_build(root, folder, mode):
    root = root.resolve()
    dev = runpy.run_path(str(root / "scripts/dev"))
    manifest = (root / "frontend/.next/routes-manifest.json").read_text("utf8")
    port = int(re.search(r'http://127\.0\.0\.1:(\d+)/api/cases/', manifest)[1])
    ui = next(p for p in range(13101,13121) if dev["free"](p))
    assert dev["free"](port), "Use another local build. The configured API port is busy."
    env = dict(dev["ENV"], CROSSING_REVIEW_PORT=str(port))
    url = f"http://127.0.0.1:{ui}/"
    hits = folder / "local-requests.json"
    assert not hits.exists()
    with tempfile.TemporaryDirectory(prefix="crossing-check-") as tmp:
        db = Path(tmp).resolve()/"test.sqlite"
        api = subprocess.Popen([dev["PY"], "-c", CHILD, db, str(port), hits, mode],
                               cwd=root, env=env, stdin=subprocess.PIPE)
        front = None
        try:
            dev["ready"](api, f"http://127.0.0.1:{port}/api/health")
            front = subprocess.Popen([shutil.which("node"), dev["NEXT"], "start", "--hostname", "127.0.0.1",
                                      "--port", str(ui)], env=env, cwd=root/"frontend")
            dev["frontend_ready"](front, url)
            if db.exists():
                with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as connection:
                    assert connection.execute("select count(*) from assessment_streams").fetchone()==(0,)
            print("PASS readiness without assessments", mode)
            yield db, url
        finally:
            try:
                api.communicate(b"stop\n", timeout=16)
                assert api.returncode == 0
            finally:
                if front is not None and front.poll() is None:
                    front.terminate()
                    front.wait(12)


def check(root, out, mode, cases):
    os.environ.setdefault("PLAYWRIGHT_NODEJS_PATH", shutil.which("node") or "node")
    from playwright.sync_api import expect, sync_playwright
    import r20_browser as compare
    out.mkdir(parents=True, exist_ok=False)
    results = []
    with local_build(root, out, mode) as (db, url), sync_playwright() as pw:
        compare.URL=url
        browser = pw.chromium.launch()
        for num, (w,h,audit) in enumerate(cases, 1):
            tag = str(w) + ("-audit" if audit else "-plain")
            touch = w <= 400
            ctx = browser.new_context(locale="zh-CN", reduced_motion="reduce", viewport=dict(width=w,height=h),
                                      is_mobile=touch, has_touch=touch, service_workers="block")
            ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
            p = ctx.new_page()
            p.set_default_timeout(6500)
            errors=[]
            p.on("pageerror",lambda err:errors.append(str(err)))
            if audit:
                p.add_init_script("localStorage.setItem('crossing.view','audit')")
            p.goto(url+"?case=5587611", wait_until="domcontentloaded")
            expect(p.locator("aside")).to_have_attribute("data-state", "WAIT")
            notice = p.locator(".guard-notice")
            button = notice.get_by_role("button", name="查看人工核验草稿")
            expect(button).to_be_visible()
            button.focus()
            button.evaluate("b=>b.scrollIntoView({block:'center'})")
            p.screenshot(path=out/(tag+"-notice.png"))
            notice.screenshot(path=out/(tag+"-cta.png"))
            button.tap() if touch else p.keyboard.press("Enter")
            draft = p.locator(".draft" if audit else ".draft-sheet[open] .draft")
            try:
                expect(draft).to_be_visible(timeout=2500)
            except AssertionError:
                p.screenshot(path=out/(tag+"-failure.png"))
                print(tag, "after first action, secondary trigger count:",
                      p.get_by_role("button",name="核验草稿",exact=True).count())
                raise
            refs = draft.locator(".refs a")
            links = refs.evaluate_all("l=>l.map(a=>a.getAttribute('href'))")
            assert links == ["#ref-n1","#ref-n2a","#ref-n2b"],links
            p.screenshot(path=out/(tag+"-draft.png"))
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if not audit:
                expect(p.locator(".atlas-links button",has_text="核验草稿")).to_have_count(0)
                refs.first.click()
                expect(p.locator(".sources-sheet[open] #ref-n1")).to_be_visible()
                p.screenshot(path=out/(tag+"-source.png"))
                p.keyboard.press("Escape")
                expect(draft).to_be_visible()
                p.keyboard.press("Escape")
                expect(draft).to_have_count(0)
                if not touch:
                    expect(button).to_be_focused()
                button.click()
                expect(draft).to_be_visible()
                p.keyboard.press("Escape")
            if audit and mode=="bad":
                details=p.locator("[data-sheets]")
                details.locator("summary").click()
                expect(details.locator("section")).to_have_count(2)
                expect(details.locator('section[lang=en]')).to_contain_text("Original pin")
            with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as con:
                rows=con.execute("select run_id from assessment_streams where case_id='5587611' order by rowid").fetchall()
            assert len(rows)==num, len(rows)
            run=rows[-1][0]
            data, events, view=compare.from_db(db,run)
            streamed=compare.from_sse("5587611",run,out/(tag+"-stream.sse"))
            assert streamed[0]==data and streamed[1]==events
            assert data["pending_actions"]=="L0,LN,T,R" and data["total_cost"]=="4" and data["state"]=="WAIT",data
            assert view["t02"]["network_calls"]==0 and not view["t02"]["candidates"]
            assert not view["handoff"]["question"]
            calls=sum(e["network_calls"] for e in events)
            assert calls==(2 if mode=="bad" else 0),calls
            assert ("MODEL_INVALID_OUTPUT_EXHAUSTED" if mode=="bad" else "MODEL_KEY_MISSING") in json.dumps(events)
            assert not errors,errors
            print("PASS",tag,mode,links,calls,data["state"],data["pending_actions"])
            results.append(dict(tag=tag,links=links,calls=calls,**data))
            ctx.close()
        browser.close()
    hits=json.loads((out/"local-requests.json").read_text("utf8"))
    assert len(hits)==sum(x["calls"] for x in results), len(hits)
    assert all(h["task"]=="T01" and h["note"]==5587611 for h in hits)
    (out/"checked.json").write_text(json.dumps(results,indent=2),"utf8")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root",type=Path,default=Path(__file__).resolve().parents[1])
    ap.add_argument("out",type=Path)
    opts=ap.parse_args()
    for fault in ("bad","missing"):
        check(opts.root,opts.out.resolve()/fault,fault,[(1440,900,False),(390,844,False),(1280,800,True)])
