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

CATALOG_SHA = "09cee1247c00ce0d9ad729f0d44e6da8a0354394e0b5cf566f918afd3fc0e040"
NEAR = "cat_nearby_location_1.0"
WORKS = "cat_works_location_1.0"
PAIRS = {
    ("around", NEAR): ("你对标注点附近同一处过街点的定位核查结果是什么？",
                       "What did your location check find for the same crossing near this map pin?"),
    ("east", NEAR): ("标注点以东 30 米内同一处过街设施的核查结果是什么？",
                     "What did your check find for the same crossing within 30 m east of the pin?"),
    ("around", WORKS): ("施工期间标注点附近同一处过街点的位置核查结果是什么？",
                        "What did your location check find for the same crossing near the pin during construction?"),
    ("east", WORKS): ("施工期间标注点以东 30 米内同一处过街点的位置核查结果是什么？",
                      "What did your location check find for the same crossing within 30 m east of the pin during construction?"),
}
ZH = ["找到同一处过街点时，标出坐标或写明路口哪一侧与附近地标，并注明观察日期。",
      "未找到时，注明观察日期、已查路侧或路段及有无遮挡。只写实际看过的范围，标明未看清区域。"]
EN = ["If found, give coordinates or the junction side and nearby landmark, with the observation date.",
      "If not found, give the observation date, side or stretch checked and any obstructions. "
      "Describe only the area you saw and mark any areas you could not see."]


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
    """A single open location slot, specialized by actual works evidence when present."""
    obs = payload["observations"]
    absent = [o["id"] for o in obs if o["kind"] == "REPORTED_ABSENCE"]
    if not absent or "nearby_identity" not in payload["unknowns"] or "LN" not in payload["actions"]:
        return {}
    works = [o["id"] for o in obs if o["kind"] == "WORKS_CLUE"]
    catalog = WORKS if works else NEAR
    refs = absent + [o["id"] for o in obs if o["east"]] + works
    sector = payload["sector"]
    scope = "以东" if sector == "east" else "周围"
    return {catalog: dict(refs=list(dict.fromkeys(refs)), pair=PAIRS[sector, catalog],
                          requirement=f"首报时到场并能辨认标注点{scope} 30 米内同一过街设施")}


def fixture(payload):
    out = []
    for key, rule in options(payload).items():
        spec = payload["catalogs"][key]
        out.append(dict(question_id="q_works" if key == WORKS else "q_location",
                        missing_fact=spec["missing_fact"], catalog_id=key,
                        zh=rule["pair"][0], en=rule["pair"][1], input_hints_zh=ZH, input_hints_en=EN,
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
    if q.input_hints_zh != ZH or q.input_hints_en != EN:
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
