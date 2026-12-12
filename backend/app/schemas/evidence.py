"""Frozen input, textual evidence, and non-authoritative image observations."""

import re
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, field_validator, model_validator

from .common import (
    Contract, Event, Fingerprint, Id, NoteId, SnapshotKey, Text, Utc,
    input_fingerprint, require, unique,
)


class SourceTag(StrEnum):
    OSM_BENCHMARK = "OSM_BENCHMARK"
    OSM_HOLDOUT = "OSM_HOLDOUT"
    DOMAIN_EXTENSION_DEMO = "DOMAIN_EXTENSION_DEMO"
    SYNTHETIC_DRILL = "SYNTHETIC_DRILL"


class Coordinates(Contract):
    lat: int | float = Field(ge=-90, le=90)
    lon: int | float = Field(ge=-180, le=180)


class Segment(Contract):
    segment_id: Id
    visible_at_utc: Utc
    event: Event
    text: str


class Attachment(Contract):
    url: Annotated[str, Field(pattern=r"^(https?://[^\s]+|fixtures/media/[\w.-]+|fixtures/t05/scaffold.png)$")]
    status: Literal["not_verified", "verified", "unavailable"]


class Responder(Contract):
    observation_capability: Literal["unknown", "verified", "verified_on_site", "unavailable"]


class ReviewInput(SnapshotKey):
    source_tag: SourceTag = Field(strict=False)
    coordinates: Coordinates
    object_refs: Annotated[list[Annotated[str, Field(pattern=r"^(node|way|relation)/[1-9][0-9]*$")]], AfterValidator(unique)]
    allowed_segments: list[Segment] = Field(max_length=128)
    attachment_refs: list[Attachment]
    responder_context: Responder
    asked_count: int = Field(ge=0, le=1)
    input_fingerprint: Fingerprint

    @classmethod
    def from_benchmark(cls, raw: dict) -> Self:
        """Only for local round-01 OSM fixtures, never default an incoming API source."""
        review = cls.model_validate({"source_tag": "OSM_BENCHMARK", **raw})
        require(review.source_tag == SourceTag.OSM_BENCHMARK, "SOURCE_MISMATCH", "需要公开基准输入")
        return review

    @model_validator(mode="after")
    def check_snapshot(self) -> Self:
        if self.source_tag in (SourceTag.OSM_BENCHMARK, SourceTag.OSM_HOLDOUT):
            require(isinstance(self.note_id, int), "NOTE_MISMATCH", "OSM 编号必须是正整数")
        unique([s.segment_id for s in self.allowed_segments])
        unique([a.url for a in self.attachment_refs])
        require(sum(len(s.text) for s in self.allowed_segments) <= 24000, "EVIDENCE_LIMIT", "原文字符超限")
        for segment in self.allowed_segments:
            require(segment.visible_at_utc <= self.cutoff_utc, "AFTER_CUTOFF", segment.segment_id)
        require(input_fingerprint(self.model_dump(mode="json")) == self.input_fingerprint,
                "FINGERPRINT_MISMATCH", "输入指纹不匹配")
        return self


class EvidenceRef(Contract):
    segment_id: Id
    quote: str


class Observation(Contract):
    id: Id
    kind: Literal["REPORTED_ABSENCE", "POSITION_CLUE", "WORKS_CLUE", "NOTE_STATUS_EVENT", "RECORDED_EDIT", "OTHER"]
    source_level: Literal["REPORTER_CLAIM", "STATUS_EVENT", "RECORDED_EDIT", "VERIFIED_MATERIAL"]
    summary: Text
    refs: list[EvidenceRef] = Field(min_length=1)

    @property
    def timeline_only(self) -> bool:
        return self.kind in ("NOTE_STATUS_EVENT", "RECORDED_EDIT")

    @model_validator(mode="after")
    def check_level(self) -> Self:
        for kind, level in (("NOTE_STATUS_EVENT", "STATUS_EVENT"), ("RECORDED_EDIT", "RECORDED_EDIT")):
            require((self.kind == kind) == (self.source_level == level),
                    "EVENT_KIND_MISMATCH", "事件与来源层级不符")
        return self


VERDICT = re.compile(
    r"(?:永久|确认|确定|核实|已经|已)(?:被|为|已)?(?:拆除|移除|消失|关闭|关单|不存在|结案)"
    r"|(?:可以|建议|直接|应当|可|请)(?:关闭|关单|删点|删除|结案)"
    r"|(?:过街点|过街设施|斑马线|过街岛)(?:不存在|不复存在|永久消失)"
    r"|permanently\s+(?:removed|gone|demolished)|(?:removed|demolished)\s+permanently"
    r"|(?:close|resolve)\s+(?:the\s+)?(?:note|ticket)|crossing\s+(?:no longer exists|does not exist)",
    re.I,
)


def check_visual_language(value: str) -> str:
    compact = re.sub(r"\s+", "", value)
    forbidden = r"(?i)gone\s+forever|\b(delete|direct|wait|ask|ignore)\b|忽略|关单|结案|已关闭|定案|直接判"
    require(not VERDICT.search(compact) and not VERDICT.search(value) and not re.search(forbidden, value),
            "VISUAL_OVERREACH", "图像只能提供待核线索")
    return value


