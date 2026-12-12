"""Shared wire primitives. Keep strings verbatim for evidence and hashing."""

import hashlib
import json
import re
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from pydantic_core import PydanticCustomError


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, revalidate_instances="always")


def require(condition: object, code: str, message: str) -> None:
    if not condition:
        raise PydanticCustomError(code, message)


def unique(values: list) -> list:
    require(len(values) == len(set(values)), "DUPLICATE_ID", "引用或编号重复")
    return values


def utc(value: str) -> str:
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
            raise ValueError
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise PydanticCustomError("INVALID_UTC", "需要有效 UTC 整秒时间和 Z 后缀") from None
    return value


Utc = Annotated[str, AfterValidator(utc)]
Text = Annotated[str, StringConstraints(pattern=r"\S")]
Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")]
Ids = Annotated[list[Id], AfterValidator(unique)]
NoteId = Annotated[int, Field(ge=1, le=9007199254740991)] | Annotated[str, Field(pattern=r"^CN-[0-9]+$")]
Fingerprint = Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]
Event = Literal["opened", "closed", "commented", "reopened", "hidden", "recorded_edit"]
State = Literal["ASK", "DIRECT", "WAIT"]


class SnapshotKey(Contract):
    note_id: NoteId
    cutoff_utc: Utc


def canonical_json(value: Any) -> str:
    """Appendix A2. Keys are sorted recursively, array order and Unicode are preserved."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256_json(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def input_fingerprint(payload: dict) -> str:
    body = {k: v for k, v in payload.items() if k != "input_fingerprint"}
    # Appendix A encodes the original OSM benchmark as the implicit default source.
    if body.get("source_tag") == "OSM_BENCHMARK":
        del body["source_tag"]
    return sha256_json(body)
