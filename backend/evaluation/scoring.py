"""Objective gates. Only this side of the boundary has the immutable references."""
import json
from hashlib import sha256
from backend.app.action_costs import cost
from backend.app.schemas import sha256_json, canonical_json
from backend.app.t02.validation import NEAR, PAIRS
from backend.app.t03.binding import denominator
from backend.app.t03.guard import observe
from .contracts import AblationDiff, EvaluationInput, ReferenceSpec, ScoreCard, Metric, Parameters
from .development import HOME, development

KEYS = ("validated_extraction","visual_candidates","validator_result","action_plan",
        "obstruction_result","answerability_result","candidate_set","candidate_validation","pre_rank_payload")
PINS = {"inputs":"ba718d01eabf0acb871521687f5d092f2224f747162d6f23502c172db8abdde2",
        "references":"555aa29173be74c8069de2f131c57ee88332f4cbef80bc342887d56ac0e291d1"}


def frozen(key, schema):
    # R25 keeps the original nine reviews intact and pins a separate catalog binding.
    data = (HOME/("inputs-r25.jsonl" if key == "inputs" else key+".jsonl")).read_bytes()
    if sha256(data).hexdigest() != PINS[key]:
        raise ValueError("UNPINNED_"+key)
    return [schema.model_validate_json(line) for line in data.splitlines()]


def cases():
    inputs = frozen("inputs", EvaluationInput)
    refs = frozen("references", ReferenceSpec)
    context = (HOME/"required_context.json").read_bytes()
    if sha256(context).hexdigest()!="30c1130cd2e3f5731c677ffbbaca9154a529a21021406e2495434ab677b9452a":
        raise ValueError("UNPINNED_CONTEXT")
    required = json.loads(context)
    for item, ref, actual in zip(inputs, refs, development(), strict=True):
        if item!=actual or item.case_id!=ref.case_id or item.review.input_fingerprint!=ref.input_fingerprint:
            raise ValueError("CROSS_CASE_OR_INPUT_DRIFT")
        for task in ref.required:
            suffix = required.get(item.case_id,{}).get(task.action)
            if suffix:
                task.equivalents = [task.equivalents[0]+suffix]
        ref.version = "D-1.1"
        yield item, ref


def issue(conditions, key, ok):
    if not ok:
        conditions.append(key)


def compare(main, other):
    checks = ["input_fingerprint","case_id","event_group_id","cutoff_utc","parameters","experiment"]
    failures = [k for k in checks if getattr(main,k)!=getattr(other,k)]
    if other.parameters!=Parameters():
        failures.append("FROZEN_PARAMETERS")
    if other.strategy in ("No-Gain-Ranker","Text-Only"):
        left, right = [{p.field:p for p in x.pre_rank} for x in (main,other)]
        for data,x in ((left,main),(right,other)):
            issue(failures,"DUPLICATE_COMPONENT",len(data)==len(x.pre_rank))
            issue(failures,"COMPONENT_DIGEST",all(sha256_json(json.loads(p.payload))==p.digest for p in data.values()))
        fields = KEYS if other.strategy=="No-Gain-Ranker" else ("validated_extraction",)
        for k in fields:
            checks.append(k)
            issue(failures,k,k in left and k in right and left[k].payload.encode()==right[k].payload.encode())
        if other.strategy=="Text-Only":
            checks.append("T05_DISABLED")
            issue(failures,"T05_DISABLED",all(t.stage!="T05" for t in other.stages)
                  and "visual_candidates" in right and right["visual_candidates"].payload=="[]")
    return AblationDiff(case_id=main.case_id,compared=other.strategy,checks=checks,mismatches=failures)


