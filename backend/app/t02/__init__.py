"""Generate once. Recompute authorization and check accepted proposals without calling a model."""
import os
import re
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
from threading import Thread
from contextvars import copy_context
from time import monotonic
from typing import Literal

from ..action_costs import FULL_ACTIONS, VERSION
from ..schemas import QuestionCandidate, canonical_json, sha256_json
from ..schemas.common import Contract, Fingerprint, Id
from ..t01 import request_completion
from .gate import AnswerabilityGate, Qualification
from .validation import CATALOG_SHA, Check, catalogs, fixture, options, validate
from .validation import EN as EN, ZH as ZH  # Legacy E2 diagnostic vocabulary.

TEMPLATE = Path(__file__).with_name("template.txt").read_text("utf8").strip()


class T02View(Contract):
    gate: Qualification
    mode: Literal["offline_replay", "live_model"]
    prompt_version: Literal["t02-1.1"] = "t02-1.1"
    catalog_hash: Fingerprint = "sha256:" + CATALOG_SHA
    prompt_hash: Fingerprint | None = None
    output_hash: Fingerprint | None = None
    fixture_calls: Literal[0, 1] = 0
    network_calls: Literal[0, 1, 2] = 0
    sent: Literal[0] = 0
    replies: Literal[0] = 0
    candidates: list[QuestionCandidate]
    checks: list[Check]


class T02Receipt(T02View):
    run_id: Id


def project_features(gate, facts):
    """Only project bounded flags. A bare denial cannot establish visibility or works."""
    obs = []
    simple = bool(gate.proof and not gate.proof.object_refs and gate.sector == "around")
    for o in facts.observations:
        if o.timeline_only:
            continue
        quotes = [r.quote.strip() for r in o.refs]
        item = dict(id=o.id, kind=o.kind, east=o.kind == "POSITION_CLUE" and
                    any("往东" in q for q in quotes))
        if o.kind == "WORKS_CLUE":
            item["open_boundary"] = any(
                re.search(r"\b(?:road works?|construction)\b|施工|新沥青|new asphalt", q, re.I)
                and not re.search(r"\b(?:no|finished|ended|removed|complete)\b|无施工|没有施工|施工结束|已完工|已撤", q, re.I)
                for q in quotes)
        elif o.kind == "REPORTED_ABSENCE":
            simple &= all(re.fullmatch(
                r"(?:no (?:pedestrian )?crossing here|crossing does not exist|"
                r"(?:这里|原点|标注点)?(?:没看到|未见到?|看不到|没)(?:斑马线|过街点|过街设施)?)[.。!！]?",
                q, re.I) is not None for q in quotes)
        else:
            simple = False
        obs.append(item)
    return obs, simple


def messages(gate, facts):
    if gate.reason != "ELIGIBLE" or not gate.verified or gate.asked_count or facts.obstruction_signal:
        raise ValueError("T02_BLOCKED")
    # Project typed features, never forward raw text, attachment links, replies or labels.
    if (gate.note_id, gate.cutoff_utc) != (facts.note_id, facts.cutoff_utc):
        raise ValueError("T02_SCOPE_MISMATCH")
    observations, origin_unbounded = project_features(gate, facts)
    payload = dict(note_id=gate.note_id, cutoff_utc=gate.cutoff_utc, input_fingerprint=gate.input_fingerprint,
                   source_tag=gate.source_tag, sector=gate.sector, radius_m=gate.radius_m,
                   verified_on_site=gate.verified, asked_count=gate.asked_count, observations=observations,
                   origin_unbounded=origin_unbounded, unknowns=facts.unknowns,
                   actions=list(FULL_ACTIONS), rule_version=VERSION,
                   high_obstruction_risk=facts.obstruction_signal, catalogs=catalogs())
    grammar = dict(forms=options(payload))
    system = TEMPLATE.replace("{{candidate_input_json}}", "下一条用户 JSON")
    system += "\n仅使用许可句对与对应提示，按 refs 绑定证据，requirement 原样填入 responder_requirement。无匹配时不拟问。"
    return payload, [dict(role="system", content=system + canonical_json(grammar)),
                     dict(role="user", content=canonical_json(payload))]


