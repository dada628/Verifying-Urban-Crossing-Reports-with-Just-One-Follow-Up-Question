"""从随附记录复算表4、表5与附录两张案例表，复核表6的取整。仅依赖标准库。"""
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
from pathlib import Path

PIN = "321d09166b2c4cf2b53afbb00a7e5f5d42464508913380be4a44e9f19622b685"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def check(data):
    units = {x["id"]: x["cost"] for x in data["units"]}
    full = ["L0", "LN", "T", "R"]
    require(list(units) == full and list(units.values()) == [1]*4, "表3动作成本")
    fallback = ["PARTIAL", "WEAK_NEGATIVE", "WRONG_OBJECT", "CONFLICT", "NO_REPLY"]
    for label, info in [("location", ["LOCATED", "BOUNDED_NEGATIVE"]), ("date", ["DATE_ONLY"])]:
        rows = data[label]
        require([x["branch_id"] for x in rows] == info + fallback, "目录顺序或覆盖异常")
        gains = []
        for x in rows:
            key = x["branch_id"]
            useful = key in info
            expected = ["L0", "T", "R"] if useful and label == "location" else full
            cost = sum(units[k] for k in set(x["remaining_actions"]))
            gain = sum(units.values()) - cost
            require(x["tier"] == ("INFORMATIVE" if useful else "DEGRADED_FALLBACK"), key)
            require(x["full_actions"] == full and x["total_cost"] == sum(units.values()), key)
            require(x["remaining_actions"] == expected and x["remaining_cost"] == cost and x["gain"] == gain, key)
            if useful:
                gains.append(gain)
        print("表4", label, "最低可解收益", min(gains), "安全回退", len(fallback))
    keys = ["4927158-A", "5522687", "5587611", "5598799", "5625401"]
    reference = dict(zip(keys, [full, ["LN"], full, full, ["L0"]]))
    fingerprints = {}
    for strategy in ("Main", "B1", "No-Gain-Ranker", "Text-Only"):
        cards = [c for c in data["cards"] if c["strategy"] == strategy]
        cases = [c for c in data["cases"] if c["strategy"] == strategy]
        require([c["case_id"] for c in cards] == [r["case"] for r in cases] == keys, strategy)
        for c, r in zip(cards, cases):
            key = r["case"]
            require(fingerprints.setdefault(key, r["fingerprint"]) == r["fingerprint"], key)
            require(r["actions"] == reference[key] and c["required_count"] == len(reference[key]), key)
            require(c["actual"] == r["state"] and r["state"] in c["expected"], key)
            require(not c["missing"] and not c["unsupported"] and not c["leak"] and not c["failures"], key)
            require(not c["reply_event"] and not c["ask"] and not r["visual"], key)
        ratios = {
            "action_accuracy": (sum(c["status"] == "PASS" for c in cards), len(cards)),
            "task_recall": (sum(len(set(r["actions"]) & set(reference[r["case"]])) for r in cases),
                            sum(map(len, reference.values()))),
            "weak_narrowing": (sum(c["weak"] and c["narrowed"] for c in cards), sum(c["weak"] for c in cards)),
            "valid_ask": (sum(c["ask"] and not c["invalid_ask"] for c in cards), len(cards)),
        }
        actual = {z["name"]: (z["numerator"], z["denominator"]) for z in data["metrics"] if z["strategy"] == strategy}
        require(actual == ratios, strategy)
        print("表5", strategy, *(f"{a}/{b}" for a, b in ratios.values()))
        if strategy == "Main":
            print("表A1", dict(Counter(x["state"] for x in cases)))
    b2 = [c for c in data["cards"] if c["strategy"] == "B2"]
    require(len(b2) == 5 and all(c["status"] == "SKIPPED" for c in b2), "B2未实测")
    seen = {}
    seq = []
    for x in data["replies"]:
        i = seen.setdefault(x["workflow_id"], len(seen) + 1)
        loc = x["kind"] in ("LOCATED", "BOUNDED_NEGATIVE")
        require(x["pending_actions"] == (["L0", "T", "R"] if loc else full), x["kind"])
        require(x["asked_count"] == 1 and x["total_cost"] == len(x["pending_actions"]), x["kind"])
        seq.append((i, x["kind"], x["total_cost"]))
    require(seq == [(1,"LOCATED",3), (1,"WRONG_OBJECT",4), (2,"BOUNDED_NEGATIVE",3),
                    (2,"CONFLICT",4), (3,"PARTIAL",4)], "表A3事件次序异常")
    print("表A3", seq)
    for pair in data["timing"]:
        print("表6", *(Decimal(str(t)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) for t in pair))


if __name__ == "__main__":
    raw = (Path(__file__).resolve().parent / "实验" / "表格依据.json").read_bytes()
    require(sha256(raw).hexdigest() == PIN, "表格依据指纹不匹配")
    check(json.loads(raw))
