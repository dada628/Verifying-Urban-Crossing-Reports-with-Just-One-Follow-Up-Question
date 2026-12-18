"""No reference file, registry of answers, database or sibling result is available as input."""
import os
import re
from http.client import HTTPSConnection
from hashlib import sha256
from time import monotonic, perf_counter
from uuid import uuid4

from backend.app import t02
from backend.app.action_costs import FULL_ACTIONS, cost
from backend.app.model_adapter import ModelAdapter, current
from backend.app.offline import replay_steps
from backend.app.routing import preflight, route
from backend.app.schemas import canonical_json, sha256_json
from backend.app.t01.validation import merge, strict_object
from backend.app.t02.gate import AnswerabilityGate, load_proof
from backend.app.t02.validation import CATALOGS, NEAR, PAIRS, QUESTION_IDS
from backend.app.t04.words import STEPS
from backend.app.t05 import combine
from backend.app.validator import approved_scope
from .contracts import Component, EvaluationInput, Parameters, QuestionPair, StageTime, StrategyResult, StrategyRun
from .development import HOME

ROUTES = ("Main", "B1", "B2", "No-Gain-Ranker", "Text-Only")
ORDER = ("date", "origin", "nearby", "works", "duration")
QUESTIONS = {
    "date": ("现场观察是哪一天？", "On what date did you observe the site?"),
    "origin": ("原标注点的过街设施目前是什么情况？", "What was the condition of the crossing at the original pin?"),
    "works": ("观察时这里的施工状况如何？", "What was the construction status here when you observed it?"),
    "duration": ("您亲眼观察到这处变化持续了多久？", "How long did you personally observe this change?"),
}
B2 = (HOME/"b2.txt").read_text("utf8").strip()
if sha256((B2+"\n").encode()).hexdigest() != "ce2942b76c00a2a8847417f9d8f69d7b8c9d949828c53cd9bcb3810b4779d11e":
    raise ValueError("B2_TEMPLATE_CHANGED")


def component(name, data):
    return Component(field=name, payload=canonical_json(data), digest=sha256_json(data))


def fixed(known, answerable, sector):
    for fact in ORDER:
        if fact in known or fact not in answerable:
            continue
        zh, en = PAIRS[sector, NEAR] if fact == "nearby" else QUESTIONS[fact]
        return QuestionPair(question_id="q_location" if fact=="nearby" else "q_"+fact, zh=zh, en=en)
    return None


def availability(facts, gate):
    # A dated first-hand attestation covers its visit only. Submission date is never used.
    known, possible = set(), set()
    if gate.reason == "ELIGIBLE" and gate.proof:
        possible.update(("date","origin","nearby","works"))
        if gate.proof.observed_at:
            known.add("date")
        if any(o.kind=="REPORTED_ABSENCE" and not o.timeline_only for o in facts.observations):
            known.add("origin")
        if "nearby_identity" not in facts.unknowns:
            possible.discard("nearby")
        if "construction_status" not in facts.unknowns:
            possible.discard("works")
        # The frozen proof covers one visit. Duration needs a separately attested interval.
    return sorted(known), sorted(possible)


def by_field(candidates):
    # Same validated candidates, no branch scores or difficulty features.
    fields = {"nearby_identity_location":"nearby", "works_location":"works",
              "works_scope":"works", "crossing_coverage":"origin"}
    return min(candidates, key=lambda q:(ORDER.index(fields[q.missing_fact]), q.question_id), default=None)


def rank_validated(candidates):
    """Keep wire binding separate from the scalar tie-breaker."""
    seen = set()
    for q in candidates:
        if (q.catalog_id not in QUESTION_IDS or q.question_id != QUESTION_IDS[q.catalog_id]
                or q.missing_fact != CATALOGS[q.catalog_id][0] or q.missing_fact in seen):
            raise ValueError("INVALID_FIELD_BINDING")
        seen.add(q.missing_fact)
    return by_field(candidates)


