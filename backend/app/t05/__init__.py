"""Single-image T05. Offline by default. No credentials or image bytes in audit records."""
import base64
from hashlib import sha256
import os
from threading import Thread
from contextvars import copy_context
from ..model_adapter import current
from time import monotonic
from typing import Literal

from pydantic import ValidationError

from ..schemas import ReviewInput, VisualExtraction, canonical_json, input_fingerprint, sha256_json
from ..schemas.common import Contract, Fingerprint, SnapshotKey, Utc
from ..t01 import request_completion
from .assets import MARKINGS, RASTERS, ROOT, SCAFFOLD, Skip, binding, local_image, public_image, remaining
from .validation import SYSTEM, validate
from ..validator import Rejected, visual_input

BUDGET = 3.0
CAUTION = "现场注意事项　图像存在盲区，请到场核对未覆盖区域，保留原有核验动作。"


class VisualReport(SnapshotKey):
    input_fingerprint: Fingerprint
    source_tag: str
    mode: Literal["offline_replay", "live_model"]
    origin: Literal["NO_ATTACHMENT", "PUBLIC_LINK", "PUBLIC_PHOTO", "DOMAIN_DIAGRAM", "SYNTHETIC_DIAGRAM", "UNVERIFIED"]
    status: Literal["absent", "unavailable", "verified"]
    reason: str
    visible_at_utc: Utc | None = None
    image_sha256: str | None = None
    output: VisualExtraction | None = None
    visual_obstruction_signal: bool = False


def messages(metadata, data, mime):
    image = "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": [{"type": "text", "text": canonical_json(metadata)},
                                         {"type": "image_url", "image_url": {"url": image}}]}]


def offline_result(url, digest):
    name = {MARKINGS: "cn02", SCAFFOLD: "scaffold"}[url]
    from ..t01.validation import strict_object
    fixture = strict_object((ROOT / f"fixtures/t05/{name}.json").read_text(encoding="utf-8"))
    if fixture["image_sha256"] != digest:
        raise Skip("FIXTURE_IMAGE_MISMATCH")
    return canonical_json(fixture["output"])


def _run(review, text, live, fetch, deadline, record):
    photo = binding(review)
    ref = photo.attachment
    record["visible_at_utc"] = photo.visible_at_utc
    if live and (not os.getenv("OPENAI_API_KEY") or not os.getenv("OPENAI_VISION_MODEL")):
        raise Skip("NO_VISION_KEY_OR_MODEL")
    if ref.url in (SCAFFOLD, MARKINGS) and ref.status == "verified":
        data, mime = local_image(ref.url), "image/png"
    elif live and fetch and ref.status == "not_verified":
        data, mime = public_image(ref.url, deadline), "image/jpeg"
    else:
        raise Skip("PUBLIC_FETCH_DISABLED" if live else "NO_CACHED_IMAGE")
    digest = sha256(data).hexdigest()
    metadata = dict(note_id=review.note_id, cutoff_utc=review.cutoff_utc, attachment_url=ref.url,
                    visible_at_utc=photo.visible_at_utc, text_summary=dict(scope=text.scope,
                    kinds=[o.kind for o in text.observations if not o.timeline_only],
                    obstruction_hint=text.obstruction_hint))
    prompt = messages(metadata, data, mime)
    record.update(image_sha256=digest, metadata=metadata, prompt_hash=sha256_json(prompt))
    if live:
        raw = request_completion(record["vision_model_id"], prompt, record, timeout=remaining(deadline))
    else:
        raw = offline_result(ref.url, digest)
    record["output_hash"] = sha256_json(raw)
    try:
        return visual_input(review, raw, ref.url)
    except Rejected as exc:
        record["issue"] = exc.issue()
        if exc.__cause__:
            raise exc.__cause__
        raise Skip("VISUAL_OVERREACH" if exc.code == "VISUAL_OVERCLAIM" else exc.code) from None


