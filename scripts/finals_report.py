"""Build an editable local HTML technical report and print it with the locked browser."""
from pathlib import Path
from html import escape as e
import json
import os
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
D=ROOT/"docs/开发记录/24轮/第24轮"
os.environ["PLAYWRIGHT_NODEJS_PATH"]=shutil.which("node") or "node"
from playwright.sync_api import sync_playwright

CHAPTERS=["现场与职责","协作开发","证据与决策","工作台","开发验证","复现与边界"]
PAGES=json.loads((D/"04-内容源.json").read_text(encoding="utf8"))
CHECKS={"J":"py -3.12 -X utf8 scripts/judge.py",
        "A":"backend/.venv/Scripts/python.exe -X utf8 scripts/verify_replay.py --case 4927158",
        "D":"py -3.12 scripts/check_r22.py docs/开发记录/24轮/第22轮/开发验证",
        "E":"py -3.12 scripts/finals_evidence.py --replay artifacts/PDF-replay"}
CSS="""
@page{size:1200px 800px;margin:0}
*{box-sizing:border-box}
body{margin:0;color:#133448;font-family:"Microsoft YaHei","Noto Sans CJK SC",sans-serif;background:#dbe6e5;-webkit-print-color-adjust:exact;print-color-adjust:exact}
section{position:relative;width:1200px;height:800px;background:#fffefa;break-inside:avoid;break-after:page;padding:44px 62px}
section:last-of-type{break-after:auto}
@media screen{section{margin:20px auto;box-shadow:0 2px 12px #25465829}}
header,footer,.row,.chips,.bar{display:flex;align-items:center;justify-content:space-between}
header{font-size:16px;letter-spacing:1px;font-weight:700;color:#14645d}
.brand{display:flex;align-items:center;gap:16px;color:#17394b}
.mark{display:inline-block;width:36px;height:20px;background:repeating-linear-gradient(90deg,#078278 0 5px,transparent 5px 10px);transform:skew(-22deg)}
header i{display:inline-block;width:44px;background:#dfe9e7;height:5px;margin-right:4px}
i.current{background:#ee7544}
h1{font-size:42px;letter-spacing:-1px;line-height:1.33;margin:34px 0 10px;font-weight:700}
.lead{font-size:21px;line-height:1.65;color:#496270;max-width:1040px;margin:0}
.body{position:absolute;top:245px;left:62px;right:62px;height:438px;display:grid;grid-template-columns:385px 1fr;gap:46px}
.prose{display:flex;flex-direction:column;justify-content:center;gap:25px}
.prose p{margin:0;line-height:1.78;font-size:18px;letter-spacing:.1px}
.prose p:before{display:block;content:"";width:24px;height:3px;background:#148979;margin-bottom:9px}
.prose p:first-child:before{background:#ed7b46}
figure{margin:0;height:438px;display:flex;flex-direction:column}
.art{background:#ecf4f0;flex:1;display:flex;min-height:0;position:relative;flex-direction:column;justify-content:center;padding:25px 32px;gap:15px;border-top:4px solid #148579}
figcaption{font-size:14px;margin-top:10px;line-height:1.5;color:#536e76}
footer{position:absolute;bottom:30px;left:62px;right:62px;border-top:1px solid #b6cecc;padding-top:13px;font-size:13px;color:#4e6770}
footer b{font:700 17px Consolas;color:#106660}
code,small,.mono{font-family:Consolas,"Microsoft YaHei",monospace}
small{font-size:15px;letter-spacing:.7px;color:#146660}
.art strong{font-size:28px}
.art p{margin:0;font-size:18px;line-height:1.55}
.art em{font-size:20px;font-style:normal;font-weight:bold;color:#086f62}
.row{padding:11px 0;gap:15px;border-bottom:1px solid #bfd4d2;font-size:17px}
.row:last-child{border:0}
.row b{font:700 19px Consolas,"Microsoft YaHei";color:#16566a;flex-shrink:0}
.row span{flex:1}
.row code{font-size:16px}
.tag{font-size:14px;letter-spacing:1px;padding:4px 10px;background:#116b61;color:white}
.readout{background:#103346;color:#f1f7f6;border-top-color:#ed7b46}
.readout small,.readout em,.readout .row b{color:#8ce2cc}
.readout .row{border-color:#385668}
.quote{font:26px/1.4 "Microsoft YaHei",sans-serif}
.chips{gap:10px}
.chips div{background:white;color:#214252;padding:16px;flex:1;min-height:96px;border-left:3px solid #148579}
.chips strong{display:block;font-size:32px;color:#0d7468}
.chips div:last-child{border-color:#ef8048}
.chips span{font-size:16px}
.tight{gap:3px}.tight .row{padding:7px 0}.tight .row b{font-size:16px}
.pic{display:grid;grid-template-columns:1fr 1fr;gap:15px;padding:0;border:0;background:transparent;align-items:center}
.pic img{max-height:404px;object-fit:contain;width:100%;border:1px solid #c7d9d6}
.pic img:only-child{grid-column:span 2}
.shot .body,.close .body{grid-template-columns:339px 1fr;gap:29px}
.shot .prose p,.close .prose p{font-size:17px}
.mobile .pic{grid-template-columns:170px 1fr;background:#ecf4f0;gap:20px;padding:5px 18px}
.mobile .pic img{height:389px;border:0}
.mobile .pic p{margin:12px 0;font-size:19px}
.pair .pic{display:flex;justify-content:center;gap:12px}
.pair .pic img{max-height:181px;width:273px;object-fit:contain}
.pair .pic .row{width:100%;justify-content:start;padding:0 0 7px}
.pair .pic .row b{font-size:32px}
.bar{font-size:17px;gap:13px}
.bar label{flex:0 0 140px}.track{background:#d7e6e2;flex:1;height:18px}.bar i{display:block;height:100%;background:#0f8375}
.bar b{font:700 20px Consolas;flex:0 0 95px}
.cover{background:#0c2e41;color:white}
.cover header,.cover .brand,.cover footer,.cover footer b{color:#a7dcd1}
.cover .mark{background:repeating-linear-gradient(90deg,#8adfc7 0 5px,transparent 5px 10px)}
.cover h1{font-size:78px;margin:128px 0 16px;letter-spacing:4px}
.cover h2{font-size:28px;color:#a1e5d2;margin:0 0 50px}
.cover .sub{font-size:22px;width:414px;line-height:1.8}
.cover .credit{position:absolute;bottom:120px;line-height:1.9;color:#c0dcd7;font-size:15px}
.cover svg{position:absolute;right:12px;top:100px;width:610px}
"""
def row(left,body="",right=""):
    return f"<div class='row'><b>{left}</b><span>{body}</span><code>{right}</code></div>"

