"""R28 isolated, first-report-only intake. No access to frozen histories or model credentials."""
import base64
import hashlib
import io
import json
import re
import time
from datetime import date, datetime, timezone
from http.client import HTTPSConnection
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from backend.app.snapshot_builder import History, SnapshotBuilder
from backend.app.schemas import sha256_json

SOURCE = "CUSTOM_LIVE_INPUT"
OBJECT_URL = re.compile(r"https?://(?:www\.)?(?:osm|openstreetmap)\.org/(?:node|way|relation)/[1-9]\d{0,14}(?=$|[\s.,)。，])", re.I)
MAX_BYTES = 4 * 1024 * 1024
ID = re.compile(r"(?:(?i:https://(?:www\.)?openstreetmap\.org/note/))?([1-9][0-9]{0,11})/?(?:#map=\d{1,2}/-?\d{1,3}(?:\.\d+)?/-?\d{1,3}(?:\.\d+)?)?")
PRIVATE = re.compile(r"[\x00-\x08\x0b-\x1f\u202a-\u202e\u2066-\u2069]|[\w.+-]+@[\w.-]+\.\w+|(?<!\d)1[3-9]\d{9}(?!\d)|sk-[\w-]{10,}|(?:cookie|token|password|authorization|api.?key)\s*[:=]", re.I)


class Invalid(ValueError):
    pass


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    run: str = Field(pattern="^[a-f0-9]{32}$")
    kind: Literal["MANUAL", "OSM_NOTE"]
    note: str = Field(default="", max_length=180)
    text: str = Field(default="", max_length=4000)
    observed: str = Field(default="", max_length=10)
    lat: float | None = Field(default=None, gt=-85, lt=85)
    lon: float | None = Field(default=None, ge=-180, le=180)
    photo: str = ""
    taken: str = Field(default="", max_length=10)
    permission: bool = False
    allow_model: bool = False


def day(value, now):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        raise Invalid("DATE")
    try:
        if date.fromisoformat(value) > now.date():
            raise Invalid("DATE")
    except ValueError:
        raise Invalid("DATE") from None
    return value


def photo(form, now):
    if not form.photo:
        if form.taken or form.permission:
            raise Invalid("PHOTO_FIELDS")
        return None
    if not form.permission:
        raise Invalid("PERMISSION")
    taken = day(form.taken, now)
    if taken > form.observed:
        raise Invalid("PHOTO_TIME")
    head, _, data = form.photo.partition(",")
    mime = {"data:image/jpeg;base64": "JPEG", "data:image/png;base64": "PNG"}.get(head)
    if not mime or len(data) > (MAX_BYTES + 2) // 3 * 4:
        raise Invalid("PHOTO_TYPE_OR_SIZE")
    try:
        raw = base64.b64decode(data, validate=True)
        if len(raw) > MAX_BYTES:
            raise Invalid("PHOTO_TYPE_OR_SIZE")
        with Image.open(io.BytesIO(raw), formats=[mime]) as im:
            w, h = im.size
            if min(w, h) < 64 or w*h > 12_500_000 or getattr(im, "n_frames", 1) != 1:
                raise Invalid("DIMENSIONS")
            im.verify()
        with Image.open(io.BytesIO(raw), formats=[mime]) as im:
            im.load()
            exif = im.getexif()
            if any(k in exif for k in (34853, 315, 37510, 42033)) or "xmp" in im.info:
                raise Invalid("PRIVATE_METADATA")
            stamp = exif.get_ifd(34665).get(36867) if 34665 in exif else None
            if stamp and stamp[:10].replace(":", "-") != taken:
                raise Invalid("PHOTO_TIME")
    except Invalid:
        raise
    except Exception:
        raise Invalid("PHOTO_DECODE") from None
    return dict(sha256=hashlib.sha256(raw).hexdigest(), width=w, height=h, taken=taken,
                permission_confirmed=True, origin="LOCAL_UPLOAD", status="UNVERIFIED")


def clean_jpeg(form, meta):
    """Only called after freeze. Rebind the bytes and discard every metadata block."""
    raw = base64.b64decode(form.photo.partition(",")[2], validate=True)
    if (not form.allow_model or not form.permission or meta["taken"] != form.taken
            or hashlib.sha256(raw).hexdigest() != meta["sha256"]):
        raise Invalid("PHOTO_BINDING")
    with Image.open(io.BytesIO(raw)) as source:
        im = ImageOps.exif_transpose(source).convert("RGB")
        im.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        if min(im.size) < 64 or max(b-a for a,b in im.getextrema()) < 8:
            raise Invalid("PHOTO_LOW_QUALITY")
        clean = Image.new("RGB", im.size)
        clean.paste(im)
        out = io.BytesIO()
        clean.save(out, format="JPEG", quality=82)
        return out.getvalue()


