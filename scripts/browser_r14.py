"""Real same-origin Chromium traffic. Only mutated GET copies are intercepted."""
from argparse import ArgumentParser
from copy import deepcopy
from datetime import datetime,timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from browser_r13 import URL,samples


def run(folder):
    folder.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        print("Chromium",browser.version)
        for width in (1480,390):
            p=browser.new_page(viewport={"width":width,"height":950},locale="zh-CN")
            p.set_default_timeout(8000)
            errors=[]
            calls=[]
            p.on("pageerror",lambda err:errors.append(str(err)))
            p.on("request",lambda req:calls.append(req.url))
            panel=p.locator(".flow")
            def switch(case):
                if width==390:
                    p.get_by_label("切换案例").select_option(case)
                else:
                    p.locator('button[data-id="'+case+'"]').click()
            def start():
                p.goto(URL,wait_until="networkidle")
                switch("5598799")
                p.get_by_text("查看合格观察者演练",exact=True).click()
                expect(panel).to_be_visible()
                expect(panel.locator(".timeline")).to_have_count(0)
            def click(name):
                panel.get_by_text(name,exact=True).click()
            def phase(name):
                expect(panel).to_have_attribute("aria-busy","false")
                expect(panel).to_have_attribute("data-phase",name)
            def post(name):
                with p.expect_response(lambda r:r.url.endswith("/workflow")) as rec:
                    click(name)
                assert rec.value.ok,rec.value.text()
                return rec.value.json()
            def shot(name):
                panel.screenshot(path=folder/f"{name}-{width}.png",animations="disabled")
                p.screenshot(path=folder/f"page-{name}-{width}.png",full_page=True,animations="disabled")
                assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
            start()
            post("新建演练并锁定")
            phase("LOCKED")
            sent=post("模拟发问一次")
            phase("AWAITING_REPLY")
            panel.locator("summary").click()
            assert post("重送末次事件")==sent
            panel.locator("summary").click()
            box=panel.locator("textarea")
            box.fill(samples[0])
            post("接收流程答复")
            phase("PRIORITIZED")
            expect(panel).to_contain_text("4 → 3")
            shot("progress")
            box.fill("现场确认是相邻另一处设施")
            final=post("追加复核证据")
            phase("WAIT")
            expect(panel).to_contain_text("3 → 4")
            for i,label in enumerate(("查看旧依据","查看新依据")):
                click(label)
                assert p.url.endswith("#ev-"+final["steps"][i+2]["event"]["reply"]["result"]["reply_id"])
            panel.locator("summary").click()
            assert post("重送末次事件")==final
            shot("withdrawn")
            print("PASS",width,"v1-v4",final["initial"]["workflow_id"],"4→3→4, citations, send + restore retry")
            start()
            read="读取演练记录"
            click(read)
            phase("WAIT")
            path="**/api/cases/*/workflow/*"
            for field,value in [("phase","PRIORITIZED"),("total_cost",3),("withdrawal",None),
                                ("asked_count",0),("pending_actions",["L0","T","R"]),("note_id",4927158)]:
                copy=deepcopy(final)
                last=copy["steps"][-1]
                (last if field=="withdrawal" else last["state"])[field]=value
                p.route(path,lambda route:route.fulfill(json=copy),times=1)
                click(read)
                expect(panel.locator("[role=alert]")).to_be_visible()
                expect(panel.locator(".timeline")).to_have_count(0)
                click(read)
                phase("WAIT")
                print("PASS",width,field,"rejected and recovered")
            post("新建演练并锁定")
            phase("LOCKED")
            view=post("模拟发问一次")
            phase("AWAITING_REPLY")
            cmd=view["steps"][-1]["event"]["command"]
            stamp=(datetime.fromisoformat(cmd["lock"]["locked_at"])+timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
            cmd.update(action="ANSWER",expected_version=2,occurred_at_utc=stamp,visible_at_utc=stamp,text="没找到")
            results=p.evaluate("""c=>Promise.all([1,2].map(async()=> {
              const r=await fetch('/api/cases/5598799-drill/workflow',{method:'POST',
                headers:{'Content-Type':'application/json'},body:JSON.stringify({...c,event_id:crypto.randomUUID()})});
              return [r.status,(await r.json()).detail??'OK']
            }))""",cmd)
            assert sorted(results)==[[200,"OK"],[409,"VERSION_CONFLICT"]],results
            click("记录模拟超时")
            expect(panel).to_contain_text("版本已更新")
            click(read)
            phase("WAIT")
            expect(panel).to_have_attribute("data-version","3")
            p.evaluate("""()=>{const f=window.fetch;window.fetch=async(...args)=>{
              const res=await f(...args);
              if(String(args[0]).includes('/workflow/'))await new Promise(ok=>window.release=ok);
              return res;
            }}""")
            click(read)
            p.wait_for_function("typeof window.release==='function'")
            switch("CN-01")
            expect(p.locator(".question")).to_contain_text("以东 30 米")
            p.evaluate("window.release()")
            p.wait_for_timeout(200)
            expect(panel.locator(".timeline")).to_have_count(0)
            post("新建演练并锁定")
            phase("LOCKED")
            post("模拟发问一次")
            phase("AWAITING_REPLY")
            post("记录模拟超时")
            phase("WAIT")
            expect(panel).to_contain_text("NO_REPLY")
            assert not errors and all(url.startswith(URL) for url in calls),errors
            print("PASS",width,results,"stale, delayed switch, CN independent timeout, no external traffic or JS errors")
            p.close()
        browser.close()


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--shots",type=Path,default=Path("artifacts/r14-browser"))
    run(parser.parse_args().shots)
