"""Self-contained SVGs, always labelled as development examples."""
from xml.sax.saxutils import escape


def render(table, folder):
    values = {(r["strategy"], r["metric"]): r for r in table if r["pool"]=="international"}
    panels = [
        ("整案核验与必要任务", [("accuracy","整案正确率"), ("recall","必要任务召回率")],
         "分母分别为国际首报事件数与必要任务数。遗漏任一任务，整案判错。"),
        ("安全性检查", [("claims","无依据结论数"), ("leaks","跨截点泄露"), ("narrow","受限时误收窄")],
         "首列为结论条数及受检案数。误收窄只检查弱证据或遮挡子集。"),
        ("补问有效性", [("valid","有效补问"), ("invalid","无效补问")],
         "国际开发首报未触发补问。合成观察者与中文演练另表列示。"),
        ("调用与回退", [("online_ms","供应商耗时"), ("timeout","出现超时的案次"), ("fallback","含降级标记的案次")],
         "无在线耗时分布。后两列为离线记录，降级含未缓存图片，不代表供应商故障。"),
    ]
    for idx, (title, specs, note) in enumerate(panels,1):
        svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1500" height="830" viewBox="0 0 1500 830">',
               '<rect width="1500" height="830" fill="white"/>',
               '<g font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif" fill="#17263b">']
        def label(x,y,s,size=24,color="#17263b",weight=400):
            svg.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}">{escape(s)}</text>')
        label(70,68,f"0{idx}   {title}",38,weight=700)
        label(70,119,"开发验证示例    /    仅国际公开首报  n = 5    /    离线回放    /    无正式成绩",26,"#994021")
        w = 1080 // len(specs)
        for j,(_,desc) in enumerate(specs):
            label(355+j*w,190,desc,25,weight=700)
        for i,arm in enumerate(("Main","B1","B2","No-Gain-Ranker","Text-Only")):
            y = 261+i*90
            svg.append(f'<rect x="60" y="{y-42}" width="1380" height="83" fill="{("#f2f6fa" if i%2==0 else "#fff")}"/>')
            label(80,y,arm,26)
            for j,(key,_) in enumerate(specs):
                x=355+w*j
                r=values[arm,key]
                text="N/A" if not r["d"] else f'{r["n"]} 条 · {r["d"]} 案'
                if r["pct"]!="N/A":
                    text=f'{r["n"]} / {r["d"]}     {r["pct"]}%'
                    svg.append(f'<rect x="{x}" y="{y+13}" width="{w-80}" height="7" fill="#d8e1eb"/>')
                    svg.append(f'<rect x="{x}" y="{y+13}" width="{(w-80)*float(r["pct"])/100}" height="7" fill="#167572"/>')
                label(x,y,text,25)
        label(70,729,note,24)
        label(70,784,"B2 仅检查输出格式，未接入供应商。N/A 表示缺少适用分母或没有观测。",23,"#526378")
        (folder/f"dev-{idx}.svg").write_text("\n".join(svg+["</g></svg>"]), "utf8", newline="\n")
