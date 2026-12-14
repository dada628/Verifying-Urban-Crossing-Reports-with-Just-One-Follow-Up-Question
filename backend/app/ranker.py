"""R11. Score hypothetical changes only. Production admission always rechecks the T02 receipt."""
from hashlib import sha256
import json
from pathlib import Path
from .matrix import MATRIX, read_matrix

from .action_costs import Action, canonicalize_actions, DIGEST, FULL_ACTIONS, cost, load_rules
from .schemas import QuestionCandidate, sha256_json
from .schemas.common import Contract, Fingerprint, Id, Ids, SnapshotKey, State
from .schemas.decision import Actions, CATALOGS, MatrixRow
from .t02 import recheck
from .t02.validation import catalogs, CATALOG_SHA

RULE_FILE = Path(__file__).resolve().parents[2] / "rules/ranking.json"
RANK_SHA = "b718268343fb2c33151534589e213c9b427f7edea278bbddad70d70d549f5543"


def load_policy():
    load_rules()
    raw = RULE_FILE.read_bytes()
    if sha256(raw).hexdigest() != RANK_SHA:
        raise ValueError("RANK_RULES_MISMATCH")
    policy = json.loads(raw)
    if policy["action_sha256"] != DIGEST or policy["catalog_sha256"] != CATALOG_SHA:
        raise ValueError("RANK_DEPENDENCY_MISMATCH")
    registry = catalogs()
    if read_matrix() != MATRIX or policy["version"] != MATRIX["rule_version"] or set(MATRIX["branches"]) != (
            set(policy["discharge"]) | set(policy["handlers"])):
        raise ValueError("MATRIX_POLICY_MISMATCH")
    for key, spec in registry.items():
        if not spec["INFORMATIVE"] or not spec["DEGRADED_FALLBACK"]:
            raise ValueError("MISSING_REQUIRED_BRANCH")
        if {b: policy["discharge"][b] for b in spec["INFORMATIVE"]} != CATALOGS[key][1]:
            raise ValueError("ACTION_MAPPING_MISMATCH")
        if any(policy["handlers"].get(b) != "retain_all" for b in spec["DEGRADED_FALLBACK"]):
            raise ValueError("UNSAFE_FALLBACK")
    return registry, policy


class Score(Contract):
    question_id: Id
    catalog_id: Id
    missing_fact: Id
    evidence_refs: Ids
    normalized_from_order: list[Action]
    difficulty_features: Ids
    difficulty: int
    branch_matrix: list[MatrixRow]
    min_informative_gain: int
    fallback_safe: bool
    reason: Id


class Ranking(SnapshotKey):
    matrix_version: Id
    source_tag: Id
    input_fingerprint: Fingerprint
    rule_version: Id
    config_sha256: Fingerprint
    catalog_sha256: Fingerprint
    action_sha256: Fingerprint
    gate: Id
    asked_count: int
    candidate_hash: Fingerprint
    full_actions: Actions
    total_cost: int
    scores: list[Score]
    order: Ids
    winner: Id | None
    reason: Id
    state: State
    # Separate from scores, never used to select a question.
    diagnostic: list[Score]


def check_coverage(q, registry):
    spec = registry.get(q.catalog_id)
    if not spec or spec["missing_fact"] != q.missing_fact:
        raise ValueError("CATALOG_MISMATCH")
    for tier, supplied in (("INFORMATIVE", q.informative_branches),
                           ("DEGRADED_FALLBACK", q.fallback_branches)):
        required = spec[tier]
        if not required or sorted(supplied) != sorted(required) or len(set(supplied)) != len(supplied):
            missing = sorted(set(required) - set(supplied))
            invalid = sorted(set(supplied) - set(required))
            raise ValueError(f"MISSING_REQUIRED_BRANCH {tier} missing={missing} extra={invalid}")
    return spec


def retain_all(full):
    return list(full)


HANDLERS = {"retain_all": retain_all}


def score(q, registry, policy, full, blocker=None):
    """Lower-level arithmetic shared by authorized selection and isolated diagnostics."""
    spec = check_coverage(q, registry)
    q = QuestionCandidate.model_validate(q)
    original = list(full)
    full = canonicalize_actions(original)
    if tuple(full) != FULL_ACTIONS:
        raise ValueError("MATRIX_MISMATCH: incomplete action set")
    total = cost(full)
    rows, gains = [], []
    for tier in ("INFORMATIVE", "DEGRADED_FALLBACK"):
        for branch in spec[tier]:
            if tier == "INFORMATIVE":
                remove = policy["discharge"][branch]
                left = [a for a in full if a != remove]
                handler = "project"
                gains.append(total - cost(left))
            else:
                handler = policy["handlers"].get(branch)
                if handler != "retain_all" or handler not in HANDLERS:
                    raise ValueError("UNSAFE_FALLBACK")
                left = HANDLERS[handler](tuple(full))
                if left != list(full) or cost(left) != total:
                    raise ValueError("UNSAFE_FALLBACK")
            remaining = cost(left)
            rows.append(MatrixRow(**MATRIX["branches"][branch], matrix_version=MATRIX["version"],
                                  rule_version=policy["version"], question_id=q.question_id,
                                  full_actions=full, total_cost=total, catalog_id=q.catalog_id,
                                  evidence_refs=q.evidence_refs, branch_id=branch, tier=tier, remaining_actions=left,
                                  remaining_cost=remaining, gain=total-remaining, handler=handler))
    minimum = min(gains)
    features = policy["requirements"][q.missing_fact]
    return Score(normalized_from_order=original, question_id=q.question_id, catalog_id=q.catalog_id, missing_fact=q.missing_fact,
                 evidence_refs=q.evidence_refs, difficulty_features=features,
                 difficulty=sum(policy["difficulty"][f] for f in features),
                 branch_matrix=rows, min_informative_gain=minimum, fallback_safe=True,
                 reason=blocker or ("QUALIFIED" if minimum >= 1 else "NO_INFORMATIVE_GAIN"))


