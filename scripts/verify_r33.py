"""Offline UI acceptance. Run against a production build and a temporary SQLite database."""
import argparse
import re
from pathlib import Path
from r20 import services, sync_playwright, URL, expect

LEAK = re.compile(r"(?<![A-Za-z0-9])(?:[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)*|[TR]|[onvb]\d+|q_[a-z_]+|[a-f0-9]{32,}|sha256)(?![a-zA-Z0-9])")
CASES = ("4927158","5598799","5587611","5522687","5625401","CN-01","CN-02","CN-25")


def run(browser,width,out):
    p=browser.new_page(viewport={"width":width,"height":990},locale="zh-CN",reduced_motion="reduce")
    p.set_default_timeout(6500)
    p.route("https://**/*",lambda r:r.abort())
    errors=[]
    requests=[]
    p.on("pageerror",lambda error:errors.append(str(error)))
    p.on("request",lambda req:requests.append(req.url) if "/api/" in req.url else None)
    L=p.locator
    def click(text,box=p):
        box.get_by_role("button",name=text,exact=True).click()
    def dismiss():
        if L("dialog[open]").count():
            p.keyboard.press("Escape")
            expect(L("dialog[open]")).to_have_count(0)
    def case(key):
        dismiss()
        L("[data-library]").click()
        L('.atlas-cases button[data-id="'+key+'"]').click()
        L('article[data-note-id="'+key+'"]').wait_for()
        L(".survey[data-map=ready]").wait_for()
    def shot(name,full=False):
        p.screenshot(path=out/f"{name}-{width}.png",full_page=full,animations="disabled")
    def check(label):
        expect(L("[data-view-mode]")).to_have_attribute("data-view-mode","friendly")
        text=L("body").inner_text()
        # Preserve the actual English compass abbreviation in the post-reveal quotation.
        if label=="revealed":
            assert "NE of the junctions with Cringle Street and Moat Street?" in text
            text=text.replace("NE of the junctions with Cringle Street and Moat Street?","")
        codes=LEAK.findall(text)
        if codes:
            print("LEAK",label,codes,flush=True)
            (out/f"fail-{label}.txt").write_text(text,"utf8")
        assert not codes,(label,codes)
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),label
        assert not errors,errors
    def switch(audit):
        dismiss()
        if not audit:
            click("直观模式",L(".view-switch"))
        elif L(".enter-audit").is_visible():
            L(".enter-audit").click()
        else:
            L("[data-help]").click()
            L(".guide-end button").click()
        expect(L("[data-view-mode]")).to_have_attribute("data-view-mode","audit" if audit else "friendly")
    try:
        p.goto(URL+"?case=4927158",wait_until="networkidle")
        for i,key in enumerate(CASES):
            if i:case(key)
            expect(L(".plain-steps")).to_have_count(0)
            L(".why-link").click()
            L(".plain-steps").wait_for()
            expected=L("aside").get_attribute("data-state")
            n=1 if expected=="DIRECT" else 4
            expect(L(".patrol button")).to_have_count(n)
            assert L(".plain-steps ol li").count()==3
            assert not L(".plain-steps details").evaluate("e=>e.open")
            assert L(".patrol svg").count()==n
            if key=="CN-01":
                expect(L(".patrol [data-action=LN]")).to_contain_text("以东")
            dismiss()
            if key=="CN-02" or i<5:
                L(".atlas-links button").first.click()
                if key=="CN-02":
                    expect(L(".vision")).to_contain_text("人工")
                else:
                    assert L(".sources-sheet .translation").count()==L(".sources-sheet blockquote").count()>0
                check(key+"-sources")
                dismiss()
            if key in ("4927158","CN-01","CN-02","5598799"):
                p.evaluate("window.scrollTo(0,0)")
                shot(key)
            check(key)
            fingerprint=L(".survey").get_attribute("data-scope")
            assert re.fullmatch("sha256:[a-f0-9]{64}",fingerprint)
            L(".why-link").click()
            L(".plain-steps summary").click()
            expect(L(".plain-steps ul li")).to_have_count(6)
            check(key+"-open")
            start=len(requests)
            switch(True)
            expect(L(".pipeline [data-step]")).to_have_count(6)
            expect(L(".audit-summary")).to_contain_text(fingerprint)
            expect(L(".audit-summary")).to_contain_text("原文 → 观察 → 决策 → 交接")
            expect(L(".state b")).to_have_text(expected)
            assert L(".audit-summary a").count()>0
            expect(L(".audit-summary")).to_contain_text("crossing-rule-")
            assert L(".audit-summary pre").text_content().count(fingerprint)>0
            assert L(".audit-summary a").first.inner_text().count("→")==3
            if not i:
                shot("audit",True)
                p.evaluate("window.scrollTo(0,0)")
                shot("technical")
                expect(L(".pipeline")).to_contain_text("RESPONDER_CAPABILITY_UNKNOWN")
            if key=="CN-02":expect(L(".vision")).to_contain_text("VISUAL_CANDIDATE")
            switch(False)
            assert not [x for x in requests[start:] if "stream-assess" in x or "assess" in x]
            assert L(".survey").get_attribute("data-scope")==fingerprint
            check(key+"-back")
            print("PASS",width,key,expected,n,"friendly / audit / friendly",flush=True)
        case("5522687")
        click("生成现场核验单")
        L(".transfer .paper-head").wait_for()
        check("handoff")
        case("4927158")
        assert "东北" not in L("body").inner_text()
        L(".capsule a").click()
        click("审阅首判")
        note=L(".disclosure textarea")
        note.fill("请先复核标注点")
        switch(True)
        expect(note).to_have_value("请先复核标注点")
        switch(False)
        L(".capsule a").click()
        note.fill("")
        click("锁定首判")
        expect(p.get_by_text("揭晓历史",exact=True)).to_be_enabled()
        switch(True)
        L(".receipt").wait_for()
        switch(False)
        assert "东北" not in L("body").inner_text()
        L(".capsule a").click()
        click("揭晓历史")
        L(".revealed-target").wait_for()
        dismiss()
        L(".atlas-links button").first.click()
        check("revealed")
        expect(L(".revealed-target")).to_contain_text("东北")
        print("PASS",width,"locked A / revealed B",flush=True)
        case("CN-01")
        flow=L(".flow")
        L(".patrol [data-action=LN]").click()
        expect(L(".survey")).to_have_attribute("data-task","LN")
        check("selected")
        switch(True)
        click("新建演练并锁定",flow)
        click("模拟发问一次",flow)
        click("准确定位",flow)
        click("接收流程答复",flow)
        switch(False)
        L(".patrol [data-change=paused]").wait_for()
        expect(L(".patrol button:enabled")).to_have_count(3)
        check("paused")
        shot("paused",True)
        switch(True)
        expect(flow).to_have_attribute("data-version","3")
        flow.locator("textarea").fill("现场确认是相邻另一处设施")
        click("追加复核证据",flow)
        switch(False)
        L(".patrol [data-change=restored]").wait_for()
        expect(L(".patrol button:enabled")).to_have_count(4)
        check("restored")
        shot("restored",True)
        switch(True)
        expect(flow).to_have_attribute("data-version","4")
        expect(flow).to_contain_text("withdrawn_action_ids")
        p.reload(wait_until="networkidle")
        L("[data-view-mode=audit]").wait_for()
        switch(False)
        p.reload(wait_until="networkidle")
        check("refresh")
        print("PASS",width,"4/3/4, persistence, no overflow or page errors",flush=True)
        L(".intake-open").click()
        check("drawer")
        L("dialog textarea").fill("路口过街设施旁有施工围挡，临时行人通道遮挡视线。原标注点的斑马线是否移位？")
        L("dialog input[type=date]").first.fill("2021-09-30")
        y,x=L("dialog .pair input").all()
        y.fill("51.519058")
        x.fill("-0.132775")
        click("开始核验",L("dialog"))
        expect(L(".custom-scene .patrol button")).to_have_count(4)
        check("custom")
        switch(True)
        expect(L(".custom-scene aside")).to_have_attribute("data-state","WAIT")
        expect(L(".custom-scene .live-draft")).to_contain_text("HIGH_OBSTRUCTION_RISK")
        switch(False)
        check("custom-return")
        print("PASS",width,"custom review, draft and unsaved notes preserved",flush=True)
    except Exception:
        shot("failure",True)
        raise
    finally:
        p.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",required=True,type=Path)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    with services("offline"),sync_playwright() as pw:
        browser=pw.chromium.launch()
        for width in (1440,1280,390):
            run(browser,width,args.out)
        browser.close()
