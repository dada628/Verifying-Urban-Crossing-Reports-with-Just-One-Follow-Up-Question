"""Offline review of the delivered checkout. Does not contact a model or open a live database."""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "backend/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
PINS = ROOT / "review-code.sha256"
SCOPE = ("backend", "frontend", "rules", "fixtures", "scripts")
ALL = ["L0", "LN", "T", "R"]
THREE = ["L0", "T", "R"]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_files():
    if not PINS.is_file():
        require(not (ROOT / "评审副本说明.md").is_file(), "缺少评审副本代码清单")
        print("开发工作区无交付清单，仅运行行为检查。")
        return None
    raw = PINS.read_bytes()
    records = raw.decode("utf-8").splitlines()
    names = []
    for line in records:
        digest, name = line.split("  ", 1)
        path = (ROOT / name).resolve()
        require(name.split("/", 1)[0] in SCOPE and path.is_relative_to(ROOT)
                and path.is_file(), "交付缺件 " + name)
        require(sha256(path.read_bytes()).hexdigest() == digest, "文件与交付清单不同 " + name)
        names.append(name)
    require(names == sorted(set(names)) and all(any(n.startswith(x + "/") for n in names) for x in SCOPE)
            and "scripts/judges.py" in names, "清单范围或顺序异常")
    result = {"files":len(records), "sha256":sha256(raw).hexdigest()}
    print("PASS 交付清单", result["files"], "个文件", result["sha256"])
    return result


def paths(out):
    from scripts.verify_r14 import main, CN, EAST, OTHER, apply, command, start, read

    main.DATABASE = out / "demo.sqlite3"
    with closing(sqlite3.connect(main.DATABASE)) as db:
        for migration in sorted(main.SQL.parent.glob("*.sql")):
            db.executescript(migration.read_text("utf8"))
    rows = []
    cases = [
        ("正确定位", "2026年12月10日，我在标注点以东10米处找到同一处过街点。", THREE),
        ("全程未见", EAST, THREE),
        ("视线受阻", "2026年12月10日，我只看到路口一侧，其余被脚手架挡住。", ALL),
        ("对象错配", "2026年12月10日，我在同一路口寻找同一处过街点。在标注点以东10米处找到一个公交站。", ALL),
        ("未证覆盖", "2026年12月10日，我没有在标注点以东12米处找到同一处过街点。", ALL),
    ]
    for label, message, expected in cases:
        lock = start(CN)
        steps = [(label, "ANSWER", message, expected)]
        if label == "正确定位":
            steps.append(("同流程追加更正", "SUPPLEMENT", OTHER, ALL))
        for title, event, text, tasks in steps:
            result = apply(command(lock,event,text),CN)
            step = result.steps[-1]
            reply = step.event.reply.result
            state = step.state
            require(state.pending_actions == tasks and state.total_cost == len(tasks),
                    f"{title} 期望 {tasks} 实际 {state.pending_actions}")
            require(state.asked_count == 1 and not reply.network_calls and not reply.in_denominator,
                    title + " 发问次数、联网或实答分母异常")
            require(read(CN,lock.lock_id).digest == result.digest, title + " 数据库重放不同")
            row = dict(title=title, original=text, event=event, kind=reply.kind, reason=reply.reason,
                       tasks=state.pending_actions, cost=state.total_cost, asks=state.asked_count,
                       sqlite_replay=True, network=reply.network_calls)
            rows.append(row)
            print("PASS",title, "→",reply.kind, "·",state.total_cost,"项", "/".join(tasks), "· 仅模拟一次 · 已读回")
    return rows


def manual():
    from backend.custom_review import Form,freeze,stages

    samples = [("斑马线偏离路口。", ["LN"]), ("斑马线未偏离路口。", ALL),
               ("斑马线是否偏离路口，待确认。", ALL),
               ("斑马线偏离路口，离标注点约80米。", ALL)]
    rows = []
    for i,(text,tasks) in enumerate(samples,1):
        form = Form(kind="MANUAL",run=f"{i:032x}",text=text,observed="2026-12-10",lat=31.23456,lon=121.45690)
        review,snapshot = freeze(form,datetime.fromisoformat("2026-12-11T12:00:00+00:00"))
        result = dict(stages(review,snapshot,form.run))
        rank = result["rank"]
        require(rank["actions"] == tasks and rank["total_cost"] == len(tasks)
                and rank["state"] == ("DIRECT" if len(tasks) == 1 else "WAIT")
                and not rank["calls"] and not rank["matrix"], f"{text} 期望 {tasks} 实际 {rank}")
        for lang in ("zh", "en"):
            sheet = result["T04"][lang]
            require(text in sheet["markdown"] and [x["action"] for x in sheet["tasks"]] == tasks, text + " 交接有误")
        rows.append(dict(text=text,state=rank["state"],tasks=rank["actions"],cost=rank["total_cost"]))
        print("PASS",text,rank["state"],"/".join(tasks))
    return rows


