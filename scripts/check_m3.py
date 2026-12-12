"""Independent, pure-stdlib recomputation against the manual's B and E examples."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.m3_sampling import draw, SEED
from random import Random
from itertools import permutations
from scripts.reprice_r11 import compute, require

FULL = ["L0","LN","T","R"]
# Literal manual arithmetic, independent of the server and of ranking.json.
INFO = {"LOCATED":["L0","T","R"], "BOUNDED_NEGATIVE":["L0","T","R"],
        "SAME_CROSSING_RELOCATED":["L0","T","R"], "ORIGINAL_CROSSING_CONFIRMED":["LN","T","R"],
        "DATE_ONLY":FULL}
FALLBACK = ["PARTIAL","WEAK_NEGATIVE","WRONG_OBJECT","CONFLICT","NO_REPLY"]
WORKS = ["PARTIAL_SITE_OBSERVATION","NO_REPLY","WRONG_OR_UNRELATED","UNVERIFIABLE","CONFLICT"]
SETS = {"cat_nearby_location_1.0":["LOCATED","BOUNDED_NEGATIVE"]+FALLBACK,
        "cat_date_1.0":["DATE_ONLY"]+FALLBACK,
        "cat_works_location_1.0":["SAME_CROSSING_RELOCATED","ORIGINAL_CROSSING_CONFIRMED"]+WORKS}


def hand(score):
    rows = score["branch_matrix"]
    require([b["branch_id"] for b in rows]==SETS[score["catalog_id"]],"COVERAGE")
    checks, gains = [], []
    for b in rows:
        key = b["branch_id"]
        left = INFO.get(key,FULL)
        count = len(set(left))
        expected = dict(remaining_actions=left, remaining_cost=count, gain=4-count,
                        handler="project" if key in INFO else "retain_all",
                        tier="INFORMATIVE" if key in INFO else "DEGRADED_FALLBACK",
                        full_actions=FULL,total_cost=4)
        actual = {k:b[k] for k in expected}
        require(actual==expected, f"{key} expected {expected} got {actual}")
        checks.append(dict(branch_id=key,manual=expected,actual=actual,match=True))
        if key in INFO:
            gains.append(4-count)
    require(score["min_informative_gain"]==min(gains) and score["fallback_safe"],"MIN_OR_FALLBACK")
    return dict(question_id=score["question_id"],checks=checks,min_informative_gain=min(gains),
                reason=score["reason"])


def inspect(out):
    def read(key):
        return json.loads((out/(key+".json")).read_bytes())
    summary = read("summary")
    keys = {x["case"] for x in summary}
    require(len(keys)==len(summary)==9 and sum(x["state"]=="ASK" for x in summary)==2
            and sum(x["state"]=="WAIT" for x in summary)==4,"POOL")
    pool = {}
    for item in summary:
        key = item["case"]
        data = read(key)
        packet = data["packet"]
        plan = data["audit"]["plan"]["ranking"]
        require(plan["state"]==item["state"]==packet["decision"]["state"]==packet["handoff"]["state"]
                and item["gate"]==plan["gate"] and plan["winner"]==packet["decision"]["question_id"]
                and plan["input_fingerprint"]==packet["review"]["input_fingerprint"],"STATE")
        require(data["inputs"]["candidates"]==data["audit"]["t02"]["candidates"],"CANDIDATES")
        calc = compute(**data["inputs"])
        require(calc==data["computed"] and all(plan[k]==v for k,v in calc.items()),key)
        require(not plan["asked_count"] and not packet["decision"]["withdrawn_action_ids"],"PREMATURE")
        if item["state"]=="ASK":
            require(plan["winner"]=="q_location" and plan["scores"][0]["branch_matrix"]==
                    packet["decision"]["branch_matrix"],"WINNER")
        else:
            require(not (plan["scores"] or plan["diagnostic"] or packet["decision"]["branch_matrix"]
                         or data["audit"]["t02"]["fixture_calls"] or plan["winner"]),"NOT_EMPTY")
        pool[key] = dict(input_fingerprint=plan["input_fingerprint"],state=plan["state"],reason=plan["reason"],
                         winner=plan["winner"],actions=calc["full_actions"],cost=calc["total_cost"],
                         production=[hand(s) for s in calc["scores"]])
    trial = read("stability")
    cases = trial["candidates"]
    seqs = list(permutations(cases))
    gen = Random(SEED)
    for _ in range(32):
        seq = list(cases)
        gen.shuffle(seq)
        seqs.append(seq)
    checks = trial["details"]["checks"]
    require(len(checks)==len(seqs),"STABILITY_COUNT")
    for seq,chk in zip(seqs,checks):
        comp = compute(seq,FULL+["LN"],["o1"],matrix_version="matrix-1.0")
        require([q["question_id"] for q in seq]==chk["sequence"] and comp["scores"]==trial["scores"]
                and comp["order"]==chk["order"]==["b","z","a_works"]
                and comp["total_cost"]==chk["unique_cost"]==4, "STABILITY")
    print("PASS stability 6 permutations and 32 shuffles, deduplicated cost 4")
    result = draw(summary)
    for sample in result["samples"].values():
        sample["fingerprints"] = {k:pool[k]["input_fingerprint"] for k in sample["pool"]}
        sample.update(pool[sample["selected"]])
        print("PASS draw",sample["selected"],sample["state"],sample["reason"],"scores",len(sample["production"]))
    result["supplemental_diagnostics"] = {}
    for name in ("WAIT-diagnostic","COVERAGE-WORKS-01","B1"):
        data = read(name)
        calc = compute(**data["inputs"])
        require(calc==data["computed"],name)
        require(calc["winner"]==("q_location" if name=="B1" else None),"DIAGNOSTIC_WINNER")
        if name=="COVERAGE-WORKS-01":
            rank = data["plan"]["ranking"]
            require(rank["state"]=="WAIT" and rank["reason"]=="HIGH_OBSTRUCTION_RISK"
                    and not rank["scores"] and not data["production_gate"]["fixture_calls"],"E2_GATE")
            fp = rank["input_fingerprint"]
        else:
            fp = data["gate"]["input_fingerprint"]
            require(fp==pool["5598799-drill"]["input_fingerprint"],"DRILL")
        if name=="WAIT-diagnostic":
            require(data["state"]=="WAIT" and data["reason"]=="NO_INFORMATIVE_GAIN"
                    and calc["scores"][0]["min_informative_gain"]==0,"DATE")
        result["supplemental_diagnostics"][name] = dict(input_fingerprint=fp,winner=calc["winner"],
                                                       scores=[hand(s) for s in calc["scores"]])
        print("PASS isolated",name,[(s["question_id"],s["min_informative_gain"]) for s in calc["scores"]])
    return result


if __name__=="__main__":
    folder = Path(sys.argv[1] if len(sys.argv)>1 else "artifacts/r12-verify")
    report = inspect(folder)
    require(report==json.loads((folder/"sampling.json").read_bytes()),"DRAW_CHANGED")
    print("PASS manual B/E, nine production comparisons and seeded sample reproduction")
