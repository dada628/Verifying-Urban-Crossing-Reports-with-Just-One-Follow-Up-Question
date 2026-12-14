"""Frozen, server-owned descriptions of hypothetical answer branches."""
from hashlib import sha256
import json
from pathlib import Path

FILE = Path(__file__).resolve().parents[2] / "rules/branch_matrix.json"
DIGEST = "a49e8d5e3bc3b84e05fc6a1c2495e8f6a3cbe993933ee5d33e577730946e9394"


def read_matrix():
    raw = FILE.read_bytes()
    if sha256(raw).hexdigest() != DIGEST:
        raise ValueError("MATRIX_POLICY_MISMATCH")
    return json.loads(raw)


MATRIX = read_matrix()