def rows(items):
    return "".join(row(*r) for r in items)

def chips(*items):
    return "<div class='chips'>"+''.join(f"<div><strong>{a}</strong><span>{b}</span></div>" for a,b in items)+"</div>"

def bars(items):
    return "".join(f"<div class='bar'><label>{label}</label><div class='track'><i style='width:{v}%'></i></div><b>{value}</b></div>" for label,v,value in items)

def picture(source,alt):
    return f"<img src='{e(source)}' alt='{e(alt)}'>"

def cover():
    stripes="".join(f'<rect x="{x}" y="280" width="13" height="52" fill="#dbf6e9"/>' for x in range(157,453,27))
    return f"""<h1>只补问一句</h1><h2>城市过街设施报错高可信核验工作台</h2>
    <div class="sub">一条含糊的地图报错，<br>如何变成一份可以执行的核验单？</div>
    <div class="credit">AI 创新应用挑战赛　／　技术报告<br>公开事件复盘与中文演练　·　开发验证版</div>
    <svg viewBox="0 0 610 610" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="原位与邻近核验范围的过街点示意图">
    <g transform="rotate(-23 305 305)">
    <path d="M5 210H605 M5 402H605 M165 0V610 M445 0V610" fill="none" stroke="#235469" stroke-width="2"/>
    <rect x="197" y="0" width="216" height="610" fill="#184357"/>
    <path d="M305 0V610" stroke="#81adad" stroke-width="3" stroke-dasharray="20 15"/>
    <circle cx="305" cy="305" r="230" fill="#118575" fill-opacity=".24" stroke="#69cdb9" stroke-width="2" stroke-dasharray="5 8"/>
    <circle cx="305" cy="305" r="107" stroke="#73e1c7" fill="#106e69" stroke-width="2"/>
    {stripes}</g>
    <circle cx="305" cy="305" r="23" fill="#fa8b51" stroke="#092d40" stroke-width="7"/>
    <path d="M322 282L412 167H562" fill="none" stroke="#fa8b51" stroke-width="2"/>
    <text x="415" y="153" fill="#ffae7b" font-size="20">过街点 · 示意</text>
    </svg>"""

