"""Scorer-side cross-strategy join. No model-side evidence or reference mutations."""
from backend.evaluation.pairing import classify
from scripts.r27_gate import ARMS


def cohorts(locked, observations, certified):
    if set(locked) != set(ARMS):
        raise ValueError("LANES")
    counts, all_events = {}, set(observations)
    eligible = []
    for arm in ARMS:
        if set(locked[arm]) != all_events:
            raise ValueError("MISSING_EVENT")
        acc = {}
        joint = set()
        for event, (fingerprint, target, comment) in observations.items():
            question, pair = locked[arm][event]
            code = classify(pair, event=event, fingerprint=fingerprint, question=question,
                            target=target, comment=comment, certified=certified)
            acc.setdefault(code, []).append(event)
            if code == "MATCHED":
                joint.add((event, fingerprint, target, comment))
        counts[arm] = acc
        eligible.append(joint)
    return counts, set.intersection(*eligible)