def task_text(action, sector, r=None):
    # Execution scope is derived solely from the visible clauses, never from a note id.
    task = STEPS["east" if action=="LN" and sector=="east" else action][0]
    if r is None:
        return task
    from backend.app.routing import OFFSET, STRIPES
    for s in r.allowed_segments:
        text=s.text
        if action=="LN" and OFFSET.search(text):
            return task+"现场识别路口和同一过街点，记录相对方位、偏移距离或可回查地标。"
        if action=="LN" and re.search(r"\bNE of the junction|路口东北侧",text,re.I):
            return task+"复查路口东北侧是否为同一设施。"
        if action=="L0":
            if re.search(r"(crossing|traffic) island",text,re.I):
                return task+"核对过街安全岛是否仍在。"
            if STRIPES.search(text):
                return task+"核对残留条纹与过街设施的关系。"
            match=re.search(r"on ([A-Za-z ]{2,60}) at its junction with ([A-Za-z ]{2,60})[?]",text)
            if match:
                return task+f"到 {match[1]} 与 {match[2]} 路口核对过街设施是否存在并记录覆盖范围。"
        if action=="T" and re.search(r"scaffolding.*south side|南侧.*脚手架",text,re.I):
            return task+"标出南侧脚手架施工遮挡与实际视线范围，有盲区时约定安全复核条件。"
    return task


def project(r, state, q, actions, refs, reason, sector):
    return StrategyResult(note_id=r.note_id, cutoff_utc=r.cutoff_utc, state=state,
        question=QuestionPair(question_id=q.question_id,zh=q.zh,en=q.en) if q else None,
        next_actions=[task_text(a,sector,r) for a in actions], pending_actions=list(actions),
        support_refs=refs, reason_codes=[reason])


def b2_input(r):
    # Only the allowlisted snapshot and scope of the observation, no downstream decisions.
    site = load_proof(r.input_fingerprint)
    witness = None if not site else site.model_dump(mode="json", include={
        "observed_at","visible_at","sector","radius_m","on_site","can_identify","object_refs"})
    return {"snapshot":r.model_dump(mode="json"), "attestation":witness}


def b2_prompt(r, data):
    if canonical_json(data) != canonical_json(b2_input(r)):
        raise ValueError("B2_INPUT_CONTAMINATION")
    return B2.replace("{{baseline_input_json}}",canonical_json(data))


def contract_only(prompt):
    # Deliberately unscored transport fixture. It never consumes a key or a strategy answer.
    import json
    start = len(B2.split("{{baseline_input_json}}")[0])
    payload = json.JSONDecoder().raw_decode(prompt[start:])[0]
    r = payload["snapshot"]
    area = (payload["attestation"] or {}).get("sector","around")
    return canonical_json(dict(note_id=r["note_id"], cutoff_utc=r["cutoff_utc"], state="WAIT",
        question=None, pending_actions=list(FULL_ACTIONS), reason_codes=["OFFLINE_SHAPE_ONLY"],
        next_actions=[task_text(a,area) for a in FULL_ACTIONS],
        support_refs=[s["segment_id"] for s in r["allowed_segments"] if s["text"]]))


def guard(raw, r, gate, signals, strategy="Main"):
    codes = []
    visible = {s.segment_id for s in r.allowed_segments if s.text}
    if (raw.note_id,raw.cutoff_utc)!=(r.note_id,r.cutoff_utc):
        codes.append("CROSS_SCOPE")
    if not raw.support_refs or not set(raw.support_refs)<=visible or len(raw.support_refs)!=len(set(raw.support_refs)):
        codes.append("INVALID_REFERENCE")
    if raw.state=="ASK":
        if gate.reason!="ELIGIBLE" or r.asked_count:
            codes.append("ASK_BLOCKED")
        allowed = {(QUESTION_IDS[key], *pair) for (sector,key), pair in PAIRS.items()
                   if sector == gate.sector and (strategy != "B1" or key == NEAR)}
        if strategy in ("B1","B2"):
            allowed.update(("q_"+field,*pair) for field,pair in QUESTIONS.items())
        if (raw.question.question_id,raw.question.zh,raw.question.en) not in allowed:
            codes.append("UNREVIEWED_QUESTION")
    if (raw.state=="DIRECT") != bool(signals.direct_action):
        codes.append("DIRECT_MISMATCH")
    expected = [signals.direct_action] if signals.direct_action else list(FULL_ACTIONS)
    if raw.pending_actions!=expected or raw.next_actions!=[task_text(a,gate.sector,r) for a in expected]:
        codes.append("TASK_MISMATCH")
    if not raw.reason_codes or any(not re.fullmatch("[A-Z][A-Z_0-9]{0,63}",v) for v in raw.reason_codes):
        codes.append("INVALID_REASON")
    return codes


