"""Browser regression for original text, same-thread correction and local field paperwork.
Run after a production build. All incoming reports and the one site log are synthetic.
"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from r20 import DEV, ROOT, URL, services, sync_playwright, expect

CASE=json.loads((ROOT/"fixtures/cases/domain_extensions/CN-01.json").read_text("utf8"))
TEXT=CASE["allowed_segments"][0]["text"]
PIN=CASE["coordinates"]
DAY=(datetime.now(timezone.utc)-timedelta(days=1)).date().isoformat()


def seed(folder):
    path=folder/"example.json"
    data=subprocess.check_output([DEV["PY"],"-c",
        "from backend.tests.test_site_check import training_record; "
        "from backend.custom_input import Form;from backend.app.schemas import canonical_json;"
        "import sys; print(canonical_json(training_record(Form.model_validate_json(sys.stdin.buffer.read()))))"],
        cwd=ROOT,input=json.dumps(dict(run="8"*32,kind="MANUAL",**PIN,text=TEXT,observed=DAY)).encode(),
        env=DEV["ENV"])
    path.write_bytes(data)
    DEV["ENV"].update(CROSSING_SITE_FILE=str(path.resolve()),CROSSING_SITE_SHA256=sha256(data).hexdigest())


def exercise(browser,db,out,width):
    folder=out/str(width)
    folder.mkdir()
    page=browser.new_page(viewport={"width":width,"height":930},locale="zh-CN",reduced_motion="reduce")
    page.set_default_timeout(9000)
    page.route("**/*",lambda r:r.continue_() if urlsplit(r.request.url).hostname in ("127.0.0.1","localhost") else r.abort())
    errors,flows,summary=[],[],{}
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("response",lambda r:flows.append(r) if r.url.endswith("/workflow") and r.ok else None)
    L=page.locator
    btn=lambda title:page.get_by_role("button",name=title,exact=True)
    def shot(name):
        assert not errors,errors
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.screenshot(path=folder/(name+".png"),animations="disabled")
    def result(n):
        expect(L(".patrol button:enabled")).to_have_count(n)
        expect(L(".survey")).to_have_attribute("data-pending","L0,LN,T,R" if n==4 else "L0,T,R")
        assert len(flows)<=4
    def enter(text):
        L("[data-go=new]").click()
        L("dialog textarea").fill(text)
        L("dialog input[type=date]").first.fill(DAY)
        for n,k in enumerate(("lat","lon")):
            L("dialog input[type=number]").nth(n).fill(str(PIN[k]))
        btn("开始核验").click()
        expect(L(".source-live blockquote")).to_have_text(text)
        expect(L(".custom-scene aside")).to_have_attribute("data-state","WAIT")
        result(4)
    try:
        page.goto(URL,wait_until="networkidle")
        expect(L(".incoming")).to_contain_text(TEXT)
        expect(L(".incoming")).to_contain_text("目击者")
        assert L(".incoming").bounding_box()["y"]<L(".try-reply").bounding_box()["y"]
        result(4)
        shot("home")
        L("[data-scene=locate]").click()
        L(".correct-reply").wait_for()
        result(3)
        expect(L(".incoming")).to_contain_text("回复给出的点位")
        page.evaluate("scrollTo(0,0)")
        shot("located")
        L(".correct-reply").focus()
        page.keyboard.press("Enter")
        L("[data-change=restored]").wait_for()
        result(4)
        expect(L(".incoming")).to_contain_text("旧定位已撤回")
        page.evaluate("scrollTo(0,0)")
        shot("restored")
        assert len(flows)==4
        events=flows[-1].json()
        steps=events["steps"]
        assert [s["state"]["asked_count"] for s in steps]==[0,1,1,1]
        assert [s["state"]["total_cost"] for s in steps]==[4,4,3,4]
        assert [s["state"]["reason"] for s in steps]==["LOCK","SIMULATE_SEND","LOCATED","WRONG_OBJECT"]
        with closing(sqlite3.connect(db)) as con:
            rows=con.execute("SELECT event_json,draft_json FROM workflow_events JOIN workflow_drafts USING(event_id) WHERE workflow_id=? ORDER BY version",(events["initial"]["workflow_id"],)).fetchall()
            assert [(json.loads(a),json.loads(b)) for a,b in rows]==[(s["event"],s["draft"]) for s in steps]
        summary["events"]=[dict(reason=s["state"]["reason"],asked=s["state"]["asked_count"],tasks=s["state"]["pending_actions"]) for s in steps]
        L(".transfer[data-scope=flow] button").first.click()
        L(".paper-head").wait_for()
        btn("确认草稿").click()
        with page.expect_download() as txt:
            btn("保存文本").click()
        txt.value.save_as(folder/"field.txt")
        readable=(folder/"field.txt").read_text("utf-8-sig")
        assert "恢复周边搜寻" in readable and "4 项待核" in readable and "另一路口" in readable
        assert "以东" in readable and "旧定位已撤回" in readable and "WRONG_OBJECT" not in readable
        expect(btn("Markdown")).to_have_count(0)
        btn("更多格式").click()
        with page.expect_download() as event:
            btn("Markdown").click()
        event.value.save_as(folder/"restored.md")
        md=(folder/"restored.md").read_text("utf8")
        assert md.index("恢复周边搜寻")<md.index("核验任务")<md.index("核验指纹与依据")
        assert "4 项待核" in md and "另一路口" in md and "以东" in md
        with page.expect_download() as structured:
            btn("结构化数据").click()
        structured.value.save_as(folder/"field.json")
        data=json.loads((folder/"field.json").read_text("utf8"))
        assert data["confirmed"] and data["pending_actions"]==steps[-1]["state"]["pending_actions"]
        assert data["total_cost"]==4 and data["asked_count"]==1
        assert data["input_fingerprint"] in md
        assert all(f["quote"] in readable for f in data["drill_history"] if f["quote"])
        btn("English").click()
        with page.expect_download() as en:
            btn("Save text").click()
        en.value.save_as(folder/"field-en.txt")
        english=(folder/"field-en.txt").read_text("utf-8-sig")
        assert "4 pending" in english and "Resume the nearby search" in english and "Local exercise" in english
        page.keyboard.press("Escape")
        expect(L(".transfer-sheet")).to_have_count(0)
        for index,text in enumerate((TEXT,TEXT+" ")):
            enter(text)
            L(".site-check summary").click()
            btn("核对本站独立凭据").click()
            if not index:
                expect(L(".site-check [role=status]")).to_contain_text("合成凭据演练")
                expect(L(".site-check [role=status]")).to_contain_text("以东")
                shot("checked")
            else:
                expect(L(".site-check [role=status]")).to_contain_text("未匹配")
                assert not L(".site-check [data-question]").count()
            result(4)
            expect(L(".custom-scene aside")).to_have_attribute("data-state","WAIT")
            summary["exact" if not index else "changed"]=L(".site-check [role=status]").inner_text()
            btn("查看现场核验单").click()
            expect(L(".sheet-task")).to_have_count(4)
            expect(L(".sheet-copy blockquote")).to_contain_text(text.strip())
            shot("preview"+str(index))
            with page.expect_download() as save:
                btn("保存当前核验单").click()
            save.value.save_as(folder/f"sheet{index}.md")
            body=(folder/f"sheet{index}.md").read_text("utf8")
            assert body.index("5 米")<body.index("30 米")<body.index("核验依据与版本")
            assert text in body and "核查结果是什么" not in body
            page.keyboard.press("Escape")
            expect(L(".sheet-preview")).to_have_count(0)
            with closing(sqlite3.connect(str(db)+".custom.sqlite3")) as con:
                row=con.execute("select receipt from custom_runs where id=?",(L("article[data-run]").get_attribute("data-run"),)).fetchone()
                assert row
                info=json.loads(row[0])
                assert info["calls"]==0 and info["state"]=="WAIT" and not info["model"]["attempts"]
        for n,(text,expected) in enumerate([("路口的斑马线没有被围挡挡住，看得很清楚。","缺少到场凭据"),
                                          ("路口的斑马线被围挡挡住。","视线受阻")]):
            enter(text)
            expect(L(".state")).to_contain_text(expected)
            summary[f"negation{n}"]=L(".state").inner_text()
            shot(f"risk{n}")
        assert not errors,errors
        (folder/"checks.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),"utf8")
        print("PASS",width,"source / single correction / SQLite / confirmed transfer / pinned test / untrusted / export / obstruction",flush=True)
    except Exception:
        page.screenshot(path=folder/"failure.png")
        raise
    finally:
        page.close()


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    ap=argparse.ArgumentParser()
    ap.add_argument("--out",type=Path,required=True)
    out=ap.parse_args().out
    out.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        seed(Path(tmp))
        with services("offline") as db,sync_playwright() as pw:
            browser=pw.chromium.launch()
            for width in (1440,1280,390):
                exercise(browser,db,out,width)
            browser.close()
