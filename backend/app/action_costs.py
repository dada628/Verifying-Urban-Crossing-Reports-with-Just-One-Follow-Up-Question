"""Appendix B1. A reviewed version pins both the radii and the action vocabulary."""
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from types import MappingProxyType
from typing import Literal, get_args

Action = Literal["L0", "LN", "T", "R"]
FILE = Path(__file__).resolve().parents[2] / "rules/action_costs.json"
DIGEST = "72b5beb47f3d99708525ad8dbb3c1420c5435dc8e8e839005aaf718fbb825609"


def load_rules():
    try:
        data = FILE.read_bytes()
    except OSError:
        raise ValueError("ACTION_RULES_UNAVAILABLE") from None
    if sha256(data).hexdigest() != DIGEST:
        raise ValueError("ACTION_RULES_MISMATCH")
    config = json.loads(data)
    units = {row["id"]: MappingProxyType(row) for row in config["actions"]}
    if tuple(units) != get_args(Action):
        raise ValueError("ACTION_VOCABULARY_MISMATCH")
    return config["rule_version"], MappingProxyType(units)


VERSION, UNITS = load_rules()
FULL_ACTIONS = tuple(UNITS)
ORIGIN_M = UNITS["L0"]["max_m"]
NEARBY_M = UNITS["LN"]["max_m"]


def spatial_action(metres: float) -> Action | None:
    """Never round a measured distance before assigning its interval."""
    if type(metres) not in (int, float) or not isfinite(metres) or metres < 0:
        raise ValueError("INVALID_DISTANCE")
    if metres <= ORIGIN_M:
        return "L0"
    return "LN" if metres <= NEARBY_M else None


def canonicalize_actions(actions) -> list[Action]:
    """Project a multiset onto the order pinned by action_costs.json."""
    if isinstance(actions, (str, bytes)):
        raise ValueError("UNKNOWN_ACTION")
    unique = set()
    for item in actions:
        if not isinstance(item, str) or item not in UNITS:
            raise ValueError("UNKNOWN_ACTION")
        unique.add(item)
    return [item for item in FULL_ACTIONS if item in unique]


def cost(actions):
    return sum(UNITS[k]["cost"] for k in canonicalize_actions(actions))
