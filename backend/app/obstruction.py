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
NEGATED = re.compile(r"(?:\b(?:no|without|not|no longer)(?: any)?\s+|没有|并无|无|"
                     r"(?:没(?:有)?|未)(?:见到?|看到|看见|发现)|未被|未|不)$", re.I)
CLEARED = re.compile(r"^\s*(?:(?:has been|was|is|were|are|have been)\s+)?(?:removed|cleared|gone|"
                     r"does not block|not blocking)\b(?!\s+(?:in part|partially))", re.I)
# Scope each exception to this occurrence. A negative assertion about one side
# cannot clear another barrier, a temporary path or an independent visual clue.
DOUBLE_NEGATIVE = re.compile(r"(?:不是|并非|不能说|并不是|很难说)(?:完全)?(?:没有|没|未|无)"
                             r"(?:被|让|看到|看见|见到?|发现)?$")
PASSIVE = re.compile(r"(?:没有|没|未|不再)(?:被|让)$")
BLOCK = r"(?:挡住|遮住|遮挡|遮蔽|挡着|阻挡|挡到)"
PART = r"(?:了)?(?:一半|大半|部分|一部分|一小部分|一段|一块|一截|一些|全部标线|[0-9一二三四五六七八九十几]+(?:米|成|块|段|%))"
NOT_BLOCKING = re.compile(r"^" + BLOCK + "(?!" + PART + ")")
DOES_NOT_BLOCK = re.compile(
    r"^(?:[，,]\s*(?:但(?:是)?|不过|然而|却)?)?(?:并|也)?(?:不再|并未|未|没有|没|不)" + BLOCK)
GONE = re.compile(
    r"^(?:(?:也|都|现|目前)?已(?:经)?(?:于(?:今天|昨天|前天|今日|昨日|本周|上周))?(?:全部|完全|彻底)?(?:被)?"
    r"|(?:也|都|现|目前)?(?=(?:拆除|撤除|移除|撤走|拆掉|拆走|移走)了))"
    r"(?:拆除|撤除|移除|撤走|拆掉|拆走|移走)(?!" + PART + ")")


def cleared_here(before, after):
    """Recognize explicit absence or removal. Partial removal is still a risk."""
    if DOUBLE_NEGATIVE.search(before):
        return False
    if PASSIVE.search(before):
        return bool(NOT_BLOCKING.match(after))
    return bool(NEGATED.search(before) or CLEARED.match(after)
                or DOES_NOT_BLOCK.match(after) or GONE.match(after))


def hazards(text):
    for match in OBSTRUCTION.finditer(text):
        if cleared_here(text[max(0, match.start()-48):match.start()], text[match.end():match.end()+48]):
            continue
        yield match.lastgroup


def active_risks(quote, clauses):
    """A short quote cannot strip a negation or turn a question into a claim."""
    present = set()
    for clause in clauses:
        if quote in clause and not clause.endswith(("?", "？")):
            present.update(hazards(clause))
    return [k for k in dict.fromkeys(hazards(quote)) if k in present]
