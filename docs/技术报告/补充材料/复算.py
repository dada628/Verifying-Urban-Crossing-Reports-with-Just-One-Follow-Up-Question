"""从存档逐行复算图 5。只用 Python 标准库，不载入应用或请求模型。"""
from collections import Counter
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "实验"
SUMMARY = "5ec46f43764df930095c5eb1ebfc0c8193708184e8c884f2ad00b7a1c29ddd21"
ACTIONS = ("L0", "LN", "T", "R")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(name, fingerprint):
    raw = (ROOT / name).read_bytes()
    require(sha256(raw).hexdigest() == fingerprint, f"{name} SHA-256 不符")
    return json.loads(raw)


def main():
    summaries = read("summary.json", SUMMARY)
    require([r["rev"] for r in summaries] == ["f8b1f28", "d555b6c", "21a623d"], "版本不符")
    for key in ("input_fingerprint", "candidate_sha256"):
        require(len({r[key] for r in summaries}) == 1, key)
    orders = set(permutations(ACTIONS))
    for repeated in ACTIONS:
        orders.update(permutations(ACTIONS + (repeated,)))
    universe = {(s, q) for s in orders for q in ("q_location", "q_date")}
    require(len(universe) == 528, "枚举规模异常")
    for meta in summaries:
        version = meta["rev"]
        result = read(version + ".json", meta["evidence_sha256"])
        rows = result.pop("rows")
        require(result == {k: v for k, v in meta.items() if k not in ("rev", "evidence_sha256")},
                f"{version} 摘要和记录不符")
        observed = Counter((tuple(seq), q) for seq, q, _ in rows)
        require(observed == Counter(universe), f"{version} 缺项、重复或未知输入")
        n = Counter()
        for seq, q, outcome in rows:
            valid = {"f8b1f28": len(seq) == 4, "d555b6c": True,
                     "21a623d": tuple(sorted(ACTIONS, key=seq.index)) == ACTIONS}[version]
            require(outcome == ("valid" if valid else "MatrixRow"), (version, seq, q, outcome))
            n[f"len{len(seq)}_{outcome}"] += 1
        require(dict(n, omissions_rejected=2**7 - 1) == result["counts"], version)
        alias = tuple(result[k] for k in ("alias_state", "alias_winner", "alias_check"))
        expected = (("ASK", "q_date", "ACCEPTED") if version == "f8b1f28"
                    else ("WAIT", None, "RESERVED_DIAGNOSTIC_ID"))
        require(alias == expected, f"{version} 诊断编号结果异常")
        print(version, f"无重复 {n['len4_valid']}/48，含重复 {n['len5_valid']}/480，"
              f"拒收 {n['len4_MatrixRow'] + n['len5_MatrixRow']}，编号检查 {alias[-1]}")
    print("PASS  逐行复算 1,584 组输入，另核对各版本漏列拒收计数 127。")


if __name__ == "__main__":
    main()
