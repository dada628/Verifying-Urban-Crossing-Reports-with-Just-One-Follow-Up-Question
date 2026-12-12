"""Shared, bilingual obstruction rules for T01 validation and the post-validation gate."""
import re

PATTERNS = {
    "SCAFFOLD": r"\bscaffold(?:ing|s)?\b|脚手架",
    "BARRIER": r"\b(?:construction|site|works?) (?:barriers?|fencing|fences?)\b|(?:施工)?围挡",
    "TEMPORARY_PATH": r"temporary (?:pedestrian (?:paths?|routes?)|walkways?)|临时(?:行人|人行)(?:绕行)?通道",
    "SIGHT_BLOCKED": r"(?:view|visibility) (?:is )?(?:blocked|obstructed)|can['’]t see any markings|"
                     r"视线(?:被遮挡|受阻)|遮挡视线|被挡住看不清",
}
OBSTRUCTION = re.compile("|".join(f"(?P<{k}>{v})" for k,v in PATTERNS.items()), re.I)
NEGATED = re.compile(r"(?:\b(?:no|without|not|no longer)(?: any)?\s+|没有|并无|无|未见|没有发现|未被|未|不)$", re.I)
CLEARED = re.compile(r"^\s*(?:(?:has been|was|is|were|are|have been)\s+)?(?:removed|cleared|gone|"
                     r"does not block|not blocking|已(?:经)?(?:拆除|撤除|移除)|(?:并)?(?:不|未)遮挡)", re.I)


def hazards(text):
    for match in OBSTRUCTION.finditer(text):
        if NEGATED.search(text[:match.start()]) or CLEARED.search(text[match.end():]):
            continue
        yield match.lastgroup


def active_risks(quote, clauses):
    """A short quote cannot strip a negation or turn a question into a claim."""
    present = set()
    for clause in clauses:
        if quote in clause and not clause.endswith(("?", "？")):
            present.update(hazards(clause))
    return [k for k in dict.fromkeys(hazards(quote)) if k in present]
