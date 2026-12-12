"""Frozen, server-owned descriptions of hypothetical answer branches."""
from hashlib import sha256
import json
from pathlib import Path

FILE = Path(__file__).resolve().parents[2] / "rules/branch_matrix.json"
DIGEST = "8b7328b70165637477fffbc27cd49f974ad66a77e6f0bd095c2a54c7730aeee0"


def read_matrix():
    raw = FILE.read_bytes()
    if sha256(raw).hexdigest() != DIGEST:
        raise ValueError("MATRIX_POLICY_MISMATCH")
    return json.loads(raw)


MATRIX = read_matrix()