def graphic(p):
    g=p["graphic"]
    alt=p["alt"]
    style=""
    if g=="quote":
        style="readout"
        content="""<small>#4927158　／　n1　　2025-08-24</small><div class="quote">“Crossing island removed - is this temporary or permanent?”</div>
        <small>#4927158　／　n2　　2026-09-23</small><div class="quote">“no traffic island here, can see new asphalt”</div>
        <p>两条记录都没有确认永久拆除。</p>"""
    elif g=="tri":
        content="<small>负责核验的人接下来要做什么？</small>"+rows([("DIRECT","检查已明确的标注位置","原位核验"),("ASK","请合格观察者定位同一设施","草稿待审"),("WAIT","列出尚未确认的范围与盲区","转人工")])+"<p>三条路径共用同一套引用与交接要求。</p>"
    elif g=="road":
        style="tight"
        content=rows([("01–04","最小闭环与免 Key 演示","M1"),("05–08","截点、图文证据与确定性守卫","M2"),("09–12","动作成本与唯一问句","M3"),("13–16","实答、撤回、锁判与交接","M4"),("17–20","地图、SSE 与模型联调","M5 待验"),("21–24","对照评测与评审资料","M6 待验")])
    elif g=="contract":
        style="readout"
        content="<small>R11　/　原始约束摘录</small><strong>“禁止模型自行指定收益”</strong><p>把一句要求拆成三条可执行断言</p>"+rows([("01","候选不得携带排序结果"),("02","从冻结成本独立计算剩余工作量"),("03","日期诊断不得进入对外问题")])
    elif g.startswith("chain"):
        rules={
        "chain1":("倒填可见时间","2bd0468","b013af3","失效版本与幂等键","04f9d1b","7229172","截点 A 只能读到 n1、n2。"),
        "chain2":("复现旧行为","f8b1f28","2 failed","保持测试不变","d555b6c","2 passed","full = list(dict.fromkeys(full))"),
        "chain3":("否定与观察范围","af909f6","0ffd380","回滚口径","97bbeac","5f29145","检查引用、版本和实际写入的全部表。"),
        "chain4":("原生锚点与恢复","a55a9dc","8be2b0f","任务与进度语义","ed7518f","40ee36e","两项任务 + 六段进度，分别呈现。")}
        a,b,c,x,y,z,msg=rules[g]
        style="readout"
        content=f"<small>GIT　／　{'历史版本同条件复演' if g=='chain2' else '问题检查点 → 修复检查点'}</small>"+rows([(a,b,c),(x,y,z)])+f"<strong style='font-size:23px'>{msg}</strong><p>核查入口　docs/ai-evolution/Chain-0{g[-1]}.md</p>"
    elif g=="arch":
        content=rows([("01","地图、原文与交接面板","Next.js"),("02","六阶段进度及游标续读","SSE"),("03","截点授权和结构校验","FastAPI"),("04","受控抽取、规则门控和排序","Python"),("05","审计归档、锁判版本和揭示","SQLite")])
    elif g=="ab":
        content="<small>2026-09-23　/　UTC　/　#4927158</small>"+rows([("A　09:34:44","n1 · n2","17bff50a…"),("锁定","绑定版本与首次审计","禁止预读"),("B　17:57:24","+ b2 · b3a · b3","01398d97…")])+chips(("WAIT","首判 · 4 项"),("WAIT","揭示后 · 4 项"))
    elif g=="refs":
        content="<small>从原文到交接　/　以截点 B 的路口询问为例</small>"+rows([("01","原文片段 b2","10:57:17Z"),("02","抽取观察 o4","路口东北侧"),("03","决策引用关联观察","WAIT"),("04","交接证据返回原文 b2","可回跳")])+"<p>观察是核验线索，路口方位仍要现场确认。</p>"
    elif g=="actions":
        content=rows([("L0","原位核验　≤ 5 m","1"),("LN","邻近核验　&gt; 5 m，≤ 30 m","1"),("T","施工核验　围挡、临时通道","1"),("R","历史核验　误录、移位、变化","1")])+"<em>当前总成本　1 + 1 + 1 + 1 = 4</em>"
    elif g=="math":
        style="readout"
        content="""<small>可解信息　/　INFORMATIVE</small><strong>G(q) = min [ C(A) − C(A<sub>b</sub>) ]</strong>
        <p>b 遍历可解分支。A 为当前动作集合，A<sub>b</sub> 为假设收到答复后的剩余集合。C 按冻结单位成本求和。</p>
        <em>可解集非空，且 G(q) ≥ 1 才能入围。</em>
        <small>安全回退　/　DEGRADED_FALLBACK</small><p>对每个回退分支，剩余集合必须等于 A，净收益为 0。</p>"""
    elif g=="matrix":
        style="tight"
        data=json.loads((D/p['asset']).read_text(encoding="utf8"))["branch_matrix"]
        score=data["scores"][0]
        content="<small>分支　　　　　　　　剩余动作　　　　　　成本　 /　收益</small>"
        for x in score["branch_matrix"]+data["diagnostic"][0]["branch_matrix"][:1]:
            content+=row(x["branch_id"],"",",".join(x["remaining_actions"])+"　　"+str(x["remaining_cost"])+"　/　"+str(x["gain"]))
        content+="<em>Q1　min(1, 1) = 1　　 Q2　min(0) = 0</em>"
    elif g=="works":
        content="<small>COVERAGE-WORKS-01　/　合成对照</small>"+rows([("漏列","PARTIAL_SITE_OBSERVATION","拒收"),("补齐","定位变化与原位确认均净减 1","试算 1"),("生产","围挡和临时绕行导致高风险","WAIT")])+chips(("0","T02 调用"),("4","当前成本"),("0","实际撤销"))
    elif g=="flow":
        content="<small>合格观察者演练　/　同一工作流</small>"+chips(("4","开始演练"),("3","准确定位"),("4","错对象反证"))+rows([("定位后","L0　T　R","优先核验"),("撤回后","L0　LN　T　R","WAIT")])+"<p>撤回记录保留旧优先项标识。发问预算已使用一次。</p>"
    elif g in ("shot","close","mobile","pair"):
        style="pic"
        content=picture(p["asset"],alt)
        if g=="mobile":
            content+="""<div><small>CN-01　/　中文迁移演练</small>
            <p>标注点以东 30 米内同一处过街设施的核查结果是什么？</p>
            <p>What did your check find for the same crossing within 30 m east of the pin?</p>
            <em>同一问题　·　尚未发送</em></div>"""
        if g=="pair":
            content="".join("<div class='row'>"+picture("运行/1440/5598799-drill/"+name+".png",txt)+f"<div><b>{cost} 项</b><p>{txt}</p></div></div>" for name,cost,txt in [("LOCATED",3,"准确定位 · 优先核验"),("WRONG_OBJECT",4,"错对象 · 恢复 LN")])
    elif g=="lanes":
        content=rows([("Main","完整门控与收益排序"),("B1","固定字段次序"),("B2","通用澄清问句","夹具排除"),("No-Gain-Ranker","只替换排序"),("Text-Only","只关闭视觉")])
    elif g=="cohort":
        style="readout"
        content=chips(("160","历史索引"),("142","风险组"),("0","可直接封存"))+"<strong>正式评测　BLOCKED</strong><p>50 米空间邻近归组，结合对象与事件。<br>筛选窗口取自 2026-12-12 冻结的伦敦候选池。</p><small>计划 20–30 个独立未见事件，未用演练补齐。</small>"
    elif g=="results":
        content="<small>动作综合准确率　/　国际开发首轮　n = 5</small>"+bars([(x,0 if x=="B2" else 100,"N/A" if x=="B2" else "5/5") for x in ["Main","B1","B2","去收益排序","关闭视觉"]])+"<p>B2 缺失，空白不代表零分。没有真实模型对照成绩。</p>"
    elif g=="ablate":
        content="<small>开发集　/　主策略减去对照策略</small>"+rows([("B1","两者全部命中","0 个百分点"),("B2","真实调用未执行","N/A"),("去排序","差异未显现","0 个百分点"),("去视觉","差异未显现","0 个百分点")])+"<em>正式目标 +10 个百分点　·　尚未验证</em>"
    elif g=="dual":
        content=chips(("5","公开首轮"),("0","认证实答"),("0","共同实答"))+rows([("无后续","封存抽检无样本","N/A"),("仅闭单","封存抽检无样本","N/A"),("匹配实答","封存抽检无样本","N/A")])+"<small>正式抽检种子 20261213　/　各层空缺</small>"
    elif g=="timing":
        items=[]
        for tag,label in (("cold","全新安装"),("cache","已有缓存"),("installed","已有依赖")):
            wall=json.loads((D/f"运行/{tag}-trial.json").read_text("utf8"))["wall"]
            items.append((label,wall/6,f"{wall:.3f}s"))
        content="<small>本地 Git 克隆起算　/　全轨为 600 秒</small>"+bars(items)+"""<p>冷安装包含浏览器下载约 78 秒。预填缓存使用已有浏览器与安装包，已装依赖路径重新复制前端模块。</p><small>从完整 Git 根目录运行</small><code>py -3.12 scripts/judge_clone.py "artifacts/演练01" --cold</code>"""
    else:
        raise ValueError(g)
    return f"<figure><div class='art {style}'>{content}</div><figcaption>图 {p['page']:02}　{alt}</figcaption></figure>"


