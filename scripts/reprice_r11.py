"""Independent arithmetic. Standard library only. No application imports or model access."""
import json
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def require(value, code):
    if not value:
        raise ValueError(code)


def read_rules():
    raw = {key:(ROOT / "rules" / (key+".json")).read_bytes()
           for key in ("ranking", "branch_catalogs", "action_costs")}
    cfg = json.loads(raw["ranking"])
    require(sha256(raw["action_costs"]).hexdigest()==cfg["action_sha256"], "PRICE_HASH")
    require(sha256(raw["branch_catalogs"]).hexdigest()==cfg["catalog_sha256"], "CATALOG_HASH")
    prices = {a["id"]:a["cost"] for a in json.loads(raw["action_costs"])["actions"]}
    require(prices==dict.fromkeys(("L0","LN","T","R"),1),"B1_PRICES")
    return prices,json.loads(raw["branch_catalogs"]),cfg


def compute(candidates, full, evidence, blocked=None, matrix_version=None):
    if matrix_version is not None:
        raw = (ROOT/"rules/branch_matrix.json").read_bytes()
        require(sha256(raw).hexdigest()=="a49e8d5e3bc3b84e05fc6a1c2495e8f6a3cbe993933ee5d33e577730946e9394", "MATRIX_DIGEST")
        labels = json.loads(raw)
        require(labels["version"]==matrix_version, "MATRIX_VERSION")
    prices, catalogs, cfg = read_rules()
    full = list(full)
    require(set(full)<=prices.keys(),"UNKNOWN_ACTION")
    require(not candidates or set(full)==prices.keys(), "MATRIX_MISMATCH")
    work = [k for k in prices if k in full]
    total = sum(prices[k] for k in work)
    ids = [q["question_id"] for q in candidates]
    require(len(set(ids))==len(ids),"DUPLICATE_ID")
    results = []
    for q in sorted(candidates,key=lambda x:x["question_id"]):
        require(q["evidence_refs"] and set(q["evidence_refs"])<=set(evidence),"INVALID_EVIDENCE_REFS")
        directory = catalogs[q["catalog_id"]]
        fact = directory["missing_fact"]
        require(fact==q["missing_fact"],"CATALOG_MISMATCH")
        info, fallback = directory["INFORMATIVE"], directory["DEGRADED_FALLBACK"]
        for actual,expected in ((q["informative_branches"],info),(q["fallback_branches"],fallback)):
            require(expected and len(actual)==len(expected) and set(actual)==set(expected),
                    "MISSING_REQUIRED_BRANCH")
        require(set(info).isdisjoint(fallback),"UNSAFE_FALLBACK")
        matrix = []
        for name in info + fallback:
            remaining = work.copy()
            if name in info:
                drop = cfg["discharge"][name]
                if drop in remaining:
                    remaining.remove(drop)
                handler = "project"
            else:
                handler = cfg["handlers"].get(name)
                require(handler=="retain_all","UNSAFE_FALLBACK")
            amount = sum(prices[k] for k in remaining)
            matrix.append(dict(branch_id=name, tier="INFORMATIVE" if name in info else "DEGRADED_FALLBACK",
                               handler=handler,remaining_actions=remaining,remaining_cost=amount,gain=total-amount))
            if matrix_version is not None:
                matrix[-1].update(**labels["branches"][name], matrix_version=matrix_version,
                                  rule_version=cfg["version"], catalog_id=q["catalog_id"],
                                  question_id=q["question_id"], evidence_refs=q["evidence_refs"],
                                  full_actions=work, total_cost=total)
        minimum = total-max(x["remaining_cost"] for x in matrix if x["branch_id"] in info)
        features = cfg["requirements"][fact]
        results.append(dict(normalized_from_order=list(full), question_id=q["question_id"],missing_fact=fact,catalog_id=q["catalog_id"],
                            evidence_refs=q["evidence_refs"],difficulty_features=features,
                            difficulty=sum(cfg["difficulty"][x] for x in features),
                            min_informative_gain=minimum,fallback_safe=True,branch_matrix=matrix,
                            reason=blocked or ("NO_INFORMATIVE_GAIN" if minimum<1 else "QUALIFIED")))
    eligible = [s for s in results if s["reason"]=="QUALIFIED"]
    eligible.sort(key=lambda s:s["difficulty"])
    eligible.sort(key=lambda s:s["min_informative_gain"],reverse=True)
    order = [s["question_id"] for s in eligible]
    return dict(full_actions=work,total_cost=total,scores=results,order=order,winner=order[0] if order else None)


def report(label,result):
    print(label, "full", "+".join(result["full_actions"]), result["total_cost"], "order",result["order"],
          "winner",result["winner"])
    for row in result["scores"]:
        print(row["question_id"],row["reason"],"min",row["min_informative_gain"],
              "difficulty",row["difficulty"],row["difficulty_features"],"safe",row["fallback_safe"])
        for b in row["branch_matrix"]:
            print(" ",b["branch_id"],b["tier"],"+".join(b["remaining_actions"]),
                  "cost",b["remaining_cost"],"gain",b["gain"],b["handler"])


if __name__=="__main__":
    import sys
    for file in sys.argv[1:]:
        record = json.loads(Path(file).read_bytes())
        computed = compute(**record["inputs"])
        require(computed==record["computed"],"MATRIX_MISMATCH")
        report(Path(file).stem,computed)