def episode(out):
    """Recount archived observations separately from the current executable."""
    folder = ROOT / "docs/开发记录/国一冲刺8轮/第25轮/运行"
    archive = ["ide-before.json", "ide-after.json"]
    items = [json.loads((folder / f).read_bytes()) for f in archive]
    fresh = json.loads((out / "probe.json").read_bytes())
    require(items[0]["candidate_sha256"] == items[1]["candidate_sha256"], "历史候选不一致")
    require(items[0]["input_fingerprint"] == items[1]["input_fingerprint"] == fresh["input_fingerprint"],
            "截点摘要不一致")
    def rows(x):
        result={(tuple(a),q):v for a,q,v in x["rows"]}
        require(len(x["rows"]) == len(result) == 528 and set(result.values()) <= {"valid","MatrixRow"},
                "重复或未知的试验行")
        return result
    before, after, current = map(rows,[*items, fresh])
    require(before.keys() == after.keys() and after == current, "输入排列或当前结果有差异")
    counts=[sum(v=="valid" for v in group.values()) for group in (before, after, current)]
    require(counts == [22,528,528], f"归档条目重计异常 {counts}")
    print("PASS 原录归档逐行重计 22 → 528 / 528，当前代码另跑同一组排列 528 / 528")
    equal = fresh["candidate_sha256"] == items[1]["candidate_sha256"]
    if not equal:
        print("提示  历史两次的问句摘要相同。本版问句摘要有变化，重跑核对动作排列与结果。")
    return dict(before=counts[0],after=counts[1],executed_now=counts[2],
                original_candidate=items[1]["candidate_sha256"],current_candidate=fresh["candidate_sha256"],
                same_question_across_versions=equal,identical_order_inputs=True)


def run(report):
    # Keep inherited credentials, optional site attestations and online modes out of the children.
    for key in list(os.environ):
        if key.startswith(("CROSSING_", "OPENAI_", "AI_DASHSCOPE_", "DASHSCOPE_", "GEMINI_", "DEEPSEEK_", "ZHIPU_")):
            os.environ.pop(key)
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    from scripts.verify_r03 import offline
    sys.addaudithook(offline)
    from scripts.verify_replay import verify
    from scripts.verify_r25 import figure,competition
    from backend.app.snapshots import Snapshots
    from backend.app.offline import replay
    from backend.app.t02.gate import observer_drill

    verify()
    audit = {}
    public = replay(Snapshots().initial(5598799),audit=audit)
    training = replay(observer_drill(Snapshots()))
    require(public.decision.state == "WAIT" and not public.decision.question_id and
            not audit["t02"]["fixture_calls"] and not audit["t02"]["network_calls"], "公开原案不应调用 T02")
    require(training.decision.state == "ASK" and training.decision.question_id == "q_location", "观察者对照异常")
    print("PASS #5598799 公开原案 WAIT · T02 零调用 / 合格观察者演练 ASK · 仅草稿")
    report.update(seven_snapshots=True,separate_qualification=True)
    with TemporaryDirectory(prefix="cross-review-") as directory:
        out = Path(directory)
        report["replies"] = paths(out)
        report["manual"] = manual()
        report["order"] = figure(out)
        report["episode"] = episode(out)
        report["coverage"] = competition(out)
        print("PASS 顺序 528 组，定位单族拒收 127 组，三族合计拒收 381 组，候选顺序 6 种。")


def main():
    parser = argparse.ArgumentParser(description="评审一键核验 · 冻结开发样例与受控演练，不计正式成绩")
    parser.add_argument("--out", type=Path, help="可选，写入一份新的 JSON 结果。默认不留运行数据")
    args = parser.parse_args()
    require(__debug__, "请勿关闭断言")
    if PY.is_file() and Path(sys.prefix).resolve() != PY.parent.parent.resolve():
        return subprocess.call([str(PY),"-B","-X","utf8",str(Path(__file__).resolve()),*sys.argv[1:]])
    dest = args.out.resolve() if args.out else None
    if dest:
        require(dest.parent.is_dir() and not dest.exists(), "请指定已存在目录下的新文件")
    start = time.monotonic()
    report = {"mode":"offline_development","files":check_files()}
    try:
        run(report)
    except ModuleNotFoundError as exc:
        raise SystemExit(f"当前环境缺少 {exc.name}。请先运行 py -3.12 scripts/dev 安装项目依赖。") from exc
    report["elapsed_s"] = round(time.monotonic()-start,3)
    if dest:
        with dest.open("x",encoding="utf8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
    print("通过 · 本地开发验证 · 供应商调用 0 · 未对外发送 ·",report["elapsed_s"],"秒")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
