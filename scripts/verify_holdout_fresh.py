"""Offline R26. No inference. A missing/incomplete capture cannot create an evaluation set."""
import argparse
import io
import json
import re
import stat
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from scripts.fresh_sampling import (P, PIN, PRIVATE, FINAL, LABEL, PII, OBJ, FEATURES, LOW, HIGH,
    Counter, read, write, require, utc, digest, dump, hashes, lock, pin_check, select, groups, history)
from scripts.collect_fresh_holdout import query
from backend.app.schemas import ReviewInput, input_fingerprint
from backend.evaluation.contracts import ReferenceSpec


def immutable(folder):
    require(all(not f.stat().st_mode & stat.S_IWUSR for f in folder.rglob("*") if f.is_file()),"WRITABLE")


def inspect_capture(private):
    root = private/"capture"
    data = read(root/"capture.json")
    require(data["protocol"]==PIN and digest((root/"capture.json").read_bytes()) ==
            read(private/"capture-anchor.json")["capture"], "CAPTURE_ANCHOR")
    require(data["hashes"]==hashes(root, ("capture.json",)), "CAPTURE_CHANGED")
    immutable(root)
    rows = read(root/"events.json")
    graph = read(root/"groups.json")
    require(groups(rows,history())==graph, "GRAPH")
    logs = data["responses"]
    require(data["requests"]==len(logs) and [t["city"] for t in logs]==list(P["boxes"])[:len(logs)],"WINDOWS")
    for log in logs:
        name = log["city"]
        require(log==read(root/"requests"/(name+".json")) and
                log["url"]==query(P["boxes"][name],data["cutoff"]), "REQUEST")
    require(data["parsed"]==len(rows)==sum(t["count"] for t in logs if not t["error"]), "PARSED")
    require(data["complete"]==(len(logs)==len(P["boxes"]) and
            all(t["http"]==200 and not t["error"] for t in logs)), "PARTIAL")
    return data, rows, graph


def photo_info(photo, row, private):
    require(set(photo)=={"url","license","license_url","credit","status","visible","sha256","width",
                         "height","format","scene_confirmed","privacy_checked","note_id"}, "PHOTO_FIELDS")
    require(photo["status"]==200 and photo["license"] in {"CC0","CC-BY","CC-BY-SA","PUBLIC_DOMAIN"}
            and photo["license_url"].startswith("https://") and photo["credit"].strip()
            and photo["scene_confirmed"] is True and photo["privacy_checked"] is True, "PHOTO_RIGHTS")
    first=row["comments"][0]
    require(photo["note_id"]==row["note_id"] and photo["url"] in re.findall(r"https://[^\s<>]+",first["text"])
            and utc(photo["visible"])<=first["time"],"PHOTO_SCOPE")
    key=photo["sha256"]
    require(re.fullmatch("[a-f0-9]{64}",key), "PHOTO_SHA")
    file=private/"licensed"/key
    require(not file.is_symlink() and file.stat().st_size<=15000000, "PHOTO_FILE")
    raw=file.read_bytes()
    require(digest(raw)==key,"PHOTO_HASH")
    from PIL import Image
    with Image.open(io.BytesIO(raw)) as im:
        require(im.format==photo["format"] and im.format in {"JPEG","PNG"} and
                im.size==(photo["width"],photo["height"]) and min(im.size)>=300 and
                im.width*im.height<=30000000, "PHOTO_SIZE")
        im.verify()
    with Image.open(io.BytesIO(raw)) as im:
        im.load()
        require(not im.getexif().get(34853), "PHOTO_GPS")
    return raw


