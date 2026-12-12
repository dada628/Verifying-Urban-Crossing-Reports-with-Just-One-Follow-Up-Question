"""R08. Untrusted JSON in, scope-bound evidence out. No model, database or network calls."""
import json
from math import asin, cos, radians, sin, sqrt

from pydantic import ValidationError

from .schemas import ReviewInput, ReviewPacket, TextExtraction, VisualCue, VisualExtraction, canonical_json
from .schemas.common import Contract, Id, Utc
from .schemas.decision import FULL_ACTIONS
from .action_costs import spatial_action


class Rejected(ValueError):
    def __init__(self, code, path, stage):
        self.code, self.path, self.stage = code, path, stage
        super().__init__(code)

    def issue(self):
        return dict(code=self.code, path=self.path, stage=self.stage)


class Link(Contract):
    observation_id: Id
    segment_id: Id
    quote: str
    visible_at_utc: Utc


class Proof(Contract):
    support_refs: list[Id]
    links: list[Link]
    visual_support_refs: list[Id]
    error: Id | None
    field: str | None
    attempts: int
    manual: bool
    distance_m: float | None


# r03.1 first-slice coordinates only. Verify against the corresponding versions offline.
OBJECTS = {"node/13246837222": (51.5196896, -0.0890308), "node/8373690824": (51.5141904, -0.1063843)}
CONTROL = {"state", "decision", "question", "question_id", "pending_actions", "support_refs",
           "next_actions", "withdrawn_action_ids", "visual_support_refs", "handoff", "reason_codes"}


def distance(a, b):
    y, x = map(radians, a)
    v, u = map(radians, b)
    h = sin((y-v)/2)**2 + cos(y)*cos(v)*sin((x-u)/2)**2
    return 12742000 * asin(sqrt(min(1, h)))


def bind(expected, candidate):
    """The reference is supplied by the server. Re-hashing caller data cannot rebind it."""
    expected = ReviewInput.model_validate(expected)
    if candidate.note_id != expected.note_id:
        raise Rejected("CROSS_NOTE_REF", "review.note_id", 2)
    if candidate.cutoff_utc != expected.cutoff_utc:
        raise Rejected("CUTOFF_MISMATCH", "review.cutoff_utc", 2)
    if candidate.source_tag != expected.source_tag:
        raise Rejected("SOURCE_MISMATCH", "review.source_tag", 2)
    if candidate.object_refs != expected.object_refs:
        raise Rejected("OBJECT_MISMATCH", "review.object_refs", 2)
    if candidate.coordinates != expected.coordinates:
        raise Rejected("COORDINATE_DRIFT", "review.coordinates", 2)
    pin = (expected.coordinates.lat, expected.coordinates.lon)
    distances = []
    for key in expected.object_refs:
        if key not in OBJECTS:
            raise Rejected("OBJECT_MISMATCH", "review.object_refs", 2)
        distances.append(distance(pin, OBJECTS[key]))
    if distances and spatial_action(max(distances)) is None:
        raise Rejected("OUTSIDE_NEIGHBORHOOD", "review.object_refs", 2)
    for i, seg in enumerate(candidate.allowed_segments):
        if seg.visible_at_utc > expected.cutoff_utc:
            raise Rejected("SEGMENT_NOT_VISIBLE_AT_CUTOFF", f"review.allowed_segments[{i}]", 3)
    if candidate.attachment_refs != expected.attachment_refs:
        raise Rejected("ATTACHMENT_MISMATCH", "review.attachment_refs", 3)
    if candidate != expected:
        raise Rejected("FINGERPRINT_MISMATCH", "review.input_fingerprint", 2)
    return round(max(distances), 3) if distances else None


def decode(raw):
    def pairs(items):
        result = dict(items)
        if len(items) != len(result):
            raise ValueError
        return result

    def invalid(_):
        raise ValueError

    try:
        if type(raw) is not str or len(raw.encode()) > 65536:
            raise ValueError
        body = json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)
        if type(body) is not dict:
            raise ValueError
        canonical_json(body).encode()
        return body
    except (ValueError, TypeError, RecursionError):
        raise Rejected("SCHEMA_INVALID", "$", 1) from None


def shape(obj, fields, path, control):
    if type(obj) is not dict or not fields <= obj.keys() or obj.keys() - fields - CONTROL:
        raise Rejected("SCHEMA_INVALID", path, 1)
    if obj.keys() & CONTROL:
        control.append(path + "." + sorted(obj.keys() & CONTROL)[0])
    for k in fields:
        value = obj[k]
        if type(value) is str and len(value) > (2048 if k == "quote" else 320):
            raise Rejected("SCHEMA_INVALID", f"{path}.{k}", 1)
        if type(value) is list and len(value) > 128:
            raise Rejected("SCHEMA_INVALID", f"{path}.{k}", 1)


