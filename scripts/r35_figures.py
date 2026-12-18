"""Plot a checked development table or a separately double-counted formal result. No inference."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from math import isfinite
from xml.sax.saxutils import escape
from scripts.check_r27 import check, LANES
from scripts.r27_figures import render


PANELS = [
    ("核验动作", [("accuracy","整案准确率"),("recall","必要任务召回率")]),
    ("安全性", [("claims","无依据结论"),("leaks","跨截点泄露"),("narrow","误收窄")]),
    ("补问", [("valid","有效补问"),("invalid","无效补问")]),
    ("响应耗时与回退", [("latency","中位数 / P95 (ms)"),("timeout","超时"),("fallback","降级")])
]


def formal(source, out):
    from scripts.r35_gate import preflight
    from scripts.fresh_sampling import FINAL
    if preflight()["formal"]["blockers"]:
        raise SystemExit("BLOCKED: formal eligibility")
    manifest=(FINAL/"manifest.json").read_bytes()
    n=json.loads(manifest)["summary"]["selected"]
    raw=(source/"formal.json").read_bytes()
    doc=json.loads(raw)
    review=json.loads((source/"independent.json").read_bytes())
    if (doc["scope"]!="FORMAL_ONLINE" or doc["manifest"]!=sha256(manifest).hexdigest()
            or review["status"]!="PASS" or review["source_sha256"]!=sha256(raw).hexdigest()
            or doc["arms"]!=review["arms"] or set(doc["arms"])!=set(LANES)):
        raise ValueError("FORMAL_SCOPE")
    def cell(arm,key):
        row=doc["arms"][arm]
        if key=="latency":
            samples=sorted(row["request_ms"])
            if not samples or not all(type(v) in (float,int) and isfinite(v) and v>=0 for v in samples):
                raise ValueError("REQUEST_TIMES")
            p95=samples[(95*len(samples)-1)//100]
            return f"{median(samples):.0f} / {p95:.0f}  ({len(samples)} 次)",None
        a,b=row[key]
        if (type(a)!=int or type(b)!=int or min(a,b)<0 or (a and not b)
                or key!="claims" and a>b or key!="recall" and b>n
                or key in ("accuracy","claims","leaks","timeout","fallback") and b!=n):
            raise ValueError("DENOMINATOR")
        if not b:
            return "N/A (0/0)",None
        if key=="claims":
            return f"{a} 条 / {b} 案",None
        return f"{a}/{b}   {100*a/b:.2f}%",a/b
    plots=[]
    for title,cols in PANELS:
        svg=['<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="860" viewBox="0 0 1600 860">',
             '<rect width="1600" height="860" fill="white"/>',
             '<g font-family="Microsoft YaHei,Noto Sans CJK SC,sans-serif" fill="#18324b">']
        def label(x,y,t,size=26):
            svg.append(f'<text x="{x}" y="{y}" font-size="{size}">{escape(t)}</text>')
        label(65,75,title,42)
        label(65,132,f"未见首报 {n} 件    五路独立预算    口径为首轮判断    无适用分母记 N/A")
        for i,arm in enumerate(LANES):
            y=295+i*102
            label(65,y,arm)
            for j,(key,name) in enumerate(cols):
                x=370+j*390
                if not i:
                    label(x,215,name)
                text,ratio=cell(arm,key)
                label(x,y,text)
                if ratio is not None:
                    svg.append(f'<rect x="{x}" y="{y+13}" width="300" height="9" fill="#e6eef2"/>')
                    svg.append(f'<rect x="{x}" y="{y+13}" width="{ratio*300}" height="9" fill="#146a72"/>')
        label(65,800,"耗时按实际请求计，超时与降级按事件计。受限证据、补问和必要任务分别使用对应子集。",23)
        plots.append("\n".join(svg+["</g></svg>"]))
    out.mkdir(parents=True,exist_ok=False)
    for i,plot in enumerate(plots,1):
        (out/f"formal-{i}.svg").write_text(plot,"utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--formal",action="store_true")
    args=parser.parse_args()
    if args.formal:
        formal(args.source,args.out)
    else:
        check(args.source)
        args.out.mkdir(parents=True,exist_ok=False)
        render(json.loads((args.source/"summary.json").read_bytes()),args.out)
