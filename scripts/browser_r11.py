"""Real browser acceptance. Inspect hypothetical rows, clipboard isolation and forged results."""
from argparse import ArgumentParser
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
from browser_m1 import URL, FORBIDDEN, get


def run(shots):
    shots.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        page=browser.new_page(viewport={"width":1480,"height":1050},locale="zh-CN",
                              permissions=["clipboard-read","clipboard-write"])
        page.set_default_timeout(6500)
        errors,requests=[],[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("request",lambda r:requests.append(r.url))
        page.goto(URL,wait_until="networkidle")
        print("Chromium",browser.version)
        assert not any("drill" in url or "-B/" in url for url in requests)
        for key in ("4927158","5598799","5598799-drill","CN-01","5587611","5522687","5625401","CN-02"):
            if key.endswith("-drill"):
                page.get_by_text("查看合格观察者演练",exact=True).click()
            elif key!="4927158":
                page.locator(f'button[data-id="{key}"]').click()
            view=get("/"+key+"/handoff")
            r=view["plan"]["ranking"]
            expect(page.locator(".case-meta")).to_contain_text(view["source_tag"])
            expect(page.locator("aside")).to_have_attribute("data-state",r["state"])
            rank=page.locator(".ranking")
            expect(rank).to_have_attribute("data-result",r["reason"])
            rank.locator("summary").click()
            expect(rank).to_contain_text(f"当前待核 {r['total_cost']} 单元")
            expect(page.locator(".question")).to_have_count(int(bool(r["winner"])))
            expect(rank.locator("table")).to_have_count(len(r["scores"]+r["diagnostic"]))
            assert not any(x in page.content() for x in FORBIDDEN)
            for score in r["scores"]+r["diagnostic"]:
                part=rank.locator(f'.rank-matrix[data-id="{score["question_id"]}"]')
                expect(part).to_contain_text(f"最低收益 {score['min_informative_gain']}")
                trs=part.locator("tbody tr")
                expect(trs).to_have_count(len(score["branch_matrix"]))
                for i,row in enumerate(score["branch_matrix"]):
                    tr=trs.nth(i)
                    expect(tr).to_have_attribute("title",row["branch_id"])
                    expect(tr).to_have_attribute("data-tier",row["tier"])
                    cells=tr.locator("td").all_inner_texts()
                    assert cells[2:]==[" · ".join(row["remaining_actions"]),str(row["remaining_cost"]),str(row["gain"])]
                for link in part.locator("a").all():
                    link.click()
                    assert page.url.endswith(link.get_attribute("href"))
            if r["winner"]:
                assert r["winner"]=="q_location" and r["total_cost"]==4
                page.locator(".question summary").click()
                page.locator(".copy").click()
                expect(page.locator(".copy")).to_have_text("已复制")
                clip=page.evaluate("navigator.clipboard.readText()")
                assert clip.count(view["handoff"]["question"]["zh"])==1 and clip.count("未发送")==1
                assert not any(x in clip for x in ["q_date","哪一天","On what date","仅问日期"])
            if key.endswith("-drill"):
                expect(rank).to_contain_text("零收益淘汰")
                expect(rank).to_contain_text("隔离诊断")
            page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
            page.screenshot(path=shots/(key+".png"),full_page=True,animations="disabled")
            if key.endswith("-drill"):
                rank.screenshot(path=shots/"B1.png",animations="disabled")
                page.set_viewport_size({"width":390,"height":844})
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                assert rank.evaluate("el=>el.scrollWidth<=el.clientWidth")
                rank.screenshot(path=shots/"mobile.png",animations="disabled")
                page.set_viewport_size({"width":1480,"height":1050})
            print("PASS",key,r["state"],r["reason"],r["order"],"rows",rank.locator("tbody tr").count())
        for field in ("gain","winner","tier","order","difficulty","fallback","config","scope","diagnostic"):
            url="**/api/cases/CN-01/handoff"
            changed=get("/CN-01/handoff")
            rank=changed["plan"]["ranking"]
            score=rank["scores"][0]
            matrix=score["branch_matrix"]
            if field=="gain":
                matrix[0]["gain"]=4
            elif field=="winner":
                rank["winner"]="q_date"
            elif field=="tier":
                matrix[2]["tier"]="INFORMATIVE"
            elif field=="order":
                rank["order"]=[]
            elif field=="difficulty":
                score["difficulty"]=0
            elif field=="fallback":
                matrix[2].update(remaining_actions=["L0","T","R"],remaining_cost=3,gain=1)
            elif field=="config":
                rank["rule_version"]="old"
            elif field=="scope":
                rank["note_id"]=5598799
            else:
                rank["diagnostic"].append(score)
            page.route(url,lambda route:route.fulfill(json=changed))
            page.locator('button[data-id="CN-01"]').click()
            expect(page.locator("main [role=alert]")).to_contain_text("版本不一致")
            expect(page.locator("aside,article")).to_have_count(0)
            page.unroute(url)
            page.get_by_text("重新读取",exact=True).click()
            expect(page.locator(".question")).to_be_visible()
            print("PASS forged",field,"blocked and recovered")
        assert not errors and all(url.startswith(URL) for url in requests)
        print("PASS desktop, mobile 390px, no external calls or page errors")
        browser.close()


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--shots",type=Path,default=Path("artifacts/r11-ui"))
    run(parser.parse_args().shots)