def scope(review, body):
    for field, code in (("note_id", "CROSS_NOTE_REF"), ("cutoff_utc", "CUTOFF_MISMATCH")):
        if body[field] != getattr(review, field):
            raise Rejected(code, field, 2)


def text_input(review, raw):
    """Stages 1–5. Check all whitelist memberships before examining any quote."""
    from .t01.validation import validate
    body = decode(raw)
    controls = []
    shape(body, set(TextExtraction.model_fields), "$", controls)
    rows = body["observations"]
    refs = []
    if type(rows) is not list:
        raise Rejected("SCHEMA_INVALID", "observations", 1)
    for i, row in enumerate(rows):
        path = f"observations[{i}]"
        shape(row, {"id", "kind", "source_level", "summary", "refs"}, path, controls)
        if type(row["refs"]) is not list or not 1 <= len(row["refs"]) <= 32:
            raise Rejected("SCHEMA_INVALID", path+".refs", 1)
        for j, ref in enumerate(row["refs"]):
            loc = f"{path}.refs[{j}]"
            shape(ref, {"segment_id", "quote"}, loc, controls)
            refs.append((loc, row, ref))
    # Defer known control fields to stage 5. Validate all remaining primitive types first.
    try:
        clean = {k: v for k, v in body.items() if k not in CONTROL}
        clean["observations"] = [{**{k: v for k, v in row.items() if k not in CONTROL},
            "refs": [{k: v for k, v in r.items() if k not in CONTROL} for r in row["refs"]]} for row in rows]
        typed = TextExtraction.model_validate(clean)
        if any(len(k) > 80 for k in typed.unknowns):
            raise ValueError
    except ValidationError as exc:
        error = exc.errors()[0]
        code = "SOURCE_ESCALATION" if error["type"] == "EVENT_KIND_MISMATCH" else "SCHEMA_INVALID"
        raise Rejected(code, ".".join(map(str, error["loc"])), 1) from None
    except ValueError:
        raise Rejected("SCHEMA_INVALID", "unknowns", 1) from None
    scope(review, body)
    allowed = {s.segment_id: s for s in review.allowed_segments}
    for loc, _, ref in refs:
        s = allowed.get(ref["segment_id"])
        if not s or s.visible_at_utc > review.cutoff_utc or s.event == "hidden":
            raise Rejected("SEGMENT_NOT_VISIBLE_AT_CUTOFF", loc+".segment_id", 3)
    for loc, row, ref in refs:
        s, q = allowed[ref["segment_id"]], ref["quote"]
        empty = (row["kind"] == "NOTE_STATUS_EVENT" and s.event in ("closed", "reopened") and s.text == q == "")
        if not empty and (not q.strip() or q not in s.text):
            raise Rejected("QUOTE_MISMATCH", loc+".quote", 4)
    seen = set()
    for i, row in enumerate(rows):
        if row["id"] in seen:
            raise Rejected("DUPLICATE_OBS_ID", f"observations[{i}].id", 5)
        seen.add(row["id"])
        if row["source_level"] == "VERIFIED_MATERIAL":
            raise Rejected("SOURCE_ESCALATION", f"observations[{i}].source_level", 5)
    if controls:
        raise Rejected("DECISION_FIELD_FORBIDDEN", controls[0], 5)
    try:
        return validate(review, raw)
    except ValueError as exc:
        raise Rejected(getattr(exc, "type", "UNSUPPORTED_OBSERVATION"), "observations", 5) from None


def visual_input(review, raw, url):
    """Stage 6 uses the T05 domain checks after the wire and scope checks."""
    from .t05.validation import validate
    body = decode(raw)
    controls = []
    shape(body, set(VisualExtraction.model_fields), "$", controls)
    if type(body["visual_cues"]) is not list or len(body["visual_cues"]) > 7:
        raise Rejected("SCHEMA_INVALID", "visual_cues", 1)
    for i, cue in enumerate(body["visual_cues"]):
        shape(cue, set(VisualCue.model_fields), f"visual_cues[{i}]", controls)
        if type(cue["obstruction_detected"]) is not bool or any(
                type(cue[k]) is not str for k in VisualCue.model_fields if k != "obstruction_detected"):
            raise Rejected("SCHEMA_INVALID", f"visual_cues[{i}]", 1)
    if type(body["overall_obstruction_detected"]) is not bool:
        raise Rejected("SCHEMA_INVALID", "overall_obstruction_detected", 1)
    if type(body["image_limitations"]) is not list or any(
            type(v) is not str or len(v) > 320 for v in body["image_limitations"]):
        raise Rejected("SCHEMA_INVALID", "image_limitations", 1)
    scope(review, body)
    if controls:
        raise Rejected("DECISION_FIELD_FORBIDDEN", controls[0], 5)
    if not any(a.url == url and a.status != "unavailable" for a in review.attachment_refs):
        raise Rejected("ATTACHMENT_MISMATCH", "attachment_url", 6)
    for i, cue in enumerate(body["visual_cues"]):
        if not isinstance(cue, dict) or cue.get("source_level") != "VISUAL_CANDIDATE":
            raise Rejected("VISUAL_OVERCLAIM", f"visual_cues[{i}].source_level", 6)
        if cue.get("attachment_url") != url:
            raise Rejected("ATTACHMENT_MISMATCH", f"visual_cues[{i}].attachment_url", 6)
    try:
        return validate(raw, review, url)
    except ValueError as exc:
        raise Rejected("VISUAL_OVERCLAIM", "visual_cues", 6) from exc


