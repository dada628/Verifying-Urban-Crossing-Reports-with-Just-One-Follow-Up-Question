"""Draw quantitative charts from independently validated development records."""
from pathlib import Path
from functools import lru_cache
import argparse
import os
from PIL import Image, ImageDraw, ImageFont

from check_r22 import validate, csv_rows, read

NAVY="#102B45"
INK="#203952"
TEAL="#00766E"
GREY="#526C7E"
LINE="#D9E3E9"
AMBER="#A44716"
MUTED="#EEF3F6"
LANES=["Main","B1","B2","No-Gain-Ranker","Text-Only"]
GROUPS={"international":"国际首轮","chinese":"中文迁移","synthetic":"合成资格","history":"授权历史"}


@lru_cache(None)
def font(size,bold):
    return ImageFont.truetype(str(fonts[int(bold)]),size)


def text(x,y,value,size=36,color=INK,bold=False,anchor="lm"):
    f=font(size,bold)
    box=pen.textbbox((x,y),str(value),font=f,anchor=anchor)
    if box[0]<0 or box[2]>2600 or box[3]>1520:
        raise ValueError("Text outside chart")
    pen.text((x,y),str(value),font=f,anchor=anchor,fill=color)


def rect(x,y,w,h,color,r=13):
    pen.rounded_rectangle((x,y,x+w,y+h),r,fill=color)


def start(number,title,sub):
    global pen,img
    img=Image.new("RGB",(2600,1520),"#F6F9FB")
    pen=ImageDraw.Draw(img)
    rect(0,0,2600,15,TEAL,0)
    text(112,99,"只补问一句    /    评测方法复验      +      R22",34,TEAL,True)
    text(2488,99,number+"    /    03",36,GREY,True,"rm")
    text(112,209,title,69,NAVY,True)
    text(112,310,sub,37,GREY)
    rect(112,386,2376,816,"white",28)


def finish(name,note):
    text(115,1280,note,35,INK)
    rect(112,1350,2376,2,LINE,0)
    text(112,1428,"仅开发验证    ·    未运行正式留出集    ·    B2 仅测契约",35,AMBER,True)
    text(2488,1428,"数据源   dev/report.json   /   metrics.csv",30,GREY,False,"rm")
    img.save(out/name,dpi=(300,300))


def value(lane,k,pool="international"):
    x=index[pool,lane,k]
    if not int(x["d"]):
        return "N/A"
    if k.endswith("_count"):
        return x["n"]+" 件"
    return x["n"]+"/"+x["d"]+"   "+str(round(float(x["percent"])))+"%"


def plot():
    def num(key):
        return int(index["international","Main",key]["n"])
    size=index["international","Main","action_accuracy"]["d"]
    weak=index["international","Main","weak_narrowing"]["d"]
    ask=index["international","Main","invalid_ask"]["d"]
    start("01","国际开发首轮  /  动作与安全性对照",
          f"四路主比较与独立视觉消融分列。主策略覆盖 {size} 个已知事件，合理 WAIT {num('reasonable_wait')} 个，正确 DIRECT {num('correct_direct')} 个，ASK {ask} 个。")
    for x,label in [(170,"策略"),(780,"动作准确率"),(1190,"无依据结论"),(1545,"误收窄率"),(1900,"无效补问率"),(2270,"截点泄露")]:
        text(x,476,label,36,GREY,True,"lm" if x==170 else "mm")
    for i,name in enumerate(LANES):
        y=610+126*i
        rect(154,y-60,2280,2,LINE,0)
        text(170,y,name,39,NAVY,True)
        if i==4:
            text(170,y+43,"独立视觉消融",26,GREY)
        for x,k in zip((780,1190,1545,1900,2270),("action_accuracy","unsupported_count","weak_narrowing","invalid_ask","scope_leak_count")):
            val=value(name,k)
            if val=="N/A":
                text(x,y,val,36,GREY,False,"mm")
            else:
                rect(x-150,y-42,300,84,"#E4F5F1" if x==780 else MUTED)
                text(x,y,val,36,TEAL if x==780 else INK,True,"mm")
    finish("01-outcomes.png",f"主策略的误收窄分母为 {weak}，无效补问分母为 {ask}。N/A 表示没有可计算的比率。")

    start("02","消融对照  /  当前数据无法区分模块贡献",
          "按组显示 Main 的动作准确率减去各对照的准确率，单位为百分点。零差值仅描述开发样本。")
    for x,t in zip((748,1234,1744,2220),("B1","B2","关闭收益排序","关闭视觉线索")):
        text(x,475,t,37,GREY,True,"mm")
    for j,(p,label) in enumerate(GROUPS.items()):
        y=620+151*j
        rect(154,y-76,2280,2,LINE,0)
        text(170,y,label,40,NAVY,True)
        text(408,y,"n = "+index[p,"Main","action_accuracy"]["d"],31,GREY)
        for x,lane in zip((748,1234,1744,2220),LANES[1:]):
            delta=deltas[p,lane]
            if delta=="N/A":
                text(x,y,delta,38,GREY,False,"mm")
                continue
            text(x,y-19,delta,42,TEAL,True,"mm")
            rect(x-140,y+29,280,5,LINE,0)
            dot=x+round(float(delta)*1.4)
            pen.ellipse((dot-12,y+19,dot+12,y+43),fill=TEAL)
    finish("02-ablation.png","两条 ASK 各只有一个合格候选。唯一可用图像是中文演练示意图，真实照片可比样本为 0。")

    start("03","样本流向  /  旧索引没有独立未见事件",
          "第 3 轮固定窗口重算。前两项按记录计数，归组后按事件计数。旧索引已在开发阶段接触。")
    for j,(name,key) in enumerate([("接口记录","source_rows"),("首报关键词命中","keyword_hits"),("全部记录归组","groups"),("合格未见事件",None)]):
        y=500+j*134
        n=pool["frozen"][key] if key else pool["eligible"]
        text(182,y,name,37,NAVY,True)
        rect(580,y-23,1536,46,MUTED)
        if n:
            rect(580,y-23,round(1536*n/pool["frozen"]["source_rows"]),46,TEAL if j!=2 else "#3461A3")
        text(2380,y,str(n),52,AMBER if n==0 else NAVY,True,"rm")
    rect(160,987,2280,164,MUTED)
    for j,(label,num) in enumerate([("开发首轮",index["international","Main","action_accuracy"]["d"]),
                                   ("认证实答",index["international","Main","real_reply_accuracy"]["d"]),
                                   ("四路实答交集",index["international","Main","common_reply_accuracy"]["d"])]):
        x=230+744*j
        text(x,1069,label,38,NAVY,True)
        text(x+586,1069,num if int(num) else "0  /  N/A",43,TEAL if int(num) else AMBER,True,"rm")
    finish("03-cohort.png",f"历史手册曾记 {pool['history']['keyword_hits']} 条关键词命中。本次以冻结索引的 {pool['frozen']['keyword_hits']} 条为准，未把中文迁移或合成演练加入首轮。")


def markdown(root):
    headings={"action_accuracy":"动作准确率","unsupported_count":"无依据结论","scope_leak_count":"截点泄露",
              "weak_narrowing":"误收窄率","invalid_ask":"无效补问","reasonable_wait":"合理 WAIT",
              "valid_ask":"有效 ASK","task_recall":"任务召回","real_reply_accuracy":"实答","common_reply_accuracy":"共同实答"}
    cases=csv_rows(root/"cases.csv")
    lines=["# 第22轮开发验证统计","",
           "正式评测 BLOCKED。下表由已复核的开发记录生成。N/A 表示未运行或分母为零。成本按单条路径在组内求和。B2 全部为契约夹具，排除计分。",""]
    for p,label in GROUPS.items():
        lines.extend(["## "+label,"","| 路径 | "+" | ".join(headings.values())+" | 成本 |",
                      "|"+"---|"*(len(headings)+2)])
        for lane in LANES:
            group=[r for r in cases if r["pool"]==p and r["strategy"]==lane and r["status"] in ("PASS","FAIL")]
            cost=str(sum(int(c["cost"]) for c in group)) if group else "N/A"
            lines.append("| "+" | ".join([lane]+[value(lane,k,p) for k in headings]+[cost])+" |")
        lines.append("")
    for title,name in [("动作与安全性","01-outcomes"),("消融差异","02-ablation"),("抽样与分母","03-cohort")]:
        lines.extend([f"![{title}]({name}.png)",""])
    (out/"report.md").write_text("\n".join(lines),encoding="utf8",newline="\n")


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("root",type=Path)
    ap.add_argument("out",type=Path)
    font_dir = Path(os.environ.get("SystemRoot", ".")) / "Fonts"
    ap.add_argument("--regular",default=str(font_dir / "msyh.ttc"))
    ap.add_argument("--bold",default=str(font_dir / "msyhbd.ttc"))
    args=ap.parse_args()
    fonts=args.regular,args.bold
    validate(args.root)
    pool=read(args.root/"pool.json")
    index={(r["pool"],r["strategy"],r["metric"]):r for r in csv_rows(args.root/"metrics.csv")}
    deltas={(r["pool"],r["comparison"]):r["main_minus_pp"] for r in csv_rows(args.root/"delta.csv")}
    out=args.out
    out.mkdir(parents=True,exist_ok=False)
    plot()
    markdown(args.root)
    print("PASS three development charts 2600 x 1520")
