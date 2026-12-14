"""Offline R25 acceptance. Run with the backend interpreter from the repository root."""
import argparse
import itertools
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app import ranker, t02
from backend.app.offline import replay
from backend.app.schemas import QuestionCandidate, canonical_json
from backend.app.snapshots import Snapshots
from backend.app.t02.gate import competition_drill, observer_drill
from scripts.reprice_r11 import compute
from scripts.verify_r03 import offline

WORK = ["L0", "LN", "T", "R"]
EXPECTED = ["q_crossing_coverage", "q_works_scope", "q_location"]


def save(out, key, data):
    (out / (key + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf8", newline="\n")


def independent(pool, actions, refs):
    result = compute([q.model_dump() for q in pool], actions, refs, matrix_version="matrix-1.0")
    scores, order = ranker.compare(pool, actions, refs)
    assert [s.model_dump(mode="json") for s in scores] == result["scores"]
    assert order == result["order"] and result["full_actions"] == WORK and result["total_cost"] == 4
    return result


def figure(out):
    raw = subprocess.check_output([sys.executable, "-I", "-X", "utf8", "scripts/paper_replay.py", "--probe"],
                                  cwd=ROOT)
    (out / "probe.json").write_bytes(raw)
    probe = json.loads(raw)
    assert probe["counts"] == {"len4_valid": 48, "len5_valid": 480, "omissions_rejected": 127}
    assert (probe["alias_check"], probe["alias_state"], probe["alias_winner"]) == (
        "RESERVED_DIAGNOSTIC_ID", "WAIT", None)
    trial = replay(observer_drill(Snapshots()))
    assert trial.review.input_fingerprint == probe["input_fingerprint"]
    q, control = trial.candidate, ranker.date_control(["o1"])
    seen = set()
    for actions, first, status in probe["rows"]:
        assert status == "valid" and first in (q.question_id, control.question_id)
        pool = [q, control] if first == q.question_id else [control, q]
        check = independent(pool, actions, ["o1"])
        assert check["order"] == ["q_location"]
        seen.add((tuple(actions), first))
    assert len(seen) == len(probe["rows"]) == 528
    print("PASS Fig.5", probe["counts"], "independent full matrix comparisons", len(seen))
    return probe["counts"]


def reject_masks(out, pool, payload):
    rows = []
    for q in pool:
        for mask in range(1, 128):
            change = dict(informative_branches=[x for j,x in enumerate(q.informative_branches) if not mask >> j & 1],
                          fallback_branches=[x for j,x in enumerate(q.fallback_branches, 2) if not mask >> j & 1])
            bad = q.model_copy(update=change)
            body = canonical_json(dict(note_id=payload["note_id"], candidates=[bad.model_dump()]))
            accepted, checks = t02.validate(body, payload)
            assert not accepted and checks[0].code == "MISSING_REQUIRED_BRANCH", (q.question_id, mask, checks)
            try:
                ranker.compare([bad], WORK, ["o1","o2"])
            except ValueError as exc:
                assert str(exc).startswith("MISSING_REQUIRED_BRANCH")
                rows.append(dict(id=q.question_id, mask=mask, t02=checks[0].code, ranking=str(exc)))
            else:
                raise AssertionError((q.question_id, mask))
    save(out, "rejections", rows)
    assert len(rows) == 381
    print("PASS T02 and ranker both rejected 3 x 127 masks")
    return len(rows)


def competition(out):
    review = competition_drill()
    audit = {}
    p = replay(review, audit=audit)
    receipt, ranking = audit["t02"], audit["plan"]["ranking"]
    pool = [QuestionCandidate.model_validate(row) for row in receipt["candidates"]]
    assert sorted(q.question_id for q in pool) == sorted(EXPECTED)
    assert ranking["order"] == EXPECTED and not ranking["diagnostic"]
    assert ranking["winner"] == p.decision.question_id == p.handoff.question.question_id == EXPECTED[0]
    assert p.decision.pending_actions == WORK and not review.asked_count and not receipt["sent"]
    save(out, "competition", dict(review=review.model_dump(mode="json"), receipt=receipt, ranking=ranking, plan=audit["plan"],
         decision=p.decision.model_dump(mode="json"), handoff=p.handoff.model_dump(mode="json")))
    payload, _ = t02.messages(t02.AnswerabilityGate.check(review, p.extraction, "CONTINUE"), p.extraction)
    rejected = reject_masks(out, pool, payload)
    orders = []
    for seq in itertools.permutations(pool):
        raw = canonical_json(dict(note_id=review.note_id, candidates=[q.model_dump() for q in seq]))
        run = {}
        with patch.object(t02, "fixture", return_value=raw):
            item = replay(review, audit=run)
        actual = run["plan"]["ranking"]
        assert run["t02"]["fixture_calls"] == 1 and not run["t02"]["network_calls"]
        assert item.handoff.question == p.handoff.question and item.decision.pending_actions == WORK
        check = independent(seq, WORK, ["o1","o2"])
        assert actual["scores"] == ranking["scores"] == check["scores"]
        assert actual["order"] == check["order"] == EXPECTED
        orders.append(dict(input=[q.question_id for q in seq], candidate_hash=actual["candidate_hash"],
                           order=actual["order"], winner=actual["winner"]))
    assert len({row["candidate_hash"] for row in orders}) == 6
    save(out, "orders", orders)
    print("PASS six T02 permutations", EXPECTED, "one unsent draft, cost 4, zero network")
    return dict(rejected=rejected, permutations=len(orders), order=EXPECTED, source=ranking["source_tag"])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    output = ap.parse_args().out
    output.mkdir(exist_ok=False, parents=True)
    sys.addaudithook(offline)
    save(output, "summary", dict(figure=figure(output), competition=competition(output)))
