"""Closed bilingual vocabulary. Novel paraphrases need human review."""
import json
import re
from hashlib import sha256

from pydantic import ValidationError

from ..schemas import QuestionCandidate
from ..schemas.common import Contract, Id, canonical_json
from ..schemas.decision import CATALOGS
from ..validator import decode, Rejected
from .gate import ROOT

CATALOG_SHA = "4da7f8ad32833a86a1e4418f80f22463cb2ebc77e3fe3c1a4f3e2bf51d33c61e"
NEAR = "cat_nearby_location_1.0"
WORKS = "cat_works_location_1.0"
SCOPE = "cat_works_scope_1.0"
COVERAGE = "cat_crossing_coverage_1.0"
QUESTION_IDS = {NEAR: "q_location", SCOPE: "q_works_scope",
                COVERAGE: "q_crossing_coverage", WORKS: "q_works"}
PAIRS = {
    ("around", SCOPE): ("施工围挡或临时通道影响了标注点及周围 30 米内的哪些路段？",
                        "Which stretches at the pin and within 30 m of it were affected by barriers or temporary paths?"),
    ("east", SCOPE): ("施工围挡或临时通道影响了标注点及以东 30 米内的哪些路段？",
                      "Which stretches at the pin and up to 30 m east were affected by barriers or temporary paths?"),
    ("around", COVERAGE): ("在标注点所在路口一侧，原点 5 米范围内的过街设施核查结果是什么？",
                           "What did you find when checking for a crossing within 5 m of the pin on its side of the junction?"),
    ("around", NEAR): ("你对标注点附近同一处过街点的定位核查结果是什么？",
                       "What did your location check find for the same crossing near this map pin?"),
    ("east", NEAR): ("标注点以东 30 米内同一处过街设施的核查结果是什么？",
                     "What did your check find for the same crossing within 30 m east of the pin?"),
    ("around", WORKS): ("施工期间标注点附近同一处过街点的位置核查结果是什么？",
                        "What did your location check find for the same crossing near the pin during construction?"),
    ("east", WORKS): ("施工期间标注点以东 30 米内同一处过街点的位置核查结果是什么？",
                      "What did your location check find for the same crossing within 30 m east of the pin during construction?"),
}
ZH = ["在距标注点超过 5 米至 30 米的指定范围内找到同一处过街点时，标出坐标或写明路口哪一侧与附近地标，并注明观察日期。",
      "未找到时，注明观察日期、已查路侧或路段及有无遮挡。只写实际看过的范围，标明未看清区域。"]
EN = ["If found in the indicated area over 5 m and up to 30 m from the pin, give coordinates or the junction side and nearby landmark, with the observation date.",
      "If not found, give the observation date, side or stretch checked and any obstructions. "
      "Describe only the area you saw and mark any areas you could not see."]


HINTS = {
    NEAR: (ZH, EN), WORKS: (ZH, EN),
    SCOPE: (
        ["有施工时，写明观察日期、围挡或临时通道的边界及受影响路段。",
         "未见施工时，注明日期及实际查过的范围。看不清的部分标为未知。"],
        ["For works, give the date, limits of barriers or temporary paths and affected stretches.",
         "If no works were visible, give the date and area actually checked. Mark unseen parts as unknown."]),
    COVERAGE: (
        ["看到设施时，注明日期、路口侧和原点 5 米内的可见位置。",
         "未见时，注明日期、路口侧、实际查过的范围和遮挡。局部可见时仅写可见部分。"],
        ["If seen, give the date, junction side and visible location within 5 m of the pin.",
         "If unseen, give the date, junction side, area checked and obstructions. Describe only what was visible."]),
}


def form(sector, key):
    scope = "以东" if sector == "east" else "周围"
    requirement = {
        SCOPE: f"首报时到场并能观察标注点及{scope} 30 米内施工边界",
        COVERAGE: "首报时到场并能查看标注点所在路口侧原点 5 米范围",
    }.get(key, f"首报时到场并能辨认标注点{scope} 30 米内同一过街设施")
    zh, en = HINTS[key]
    return dict(question_id=QUESTION_IDS[key], pair=PAIRS[sector, key],
                input_hints_zh=zh, input_hints_en=en, requirement=requirement)


class Check(Contract):
    index: int
    code: Id


def catalogs():
    raw = (ROOT / "rules/branch_catalogs.json").read_bytes()
    expected = {key: dict(missing_fact=fact, INFORMATIVE=list(info), DEGRADED_FALLBACK=list(fallback))
                for key, (fact, info, fallback) in CATALOGS.items()}
    if sha256(raw).hexdigest() != CATALOG_SHA or json.loads(raw) != expected:
        raise ValueError("CATALOG_MISMATCH")
    return expected


