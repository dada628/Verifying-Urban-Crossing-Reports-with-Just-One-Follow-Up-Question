"""Read-only independent check of the R26 capture, without app imports or network."""
from datetime import datetime
from hashlib import sha256
from itertools import combinations
import json
import math
from pathlib import Path
import stat
import sys

ROOT=Path(__file__).resolve().parents[1]
STORE=ROOT/"fixtures/.r26-private"
RECORD=ROOT/"docs/开发记录/国一冲刺8轮/第26轮/运行/proof.json"


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def dist(a,b):
    d=math.pi/180
    y1,y2=a["lat"]*d,b["lat"]*d
    h=math.sin((y1-y2)/2)**2+math.cos(y1)*math.cos(y2)*math.sin((a["lon"]-b["lon"])*d/2)**2
    return 12742000*math.atan2(math.sqrt(h),math.sqrt(1-h))


def collision(a,b):
    return (a["note_id"]==b["note_id"] or dist(a,b)<=100.000001 or
            bool(set(a["objects"]) & set(b["objects"])) or
            bool({a["note_id"],*a.get("threads",[])} & {b["note_id"],*b.get("threads",[])}) or
            bool(set(a.get("changesets",[])) & set(b.get("changesets",[]))))


def audit():
    assert __debug__
    base=STORE/"capture"
    manifest=read(base/"capture.json")
    assert sha(base/"capture.json")==read(STORE/"capture-anchor.json")["capture"]
    protocol=ROOT/"scripts/fresh_protocol.json"
    assert sha(protocol)==manifest["protocol"]
    p=read(protocol)
    for name,expected in p["sha256"].items():
        raw=(ROOT/name).read_bytes()
        if name.endswith((".py",".js",".txt")):
            raw=raw.replace(b"\r\n", b"\n")
        assert sha256(raw).hexdigest()==expected,name
    for key,expected in manifest["hashes"].items():
        assert sha(base/key)==expected
    files=[x for x in STORE.rglob("*") if x.is_file()]
    assert all(not (x.stat().st_mode & stat.S_IWUSR) and not x.is_symlink() for x in files)
    private_digest=sha256("\n".join(sorted(sha(f) for f in files)).encode()).hexdigest()
    old=read(ROOT/"fixtures/cases/holdout_pool/index.json")
    old_ids={x["note_id"] for x in old}
    assert len(old_ids)==160 and {4927158,5522687,5587611,5598799,5625401}<=old_ids
    oldgroups=read(ROOT/"fixtures/cases/holdout_pool/exclusions.json")["decisions"]
    assert len(set(x["group_id"] for x in oldgroups))==142
    legacy=json.loads((ROOT/"archive/road-notes/data/notes.js").read_text("utf8").split("=",1)[1].strip().rstrip(";"))["notes"]
    import re
    prior=old+[dict(note_id=x["id"],lat=x["lat"],lon=x["lon"],
                    objects=re.findall(r"(?:node|way|relation)/[0-9]+",json.dumps(x).lower())) for x in legacy]
    known=len(set(x["note_id"] for x in prior))
    extras=[json.loads(v)["review"] for v in (ROOT/"backend/evaluation/inputs-r25.jsonl").read_bytes().splitlines()]
    extras.append(read(ROOT/"fixtures/t02/competition.json"))
    prior.extend(dict(note_id=x["note_id"],objects=x["object_refs"],**x["coordinates"]) for x in extras)
    rows=read(base/"events.json")
    reports=manifest["responses"]
    assert [q["city"] for q in reports]==list(p["boxes"])
    assert all(q["method"]=="GET" and q["retries"]==0 for q in reports)
    assert len(rows)==sum(q["count"] for q in reports if not q["error"])
    assert all((datetime.fromisoformat(y["started"])-datetime.fromisoformat(x["ended"])).total_seconds()>=2
               for x,y in zip(reports,reports[1:]))
    # This check describes this particular partial capture. No collisions means no transitive routes.
    assert not any(collision(x,y) for x,y in combinations(rows,2))
    assert not any(collision(x,y) for x in rows for y in prior)
    assert not read(base/"groups.json")["links"]
    unfiltered=[x for x in rows if not x["reason"]]
    for x in unfiltered:
        assert all(p["start"]<=c["time"]<manifest["cutoff"] for c in x["comments"])
        note=read(STORE/"review"/(str(x["note_id"])+".json"))
        assert note["reviewed"] and note["followup"]=="CLOSE_ONLY"
        assert all(c["action"]=="closed" for c in x["comments"][1:])
    candidate=read(STORE/"screening/input/preview.json")
    ref=read(STORE/"screening/reference/preview.json")
    chosen=next(x for x in unfiltered if x["note_id"]==candidate["note_id"])
    assert len(candidate["allowed_segments"])==1 and candidate["source_tag"]=="OSM_HOLDOUT"
    assert candidate["allowed_segments"][0]["text"]==chosen["comments"][0]["text"]
    assert candidate["cutoff_utc"]==chosen["comments"][0]["time"]
    assert ref["segment_sha256"]==sha256(chosen["comments"][0]["text"].encode()).hexdigest()
    assert not ref["eligible_reply"] and not ({"history","required","reference","state"} & set(candidate))
    assert not (ROOT/"fixtures/holdout_fresh").exists()
    return dict(status="BLOCKED",scope="screening only",protocol=sha(protocol),capture=sha(base/"capture.json"),
                protected_files=len(files),protected_digest=private_digest,checked_files=len(p["sha256"]),
                windows=len(reports),raw=sum(r["count"] for r in reports),parsed=len(rows),
                quarantined=sum(r["count"] for r in reports if r["error"]),legacy=len(legacy),
                pool=len(old),unique_known=known,development_views=len(extras),
                pair_checks=len(rows)*len(prior),internal_pairs=math.comb(len(rows),2),
                detected_edges=0,missing_object_refs=sum(not x["objects"] for x in rows),
                review_count=len(unfiltered),formal_count=0,overlap_formal=None)


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    observed=audit()
    if RECORD.exists():
        assert observed==read(RECORD)
    print(json.dumps(observed,indent=2))
    sys.exit(2)