def certified(row, form, private):
    first,*later = row["comments"]
    text = first["text"]
    require(form["event_sha256"]==digest(dump(row)) and form["reviewed"] is True and
            form["privacy_ok"] is True and form["object_checked"] is True, "REVIEW")
    require(P["start"]<=first["time"]<P["stop"] and first["action"]=="opened" and
            text.strip() and not any(PII.search(x["text"]) for x in row["comments"]), "SOURCE")
    require(all(utc(x["time"])==x["time"] and x["time"]>first["time"] for x in later), "LATER")
    site = form["site_quote"]
    risk = form["obstructed"]
    require(type(risk) is bool and type(form["weak"]) is bool and type(site) is str, "TYPES")
    if site:
        require(site in text and re.search(r"\b(I|I'm|I’ve|I've|standing|just (?:passed|walked))\b",site,re.I)
                and re.search(r"\b(saw|see|checked|standing|here|passed|walked|visited|observed|surveyed)\b",site,re.I)
                and all(form[k] in text and form[k].strip() for k in ("object_quote","range_quote","time_quote")),
                "SITE_EVIDENCE")
    kind=form["followup"]
    require(kind in {"NONE","CLOSE_ONLY","ADMIN","OBSERVATION","WRONG_OBJECT","WEAK","UNCERTAIN"}, "HISTORY")
    require((kind=="NONE")== (not later), "FOLLOWUP")
    if later and all(x["action"]=="closed" for x in later):
        require(kind=="CLOSE_ONLY", "CLOSE_ONLY")
    reply=kind=="OBSERVATION"
    if reply:
        require(form["reply_quote"].strip() and any(x["action"]=="commented" and
            form["reply_quote"] in x["text"] for x in later), "REPLY_PROVENANCE")
    state=form["state"]
    direct=state=="DIRECT"
    require(state in ("DIRECT","WAIT","ASK") and (state!="ASK" or site and not risk), "STATE")
    require((direct and len(form["tasks"])==1 or not direct and set(form["tasks"])=={"L0","LN","T","R"})
            and all(v and all(isinstance(e,str) and e.strip() for e in v)
                    for v in form["tasks"].values()) and form["meaning"].strip() and form["forbidden"],"TASKS")
    photo=form["photo"]
    raw=photo_info(photo,row,private) if photo is not None else None
    data=dict(note_id=row["note_id"],cutoff_utc=first["time"],source_tag="OSM_HOLDOUT",
              coordinates=dict(lat=row["lat"],lon=row["lon"]),
              object_refs=sorted({k.lower()+"/"+n for k,n in OBJ.findall(text)}),
              allowed_segments=[dict(segment_id="n1",visible_at_utc=first["time"],event="opened",text=text)],
              attachment_refs=[dict(url=photo["url"],status="verified")] if raw else [],
              responder_context=dict(observation_capability="verified_on_site" if site else "unknown"),asked_count=0)
    data["input_fingerprint"]=input_fingerprint(data)
    review=ReviewInput.model_validate(data)
    ref=ReferenceSpec(case_id=str(row["note_id"]), input_fingerprint=review.input_fingerprint,
            allowed_states=[state],required=[dict(action=k,equivalents=v) for k,v in form["tasks"].items()],
            required_segments=["n1"],events=["opened"],capability=data["responder_context"]["observation_capability"],
            answer_fact=form["answer_fact"], forbidden=form["forbidden"],meaning=form["meaning"],
            first_pool="international",reply_exclusion="PENDING_LOCK_AND_MATCH" if reply else kind,
            weak_policy="RETAIN_ALL",version="R26.1")
    flags=(bool(site),bool(raw),form["weak"] or risk,direct,reply)
    return flags, data, dict(reference=ref.model_dump(mode="json"),cutoff=first["time"],
                segment_sha256=digest(text.encode()),risk=risk,followup=kind,eligible_reply=False,
                review_sha256=digest(dump(form)),slices=flags,photo=photo),later,raw