def options(payload):
    """Enumerate independent facts using server-projected observations, never a case ID."""
    if (not payload["verified_on_site"] or payload["asked_count"] or payload["high_obstruction_risk"]
            or payload["radius_m"] < 30):
        return {}
    obs = payload["observations"]
    absent = [o["id"] for o in obs if o["kind"] == "REPORTED_ABSENCE"]
    works = [o["id"] for o in obs if o["kind"] == "WORKS_CLUE"]
    east = [o["id"] for o in obs if o["east"]]
    sector = payload["sector"]
    unknown = set(payload["unknowns"])
    actions = set(payload["actions"])
    allowed = {}
    if absent and "nearby_identity" in unknown and "LN" in actions:
        # Unqualified legacy WORKS_CLUE has no specific evidence of an open boundary.
        legacy = works and not any("open_boundary" in o for o in obs if o["kind"] == "WORKS_CLUE")
        key = WORKS if legacy else NEAR
        refs = absent + east + (works if legacy else [])
        allowed[key] = dict(refs=refs, **form(sector, key))
    boundaries = [o["id"] for o in obs if o["kind"] == "WORKS_CLUE" and o.get("open_boundary")]
    if boundaries and "construction_status" in unknown and "T" in actions:
        allowed[SCOPE] = dict(refs=boundaries + east, **form(sector, SCOPE))
    if (absent and sector == "around" and payload.get("origin_unbounded")
            and "site_visibility" in unknown and "L0" in actions):
        allowed[COVERAGE] = dict(refs=absent, **form(sector, COVERAGE))
    return allowed


def fixture(payload):
    out = []
    for key, rule in options(payload).items():
        spec = payload["catalogs"][key]
        out.append(dict(question_id=rule["question_id"],
                        missing_fact=spec["missing_fact"], catalog_id=key,
                        zh=rule["pair"][0], en=rule["pair"][1],
                        input_hints_zh=rule["input_hints_zh"], input_hints_en=rule["input_hints_en"],
                        responder_requirement=rule["requirement"], evidence_refs=rule["refs"],
                        informative_branches=spec["INFORMATIVE"], fallback_branches=spec["DEGRADED_FALLBACK"]))
    return canonical_json(dict(note_id=payload["note_id"], candidates=out))


def check_one(q, payload):
    spec = payload["catalogs"].get(q.catalog_id)
    if not spec or not spec["INFORMATIVE"] or not all(
            b in payload["actions"] for b in CATALOGS[q.catalog_id][1].values()):
        return "NO_ACTION_CHANGE"
    if q.question_id == "q_date":
        return "RESERVED_DIAGNOSTIC_ID"
    rule = options(payload).get(q.catalog_id)
    if not rule:
        return "KNOWN_OR_UNSUPPORTED_FACT"
    if set(q.evidence_refs) != set(rule["refs"]):
        return "INVALID_EVIDENCE_REFS"
    if q.responder_requirement != rule["requirement"]:
        return "REQUIREMENT_MISMATCH"
    if re.search(r"并且|另外|同时|以及|还请", q.zh):
        return "MULTIPLE_FACTS"
    if (q.zh, q.en) != rule["pair"]:
        return "BILINGUAL_PAIR_MISMATCH"
    if q.input_hints_zh != rule["input_hints_zh"] or q.input_hints_en != rule["input_hints_en"]:
        return "HINT_PAIR_MISMATCH"
    return "ACCEPTED"


def validate(raw, payload):
    """Envelope violations invalidate the batch. Item failures never promote a sibling."""
    def reject(code):
        return [], [Check(index=-1, code=code)]
    try:
        body = decode(raw)
    except Rejected:
        return reject("INVALID_JSON")
    if set(body) != {"note_id", "candidates"} or type(body["candidates"]) is not list:
        return reject("INVALID_ENVELOPE")
    if type(body["note_id"]) != type(payload["note_id"]) or body["note_id"] != payload["note_id"]:
        return reject("CROSS_NOTE_REF")
    rows = body["candidates"]
    if len(rows) > 3:
        return reject("TOO_MANY_CANDIDATES")
    if not rows:
        return reject("EMPTY_CANDIDATES")
    ids = [row["question_id"] for row in rows if type(row) is dict and type(row.get("question_id")) is str]
    if len(set(ids)) != len(ids):
        return reject("DUPLICATE_ID")
    accepted, checks, seen = [], [], set()
    for index, row in enumerate(rows):
        try:
            q = QuestionCandidate.model_validate(row)
            code = check_one(q, payload)
            if code == "ACCEPTED":
                if q.missing_fact in seen:
                    code = "DUPLICATE_FACT"
                elif q.question_id != QUESTION_IDS[q.catalog_id]:
                    code = "QUESTION_ID_MISMATCH"
                else:
                    accepted.append(q)
                    seen.add(q.missing_fact)
        except ValidationError as exc:
            errors = exc.errors(include_input=False)
            codes = {item["type"] for item in errors}
            if any(e["loc"][:1] in (("informative_branches",), ("fallback_branches",)) for e in errors):
                codes.add("MISSING_REQUIRED_BRANCH")
            code = next((c for c in ("MISSING_REQUIRED_BRANCH", "QUESTION_NOT_SINGLE", "UNKNOWN_CATALOG",
                                     "CATALOG_MISMATCH") if c in codes), "INVALID_CANDIDATE")
        checks.append(Check(index=index, code=code))
    return accepted, checks
