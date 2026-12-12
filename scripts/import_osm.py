"""Rebuild the public projection from private, dated, unmodified OSM responses."""
import argparse
import json
import re
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from scripts.group_pool import DEV, KEYWORDS, ROOT, encoded, group, previous_development, references

BASE = "https://api.openstreetmap.org/api/0.6/"
SEARCH = "notes/search.json?q=crossing&bbox=-0.30,51.42,0.04,51.62&closed=-1&limit=160"
PHOTO = re.compile(r"https://streetcomplete\.app/p/\d+\.jpg\b")
SITE = re.compile(r"\b(?:no (?:pedestrian )?crossing|removed|moved|relocated|set back|does not exist|"
                  r"missing crossing|new crossing|temporary|construction|road ?works?|is there a (?:pedestrian )?crossing)\b", re.I)
ATTRIBUTE = re.compile(r"\b(?:tactile|kerb|curb|tagging|bicycle|cyclists?|wheelchair|colour|type of crossing)\b", re.I)
PRIVATE = re.compile(r"/user/|[\w.+-]+@[\w.-]+\.\w+|(?<![\w./])(?:\+44|0|1[3-9])(?:[ -]?\d){9,10}\b", re.I)


def timestamp(comment):
    return datetime.strptime(comment["date"], "%Y-%m-%d %H:%M:%S UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def project(feature):
    p = feature["properties"]
    lon, lat = feature["geometry"]["coordinates"]
    comments, attachments = [], []
    for i, c in enumerate(p["comments"], 1):
        text = c["text"].strip()
        if PRIVATE.search(text):
            raise ValueError("Inspect sensitive fields before publishing")
        comments.append(dict(source_id=f"c{i}", visible_at_utc=timestamp(c), event=c["action"], text=text))
        attachments.extend(dict(url=url, source_id=f"c{i}", status="not_verified", local_copy=None)
                           for url in dict.fromkeys(PHOTO.findall(text)))
    return dict(note_id=p["id"], coordinates=dict(lat=lat, lon=lon), status_at_collection=p["status"],
                comments=comments, attachments=attachments)


def candidate(feature):
    p = feature["properties"]
    comments = p["comments"]
    lon, lat = feature["geometry"]["coordinates"]
    first = comments[0]["text"]
    if comments[0]["action"] != "opened":
        raise ValueError("Missing first report")
    return dict(note_id=p["id"], lat=lat, lon=lon, opened_at_utc=timestamp(comments[0]),
                keywords=sorted(set(KEYWORDS.findall(first.lower()))),
                signals=dict(site=bool(SITE.search(first)), attribute=bool(ATTRIBUTE.search(first))),
                **references("\n".join(c["text"] for c in comments)))


def project_history(raw, node):
    versions = []
    for x in raw["elements"]:
        if (x["type"], x["id"]) != ("node", node):
            raise ValueError("Node history mismatch")
        versions.append(dict(version=x["version"], recorded_at_utc=x["timestamp"], changeset=x["changeset"],
                             visible=x.get("visible", True),
                             coordinates={k: x[k] for k in ("lat", "lon") if k in x} or None))
    return dict(object_ref=f"node/{node}", purpose="recorded_edit_only", versions=versions)


def build(private, legacy, out):
    old = json.loads((legacy / "manifest.json").read_bytes())
    sources = {}

    def save(name, obj):
        path = out / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(encoded(obj))

    def read(key, endpoint, name):
        body = (private / f"{key}.json").read_bytes()
        meta = json.loads((private / f"{key}.meta.json").read_bytes())
        prior = old["files"]["sources/" + name]
        expected = dict(url=BASE + endpoint, retrieved_utc=prior["retrieved_utc"], http_status=200,
                        source_sha256=sha256(body).hexdigest())
        if meta != expected or prior != dict(expected, content_sha256=sha256((legacy / "sources" / name).read_bytes()).hexdigest()):
            raise ValueError(f"Invalid response provenance for {key}")
        sources[str(key)] = meta
        return json.loads(body)

    for note in DEV:
        name = f"notes/{note}.json"
        item = project(read(note, name, name))
        if item != json.loads((legacy / "sources" / name).read_bytes()) or item["note_id"] != note:
            raise ValueError(f"Comment projection changed for {note}")
        save(f"dev_benchmarks/{note}.json", item)

    for node in (13246837222, 8373690824):
        name = f"objects/node-{node}.json"
        history = project_history(read(f"node{node}", f"node/{node}/history.json", name), node)
        if history != json.loads((legacy / "sources" / name).read_bytes()):
            raise ValueError("History changed")
        save("dev_benchmarks/" + name, history)
    save("dev_benchmarks/4927158-B.json", json.loads((legacy / "review/4927158-B.json").read_bytes()))
    features = read("pool", SEARCH, "candidate-index.json")["features"]
    rows = [candidate(f) for f in features]
    prior = json.loads((legacy / "sources/candidate-index.json").read_bytes())["rows"]
    if len(rows) != 160 or len(set(r["note_id"] for r in rows)) != 160:
        raise ValueError("Window changed")
    for r, orig in zip(rows, prior, strict=True):
        if (r["note_id"], r["lat"], r["lon"], r["opened_at_utc"], bool(r["keywords"])) != (
                orig["note_id"], orig["coordinates"]["lat"], orig["coordinates"]["lon"],
                orig["opened_at_utc"], orig["keyword_hit"]):
            raise ValueError("Pool index diverged")
    log = group(rows, previous_development())
    save("holdout_pool/index.json", rows)
    save("holdout_pool/exclusions.json", log)
    save("sources.json", dict(attribution="© OpenStreetMap contributors",
                              attribution_url="https://www.openstreetmap.org/copyright",
                              license="https://opendatacommons.org/licenses/odbl/1-0/",
                              handbook_counts=dict(source_rows=160, keyword_hits=129, type="historical_counts_only"),
                              capture=sources))
    print("PASS 5 notes, 2 node histories, 160 records, 8 raw hashes and legacy metadata verified")
    print({k: v for k, v in log.items() if k not in ("decisions", "links")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("private", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--legacy", type=Path, default=ROOT / "data/crossing/round-03")
    args = parser.parse_args()
    if args.private.resolve().is_relative_to(ROOT) or args.out.exists():
        parser.error("Use archived responses outside Git and a fresh output directory")
    build(args.private, args.legacy, args.out)