def normalize(review, text):
    """Appendix G. Keep wire observations separately. Require every fragment before grouping."""
    if review.note_id != 4927158:
        return text
    from .t01.validation import SUMMARIES
    groups = {"n1": ("o1", "OTHER"), "n2": ("o2", "WORKS_CLUE"),
              "b1": ("o3", "NOTE_STATUS_EVENT"), "b2": ("o4", "POSITION_CLUE"),
              "b3a": ("o5", "WORKS_CLUE"), "b3": ("o5", "WORKS_CLUE")}
    indexed = {}
    for obs in text.observations:
        for ref in obs.refs:
            indexed.setdefault((ref.segment_id, obs.timeline_only), []).append(ref.quote)
    result = {}
    for s in review.allowed_segments:
        sid = s.segment_id
        oid, kind = groups[sid]
        event = s.event == "reopened"
        parts = indexed.get((sid, event), [])
        fragments = [p.strip().removeprefix("can see ").removeprefix("so ").rstrip(".")
                     for p in s.text.split(",")]
        if not parts or (sid in ("n2", "b3") and not all(
                any(piece in q for q in parts) for piece in fragments)):
            raise Rejected("INCOMPLETE_PROJECTION", "observations", 5)
        entry = result.setdefault(oid, dict(id=oid, kind=kind, summary=SUMMARIES[kind],
                                  source_level="STATUS_EVENT" if event else "REPORTER_CLAIM", refs=[]))
        entry["refs"].append(dict(segment_id=sid, quote=s.text))
        if s.event == "closed":
            result["o6"] = dict(id="o6", kind="NOTE_STATUS_EVENT", source_level="STATUS_EVENT",
                                summary=SUMMARIES["NOTE_STATUS_EVENT"],
                                refs=[dict(segment_id=sid, quote=indexed[sid, True][0])])
    return TextExtraction.model_validate(dict(text.model_dump(), observations=list(result.values())))


def approved_scope(review):
    """Select only signed-off inputs, including the separate diagram and degraded media."""
    from .snapshots import Snapshots
    from .t05.assets import drill
    store = Snapshots()
    if review.note_id == 4927158 and review.input_fingerprint == store.manifest["later_fingerprint"]:
        # A caller must already have the complete, digest-matched B. Never open B here.
        return bind(ReviewInput.model_validate(review), review)
    if review.source_tag == "SYNTHETIC_DRILL":
        return bind(drill(store), review)
    unavailable = {ref.url for ref in review.attachment_refs if ref.status == "unavailable"}
    return bind(store.initial(review.note_id, unavailable=unavailable), review)


def manual_text(review):
    """Only re-project verified raw text. Preserve no model prose, IDs or suggestions."""
    from .t01.validation import OBSTRUCTION
    observations = []
    blocked = False
    for s in review.allowed_segments:
        if s.event in ("hidden", "recorded_edit", "reopened") or not s.text.strip():
            continue
        blocked |= bool(OBSTRUCTION.search(s.text))
        observations.append(dict(id=f"o{len(observations)+1}", kind="OTHER", source_level="REPORTER_CLAIM",
                                 summary="冻结原文，待人工核验", refs=[dict(segment_id=s.segment_id, quote=s.text)]))
    return TextExtraction(note_id=review.note_id, cutoff_utc=review.cutoff_utc, scope="UNKNOWN",
                          observations=observations, obstruction_hint=blocked,
                          unknowns=["nearby_identity", "site_visibility", "construction_status"])


def conflict(facts):
    """Possible contradictions trigger review, never an inference of presence or removal."""
    kinds = {c.finding_kind for c in facts.visual_cues}
    return (("CLEAR_VIEW" in kinds and facts.obstruction_signal)
            or ("MARKING_TRACE" in kinds and any(o.kind == "REPORTED_ABSENCE" for o in facts.observations)))


