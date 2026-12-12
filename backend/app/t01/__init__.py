"""T01 only consumes a server-built ReviewInput, never a note archive."""
import json
import os
from datetime import datetime, timezone
from http.client import HTTPSConnection, HTTPException
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import ValidationError

from ..schemas import ReviewInput, RunAudit, TextExtraction, canonical_json, sha256_json
from ..snapshot_builder import model_payload
from ..action_costs import VERSION as RULE_VERSION
from .validation import SUMMARIES, UNKNOWN, locate, strict_object
from ..validator import Rejected, text_input

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = Path(__file__).with_name("template.txt").read_text(encoding="utf-8").strip()
VERSION = "t01-1.0"
POLICY = (
    "逐项使用以下 kind 对应的固定 summary，具体信息只放在短引文中。" + canonical_json(SUMMARIES)
    + "。unknowns 仅取 " + canonical_json(sorted(UNKNOWN))
    + "。报称未见保留 nearby_identity、site_visibility、duration、construction_status。"
    "观察编号使用 o 加正整数。有附件保留 attachment_content。新沥青可记 WORKS_CLUE，单独出现不表示遮挡。"
    "含正文的状态事件另记一条历史观察，与正文中的主张分开。地图操作仅记历史。"
    "文本无独立核验凭证，不得标为 VERIFIED_MATERIAL。只摘核心短句，不引用问卷外壳或指令。"
    "无实质观察时 scope 为 UNKNOWN 或 OUT_OF_SCOPE。"
)


def messages(review: ReviewInput) -> list[dict]:
    # Keep the untrusted substitution in a separate message, never inside system instructions.
    return [{"role": "system", "content": TEMPLATE.replace("{{review_input_json}}", "下一条用户 JSON") + "\n" + POLICY},
            {"role": "user", "content": model_payload(review).decode()}]


def fixture(payload: dict) -> str:
    note = payload["note_id"]
    if note == 4927158:
        note = {"2026-09-23T09:34:44Z": "4927158-A",
                "2026-09-23T17:57:24Z": "4927158-B"}[payload["cutoff_utc"]]
    record = strict_object((ROOT / f"fixtures/t01/{note}.json").read_text(encoding="utf-8"))
    if record["text_fingerprint"] != sha256_json([payload["note_id"], payload["cutoff_utc"],
                                                  payload["allowed_segments"]]):
        raise ValueError("T01_FIXTURE_MISMATCH")
    return canonical_json(record["output"])


def request_completion(model: str, prompt: list[dict], log: dict, *, timeout=8) -> str:
    endpoint = urlsplit(os.getenv("OPENAI_BASE_URL", ""))
    key = os.getenv("OPENAI_API_KEY")
    if not key or not model:
        raise ValueError("MISSING_MODEL_CONFIG")
    if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username is not None
            or endpoint.query or endpoint.fragment or endpoint.hostname == "example.invalid"):
        raise ValueError("INVALID_ENDPOINT")
    body = dict(model=model, messages=prompt, temperature=0, response_format={"type": "json_object"})
    log.update(provider_host=endpoint.hostname, request_hash=sha256_json(body))
    connection = HTTPSConnection(endpoint.hostname, endpoint.port, timeout=timeout)
    try:
        log["transport_attempted"] = True
        connection.request("POST", endpoint.path.rstrip("/") + "/chat/completions",
                           canonical_json(body).encode(),
                           {"Content-Type": "application/json", "Authorization": "Bearer " + key})
        response = connection.getresponse()
        log["http_status"] = response.status
        if response.status != 200:
            raise ValueError("MODEL_HTTP_ERROR")
        reply = strict_object(response.read(65537).decode())
        choice = reply["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise ValueError("INCOMPLETE_RESPONSE")
        return choice["message"]["content"]
    finally:
        connection.close()


def extract(review: ReviewInput, *, audit: dict, data_snapshot: str, live=False, timeout=8, repair=False) -> TextExtraction:
    """Call once. Audit is populated on rejection too, without raw rejected content or credentials."""
    start = monotonic()
    review = ReviewInput.model_validate(review)
    prompt = messages(review)
    if repair:
        prompt[0]["content"] += "\n上次格式无效。仅按上述契约输出一个合法 JSON 对象。"
    model = (os.getenv("OPENAI_MODEL") or None) if live else None
    meta = RunAudit(run_id=uuid4().hex, model_mode="live_model" if live else "offline_replay",
                    text_model_id=model, vision_model_id=None, prompt_version=VERSION,
                    rule_version=RULE_VERSION, data_snapshot=data_snapshot)
    audit.clear()
    audit.update(**meta.model_dump(), transport_attempted=False, started_utc=datetime.now(timezone.utc).isoformat(),
                 note_id=review.note_id, cutoff_utc=review.cutoff_utc, source_tag=review.source_tag.value,
                 input_fingerprint=review.input_fingerprint, payload_hash=sha256_json(json.loads(prompt[1]["content"])),
                 prompt_hash=sha256_json(prompt), result="REJECTED")
    try:
        raw = request_completion(model, prompt, audit, timeout=timeout) if live else fixture(json.loads(prompt[1]["content"]))
        audit["output_hash"] = sha256_json(raw)
        text = text_input(review, raw)
        audit.update(result="ACCEPTED", locations=locate(review, text), output=text.model_dump())
        return text
    except (ValueError, KeyError, IndexError, TypeError, OSError, HTTPException, RecursionError) as exc:
        if isinstance(exc, Rejected):
            code = exc.code
            audit["issue"] = exc.issue()
        elif isinstance(exc, json.JSONDecodeError):
            code = "SCHEMA_INVALID"
        elif isinstance(exc, ValidationError):
            code = exc.errors()[0]["type"]
        elif isinstance(exc, TimeoutError):
            code = "MODEL_TIMEOUT"
        elif str(exc) in {"MISSING_MODEL_CONFIG", "INVALID_ENDPOINT", "MODEL_HTTP_ERROR",
                          "INCOMPLETE_RESPONSE", "T01_FIXTURE_MISMATCH"}:
            code = str(exc)
        else:
            code = getattr(exc, "type", "T01_INVALID_RESPONSE")
        audit["error"] = code
        raise ValueError(code) from None
    finally:
        audit["elapsed_ms"] = round(1000 * (monotonic() - start))