def assess(review, text, *, audit, live=False, fetch=False, deadline=None):
    """Enforce a wall clock cap across image acquisition and completion. Late results stay private."""
    start = monotonic()
    review = ReviewInput.model_validate(review)
    ref = review.attachment_refs[0] if review.attachment_refs else None
    origin = ("NO_ATTACHMENT" if not ref else "DOMAIN_DIAGRAM" if ref.url == MARKINGS else
              "SYNTHETIC_DIAGRAM" if ref.url == SCAFFOLD else "PUBLIC_LINK")
    base = dict(note_id=review.note_id, cutoff_utc=review.cutoff_utc, input_fingerprint=review.input_fingerprint,
                source_tag=review.source_tag.value, mode="live_model" if live else "offline_replay")
    record = dict(transport_attempted=False, vision_model_id=os.getenv("OPENAI_VISION_MODEL") if live else None)
    result, reason = None, "NO_ATTACHMENT"
    if ref and ref.status == "unavailable":
        reason = "ATTACHMENT_UNAVAILABLE"
    elif ref:
        deadline = min(start + min(BUDGET, 3.0), deadline or float("inf"))
        completed = []

        def worker():
            try:
                if (text.note_id, text.cutoff_utc) != (review.note_id, review.cutoff_utc):
                    raise Skip("TEXT_SCOPE_MISMATCH")
                outcome = _run(review, text, live, fetch, deadline, record)
                completed.append((outcome, "OK"))
            except Skip as exc:
                completed.append((None, str(exc)))
            except TimeoutError:
                completed.append((None, "VISION_TIMEOUT"))
            except ValidationError as exc:
                completed.append((None, exc.errors()[0]["type"]))
            except OSError:
                completed.append((None, "MEDIA_OR_NETWORK_ERROR"))
            except (ValueError, KeyError, TypeError, IndexError, RecursionError):
                completed.append((None, "INVALID_VISUAL_OUTPUT"))
            except Exception:
                # Optional providers must not interrupt the validated text path.
                completed.append((None, "VISUAL_PROVIDER_ERROR"))

        if live and current.get():
            deadline = min(deadline, current.get().until)
        task = Thread(target=copy_context().run, args=(worker,), daemon=True)
        task.start()
        task.join(max(0, deadline - monotonic()))
        if task.is_alive() or monotonic() >= deadline:
            reason = "VISION_TIMEOUT"
        elif completed:
            result, reason = completed[0]
    if result and origin == "PUBLIC_LINK":
        origin = "PUBLIC_PHOTO"
    report = VisualReport(**base, origin=origin, status="verified" if result else "unavailable" if ref else "absent",
                          reason=reason, output=result, image_sha256=record.get("image_sha256"),
                          visible_at_utc=record.get("visible_at_utc"),
                          visual_obstruction_signal=bool(result and result.overall_obstruction_detected))
    audit.update(**record.copy(), prompt_version="t05-1.0", elapsed_ms=round(1000*(monotonic()-start)),
                 fallback_code="VISUAL_DEGRADED_TEXT_ONLY" if ref and not result else None,
                 report=report.model_dump(mode="json"))
    return report


def combine(review, facts, report):
    """Promote only the attachment's byte availability on an isolated live projection."""
    if (report.note_id, report.cutoff_utc, report.input_fingerprint, report.source_tag) != (
            review.note_id, review.cutoff_utc, review.input_fingerprint, review.source_tag):
        raise ValueError("VISUAL_BINDING_MISMATCH")
    if report.output is None:
        return review, facts
    ref = review.attachment_refs[0]
    url = ref.url
    # Every permitted r03.1 attachment is linked from the opening report.
    opening = next(s for s in review.allowed_segments if s.event == "opened")
    if report.visible_at_utc != opening.visible_at_utc or not report.image_sha256:
        raise ValueError("VISUAL_TIME_OR_DIGEST")
    if url in RASTERS:
        expected = "DOMAIN_DIAGRAM" if url == MARKINGS else "SYNTHETIC_DIAGRAM"
        if report.origin != expected or report.image_sha256 != RASTERS[url][1]:
            raise ValueError("VISUAL_ASSET_MISMATCH")
    elif not (report.mode == "live_model" and report.origin == "PUBLIC_PHOTO"
              and ref.status == "not_verified" and review.source_tag == "OSM_BENCHMARK"):
        raise ValueError("VISUAL_SOURCE_MISMATCH")
    result = validate(report.output.model_dump_json(), review, url)
    if report.status != "verified" or report.visual_obstruction_signal != result.overall_obstruction_detected:
        raise ValueError("VISUAL_STATUS_MISMATCH")
    if report.origin == "PUBLIC_PHOTO" and report.mode == "live_model" and report.image_sha256:
        data = review.model_dump(mode="json")
        data["attachment_refs"][0]["status"] = "verified"
        review = ReviewInput.model_validate(dict(data, input_fingerprint=input_fingerprint(data)))
    combined = type(facts).model_validate(dict(facts.model_dump(), visual_cues=result.visual_cues,
        obstruction_signal=facts.obstruction_signal or result.overall_obstruction_detected))
    combined.check_against(review)
    return review, combined
