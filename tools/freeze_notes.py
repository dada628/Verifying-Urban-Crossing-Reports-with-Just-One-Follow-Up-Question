"""Freeze a bounded public OpenStreetMap Notes sample for offline replay."""

import argparse
import hashlib
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SOURCE = (
    "https://api.openstreetmap.org/api/0.6/notes.json"
    "?bbox=-0.19,51.49,-0.08,51.55&closed=-1&limit=350"
)
ROAD_TERMS = re.compile(
    r"\b(?:road|street|footpath|footway|path|cycleway|crossing|pedestrian|one.way|"
    r"cyclists?|pavement|walkway|entrance|gate|access|traffic|junction|bridge|"
    r"route|sidewalk|cycle lane)\b",
    re.IGNORECASE,
)
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PHONE = re.compile(
    r"(?<![\w./])(?:0\d{10}|\+44[ .-]?(?:\d[ .-]?){9}\d|"
    r"\(?0\d{1,4}\)?[ .-]+\d{3,4}[ .-]+\d{3,4})(?![\w.])"
)
ACCOUNT_URL = re.compile(r"https?://(?:www\.)?(?:openstreetmap\.org|osm\.org)/user/\S+", re.IGNORECASE)


def safe_text(value):
    value = ACCOUNT_URL.sub("[account link]", value.strip())
    return PHONE.sub("[phone]", EMAIL.sub("[email]", value))


def select_notes(features):
    selected = {}
    for feature in features:
        properties = feature["properties"]
        comments = properties["comments"]
        if not comments or comments[0]["action"] != "opened":
            continue
        initial = safe_text(comments[0]["text"])
        if not ROAD_TERMS.search(initial):
            continue
        lon, lat = feature["geometry"]["coordinates"]
        thread = [
            {"at": item["date"], "event": item["action"], "text": safe_text(item["text"])}
            for item in comments[1:]
        ]
        note = {
            "id": properties["id"],
            "at": comments[0]["date"],
            "lat": lat,
            "lon": lon,
            "text": initial,
            "thread": thread,
        }
        key = " ".join(initial.casefold().split())
        if key not in selected or len(thread) > len(selected[key]["thread"]):
            selected[key] = note
    return list(selected.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "notes.refresh.js")
    args = parser.parse_args()
    req = urllib.request.Request(
        SOURCE, headers={"User-Agent": "MapNoteFinalsPrototype/1.0 (one offline snapshot)"}
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        raw = response.read(3_000_001)
    if len(raw) > 3_000_000:
        raise ValueError("Unexpected response size")
    features = json.loads(raw)["features"]
    notes = select_notes(features)
    data = {
        "source": SOURCE,
        "retrievedUtc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sourceSha256": hashlib.sha256(raw).hexdigest(),
        "sourceRows": len(features),
        "notes": notes,
    }
    destination = args.out.resolve()
    if destination == ROOT / "data" / "notes.js":
        parser.error("The judging snapshot is versioned. Choose a separate output path.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(data, ensure_ascii=False, indent=2)
    temporary = destination.with_suffix(".tmp")
    temporary.write_text("globalThis.OSM_SNAPSHOT = " + encoded + ";\n", encoding="utf-8")
    temporary.replace(destination)
    print(f"Saved {len(notes)} distinct notes from {len(features)} source rows.")


if __name__ == "__main__":
    main()