def parse_id(value):
    match = ID.fullmatch(value.strip())
    if not match or (not value.strip().lower().startswith("https://") and not value.strip().isascii()):
        raise Invalid("NOTE_ID")
    if not value.strip().lower().startswith("https://") and not value.strip().isdigit():
        raise Invalid("NOTE_ID")
    return int(match[1])


def fetch_note(number):
    deadline = time.monotonic()+6
    conn = HTTPSConnection("api.openstreetmap.org", timeout=5)
    try:
        conn.request("GET", f"/api/0.6/notes/{number}.json", headers={
            "Accept": "application/json", "User-Agent": "CrossingReviewWorkbench/1.0 (single-note lookup)"})
        res = conn.getresponse()
        if res.status != 200:
            raise Invalid("NOTE_MISSING" if res.status in (404,410) else "NOTE_HTTP")
        if res.headers.get_content_type() not in ("application/json", "application/geo+json"):
            raise Invalid("NOTE_FORMAT")
        body = bytearray()
        while chunk := res.read1(16384):
            if time.monotonic() > deadline:
                raise Invalid("NOTE_TIMEOUT")
            body.extend(chunk)
            if len(body) > 512*1024:
                raise Invalid("NOTE_LIMIT")
        return json.loads(body)
    except Invalid:
        raise
    except TimeoutError:
        raise Invalid("NOTE_TIMEOUT") from None
    except Exception:
        raise Invalid("NOTE_FETCH") from None
    finally:
        conn.close()


def freeze(form, now, fetch=fetch_note):
    captured = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    metadata = None
    if form.kind == "OSM_NOTE":
        if any((form.text, form.observed, form.taken, form.photo, form.permission,
                form.lat is not None, form.lon is not None)):
            raise Invalid("MIXED")
        number = parse_id(form.note)
        doc = fetch(number)
        try:
            props, geo = doc["properties"], doc["geometry"]
            first = props["comments"][0]
            if (doc["type"] != "Feature" or type(props["id"]) is not int or props["id"] != number
                    or geo["type"] != "Point" or first["action"] != "opened"):
                raise Invalid("NOTE_IDENTITY")
            latlon = geo["coordinates"]
            lon, lat = latlon
            text = first["text"]
            if first["date"] != props["date_created"]:
                raise Invalid("NOTE_TIME")
            stamp = datetime.strptime(first["date"], "%Y-%m-%d %H:%M:%S UTC")
            cutoff = stamp.strftime("%Y-%m-%dT%H:%M:%SZ")
            if cutoff > captured:
                raise Invalid("NOTE_TIME")
        except Invalid:
            raise
        except (TypeError, IndexError, KeyError, ValueError):
            raise Invalid("NOTE_FORMAT") from None
    else:
        if form.note:
            raise Invalid("MIXED")
        day(form.observed, now)
        metadata = photo(form, now)
        number = "CN-" + str(int(form.run, 16))
        lat, lon, text, cutoff = form.lat, form.lon, form.text, captured
    if (type(lat) not in (float,int) or type(lon) not in (float,int)
            or not -85 < lat < 85 or not -180 <= lon <= 180):
        raise Invalid("COORDINATES")
    if not isinstance(text,str) or not text.strip() or len(text)>4000:
        raise Invalid("TEXT_PRIVACY")
    # Exempt only complete OSM object links, without changing the original quotation.
    other = OBJECT_URL.sub("", text)
    if PRIVATE.search(other):
        raise Invalid("TEXT_PRIVACY")
    # Frozen ReviewInput only admits four historical tags. Use the extension namespace
    # inside SnapshotBuilder. The public envelope, hash and database always carry CUSTOM.
    stamp = dict(note_id=number, source_tag="DOMAIN_EXTENSION_DEMO", occurred_at_utc=cutoff,
                 visible_at_utc=cutoff, captured_at_utc=captured, publication_floor_utc=cutoff,
                 source_id="initial")
    photos = []
    if metadata:
        photos.append(dict(**stamp, attachment=dict(
            url="https://local.invalid/"+metadata["sha256"], status="not_verified")))
    history = History(note_id=number, source_tag="DOMAIN_EXTENSION_DEMO",
                      coordinates=dict(lat=lat, lon=lon), asked_count=0,
                      responder_context={"observation_capability":"unknown"}, versions=[], photos=photos,
                      comments=[dict(**stamp,event="opened", text=text, quotes=[
                          dict(segment_id="report",start=0,length=len(text))])])
    review = SnapshotBuilder(history).build(cutoff)
    public = dict(source_tag=SOURCE, kind=form.kind, note_id=number, cutoff_utc=cutoff,
                  captured_at=captured, observed=form.observed or None, photo=metadata,
                  pin=review.coordinates.model_dump(), segments=[s.model_dump() for s in review.allowed_segments],
                  unverified_objects=sorted(set(re.findall(r"\b(?:node|way|relation)/[1-9]\d{0,14}\b",text))),
                  external_media=bool(re.search(r"https?://",other)), projection_hash=review.input_fingerprint)
    public["input_fingerprint"] = sha256_json(public)
    return review, public