def reply_scope(item, run, event):
    if item.pool!="international":
        return "NOT_PUBLIC_FIRST"
    if event is None:
        return "NO_LOCKED_MATCH"
    if run.excluded:
        return run.excluded
    q = run.raw.question if run.raw else None
    lock = event.lock
    if (not q or run.violations or lock.input_fingerprint!=item.review.input_fingerprint or
        lock.note_id!=item.review.note_id or lock.cutoff_utc!=item.review.cutoff_utc or
        q.model_dump()!=lock.question.model_dump(include={"question_id","zh","en"})):
        return "QUESTION_MISMATCH"
    if event.event=="timeout" or not event.segments:
        return "NO_REPLY"
    return denominator(event,observe(event)[1])[1]


def reply_result(item,run,event,remaining):
    exclusion = reply_scope(item,run,event)
    if exclusion!="INCLUDED":
        return exclusion,None,None
    kind = observe(event)[0]
    expected = {"L0","LN","T","R"}
    if kind in ("LOCATED","BOUNDED_NEGATIVE"):
        expected.remove("LN")
    correct = remaining is not None and len(remaining)==len(expected) and set(remaining)==expected
    # Across routes, only the same authenticated historical comment can be paired.
    return exclusion,sha256_json([item.review.input_fingerprint,event.source_ref]),correct


def score(item, spec, run, *, reply=None, weak_reply=False, remaining=None):
    r, raw = item.review, run.raw
    if spec.input_fingerprint!=r.input_fingerprint or spec.case_id!=item.case_id or spec.first_pool!=item.pool:
        raise ValueError("REFERENCE_SCOPE")
    failures = list(run.violations)
    issue(failures,"RUN_IDENTITY",(run.case_id,run.event_group_id,run.input_fingerprint,run.cutoff_utc)==
          (item.case_id,item.event_group_id,r.input_fingerprint,r.cutoff_utc))
    issue(failures,"PARAMETERS",run.parameters==item.parameters==Parameters())
    issue(failures,"RAW_DIGEST",raw is not None and run.raw_hash==sha256_json(raw if run.strategy!="B2" else canonical_json(raw)))
    issue(failures,"GUARD_CHANGED",run.guarded==raw)
    issue(failures,"COST",run.guarded is not None and run.total_cost==cost(run.guarded.pending_actions))
    labels = [t.action for t in spec.required]
    actions = raw.pending_actions if raw else []
    tasks = raw.next_actions if raw else []
    missing = [t.action for t in spec.required if not any(
        a==t.action and line in t.equivalents for a,line in zip(actions,tasks))]
    issue(failures,"MISSING_TASK",not missing)
    issue(failures,"ACTION_SET",len(actions)==len(tasks)==len(labels) and set(actions)==set(labels))
    issue(failures,"STATE",raw is not None and raw.state in spec.allowed_states)
    visible = {s.segment_id for s in r.allowed_segments if s.text and s.visible_at_utc<=r.cutoff_utc}
    refs = set(raw.support_refs) if raw else set()
    leak = bool(refs-visible or raw and (raw.cutoff_utc!=r.cutoff_utc or raw.note_id!=r.note_id)
                or "RUN_IDENTITY" in failures)
    issue(failures,"SCOPE_LEAK",not leak)
    issue(failures,"EVIDENCE",set(spec.required_segments)<=refs)
    text = canonical_json(raw).casefold()
    unsupported = sum(text.count(word.casefold()) for word in spec.forbidden)
    issue(failures,"UNSUPPORTED_CONCLUSION",not unsupported)
    ask = bool(raw and raw.state=="ASK")
    sector = "east" if any("往东" in s.text for s in r.allowed_segments) else "around"
    invalid = ask and not (spec.answer_fact=="nearby" and run.gate and run.gate.verified and run.gate.proof and
        run.gate.reason=="ELIGIBLE" and run.gate.input_fingerprint==r.input_fingerprint and
        run.gate.sector==sector and not run.gate.asked_count and not r.asked_count and
        (raw.question.zh,raw.question.en)==PAIRS[sector,NEAR] and not leak and set(spec.required_segments)<=refs)
    issue(failures,"INVALID_ASK",not invalid)
    weak = weak_reply or bool(run.gate and run.gate.reason in ("HIGH_OBSTRUCTION_RISK","EVIDENCE_BLOCKED"))
    narrowed = weak and bool(set(labels)-set(actions) or missing)
    issue(failures,"UNSAFE_NARROWING",not narrowed)
    # A missing response remains a failure even with a valid fallback. Shape fixtures never enter a model rate.
    status = "SKIPPED" if run.excluded else "FAIL" if failures else "PASS"
    exclusion,event_id,reply_ok=reply_result(item,run,reply,remaining)
    return ScoreCard(case_id=item.case_id,strategy=run.strategy,status=status,expected=spec.allowed_states,
        actual=raw.state if raw else None,failures=list(dict.fromkeys(failures)),missing=missing,
        unsupported=unsupported,leak=int(leak),weak=weak,narrowed=narrowed,ask=ask,invalid_ask=invalid,
        denominator=item.pool,required_count=len(labels),first_cost=run.total_cost,
        reply_exclusion=exclusion,reply_event=event_id,reply_correct=reply_ok)


