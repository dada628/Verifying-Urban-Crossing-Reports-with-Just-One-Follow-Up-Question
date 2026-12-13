"""R22. Audit the immutable R03 metadata pool without exposing any report body."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import os

from scripts.group_pool import POOL, ROOT, encoded, group, previous_development

SEED = 20261213
CONFIG = ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL", "OPENAI_VISION_MODEL")
PATHS = ["rules/action_costs.json", "rules/branch_catalogs.json", "rules/branch_matrix.json",
         "rules/ranking.json", "frontend/package-lock.json", "backend/requirements.lock",
         "backend/requirements-test.lock", "backend/app/model_adapter.py",
         "fixtures/cases/holdout_pool/index.json", "fixtures/cases/holdout_pool/exclusions.json",
         "fixtures/cases/sources.json", "scripts/group_pool.py"]
PATHS += [p.relative_to(ROOT).as_posix() for p in sorted((ROOT/"backend/evaluation").iterdir())
          if p.suffix in {".json",".jsonl",".py",".txt"}]
PATHS += [p.relative_to(ROOT).as_posix() for p in sorted((ROOT/"backend/app").rglob("template.txt"))]


def digest(value):
    return sha256(value).hexdigest()


def tag(value):
    return digest(str(value).encode())


def settings():
    return {name:bool(os.getenv(name, "").strip()) for name in CONFIG}


def draw(events, number, seed=SEED):
    """Deterministic without replacement, with no dependence on input order."""
    if len(events) != len(set(events)):
        raise ValueError("DUPLICATE_EVENT")
    return sorted(events, key=lambda key:(tag(f"{seed}/{key}"), key))[:number]


def select(decisions):
    groups = defaultdict(list)
    for row in decisions:
        groups[row["group_id"]].append(row)
    eligible = []
    for key, rows in groups.items():
        if all(not r["excluded"] and r["scope"]=="in_scope" for r in rows):
            eligible.append(key)
    # Quarantine a short pool. Never issue an incomplete cohort as a formal seal.
    return sorted(eligible), draw(eligible, min(25,len(eligible))) if len(eligible)>=20 else []


def audit():
    raw = json.loads((POOL/"index.json").read_bytes())
    log = group(raw, previous_development())
    if encoded(log) != (POOL/"exclusions.json").read_bytes():
        raise ValueError("R03_GROUP_DRIFT")
    if log["sealed_events"] or log["allocation"] != "screening_only":
        raise ValueError("EXISTING_ALLOCATION_DO_NOT_REDRAW")
    if not all("EXPOSED_SCREENING_INDEX" in r["excluded"] for r in log["decisions"]):
        raise ValueError("R03_EXPOSURE_CHANGED")
    eligible, selected = select(log["decisions"])
    decisions = [dict(note_digest=tag(r["note_id"]), event_digest=tag(r["group_id"]),
                      scope=r["scope"], reasons=r["excluded"]) for r in log["decisions"]]
    sources = json.loads((POOL.parent/"sources.json").read_bytes())
    return dict(source=sources["capture"]["pool"], history=sources["handbook_counts"],
                frozen={k:v for k,v in log.items() if k not in ("decisions","links")},
                reasons=dict(Counter(reason for row in decisions for reason in row["reasons"])),
                seed=SEED, algorithm="ascending SHA256(seed/group), one unit per connected group",
                target=[20,30], eligible=len(eligible), selected=selected, overlap_proof=None,
                status="BLOCKED_NO_UNSEEN_EVENTS", exclusions=decisions)


def preflight():
    archive = audit()
    configured = settings()
    blockers = ["NO_UNSEEN_EVENTS","M5_ONLINE_UNVERIFIED","OPEN_VOCABULARY_UNVALIDATED",
                "NO_SEALED_REFERENCE_SPECS","REAL_PAIR_VALIDATION_PENDING"]
    if not all(configured.values()):
        blockers.append("MODEL_CONFIG_MISSING")
    # The Windows working file predates the LF checkout rule. Pin both exact historical
    # representations, not arbitrary whitespace changes or mixed endings.
    t01 = (ROOT/"backend/app/t01/template.txt").read_bytes()
    lf = t01.replace(b"\r\n",b"\n")
    if t01 not in (lf,lf.replace(b"\n",b"\r\n")):
        raise ValueError("T01_MIXED_EOL")
    return dict(version="r22.dev.2",status="BLOCKED",blockers=blockers,configured=configured,
                requests=0,fee=None,formal_scores=None,temperature=0,timeout_ms=8000,vision_ms=3000,
                actual_provider=None, seed=SEED, objective_pp=10, sample_count=len(archive["selected"]),
                pin_policy="LF for .py, .lock, package-lock.json and T01 text, exact bytes otherwise",
                t01_checkout_hashes=[digest(lf),digest(lf.replace(b"\n",b"\r\n"))],
                pins={n:digest((ROOT/n).read_bytes().replace(b"\r\n",b"\n")
                              if n.endswith((".py",".lock","package-lock.json","t01/template.txt")) else (ROOT/n).read_bytes())
                      for n in PATHS})


def sample_strata(records):
    seen = set()
    strata = {s:[] for s in ("NO_FOLLOWUP","CLOSE_ONLY","MATCHED")}
    for event, category in records:
        if event in seen:
            raise ValueError("DUPLICATE_EVENT")
        seen.add(event)
        if category in strata:
            strata[category].append(event)
    return {s:dict(pool=sorted(pool), picked=draw(pool,1), status="DRAWN" if pool else "MISSING")
            for s,pool in strata.items()}