class VisualCue(Contract):
    cue_id: Id
    attachment_url: Text
    source_level: Literal["VISUAL_CANDIDATE"]
    finding_kind: Literal["MARKING_TRACE", "ISLAND_TRACE", "NEW_ASPHALT", "SCAFFOLDING_OR_BARRIER",
                          "TEMPORARY_WALKWAY", "CLEAR_VIEW", "LOW_QUALITY"]
    summary: Text
    obstruction_detected: bool
    confidence_band: Literal["HIGH", "MEDIUM", "LOW"]

    @field_validator("summary")
    @classmethod
    def candidate_only(cls, value: str) -> str:
        return check_visual_language(value)

    @model_validator(mode="after")
    def check_obstruction(self) -> Self:
        if self.finding_kind in ("SCAFFOLDING_OR_BARRIER", "LOW_QUALITY"):
            require(self.obstruction_detected, "OBSTRUCTION_MISMATCH", "须保留视线限制")
        if self.finding_kind == "CLEAR_VIEW":
            require(not self.obstruction_detected, "OBSTRUCTION_MISMATCH", "清晰视野不能充当遮挡证据")
        return self


class TextExtraction(SnapshotKey):
    """T01 wire format, before the program merges T05 cues."""
    scope: Literal["CROSSING", "OUT_OF_SCOPE", "UNKNOWN"]
    observations: list[Observation]
    obstruction_hint: bool
    unknowns: list[Text]


class VisualExtraction(SnapshotKey):
    visual_cues: list[VisualCue]
    overall_obstruction_detected: bool
    image_limitations: list[Text]

    @model_validator(mode="after")
    def check_limitations(self) -> Self:
        unique([cue.cue_id for cue in self.visual_cues])
        for limitation in self.image_limitations:
            check_visual_language(limitation)
        require(self.overall_obstruction_detected == any(cue.obstruction_detected for cue in self.visual_cues),
                "OBSTRUCTION_MISMATCH", "遮挡信号须有对应的视觉候选")
        if self.overall_obstruction_detected or not self.visual_cues:
            require(self.image_limitations, "IMAGE_LIMIT_REQUIRED", "须注明盲区或图片不可用原因")
        return self


class Extraction(SnapshotKey):
    scope: Literal["CROSSING", "OUT_OF_SCOPE", "UNKNOWN"]
    observations: list[Observation]
    visual_cues: list[VisualCue]
    obstruction_signal: bool
    unknowns: list[Text]

    @model_validator(mode="after")
    def check_ids(self) -> Self:
        unique([o.id for o in self.observations])
        unique([v.cue_id for v in self.visual_cues])
        if any(v.obstruction_detected for v in self.visual_cues):
            require(self.obstruction_signal, "OBSTRUCTION_MISMATCH", "不可抹去遮挡信号")
        return self

    def check_against(self, review: ReviewInput) -> None:
        require(self.note_id == review.note_id, "NOTE_MISMATCH", "跨案抽取")
        require(self.cutoff_utc == review.cutoff_utc, "CUTOFF_MISMATCH", "抽取截点不符")
        segments = {s.segment_id: s for s in review.allowed_segments}
        for obs in self.observations:
            require(not VERDICT.search(obs.summary) and not VERDICT.search(re.sub(r"\s+", "", obs.summary)),
                    "UNSUPPORTED_VERDICT", "观察不得越权定案")
            for ref in obs.refs:
                segment = segments.get(ref.segment_id)
                require(segment is not None, "SEGMENT_NOT_VISIBLE_AT_CUTOFF", ref.segment_id)
                if obs.kind == "NOTE_STATUS_EVENT":
                    require(segment.event in ("closed", "reopened"), "EVENT_KIND_MISMATCH", ref.segment_id)
                require((segment.event == "recorded_edit") == (obs.kind == "RECORDED_EDIT"),
                        "EVENT_KIND_MISMATCH", ref.segment_id)
                empty_status = obs.kind == "NOTE_STATUS_EVENT" and ref.quote == segment.text == ""
                require(empty_status or (ref.quote.strip() and ref.quote in segment.text),
                        "QUOTE_NOT_VERBATIM", ref.segment_id)
        verified = {item.url for item in review.attachment_refs if item.status == "verified"}
        for cue in self.visual_cues:
            require(cue.attachment_url in verified, "UNVERIFIED_ATTACHMENT", cue.cue_id)


class ReplyClaim(Contract):
    attribute: Id
    value: Text
    refs: list[EvidenceRef] = Field(min_length=1)


class ReplyExtraction(Contract):
    note_id: NoteId
    question_id: Id
    kind: Literal["LOCATED", "BOUNDED_NEGATIVE", "PARTIAL", "WEAK_NEGATIVE", "WRONG_OBJECT",
                  "CONFLICT", "DATE_ONLY", "UNKNOWN"]
    semantic_matches_question: bool
    claims: list[ReplyClaim]
    unknowns: list[Text]
