"""Only reviewed, cutoff-bound attachments may reach T05. No caller-supplied path or URL."""
from hashlib import sha256
from http.client import HTTPSConnection
from pathlib import Path
import re
from time import monotonic
from urllib.parse import urlsplit

from ..archives import first_history
from ..schemas import ReviewInput, input_fingerprint
from ..snapshot_builder import SnapshotBuilder

ROOT = Path(__file__).resolve().parents[3]
SCAFFOLD = "fixtures/t05/scaffold.png"
MARKINGS = "fixtures/media/cn02-markings.svg"
RASTERS = {
    MARKINGS: ("cn02.png", "7aa7bd975e1dd8214b9947cba704a10ea51134745b8fc8fe1cf697620f3f9d74"),
    SCAFFOLD: ("scaffold.png", "33bd3675e06cab7e6ef70b1c1f4df327c052ae249adbee7d1b78e85001f61c94"),
}


class Skip(ValueError):
    """Safe public reason code for an attachment-level fallback."""


def drill(store):
    """Use the reviewed first text with a separate synthetic image, label and fingerprint."""
    data = store.initial(5587611).model_dump(mode="json")
    data.update(source_tag="SYNTHETIC_DRILL", attachment_refs=[dict(url=SCAFFOLD, status="verified")])
    seed = ReviewInput.model_validate(dict(data, input_fingerprint=input_fingerprint(data)))
    history = first_history(seed, store.captures, store.demo_created)
    return SnapshotBuilder(history).build(seed.cutoff_utc)


def approved_drill(store, review):
    from ..t02.gate import competition_drill, observer_drill
    if review.note_id == "CN-25":
        return competition_drill()
    return observer_drill(store) if review.note_id == 5598799 else drill(store)


def binding(review: ReviewInput):
    from ..snapshots import Snapshots

    store = Snapshots()
    approved = approved_drill(store, review) if review.source_tag == "SYNTHETIC_DRILL" else store.initial(review.note_id)
    # A locked B may re-use A's attachment. Inspect only the pinned digest and A's
    # original linkage, never open history or manufacture access to B here.
    if (review.note_id == 4927158 and review.input_fingerprint == store.manifest["later_fingerprint"]
            and review.attachment_refs == approved.attachment_refs
            and review.allowed_segments[:len(approved.allowed_segments)] == approved.allowed_segments):
        return first_history(approved, store.captures, store.demo_created).photos[0]
    if approved != review or len(review.attachment_refs) != 1:
        raise Skip("ATTACHMENT_BINDING")
    history = first_history(approved, store.captures, store.demo_created)
    if SnapshotBuilder(history).build(approved.cutoff_utc) != review:
        raise Skip("ATTACHMENT_NOT_VISIBLE")
    return history.photos[0]


def local_image(url: str) -> bytes:
    name, expected = RASTERS[url]
    data = (ROOT / "fixtures/t05" / name).read_bytes()
    if sha256(data).hexdigest() != expected:
        raise Skip("MEDIA_DIGEST_MISMATCH")
    return data


def public_image(url: str, deadline: float) -> bytes:
    """Explicitly opted-in, frozen StreetComplete URL only. Never follow redirects."""
    if not re.fullmatch(r"https://streetcomplete\.app/p/[0-9]+\.jpg", url):
        raise Skip("PHOTO_NOT_ALLOWED")
    conn = HTTPSConnection("streetcomplete.app", timeout=remaining(deadline))
    try:
        conn.request("GET", urlsplit(url).path)
        response = conn.getresponse()
        if response.status != 200:
            raise Skip("PHOTO_404" if response.status == 404 else "PHOTO_HTTP_ERROR")
        data = response.read(3_000_001)
        if (len(data) > 3_000_000 or not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9")
                or response.getheader("Content-Type", "").split(";")[0].lower() != "image/jpeg"):
            raise Skip("INVALID_PHOTO")
        return data
    finally:
        conn.close()


def remaining(deadline: float) -> float:
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds
