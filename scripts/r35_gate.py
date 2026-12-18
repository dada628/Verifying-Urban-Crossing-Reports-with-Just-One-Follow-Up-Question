"""Read-only by default. Only --authorized-smoke can submit two synthetic development inputs."""
import argparse
import asyncio
from decimal import Decimal
from hashlib import sha256
import json
import os
import re
from uuid import uuid4

from backend.custom_model import eligibility
from scripts.r27_gate import config, inspect, local_env, remote
from scripts.fresh_sampling import P, PRIVATE, FINAL, ROOT, pin_check
from scripts.verify_holdout_fresh import material


def custom(env, valid):
    return {"LOCAL_ENV":valid,"REMOTE":remote(env.get("OPENAI_BASE_URL","")),
            "CUSTOM_SCOPE":env.get("CROSSING_CUSTOM_ONLY")=="YES",
            "INPUT_LICENSE":env.get("CROSSING_CUSTOM_SMOKE_LICENSE")=="YES",
            "CONFIG":eligibility(env)=="READY"}


def state(checks):
    return dict(status="PREREQUISITES_ONLY" if all(checks.values()) else "BLOCKED",
                checks=checks,blockers=[k for k,v in checks.items() if not v])


def preflight():
    env, valid=local_env()
    def online(scope):
        token=env.get("R27_"+scope.upper()+"_MAX_TOKENS","")
        return dict(config(scope,env,valid),TOKEN_LIMIT=bool(re.fullmatch("[1-9][0-9]{0,4}",token)),
                    SCOPE=env.get("CROSSING_CUSTOM_ONLY")!="YES")
    official=inspect("formal")
    try:
        pin_check(development=True)
        current=True
    except (OSError,ValueError):
        current=False
    # Existing, unsuccessful capture only. Counts cannot replace a successful official preflight.
    old={}
    if (PRIVATE/"capture-anchor.json").is_file() and not FINAL.exists():
        try:
            counts,_=material(PRIVATE)
            old={k:counts[k] for k in ("raw","parsed","pending","reviewed","selected","blockers")}
        except (ValueError,OSError,KeyError):
            old={"blockers":["INVALID_CAPTURE"]}
    data=state({k:official["checks"][k] for k in ("PRODUCTION_PINS","SEALED_R26")})
    data.update(exit_r26=official["exit_r26"],prior_counts=old,registered_seal=(FINAL/"manifest.json").exists())
    changed={}
    for name,prior in P["sha256"].items():
        blob=(ROOT/name).read_bytes()
        if name.endswith((".py",".txt",".js")):
            blob=blob.replace(b"\r\n",b"\n")
        actual=sha256(blob).hexdigest()
        if actual!=prior:
            changed[name]=dict(original=prior,current=actual)
    return dict(read_only=True,requests=0,actual_cost=None,temperature=0,changed=changed,
        custom=state(custom(env,valid)),m5=state(dict(online("m5"),DEV35_PINS=current)),
        r26=data,formal=state(dict(online("formal"),**data["checks"])))


def estimate(values):
    # Token totals include all arms, vision tokens and repairs. No defaults or inferred prices.
    if not all(re.fullmatch(r"\d+(\.\d+)?",v) for v in values):
        raise ValueError("NONNEGATIVE_PRICE_AND_COUNTS_REQUIRED")
    a,b,c,d,e=map(Decimal,values)
    if a!=int(a) or b!=int(b):
        raise ValueError("INTEGER_TOKENS_REQUIRED")
    return {"estimate_only":str((a*c+b*d)/1000000+e),"actual_cost":None}


async def smoke(env):
    from backend.custom_input import Form
    from backend.custom_review import stream
    from backend.tests.custom_provider import picture
    db=ROOT/"backend/audit.sqlite3"
    # The development picture contains English instruction text to test the visual guard.
    for visual in (False,True):
        item=Form(run=uuid4().hex,kind="MANUAL",allow_model=True,
                  text="新街路口的过街设施旁有施工围挡，临时行人通道遮挡视线。",
                  lat=31.2,lon=121.5,observed="2026-12-14",photo=picture() if visual else "",
                  taken="2026-12-14" if visual else "",permission=visual)
        rows=[json.loads(v[6:]) async for v in stream(item,lambda:db)]
        if rows[-1]["stage"]!="T04":
            return 2
        r=rows[-1]["data"]["receipt"]
        print(json.dumps(dict(scope="SYNTHETIC_DEVELOPMENT",visual=visual,receipt=r)))
        if (r["model"]["mode"]!="online" or r["gate"]!="HIGH_OBSTRUCTION_RISK" or r["calls"]
                or r["actions"]!=["L0","LN","T","R"] or r["state"]!="WAIT"
                or visual and not rows[3]["data"]["candidate_count"]):
            return 2
    return 0


def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--authorized-smoke",action="store_true")
    group.add_argument("--estimate",nargs=5,metavar=("INPUT","OUTPUT","IN_PER_M","OUT_PER_M","OTHER"))
    args=parser.parse_args()
    if args.estimate:
        print(json.dumps(estimate(args.estimate)))
        return 0
    if args.authorized_smoke:
        env,valid=local_env()
        checks=custom(env,valid)
        if not all(checks.values()):
            print(json.dumps(state(checks)))
            return 2
        os.environ.update({k:v for k,v in env.items() if k.startswith(("CROSSING_","OPENAI_"))})
        return asyncio.run(smoke(env))
    result=preflight()
    print(json.dumps(result,indent=2))
    return 2 if any(result[k]["blockers"] for k in ("custom","m5","r26","formal")) else 0


if __name__=="__main__":
    raise SystemExit(main())
