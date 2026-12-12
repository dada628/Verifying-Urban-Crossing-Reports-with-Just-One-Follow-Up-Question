"""Exercise the same-origin Next proxy, cookie, database and the actual UI."""
from argparse import ArgumentParser
from pathlib import Path
from copy import deepcopy
import json
from uuid import uuid4
from playwright.sync_api import sync_playwright,expect
from browser_m1 import URL,FORBIDDEN


def form(v):
    a=v["current"]
    body=dict(event_id=uuid4().hex,expected_revision=a["revision"],draft=a["draft"],
              input_fingerprint=a["packet"]["review"]["input_fingerprint"])
    if v["receipt"]:
        body["receipt"]=deepcopy(v["receipt"])
    return body


def run(out):
    out.mkdir(exist_ok=True,parents=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        print("Chromium",browser.version)
        for width in (1480,390):
            p=browser.new_page(viewport={"width":width,"height":984},locale="zh-CN")
            errors=[]
            traffic=[]
            p.on("pageerror",lambda e:errors.append(str(e)))
            p.on("response",lambda response:traffic.append(response))
            p.set_default_timeout(10000)
            p.goto(URL,wait_until="networkidle")
            panel=p.locator(".disclosure")
            def click(label):
                panel.get_by_text(label,exact=True).click()
            def post(op,data,code=403,n="4927158"):
                status,res=p.evaluate("""async x=>{
                  const r=await fetch('/api/cases/'+x.n+'/'+x.op,{method:'POST',
                    headers:{'Content-Type':'application/json'},body:JSON.stringify(x.data)});
                  return [r.status,await r.json()]
                }""",dict(op=op,data=data,n=n))
                assert status==code,(status,res.get("detail"))
                if status==403:
                    assert set(res)=={"detail"} and not any(t in str(res) for t in FORBIDDEN)
                    print("PASS",width,data.get("event_id","clean"),status,res["detail"])
                return res
            def action(op,label):
                with p.expect_response(lambda r:r.url.endswith("/"+op)) as seen:
                    click(label)
                res=seen.value
                assert res.ok,res.text()
                expect(panel).to_have_attribute("aria-busy","false")
                assert not panel.locator("[role=alert]").count(),panel.inner_text()
                return res.json()
            def shot(key):
                panel.screenshot(path=out/f"{key}-{width}.png",animations="disabled")
                assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
            def switch(n):
                if width==390:
                    p.get_by_label("切换案例").select_option(n)
                else:
                    p.locator('button[data-id="'+n+'"]').click()
            post("reveal",{})
            first=action("assess","审阅首判")
            initial=action("lock","锁定首判")
            shot("initial")
            txt=panel.locator("textarea")
            txt.fill("核")
            expect(panel.get_by_text("揭晓历史",exact=True)).to_have_count(0)
            action("assess","保存新版本")
            post("reveal",form(initial))
            r=action("lock","锁定首判")
            assert initial["receipt"]["lock_id"]!=r["receipt"]["lock_id"]
            shot("locked")
            other=post("assess",{},200,"5522687")
            foreign=post("lock",form(other),200,"5522687")
            for key,value in [("lock_id",foreign["receipt"]["lock_id"]),("rule_version","changed"),
                              ("prompt_version","changed")]:
                req=form(r)
                req["receipt"][key]=value
                post("reveal",req)
            assert not any(t in p.content() for t in FORBIDDEN)
            for response in traffic:
                if "/api/cases" in response.url or response.request.resource_type in ("document","script"):
                    assert not any(t in response.text() for t in FORBIDDEN),response.url
            print("PASS",width,"before reveal",len(traffic),"responses, no future strings in HTML/scripts/API")
            p.reload(wait_until="networkidle")
            assert action("assess","审阅首判")==r
            with p.expect_response(lambda res:res.url.endswith("/reveal")) as seen:
                panel.get_by_text("揭晓历史",exact=True).evaluate("el=>{el.click();el.click()}")
            data=seen.value.json()
            expect(panel.locator(".comparison")).to_be_visible()
            assert sum(x.url.endswith("/reveal") and x.ok for x in traffic)==1
            assert data["original"]==r["current"] and data["diff"]["cost_delta"]==0
            expect(panel).to_contain_text("东北侧")
            expect(panel).to_contain_text("永久过街样态")
            panel.locator(".delta summary").click()
            shot("overview")
            panel.locator(".delta summary").click()
            shot("comparison")
            p.screenshot(path=out/f"page-{width}.png",full_page=True,animations="disabled")
            (out/f"result-{width}.json").write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n","utf8",newline="\n")
            for ref in ("A-n1","B-n1","B-b2","B-b3a","B-b3"):
                panel.locator(f'a[href="#{ref}"]').first.click()
                assert p.url.endswith("#"+ref)
            click("只看原判")
            expect(panel.locator("#B-b2")).to_have_count(0)
            click("返回对照")
            corrupt=deepcopy(data)
            corrupt["diff"]["after_cost"]=1
            p.route("**/api/cases/*/reveal",lambda route:route.fulfill(json=corrupt),times=1)
            click("揭晓历史")
            expect(panel.locator("[role=alert]")).to_be_visible()
            expect(panel.locator(".comparison")).to_have_count(0)
            action("assess","重新读取首判")
            cmd=form(r)
            del cmd["draft"],cmd["receipt"]
            cmd["reviewer_note"]="核。"
            post("assess",cmd,200)
            click("揭晓历史")
            expect(panel.locator("[role=alert]")).to_contain_text("未获授权")
            shot("blocked")
            action("assess","重新读取首判")
            action("lock","锁定首判")
            p.evaluate("""()=>{const f=window.fetch; window.fetch=async(...args)=>{
              const r=await f(...args);
              if(String(args[0]).endsWith('/reveal'))await new Promise(ok=>window.release=ok);
              return r;}}""")
            click("揭晓历史")
            p.wait_for_function("typeof window.release==='function'")
            switch("5522687")
            expect(panel).to_have_count(0)
            p.evaluate("window.release()")
            p.wait_for_timeout(150)
            assert "Cringle Street" not in p.content()
            assert not errors and all(r.url.startswith(URL) for r in traffic),errors
            network=[dict(path=r.url[len(URL):],method=r.request.method,status=r.status) for r in traffic if "/api/" in r.url]
            (out/f"network-{width}.json").write_text(json.dumps(network,indent=2)+"\n","utf8",newline="\n")
            print("PASS",width,r["receipt"]["lock_id"],"reload, double click, diff, scoped jumps, stale and delayed, recovery")
            p.close()
        browser.close()


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--shots",type=Path,default=Path("artifacts/r15-ui"))
    run(parser.parse_args().shots)