def invoke(payload, prompt, live, remaining, log):
    result = []

    def run():
        try:
            if live:
                raw = request_completion(os.getenv("OPENAI_MODEL"), prompt, log, timeout=remaining)
            else:
                log["fixture"] = True
                raw = fixture(payload)
            result.append((raw, None))
        except TimeoutError:
            result.append((None, "MODEL_TIMEOUT"))
        except (ValueError, OSError, HTTPException, TypeError, IndexError, KeyError, RecursionError) as exc:
            result.append((None, "MODEL_INVALID_OUTPUT_EXHAUSTED" if str(exc) == "MODEL_INVALID_OUTPUT_EXHAUSTED" else "MODEL_KEY_MISSING" if str(exc) == "MISSING_MODEL_CONFIG" else "MODEL_FAILURE"))

    task = Thread(target=copy_context().run, args=(run,), daemon=True)
    task.start()
    task.join(remaining)
    return result[0] if result and not task.is_alive() else (None, "MODEL_TIMEOUT")


def generate(review, facts, run_id, deadline, *, degraded=False, live=False):
    from ..routing import preflight
    _, stage, _, _ = preflight(review, facts, degraded=degraded)
    gate = AnswerabilityGate.check(review, facts, stage)
    receipt = T02Receipt(run_id=run_id, gate=gate, mode="live_model" if live else "offline_replay",
                         candidates=[], checks=[])
    if gate.reason != "ELIGIBLE":
        return receipt
    payload, prompt = messages(gate, facts)
    receipt.prompt_hash = sha256_json(prompt)
    log = {}
    remaining = deadline - monotonic()
    raw, error = invoke(payload, prompt, live, remaining, log) if remaining > 0 else (None, "MODEL_TIMEOUT")
    receipt.fixture_calls = int(bool(log.get("fixture")))
    receipt.network_calls = log.get("requests", int(bool(log.get("transport_attempted"))))
    if monotonic() >= deadline:
        error = "MODEL_TIMEOUT"
    if error:
        receipt.checks = [Check(index=-1, code=error)]
    else:
        if isinstance(raw, str):
            receipt.output_hash = "sha256:" + sha256(raw.encode("utf8", "replace")).hexdigest()
        receipt.candidates, receipt.checks = validate(raw, payload)
        if live and monotonic() >= deadline:
            receipt.candidates, receipt.checks = [], [Check(index=-1, code="MODEL_TIMEOUT")]
    return receipt


def recheck(review, facts, stage, data, run_id):
    receipt = T02Receipt.model_validate(data)
    gate = AnswerabilityGate.check(review, facts, stage)
    if (receipt.run_id != run_id or receipt.gate != gate or receipt.catalog_hash != "sha256:" + CATALOG_SHA
            or (receipt.network_calls if receipt.mode == "offline_replay" else receipt.fixture_calls)):
        raise ValueError("T02_SCOPE_MISMATCH")
    if gate.reason != "ELIGIBLE":
        if (receipt.prompt_hash or receipt.output_hash or receipt.candidates or receipt.checks
                or receipt.fixture_calls or receipt.network_calls):
            raise ValueError("T02_BLOCKED")
        return receipt
    payload, prompt = messages(gate, facts)
    accepted = receipt.candidates
    body = canonical_json(dict(note_id=review.note_id, candidates=[q.model_dump() for q in accepted]))
    if (receipt.prompt_hash != sha256_json(prompt) or not 1 <= len(receipt.checks) <= 3
            or (receipt.output_hash and not receipt.fixture_calls + receipt.network_calls)
            or (not receipt.output_hash and (receipt.checks[0].index != -1 or len(receipt.checks) != 1))
            or (receipt.checks[0].index != -1 and [c.index for c in receipt.checks] != list(range(len(receipt.checks))))
            or (receipt.checks[0].index == -1 and (accepted or len(receipt.checks) != 1))
            or sum(c.code == "ACCEPTED" for c in receipt.checks) != len(accepted)
            or (accepted and (not receipt.output_hash or receipt.fixture_calls + min(1, receipt.network_calls) != 1))
            or validate(body, payload)[0] != accepted):
        raise ValueError("T02_VALIDATION_MISMATCH")
    return receipt
