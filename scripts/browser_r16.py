"""Check the actual clipboard, download bytes, transfer version and scoped jumps."""
from argparse import ArgumentParser
from pathlib import Path
import json
from playwright.sync_api import sync_playwright,expect
from browser_r13 import URL,samples


def run(folder):
    folder.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        print("Chromium",browser.version)
        for width in (1440,390):
            p=browser.new_page(viewport=dict(width=width,height=990),locale="zh-CN",
                               permissions=["clipboard-read","clipboard-write"])
            errors,urls,downloads=[],[],[]
            p.on("pageerror",lambda e:errors.append(str(e)))
            p.on("request",lambda req:urls.append(req.url))
            p.on("download",lambda f:downloads.append(f.suggested_filename))
            p.set_default_timeout(10000)
            p.goto(URL,wait_until="networkidle")
            disc=p.locator(".disclosure")
            def click(panel,text):
                panel.get_by_text(text,exact=True).click()
            def switch(case):
                if width==390:
                    p.get_by_label("切换案例").select_option(case)
                else:
                    p.locator('button[data-id="'+case+'"]').click()
            def get(scope):
                return p.locator(f'.transfer[data-scope="{scope}"]')
            def post(box,text):
                with p.expect_response(lambda r:r.url.endswith("/transfer")) as r:
                    click(box,text)
                assert r.value.ok,r.value.text()
                expect(box).to_have_attribute("aria-busy","false")
                return r.value.json()
            def inspect(scope,tag,ref,state,edit=False):
                box=get(scope)
                v=post(box,"生成双语交接单")
                doc=v["zh"]
                assert doc["handoff"]["state"]==state
                expect(box).to_contain_text(doc["handoff"]["target"])
                if edit:
                    v=post(box,"确认草稿")
                    v=post(box,"精简重开条件")
                    assert not v["zh"]["confirmed"] and v["zh"]["revision"]==2
                    expect(box.get_by_text("JSON",exact=True)).to_have_count(0)
                v=post(box,"确认草稿")
                expect(box).to_have_attribute("data-confirmed","true")
                assert post(box,"复制交接单")==v
                p.wait_for_function("async t=>(await navigator.clipboard.readText())===t",arg=v["markdown_zh"])
                for lang in ("zh","en"):
                    if lang=="en":
                        click(box,"English")
                    data=v[lang]
                    expect(box).to_contain_text(data["handoff"]["target"])
                    expect(box.locator(".task-question")).to_have_count(int(state=="ASK"))
                    key=f"task-{scope}-{ref}"
                    box.locator(f'a[href="#{key}"]').click()
                    entry=next(x for x in data["evidence_index"]+data["visual_index"]
                               if x.get("segment_id",x.get("cue_id"))==ref)
                    assert p.url.endswith("#"+key)
                    expect(box.locator("#"+key)).to_contain_text(entry["visible_at_utc"])
                    for line in entry.get("citations",[]):
                        expect(box.locator("#"+key)).to_contain_text(line["quote"])
                    if (tag in ("A","B") or width==1440):
                        for fmt,button in (("md","Markdown"),("json","JSON")):
                            with p.expect_download() as d:
                                assert post(box,button)==v
                            fname=d.value.suggested_filename
                            assert fname==f"crossing-{data['handoff']['note_id']}-{scope}-{lang}-v{data['revision']}.{fmt}"
                            dest=folder/f"{width}-{tag}-{fname}"
                            d.value.save_as(dest)
                            raw=dest.read_text("utf8")
                            assert (json.loads(raw)==data if fmt=="json" else raw==v["markdown_"+lang])
                            assert not any(word in raw for word in ["session_id","Cookie","workflow_id","lock_id","prompt_hash","audit_hash","api_key"])
                    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
                    if lang==("en" if tag in ("B","located") else "zh"):
                        box.screenshot(path=folder/f"{tag}-{width}.png",animations="disabled")
                print("PASS",width,tag,state,ref,"zh/en copy/jump",len(downloads),"downloads",flush=True)
                return v
            click(disc,"审阅首判")
            click(disc,"锁定首判")
            a=inspect("locked","A","n1","WAIT",True)
            assert not get("later").count() and "Cringle" not in str(a)
            click(disc,"揭晓历史")
            b=inspect("later","B","b2","WAIT")
            before=len(downloads)
            b["en"]["handoff"]["target"]="CORRUPT"
            p.route("**/api/cases/*/transfer",lambda r:r.fulfill(json=b),times=1)
            click(get("later"),"JSON")
            expect(get("later")).to_contain_text("Refresh")
            assert len(downloads)==before
            del b
            assert post(get("later"),"生成双语交接单")["zh"]["confirmed"]
            p.reload(wait_until="networkidle")
            click(disc,"审阅首判")
            assert post(get("locked"),"生成双语交接单")==a
            switch("5598799")
            p.get_by_text("查看合格观察者演练",exact=True).click()
            inspect("base","ask","n1","ASK")
            flow=p.locator(".flow")
            click(flow,"新建演练并锁定")
            click(flow,"模拟发问一次")
            flow.locator("textarea").fill(samples[0])
            click(flow,"接收流程答复")
            expect(flow).to_have_attribute("data-phase","PRIORITIZED")
            v=inspect("flow","located","n1","PRIORITIZED")
            assert v["zh"]["total_cost"]==3
            flow.locator("textarea").fill("现场确认是相邻另一处设施")
            click(flow,"追加复核证据")
            expect(flow).to_have_attribute("data-phase","WAIT")
            v=inspect("flow","withdrawn","n1","WAIT")
            assert v["en"]["total_cost"]==4 and v["en"]["drill_history"][0]["withdrawn"]
            switch("CN-02")
            inspect("base","visual","v1","DIRECT")
            before=len(downloads)
            p.evaluate("""() => {
                const original=window.fetch;
                window.fetch=async(...args)=>{
                  const response=await original(...args);
                  if(String(args[0]).endsWith('/transfer'))await new Promise(ok=>setTimeout(ok,1200));
                  return response
                }
            }""")
            click(get("base"),"JSON")
            switch("5587611")
            p.wait_for_timeout(1500)
            assert not p.locator(".transfer .paper-head").count() and before==len(downloads)
            assert not errors and all(u.startswith(URL) for u in urls),errors
            print("PASS",width,"stale response, refresh, corrupt export recovery. External=0 page errors=0")
            p.close()
        browser.close()


if __name__=="__main__":
    ap=ArgumentParser()
    ap.add_argument("--shots",type=Path,default=Path("artifacts/r16-ui"))
    run(ap.parse_args().shots)