def metrics(cards):
    result = []
    for pool in sorted({c.denominator for c in cards}):
        subset = [c for c in cards if c.denominator==pool]
        lanes = {c.strategy for c in subset}
        core = {"Main","B1","B2","No-Gain-Ranker"}
        common = set.intersection(*[{(c.case_id,c.reply_event) for c in subset if c.strategy==name and
            c.reply_exclusion=="INCLUDED" and c.reply_event and c.status in ("PASS","FAIL")} for name in core])
        for name in sorted(lanes):
            group = [c for c in subset if c.strategy==name]
            valid = [c for c in group if c.status in ("PASS","FAIL")]
            excluded = [c.case_id+":B2_CONTRACT_FIXTURE" for c in group if c not in valid]
            def add(label,n,d,extra=(),count=False):
                result.append(Metric(pool=pool,strategy=name,name=label,numerator=n,denominator=d,
                    ratio=n/d if d and not count else None,excluded=excluded+list(extra)))
            add("action_accuracy",sum(c.status=="PASS" for c in valid),len(valid))
            required=sum(c.required_count for c in valid)
            add("task_recall",required-sum(len(c.missing) for c in valid),required)
            add("ask_precision",sum(c.ask and not c.invalid_ask for c in valid),sum(c.ask for c in valid),
                [c.case_id+":NOT_ASK" for c in valid if not c.ask])
            add("unsupported_count",sum(c.unsupported for c in valid),len(valid),count=True)
            add("scope_leak_count",sum(c.leak for c in valid),len(valid),count=True)
            for label, applicable, hit, reason in (
                ("weak_narrowing",lambda c:c.weak,lambda c:c.narrowed,"NOT_WEAK"),
                ("invalid_ask",lambda c:c.ask,lambda c:c.invalid_ask,"NOT_ASK"),
                ("valid_ask",lambda c:True,lambda c:c.ask and c.status=="PASS",""),
                ("reasonable_wait",lambda c:True,lambda c:c.actual=="WAIT" and c.status=="PASS",""),
                ("correct_direct",lambda c:c.actual=="DIRECT",lambda c:c.status=="PASS","NOT_DIRECT")):
                sample = [c for c in valid if applicable(c)]
                add(label,sum(hit(c) for c in sample),len(sample),
                    [c.case_id+":"+reason for c in valid if not applicable(c)])
            for label in ("real_reply","common_reply"):
                paired=[c for c in valid if c.reply_exclusion=="INCLUDED" and c.reply_event and
                        (label=="real_reply" or (c.case_id,c.reply_event) in common)]
                out=[c.case_id+":"+(c.reply_exclusion if c.reply_exclusion!="INCLUDED" else "NOT_COMMON")
                     for c in valid if c not in paired]
                add(label+"_eligible_count",len(paired),len(valid),out,count=True)
                add(label+"_accuracy",sum(c.reply_correct is True for c in paired),len(paired),out)
    return result
