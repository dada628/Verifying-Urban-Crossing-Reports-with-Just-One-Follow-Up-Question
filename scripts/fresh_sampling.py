"""R26 sampling, without any model or scoring calls."""
import json
import math
import re
import stat
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from scripts.group_pool import DEV, POOL, ROOT, distance, previous_development, references

PRIVATE = ROOT / "fixtures/.r26-private"
FINAL = ROOT / "fixtures/holdout_fresh"
CONFIG = Path(__file__).with_name("fresh_protocol.json")
PIN = "7b5120f7a00c51d6e6aedd5f0d5a46aa27cdd91e7194ca2e13506b4fe83000b4"
P = json.loads(CONFIG.read_bytes())
LONDON = [-.30, 51.42, .04, 51.62]
LABEL = "© OpenStreetMap contributors — ODbL https://www.openstreetmap.org/copyright"
FEATURES = ("site", "photo", "weak", "direct", "reply")
LOW, HIGH = (8, 6, 6, 5, 5), (10, 8, 8, 6, 30)
PII = re.compile(r"@|/users?/|\b(?:phone|contact|whatsapp|email)\b|(?:\+?\d[ ()-]*){10,}", re.I)
OBJ = re.compile(r"\b(node|way|relation)[\s/:#]+0*([1-9]\d*)\b", re.I)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def dump(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode()


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as out:
        out.write(dump(obj))


def read(path):
    return json.loads(path.read_bytes())


# Only for the offline development exporter and an isolated synthetic filesystem.
# Actual capture, production seal, and the M5/formal gates still require R26 pins.
DEV35 = {
    "backend/app/model_adapter.py": "372206f16f95d8e580179831bf10fcb4c481a0451362432ccb60bfcfcc9a34a5",
    "backend/evaluation/strategies.py": "0686dbe0f04478c90aa130be5c0334d5fcd2fc14f0a4b8ce5d5cc4d09898454a",
    "scripts/check_r22.py": "263c9ca98170be3878e2cce1b1cb192786403457ff50f0684c778b86c908225e"
}


# Successor pins for development only. Never substitute these in an actual seal.
DEV36 = {
    "backend/app/obstruction.py": "b22e21b7533ababf4b526c6be3a7824263f45564c5f615e5c1189c1f721802b2",
    "backend/app/t02/gate.py": "98b10b7ecf774ad5ee4591df010b3ba7789f8633902ccd4e9184571676d4468f",
    "backend/app/t04/store.py": "c43a935996213106f3d1a2ed991f8e177466dcf74bab346fec34f7c9486f8193"
}


# Development regression only. R26 capture, official verification and the
# provider gates below must always check the original protocol's own digest.
DEV_REVIEW = {
    "backend/app/obstruction.py": "1d60267e5d4f3a76667f73732a92bda8cd5b716c93cee231541c4bf9aa490a92",
    "backend/app/routing.py": "2a72cd2bf3764eadcf98f145c557902c4a475711c7ca4b72da9072621e55b614",
    "backend/app/t01/validation.py": "d8d5ea1a3b319b69872f75dc130579d0435cc20e082c72e6b56327f8e37dff2c",
    "backend/app/t03/guard.py": "ef111fece89a2178e09f8fb5655e6286c453d1cb954ee1b8ec9244bf24a063ad",
}


def pin_check(*, development=False):
    require(digest(CONFIG.read_bytes()) == PIN, "PROTOCOL_CHANGED")
    pins = P["sha256"] | DEV35 | DEV36 | DEV_REVIEW if development else P["sha256"]
    for name, pin in pins.items():
        data = (ROOT / name).read_bytes()
        if name.endswith((".py", ".txt", ".js")):
            data = data.replace(b"\r\n", b"\n")
        require(digest(data) == pin, "CHANGED " + name)


def utc(text):
    t = datetime.fromisoformat(text.replace(" UTC", "+00:00"))
    require(t.tzinfo is not None, "MISSING_TIMEZONE")
    return t.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def now():
    return utc(datetime.now(timezone.utc).isoformat())


def inside(r, b):
    return b[0] <= r["lon"] <= b[2] and b[1] <= r["lat"] <= b[3]


def project(f, city, end):
    p = f["properties"]
    lon, lat = f["geometry"]["coordinates"]
    n = p["id"]
    require(type(n) is int and n > 0 and f["geometry"]["type"] == "Point", "BAD_SOURCE")
    require(all(type(c) in (float, int) and math.isfinite(c) for c in (lon,lat)), "BAD_COORDS")
    result = dict(note_id=n, lat=lat, lon=lon, city=city)
    require(inside(result, P["boxes"][city]), "OUTSIDE_CITY")
    comments = [dict(time=utc(x["date"]), action=x["action"], text=x.get("text") or "")
                for x in p["comments"]]
    start = utc(p["date_created"])
    require(P["start"] <= start < end <= P["stop"], "OUTSIDE_WINDOW")
    require(comments and comments[0]["action"] == "opened" and comments[0]["time"] == start, "BAD_OPENING")
    require(all(start <= x["time"] < end and type(x["text"]) is str for x in comments)
            and comments == sorted(comments, key=lambda x:x["time"]), "TIMELINE")
    raw = "\n".join(x["text"] for x in comments)
    result.update(references(raw))
    result["objects"] = sorted({kind.lower()+"/"+number for kind,number in OBJ.findall(raw)})
    text = comments[0]["text"]
    code = None
    if PII.search(raw):
        code = "PRIVATE"
    elif not re.search(r"\b(crossings?|crosswalk|zebra|pelican|puffin)\b", text, re.I):
        code = "NO_INITIAL_CROSSING"
    elif re.search(r"\b(railway|level crossing|motorway|oneway|speed limit)\b", text, re.I):
        code = "OUT_OF_SCOPE"
    elif not re.search(r"\b(no|missing|removed|gone|exists?|there|location|here|moved|move|wrong|works?|"
                       r"roadworks?|construction|temporary|relocated|present|new|doesn.t|absent|blocked|"
                       r"offset|position|shifted|north|west|south|east|not)\b", text, re.I):
        code = "NO_SITE_SIGNAL"
    result.update(reason=code, comments=[] if code else comments)
    return result


def history():
    pool = read(POOL/"index.json")
    require(len(pool) == len({r["note_id"] for r in pool}) == 160 and
            set(DEV) <= {r["note_id"] for r in pool}, "OLD_POOL")
    prior = pool + previous_development()
    records = (ROOT/"backend/evaluation/inputs-r25.jsonl").read_bytes().splitlines()
    for i, r in enumerate([json.loads(v)["review"] for v in records] +
                          [read(ROOT/"fixtures/t02/competition.json")]):
        prior.append(dict(note_id=r["note_id"], **r["coordinates"], objects=r["object_refs"]))
    return prior


def edges(a,b):
    reasons = []
    if a["note_id"] == b["note_id"]:
        reasons.append("ID")
    if set(a["objects"]) & set(b["objects"]):
        reasons.append("OBJECT")
    if distance(a,b) <= 100.000001:
        reasons.append("SPACE")
    if a["note_id"] in b.get("threads",[]) or b["note_id"] in a.get("threads",[]):
        reasons.append("LINK")
    for field in ("threads","changesets"):
        if set(a.get(field, [])) & set(b.get(field, [])):
            reasons.append(field.upper())
    return reasons


def groups(rows, old):
    """Group every record, even an excluded intermediary. Historical nodes always taint."""
    all_rows = old + rows
    roots = list(range(len(all_rows)))
    def find(i):
        while roots[i] != i:
            roots[i] = roots[roots[i]]
            i = roots[i]
        return i
    links = []
    for i in range(len(old), len(all_rows)):
        for j in range(i):
            reasons = edges(all_rows[i], all_rows[j])
            if reasons:
                a,b = sorted([find(i),find(j)])
                roots[b] = a
                links.append([i,j,reasons])
    taint = {find(i) for i,x in enumerate(all_rows) if i < len(old) or inside(x,LONDON)}
    used = set()
    records = []
    order = sorted(range(len(old),len(all_rows)),
                   key=lambda i:digest(f"{P['seed']}:{all_rows[i]['note_id']}".encode()))
    for i in order:
        r = all_rows[i]
        k = find(i)
        reason = ("HISTORICAL_LINK" if k in taint else r["reason"] or
                  ("DUPLICATE" if k in used else None))
        if not reason:
            used.add(k)
        records.append(dict(index=i-len(old), group=k, reason=reason))
    return dict(records=records, links=links)


def select(bits):
    """First feasible combination in seeded order, no model predictions."""
    suffix = [(0,)*5]
    for row in reversed(bits):
        suffix.append(tuple(x+y for x,y in zip(row,suffix[-1])))
    @lru_cache(None)
    def search(i, n, counts):
        if any(a>b for a,b in zip(counts,HIGH)) or len(bits)-i < n:
            return None
        if any(a+min(n,b)<c for a,b,c in zip(counts,suffix[len(bits)-i],LOW)):
            return None
        if not n:
            return ()
        left = search(i+1,n-1,tuple(x+y for x,y in zip(counts,bits[i])))
        return (i,)+left if left is not None else search(i+1,n,counts)
    for n in range(25,31):
        picked = search(0,n,(0,)*5)
        if picked is not None:
            return list(picked)
    return []


def lock(folder):
    for file in folder.rglob("*"):
        if file.is_file():
            file.chmod(stat.S_IREAD)


def hashes(root, omit=()):
    result = {}
    for f in sorted(root.rglob("*")):
        require(not f.is_symlink() and not (hasattr(f,"is_junction") and f.is_junction()), "UNSAFE_PATH")
        if f.is_file() and f.name not in omit:
            result[f.relative_to(root).as_posix()] = digest(f.read_bytes())
    return result