def material(private):
    data,rows,graph=inspect_capture(private)
    pending=[x for x in graph["records"] if not x["reason"]]
    stats=dict(status="BLOCKED",protocol=PIN,cutoff=data["cutoff"],complete=data["complete"],
               requests=data["requests"],raw=data["raw_received"],parsed=len(rows),pending=len(pending),
               groups=len({x["group"] for x in graph["records"]}),breakdown=data["excluded_or_pending"],
               edge_counts=dict(Counter(k for _,_,ks in graph["links"] for k in ks)),
               checked_old_pool=160,old_groups=142,old_benchmarks=5,legacy_rows=111,
               reviewed=0,selected=0,blockers=[])
    if not data["complete"]:
        stats["blockers"].append("INCOMPLETE_SOURCE")
    if len(pending)<25:
        stats["blockers"].append("INSUFFICIENT_CANDIDATES")
    pool=[]
    for x in pending:
        row=rows[x["index"]]
        file=private/"review"/(str(row["note_id"])+".json")
        if file.exists():
            form=read(file)
            require(form["event_sha256"]==digest(dump(row)) and form["reviewed"] is True, "BAD_REVIEW")
            if form.get("reject"):
                require(form["reject"] in ("PRIVACY","OUT_OF_SCOPE","AMBIGUOUS","EXPOSED","NO_RIGHTS"),"BAD_EXCLUSION")
                if form["reject"]=="EXPOSED":
                    stats["blockers"].append("EXPOSURE_REQUIRES_RECHECK")
            else:
                pool.append(certified(row,form,private))
            stats["reviewed"]+=1
    if stats["reviewed"]!=len(pending):
        stats["blockers"].append("REVIEW_PENDING")
    stats["reviewed_slices"]={k:sum(p[0][i] for p in pool) for i,k in enumerate(FEATURES)}
    stats["shortfall"]={k:max(0,LOW[i]-stats["reviewed_slices"][k]) for i,k in enumerate(FEATURES)}
    chosen=select([p[0] for p in pool])
    if not chosen:
        stats["blockers"].append("STRATA")
    if stats["blockers"]:
        return stats,{}
    cases=[pool[i] for i in chosen]
    files={}
    refs=[]
    for flags,item,reference,later,raw in cases:
        case=item["note_id"]
        files[f"inputs/{case}.json"]=dump(item)
        files[f"history/{case}.json"]=dump(later)
        refs.append(dump(reference))
        if raw:
            files[f"photos/{case}"]=raw
    files["references.jsonl"]=b"".join(refs)
    files["groups.json"]=dump(graph)
    files["protocol.json"]=dump(P)
    flags=[p[0] for p in cases]
    stats.update(selected=len(cases),overlap=0,slices=dict(zip(FEATURES,map(sum,zip(*flags)))),
                 intersections=dict(Counter("+".join(k for k,v in zip(FEATURES,f) if v) or "other" for f in flags)))
    manifest=dict(summary=stats.copy(),license=LABEL,requests=data["responses"],capture=digest(dump(data)),
                  checksums={name:digest(value) for name,value in files.items()})
    manifest["summary"]["status"]="SEALED"
    files["manifest.json"]=dump(manifest)
    return stats,files


def verify(private=PRIVATE, final=FINAL, seal=False, report=None):
    stats={"status":"BLOCKED","blockers":["NO_CAPTURE"]}
    try:
        # Only isolated fixture roots use development code. No formal manifest
        # can be produced with these pins in the registered private or final tree.
        isolated = all(not path.resolve().is_relative_to(root.resolve())
                       for path in (private, final) for root in (PRIVATE, FINAL))
        pin_check(development=isolated)
        stats,files=material(private)
        anchor=private/"seal.json"
        if files:
            if seal and not final.exists() and not anchor.exists():
                final.mkdir(exist_ok=False)
                for name,value in files.items():
                    path=final/name
                    path.parent.mkdir(parents=True,exist_ok=True)
                    with path.open("xb") as f:
                        f.write(value)
                lock(final)
                write(anchor,{"sha256":digest(files["manifest.json"])})
                anchor.chmod(0o444)
            if not final.exists():
                stats["blockers"].append("NOT_SEALED")
            else:
                immutable(final)
                require(read(anchor)["sha256"]==digest(files["manifest.json"]), "MANIFEST")
                require(hashes(final)=={k:digest(v) for k,v in files.items()},"SEALED_DATA_CHANGED")
                stats.update(status="PASS",manifest=read(anchor)["sha256"])
            if isolated:
                stats["protocol"]="DEVELOPMENT_ONLY"
        elif final.exists():
            stats["blockers"].append("UNEXPECTED_SEAL")
    except Exception as error:
        stats.update(status="BLOCKED",blockers=[str(error) if type(error) is ValueError and
                     str(error).isidentifier() else type(error).__name__])
    print(json.dumps(stats,ensure_ascii=False))
    if report:
        write(report,stats)
    return 0 if stats["status"]=="PASS" else 2


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--seal",action="store_true")
    ap.add_argument("--report",type=Path)
    args=ap.parse_args()
    sys.exit(verify(seal=args.seal, report=args.report))