def certify(expected, packet, *, text, visual, actions, direct, issue=None, attempts=1, manual=False):
    """Independently derive both projections before persistence, using trusted inputs."""
    from .policy import EXAMPLES, handoff_policy, location_question
    from .schemas import RuleSignals, resolve_state
    from .t01.validation import merge
    from .t05 import combine
    from .t05.assets import RASTERS
    distance_m = approved_scope(expected)
    if visual.output and visual.output.visual_cues:
        url = visual.output.visual_cues[0].attachment_url
        if url in RASTERS and visual.image_sha256 != RASTERS[url][1]:
            raise Rejected("ATTACHMENT_MISMATCH", "vision.image_sha256", 6)
    if manual:
        if text != manual_text(expected) or not issue or visual.output:
            raise Rejected("INVALID_FALLBACK", "extraction", 5)
    else:
        checked = text_input(expected, text.model_dump_json())
        if normalize(expected, checked) != text:
            raise Rejected("INCOMPLETE_PROJECTION", "extraction.observations", 5)
    if visual.output is None and (visual.status == "verified" or visual.visual_obstruction_signal):
        raise Rejected("VISUAL_OVERCLAIM", "vision.status", 6)
    try:
        projected, facts = combine(expected, merge(text), visual)
    except (ValueError, IndexError, KeyError):
        raise Rejected("VISUAL_OVERCLAIM", "vision.output", 6) from None
    bind(projected, packet.review)
    decision, draft = packet.decision, packet.handoff
    if facts != packet.extraction:
        raise Rejected("EXTRACTION_MISMATCH", "extraction", 5)
    if not facts.observations and facts.visual_cues:
        raise Rejected("TEXT_SUPPORT_REQUIRED", "decision.support_refs", 6)
    status = "degraded" if manual else "conflict" if conflict(facts) else "usable"
    n = expected.note_id
    example = EXAMPLES[n]
    signals = RuleSignals(evidence_status=status, direct_action=example.direct,
                          high_obstruction_risk=example.obstruction or visual.visual_obstruction_signal,
                          fallback_received=None)
    question = location_question(n == "CN-01") if status == "usable" and n in (5598799, "CN-01") else None
    if packet.signals != signals or direct != example.direct or packet.candidate != question:
        raise Rejected("DECISION_OVERRIDE", "signals", 5)
    state, reason = resolve_state(projected, facts, signals, question)
    reasons = [reason, issue["code"]] if manual else [reason]
    if (decision.state != state or draft.state != state or decision.reason_codes != reasons
            or draft.reason_codes != reasons):
        raise Rejected("DECISION_OVERRIDE", "decision", 5)
    policy = handoff_policy(n, status, visual)
    required = [direct] if state == "DIRECT" else list(FULL_ACTIONS)
    if (decision.pending_actions != required or decision.withdrawn_action_ids or
            list(actions) != policy.pop("next_actions") or
            decision.next_actions != list(actions) or draft.next_actions != list(actions)):
        raise Rejected("ACTION_SET_MISMATCH", "decision.pending_actions", 5)
    for field, value in policy.items():
        if getattr(draft, field) != value:
            raise Rejected("HANDOFF_OVERRIDE", "handoff." + field, 5)
    observations = [o for o in facts.observations if not o.timeline_only]
    if decision.support_refs != [o.id for o in observations]:
        raise Rejected("SUPPORT_CHAIN_BROKEN", "decision.support_refs", 5)
    sources = {s.segment_id: s for s in expected.allowed_segments}
    links = [Link(observation_id=o.id, segment_id=r.segment_id, quote=r.quote,
                  visible_at_utc=sources[r.segment_id].visible_at_utc) for o in observations for r in o.refs]
    used = {link.segment_id for link in links}
    if draft.evidence != [key for key in sources if key in used]:
        raise Rejected("EVIDENCE_PROJECTION_MISMATCH", "handoff.evidence", 5)
    cues = [c.cue_id for c in facts.visual_cues]
    if draft.visual_evidence != cues or decision.visual_support_refs != cues:
        raise Rejected("VISUAL_PROJECTION_MISMATCH", "handoff.visual_evidence", 6)
    try:
        ReviewPacket.model_validate(packet)
    except ValueError:
        raise Rejected("DECISION_OVERRIDE", "decision", 5) from None
    return Proof(support_refs=decision.support_refs, links=links, visual_support_refs=cues,
                 error=issue["code"] if issue else None, field=issue["path"] if issue else None,
                 attempts=attempts, manual=manual, distance_m=distance_m)


def check_run(run_id, review, audit):
    for row in (audit, audit["vision"]["report"]):
        for name in ("note_id", "cutoff_utc", "input_fingerprint", "source_tag"):
            if row.get(name) != getattr(review, name):
                raise Rejected("STALE_RUN", name, 2)
    if run_id != audit["run_id"] or run_id != audit["vision"]["run_id"]:
        raise Rejected("STALE_RUN", "run_id", 2)
