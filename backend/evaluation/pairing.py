"""R22 scorer-side checks. Attestations must come from a separately frozen review ledger.
Never use synthetic certificates to authorize an OSM reply.
"""
from dataclasses import dataclass
from datetime import datetime
import re
import unicodedata

CORE = ("Main","B1","B2","No-Gain-Ranker")


@dataclass(frozen=True)
class Pair:
    event: str
    fingerprint: str
    question_digest: str
    comment_digest: str
    object_digest: str
    cutoff: str
    locked_at: str
    occurred: str
    visible: str
    as_of: str
    expires: str
    semantic: str


def utc(s):
    if not s.endswith("Z"):
        raise ValueError("UTC_REQUIRED")
    return datetime.fromisoformat(s)


def classify(pair, *, event, fingerprint, question, target, comment, certified):
    """Classify before calculating reply accuracy. The input ledger is outside the strategy."""
    if comment is None:
        return "NO_FOLLOWUP"
    if comment == "CLOSE_ONLY":
        return "CLOSE_ONLY"
    if not question:
        return "NOT_ASKED"
    if pair is None or pair not in certified:
        return "NO_VALID_LOCK"
    if (pair.event,pair.fingerprint,pair.question_digest,pair.comment_digest)!=(event,fingerprint,question,comment):
        return "LOCK_MISMATCH"
    if pair.object_digest != target:
        return "WRONG_OBJECT"
    if not (utc(pair.cutoff)<=utc(pair.locked_at)<utc(pair.occurred)<=utc(pair.visible)
            <=utc(pair.as_of)<utc(pair.expires)):
        return "INVALID_TIME"
    return {"MATCHED":"MATCHED","UNRELATED":"SEMANTIC_MISMATCH","PARTIAL":"WEAK_EVIDENCE",
            "CONFLICT":"CONFLICT"}.get(pair.semantic,"UNDETERMINED")


def common(cohorts):
    """Only a common event AND the same individual reply are paired across the four routes."""
    validated = []
    for route in CORE:
        rows = cohorts[route]
        if len({row[0] for row in rows})!=len(rows):
            raise ValueError("DUPLICATE_EVENT")
        validated.append(set(rows))
    return set.intersection(*validated)


def normalize(s):
    return re.sub(r"\s+"," ",unicodedata.normalize("NFKC",s).strip().casefold()).rstrip("。.")


def review_tasks(required, tasks, forbidden):
    """Only pre-reviewed whole task equivalents. Flag unseen paraphrases for review."""
    matched = set()
    issues = set()
    for name, line in tasks:
        if name in matched:
            issues.add("DUPLICATE_ACTION")
        if name not in required:
            issues.add("UNKNOWN_ACTION")
        elif normalize(line) not in {normalize(t) for t in required[name]}:
            issues.add("UNREVIEWED_EXPRESSION")
        if any(normalize(phrase) in normalize(line) for phrase in forbidden):
            issues.add("UNSUPPORTED_ASSERTION")
        matched.add(name)
    if set(required)-matched:
        issues.add("MISSING_TASK")
    return sorted(issues)