def compare(candidates, full, allowed_refs, blocker=None):
    """Pure computation. The return value has no authority to change a workflow."""
    registry, policy = load_policy()
    full = tuple(full)
    canonicalize_actions(full)  # Reject unknown units even for an empty candidate pool.
    if len(candidates) > 3:
        raise ValueError("TOO_MANY_CANDIDATES")
    ids = [q.question_id for q in candidates]
    if len(set(ids)) != len(ids):
        raise ValueError("DUPLICATE_ID")
    rows = []
    for q in sorted(candidates, key=lambda item: item.question_id):
        if not set(q.evidence_refs) <= set(allowed_refs):
            raise ValueError("INVALID_EVIDENCE_REFS")
        rows.append(score(q, registry, policy, full, blocker))
    return rows, order_scores(rows)


def order_scores(rows):
    ordered = sorted((s for s in rows if s.reason == "QUALIFIED"),
                     key=lambda s: (-s.min_informative_gain, s.difficulty, s.question_id))
    return [s.question_id for s in ordered]


def date_control(refs):
    """B1 diagnostic fixture only. Never included in T02, decision, or handoff."""
    fact, info, fallback = CATALOGS["cat_date_1.0"]
    return QuestionCandidate(question_id="q_date", missing_fact=fact, catalog_id="cat_date_1.0",
                             zh="你是哪一天看到这个情况的？", en="On what date did you observe this?",
                             input_hints_zh=["注明观察日期。"], input_hints_en=["Give the observation date."],
                             responder_requirement="首报时到场观察", evidence_refs=refs,
                             informative_branches=list(info), fallback_branches=list(fallback))


class SingleQuestionRanker:
    @staticmethod
    def select(review, facts, stage, signals, data, run_id):
        from .routing import preflight
        # Recompute prior routing, including direct and high-risk outcomes, even on direct invocation.
        trusted, actual_stage, _, _ = preflight(review, facts, degraded=signals.evidence_status=="degraded")
        if (stage, signals) != (actual_stage, trusted):
            raise ValueError("PRECHECK_MISMATCH")
        receipt = recheck(review, facts, stage, data, run_id)
        gate = receipt.gate
        questions = receipt.candidates
        _, policy = load_policy()
        direct = trusted.direct_action
        full = [direct] if direct else list(FULL_ACTIONS)
        active = [o.id for o in facts.observations if not o.timeline_only]
        eligible = (stage=="CONTINUE" and not trusted.high_obstruction_risk and gate.reason=="ELIGIBLE"
                    and gate.verified and gate.asked_count==review.asked_count==0)
        scores, order, diagnostic = [], [], []
        if eligible:
            scores, order = compare(questions, full, active)
        elif questions:
            raise ValueError("T02_BLOCKED")
        winner = next((q for q in questions if order and q.question_id==order[0]), None)
        if winner and review.source_tag=="SYNTHETIC_DRILL" and winner.missing_fact=="nearby_identity_location":
            # Only after the production winner is fixed. Keep this control out of the ordered list.
            diagnostic, _ = compare([date_control(winner.evidence_refs)], full, active)
        reason = gate.reason
        if eligible:
            reason = "SELECTED" if winner else "NO_INFORMATIVE_GAIN" if scores else "NO_VALID_CANDIDATE"
        rank = Ranking(matrix_version=MATRIX["version"], note_id=review.note_id, cutoff_utc=review.cutoff_utc,
                       source_tag=review.source_tag.value, input_fingerprint=review.input_fingerprint,
                       rule_version=policy["version"], config_sha256="sha256:"+RANK_SHA,
                       catalog_sha256="sha256:"+CATALOG_SHA, action_sha256="sha256:"+DIGEST,
                       gate=gate.reason, asked_count=gate.asked_count,
                       candidate_hash=sha256_json([q.model_dump() for q in questions]),
                       full_actions=full, total_cost=cost(full), scores=scores, order=order,
                       winner=winner.question_id if winner else None, diagnostic=diagnostic,
                       reason=reason, state="DIRECT" if direct else "ASK" if winner else "WAIT")
        return winner, rank