def render():
    sections=[]
    plan=["# 技术文档逐页素材索引","",
          "共28页，封面计入总数。页码与同目录 PDF 一一对应。插图数据为开发验证或历史复盘，标注演练的条目不计入真实分母。所有命令在完整 Git 仓库根执行，每次复演须使用新目录。",""]
    for p in PAGES:
        i=p["page"]
        group=next(j for j,last in enumerate([3,9,17,21,26,28]) if i<=last)
        if not (D/p["asset"]).is_file() or not (ROOT/p["code"]).is_file():
            raise ValueError(p["asset"])
        progress="".join("<i class='current'></i>" if n==group else "<i></i>" for n in range(6))
        header=f"<header><span class='brand'><b class='mark'></b>只补问一句　 /　 技术报告</span><span>{progress}　{group+1:02}　{CHAPTERS[group]}</span></header>"
        source=p["asset"].split("/")[-1]
        footer=f"<footer><span>2026.12.13　·　开发验证　/　OSM 数据 © OpenStreetMap contributors · ODbL</span><span>资料　{source}　 ·　详见逐页索引 {i:02}</span><b>{i:02} / 28</b></footer>"
        main=cover() if i==1 else f"<h1>{e(p['title'])}</h1><p class='lead'>{e(p['lead'])}</p><div class='body'><div class='prose'>"+''.join("<p>"+e(t)+"</p>" for t in p["paragraphs"])+"</div>"+graphic(p)+"</div>"
        sections.append(f"<section class='{p['graphic']}'>{header}{main}{footer}</section>")
        detail={"cover":"路口环带原创示意。下列实拍材料用于核对。","pair":"上图 [LOCATED](运行/1440/5598799-drill/LOCATED.png)，下图为撤回。","mobile":"[中文](运行/390/CN-01/base-zh.md)及[英文](运行/390/CN-01/base-en.md)","timing":"另见[缓存](运行/cache-trial.json)和[已安装](运行/installed-trial.json)。"}.get(p["graphic"],"")
        plan+= [f"## P{i:02}　{p['title']}","",f"章节　{CHAPTERS[group]}　｜　评分　{p['weight']}","",p["lead"],"",*["- "+t for t in p["paragraphs"]],"",f"图示与替代文字　{p['alt']}。{detail}","",f"[对应材料与引用]({p['asset']})　·　[实现入口](../../../../{p['code']})　·　[评分查证](02-评分索引.md)","","复核命令　`"+CHECKS[p["test"]]+"`",""]
    plan+=["地理数据 [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)，[ODbL](https://opendatacommons.org/licenses/odbl/1-0/)。技术报告展示的是历史快照，地图变更由人工确认。",""]
    (D/"04-逐页蓝图.md").write_text("\n".join(plan),encoding="utf8",newline="\n")
    file=D/"04-技术报告.html"
    file.write_text("<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>只补问一句 · 技术报告</title><style>"+CSS+"</style><body>"+"".join(sections)+"</body></html>",encoding="utf8",newline="\n")
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        page=browser.new_page()
        page.goto(file.as_uri())
        page.emulate_media(media="print")
        page.evaluate("document.fonts.ready")
        errors=page.evaluate("""() => [...document.querySelectorAll("section")].flatMap((s,i)=>{
          const rect=x=>x.getBoundingClientRect(), base=rect(s), footer=rect(s.querySelector("footer"))
          let list=[]
          for(const x of s.querySelectorAll("p, b, small, code, em, img, strong, figcaption, h1, span")){
            const b=rect(x)
            if(b.left<base.left-1 || b.right>base.right+1 || (!x.closest('footer') && b.bottom>footer.top-3) || (x.tagName==='IMG'&&!x.naturalWidth)) list.push([i+1,x.tagName,x.innerText?.slice(0,20)])
          }
          for (const x of s.querySelectorAll(".art,.body,.prose,.row")){
            if (x.scrollHeight>x.clientHeight+2 || x.scrollWidth>x.clientWidth+2) list.push([i+1,x.className,x.scrollHeight,x.clientHeight,x.scrollWidth,x.clientWidth])
          }
          let lead=s.querySelector('.lead')
          if(lead && rect(lead).bottom>rect(s.querySelector('.body')).top)list.push([i+1,'lead'])
          return list
        })""")
        print("layout",errors,flush=True)
        if errors:
            raise SystemExit(1)
        page.pdf(path=D/"只补问一句-技术报告.pdf",print_background=True,prefer_css_page_size=True)
        browser.close()
    print("PASS",len(PAGES),"sections")

if __name__=="__main__":
    render()