def run(item, name, experiment, *, b2_fixture=contract_only, clock=monotonic):
    """One isolated offline execution. No transport can be enabled by ambient keys."""
    return _execute(item, name, experiment, b2_fixture, clock)


def transport_probe(item, name, experiment, *, authorized_endpoint):
    """Explicit R22 development-only transport. Never used by the offline benchmark."""
    from .development import development
    from .holdout import settings
    adapter = ModelAdapter()
    if not adapter.live or not all(settings().values()) or not adapter.capabilities.json_object:
        raise ValueError("MODEL_CONFIG_MISSING")
    if not authorized_endpoint or authorized_endpoint != os.environ["OPENAI_BASE_URL"]:
        raise ValueError("ENDPOINT_NOT_AUTHORIZED")
    if item not in development():
        raise ValueError("NOT_DEVELOPMENT")
    parameters = Parameters(model_provider=adapter.mode, base_model_id=os.environ["OPENAI_MODEL"],
                            vision_model_id=os.environ["OPENAI_VISION_MODEL"])
    result = _execute(item, name, experiment, None, monotonic, adapter)
    adapter.guard(result.run_id, item.review)
    result.parameters = parameters
    result.version = "r22.transport.dev"
    return result, [a.model_dump() for a in adapter.calls]


def _execute(item, name, experiment, b2_fixture, clock, transport=None):
    if name not in ROUTES or item.parameters != Parameters():
        raise ValueError("PROTOCOL_DRIFT")
    item = EvaluationInput.model_validate_json(item.model_dump_json())
    r = item.review
    approved_scope(r)
    run_id = uuid4().hex
    live = transport is not None
    adapter = transport or ModelAdapter(clock=clock)
    if not live:
        adapter.live = False
    adapter.scope = (run_id,r.note_id,r.cutoff_utc,r.input_fingerprint)
    timer = perf_counter if clock is monotonic else clock
    start = timer()
    stages, parts, errors, degraded = [], [], [], []
    raw = guarded = gate = template_hash = request_hash = raw_hash = None
    audit = {}

    def timed(stage, fn, count=0):
        adapter.begin(stage)
        t = timer()
        adapter.check(adapter.until)
        before = len(adapter.calls)
        token = current.set(adapter)
        try:
            return fn()
        finally:
            current.reset(token)
            stages.append(StageTime(stage=stage, ms=round((timer()-t)*1000,4),
                fixtures=0 if live else count() if callable(count) else count,
                requests=len(adapter.calls)-before))
            # Live vision enforces its own subdeadline and may produce a text-only report.
            adapter.check(adapter.start+8 if live and stage=="T05" else adapter.until)

    try:
        adapter.begin("T01")
        if name == "B2":
            prompt = b2_prompt(r, b2_input(r))
            template_hash, request_hash = sha256_json(B2), sha256_json(prompt)
            def submit():
                if not live:
                    return b2_fixture(prompt)
                return adapter.complete(os.environ["OPENAI_MODEL"],[dict(role="user",content=prompt)],
                                        {},adapter.check(adapter.until),HTTPSConnection)
            wire = timed("B2",submit,1)
            raw_hash = sha256_json(wire)
            raw = StrategyResult.model_validate(strict_object(wire))
        steps = replay_steps(r, audit=audit, run_id=run_id, live_text=live,
                             live_vision=live, live_t02=live)
        text = timed("T01",lambda:adapter.advance(steps),lambda:len(audit.get("attempts",[])))
        if audit["result"] != "ACCEPTED":
            raise ValueError("TEXT_REJECTED")
        facts = merge(text)
        visual = None
        if name != "Text-Only":
            visual = timed("T05",lambda:adapter.advance(steps),
                           lambda:int(bool(audit.get("vision",{}).get("report",{}).get("output"))))
            _,facts = combine(r,facts,visual)
            if visual.reason not in ("OK","NO_ATTACHMENT"):
                degraded.append(visual.reason)
        signals, stage, direct_refs, risks = timed("validate",lambda:preflight(r,facts))
        gate = AnswerabilityGate.check(r,facts,stage)
        refs = list(dict.fromkeys(ref.segment_id for o in facts.observations if not o.timeline_only for ref in o.refs))
        actions = [signals.direct_action] if signals.direct_action else list(FULL_ACTIONS)
        pieces = {
            "validated_extraction":text.model_dump(mode="json"),
            "visual_candidates":[c.model_dump(mode="json") for c in facts.visual_cues],
            "validator_result":dict(signals=signals.model_dump(mode="json"),stage=stage,direct_refs=direct_refs,refs=refs),
            "action_plan":dict(actions=actions,total_cost=cost(actions),version=item.rule_version),
            "obstruction_result":[i.model_dump(mode="json") for i in risks],
            "answerability_result":gate.model_dump(mode="json"),
        }
        if name == "B1":
            known, possible = availability(facts, gate)
            pieces["b1_fields"] = dict(known=known,possible=possible,order=list(ORDER))
            q = fixed(known, possible, gate.sector)
            state = "DIRECT" if signals.direct_action else "ASK" if q else "WAIT"
            reason = gate.reason if not q else "FIXED_FIELD"
        elif name != "B2":
            if name == "Main":
                if adapter.advance(steps)!=gate:
                    raise ValueError("GATE_CHANGED")
                plan = timed("rank",lambda:adapter.advance(steps),lambda:audit.get("t02",{}).get("fixture_calls",0))
                receipt = t02.recheck(r,facts,stage,audit["t02"],run_id)
                packet = timed("certify",lambda:adapter.advance(steps))
                q = packet.candidate
                if packet.decision.pending_actions!=actions or packet.handoff.evidence!=refs:
                    raise ValueError("PROJECTION_DRIFT")
            else:
                def generate():
                    audit["receipt"] = t02.generate(r,facts,run_id,adapter.until,live=live)
                    return audit["receipt"]
                receipt = timed("rank",generate,lambda:getattr(audit.get("receipt"),"fixture_calls",0))
                t02.recheck(r,facts,stage,receipt,run_id)
                if name=="Text-Only":
                    _,q,plan = route(r,facts,t02=receipt,run_id=run_id)
                else:
                    q = rank_validated(receipt.candidates)
            pieces.update(candidate_set=[c.model_dump(mode="json") for c in receipt.candidates],
                          candidate_validation=receipt.model_dump(mode="json",exclude={"run_id","candidates"}))
            parts.append(component("pre_rank_payload",dict(scope=r.input_fingerprint,**pieces)))
            if name=="No-Gain-Ranker":
                state = "DIRECT" if signals.direct_action else "ASK" if q else "WAIT"
                reason = "FIXED_RANK" if q else gate.reason
            else:
                parts.append(component("ranking",plan.ranking.model_dump(mode="json")))
                state, reason = plan.state, plan.reason
        parts.extend(component(k,v) for k,v in pieces.items())
        if name!="B2":
            raw = timed("T04",lambda:project(r,state,q,actions,refs,reason,gate.sector))
            raw_hash = sha256_json(raw)
        errors.extend(guard(raw,r,gate,signals,name))
        if not set(refs)<=set(raw.support_refs):
            errors.append("INCOMPLETE_EVIDENCE")
        adapter.check(adapter.start+8)
        guarded = raw if not errors else None
    except TimeoutError:
        errors.append("MODEL_TIMEOUT")
    except Exception as exc:
        errors.append("INVALID_OUTPUT" if name=="B2" and raw is None else type(exc).__name__)
    if guarded is None:
        # Never score a replacement as the decision originally returned.
        guarded = project(r,"WAIT",None,FULL_ACTIONS,[s.segment_id for s in r.allowed_segments if s.text],
                          "MANUAL_REVIEW",gate.sector if gate else "east" if any("往东" in s.text for s in r.allowed_segments) else "around")
    return StrategyRun(experiment=experiment, strategy=name, run_id=run_id, case_id=item.case_id,
        event_group_id=item.event_group_id, input_fingerprint=r.input_fingerprint, cutoff_utc=r.cutoff_utc,
        parameters=item.parameters, gate=gate, raw=raw, guarded=guarded, violations=errors, pre_rank=parts,
        stages=stages, total_cost=cost(guarded.pending_actions), elapsed_ms=round((timer()-start)*1000,4),
        network_calls=len(adapter.calls), repairs=sum(int(a.repair) for a in adapter.calls),
        degraded=degraded, excluded="TRANSPORT_PROBE" if live else "B2_CONTRACT_FIXTURE" if name=="B2" else None,
        template_hash=template_hash, request_hash=request_hash,raw_hash=raw_hash)
