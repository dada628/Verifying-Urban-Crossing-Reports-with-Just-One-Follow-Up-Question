"""Screen a metadata-only London capture. No selection or release of holdout answers."""
import json
import math
import re
from collections import Counter
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POOL = ROOT / "fixtures/cases/holdout_pool"
DEV = (4927158, 5522687, 5587611, 5598799, 5625401)
KEYWORDS = re.compile(r"\b(?:crossing|crosswalk|zebra)\b", re.I)
OBJECTS = re.compile(r"\b((?:node|way|relation)/[1-9]\d*)\b", re.I)
THREAD = re.compile(r"\b(?:notes?/|note\s+#?)([1-9]\d*)\b", re.I)
CHANGE = re.compile(r"\bchangeset/([1-9]\d*)\b", re.I)
# Manual checks carried over from the prior development archive.
EXCLUDED = {5363464: "CYCLE_TAGGING", 5668993: "KERB_HEIGHT",
            4694596: "EXPOSED_DUPLICATE", 5643106: "EXPOSED_DUPLICATE"}


def references(text):
    return dict(objects=sorted(set(OBJECTS.findall(text.lower()))),
                threads=sorted(set(map(int, THREAD.findall(text)))),
                changesets=sorted(set(map(int, CHANGE.findall(text)))))


def previous_development():
    path = ROOT / "archive/road-notes/data/notes.js"
    raw = path.read_text(encoding="utf-8").split("=", 1)[1].strip().rstrip(";")
    return [dict(note_id=n["id"], lat=n["lat"], lon=n["lon"],
                 **references(json.dumps(n))) for n in json.loads(raw)["notes"]]


def distance(a, b):
    lat1, lat2 = map(math.radians, (a["lat"], b["lat"]))
    delta = math.radians(b["lon"] - a["lon"])
    h = math.sin((lat2 - lat1) / 2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(delta / 2)**2
    return 12742000 * math.asin(min(1, math.sqrt(h)))


def edges(a, b):
    why = []
    if a["note_id"] == b["note_id"]:
        why.append("NOTE")
    if distance(a, b) <= 50:
        why.append("WITHIN_50M")
    if set(a["objects"]) & set(b["objects"]):
        why.append("OBJECT")
    if {a["note_id"], *a["threads"]} & {b["note_id"], *b["threads"]}:
        why.append("THREAD")
    if set(a["changesets"]) & set(b["changesets"]):
        why.append("CHANGESET")
    return why


def scope(row):
    note = row["note_id"]
    if note in DEV:
        return "in_scope", "BENCHMARK"
    if note in (5363464, 5668993):
        return "out_of_scope", EXCLUDED[note]
    if row["signals"]["site"]:
        return "in_scope_candidate", "POSITION_EXISTENCE_OR_WORKS"
    if row["signals"]["attribute"]:
        return "out_of_scope_candidate", "ATTRIBUTE_ONLY_SIGNAL"
    return "uncertain", "NEEDS_REVIEW" if row["keywords"] else "NO_INITIAL_KEYWORD"


def group(rows, previous):
    # Transitive closure prevents a near-neighbour chain from straddling splits.
    graph = {r["note_id"]: set() for r in rows + previous}
    links = []
    records = rows + previous
    for i, j in combinations(range(len(records)), 2):
        a, b = records[i], records[j]
        why = edges(a, b)
        if not why:
            continue
        x, y = a["note_id"], b["note_id"]
        graph[x].add(y)
        graph[y].add(x)
        links.append(dict(pair=[x, y], sources=["index" if k < len(rows) else "legacy" for k in (i, j)],
                          metres=round(distance(a, b), 2), reasons=why))
    components = {}
    for start in graph:
        if start in components:
            continue
        seen, todo = set(), [start]
        while todo:
            n = todo.pop()
            if n not in seen:
                seen.add(n)
                todo.extend(graph[n] - seen)
        for n in seen:
            components[n] = seen
    legacy = {r["note_id"] for r in previous}
    decisions = []
    for row in rows:
        n = row["note_id"]
        members = components[n]
        status, reason = scope(row)
        blocked = ["EXPOSED_SCREENING_INDEX"]
        if members.intersection(DEV):
            blocked.append("DEV_GROUP")
        if members & legacy:
            blocked.append("LEGACY_GROUP")
        if members.intersection(EXCLUDED):
            blocked.extend(sorted({EXCLUDED[i] for i in members.intersection(EXCLUDED)}))
        if len(members) > 1:
            blocked.append("GROUP_ONLY")
        decisions.append(dict(note_id=n, group_id=f"event-{min(members)}", scope=status,
                              reason=reason, excluded=blocked))
    ids = {r["note_id"] for r in rows}
    relevant = set().union(*(components[n] for n in ids))
    return dict(radius_m=50, source_rows=len(rows), keyword_hits=sum(bool(r["keywords"]) for r in rows),
                groups=len({r["group_id"] for r in decisions}),
                scope_counts=dict(Counter(r["scope"] for r in decisions)),
                blocked_by_dev_group=sum("DEV_GROUP" in r["excluded"] for r in decisions),
                sealed_events=0, allocation="screening_only", decisions=decisions,
                links=[link for link in links if link["pair"][0] in relevant])


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


if __name__ == "__main__":
    records = json.loads((POOL / "index.json").read_bytes())
    result = group(records, previous_development())
    if encoded(result) != (POOL / "exclusions.json").read_bytes():
        raise SystemExit("Screening log differs from the frozen copy")
    print({k: v for k, v in result.items() if k not in ("links", "decisions")})
