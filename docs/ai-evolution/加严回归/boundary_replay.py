"""已知反例复算。对照同一范围内的合法输入。仅在临时库演练，不接入网络或评测数据。"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import runpy
import sqlite3
import sys

FULL = ["L0","LN","T","R"]
SMALL = ["L0","T","R"]
A = "斑马线偏离路口，离原标注点"
B = "2026年12月10日，同一路口标注点以东30米内各侧人行道我都检查过了，无遮挡，没找到同一处过街点。"
C = "2026年12月10日，我在标注点以东12米处找到了同一处过街点。"
CASES = [
    ("A1", A+"30米。", ["LN"], "明确在边界上"),
    ("A2", A+"30米以外。", FULL, "不在标注范围内"),
    ("A3", A+"三十多米。", FULL, "可能落在范围之外"),
    ("A4", A+"超过30米。", FULL, "上界和前缀表达一致"),
    ("B1", B, SMALL, "完整覆盖后未见"),
    ("B2", B+"路口的东南角我忘了去。", FULL, "漏查一角"),
    ("B3", B+"但是东侧施工区域没法进去。", FULL, "有区域不可达"),
    ("B4", B+"我忘了带笔，后来用手机记录。", SMALL, "忘带物品不影响核验"),
    ("C1", C, SMALL, "亲历定位"),
    ("C2", C+"我人在家里，视频是朋友发来的。", FULL, "第三方视频"),
    ("C3", C+"看的是三年前的视频。", FULL, "时间不匹配"),
    ("C4", C+"后来发现走错地方了。", FULL, "对象不匹配"),
]
def check(path):
    env=runpy.run_path(str(path/"replay.py"))
    service=env["main"]
    service.DATABASE=env["WORK"]/"bound.sqlite"
    results=[]
    try:
        with closing(sqlite3.connect(service.DATABASE)) as db:
            for migration in sorted(service.SQL.parent.glob("*.sql")):
                db.executescript(migration.read_text("utf8"))
        for key,text,expected,why in CASES:
            manual=key.startswith("A")
            raw=env["intake" if manual else "answer"](text)
            state="WAIT" if expected==FULL else ("DIRECT" if manual else "PRIORITIZED")
            ok=raw["state"]==state and raw["actions"]==expected and raw["cost"]==len(expected)
            if not manual:
                ok &= raw["asked"]==1 and raw["replay"] and raw["priority"]==(expected==SMALL)
                ok &= raw["removed"]==(["LN"] if expected==SMALL else [])
            results.append(dict(key=key,text=text,explanation=why,expected=expected,
                                expected_state=state,state=raw["state"],actual=raw["actions"],
                                reason=raw["reason"],cost=raw["cost"],asked=raw.get("asked",0),
                                matched=ok))
            print("PASS" if ok else "FAIL",key,why,raw["state"],raw["actions"])
    finally:
        env["sandbox"].cleanup()
    return results

if __name__=="__main__":
    if not __debug__:raise SystemExit("请勿禁用断言")
    sys.dont_write_bytecode=True
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path,help="将此次运行写入新文件")
    args=ap.parse_args()
    rows=check(Path(__file__).resolve().parent)
    if args.out:
        with args.out.open("x",encoding="utf8") as f:
            json.dump(rows,f,ensure_ascii=False,indent=2)
    n=sum(r["matched"] for r in rows)
    print(f"匹配 {n}/{len(rows)}。仅检查已知反例，不估算现场效果。")
    if n!=len(rows):raise SystemExit(1)
