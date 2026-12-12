"""Precommitted sampling policy. Draw only after all nine production views are evaluated."""
from random import Random

BASELINE = "910dbca8c97ce79c7b2dbd45233c51f9c4c7aa82"
SEED = int(BASELINE[:16], 16)


def draw(summary):
    random = Random(SEED)
    selected = {}
    for state in ("ASK", "WAIT"):
        pool = sorted(row["case"] for row in summary if row["state"] == state)
        selected[state] = dict(pool=pool, selected=random.choice(pool))
    return dict(baseline=BASELINE, seed_hex=BASELINE[:16], seed_decimal=str(SEED),
                algorithm="CPython random.Random(seed), sorted case keys, choice ASK then WAIT, no redraw",
                samples=selected)
