"""Compare frozen revisions in temporary trees. No remote, live model or external write."""
from collections import Counter
from hashlib import sha256
from io import BytesIO
from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

REVISIONS = ("f8b1f28", "d555b6c", "21a623d")


def probe():
    sys.path.insert(0, str(Path.cwd()))
    from backend.app import ranker, t02
    from backend.app.schemas import canonical_json
    from backend.app.snapshots import Snapshots
    from backend.app.offline import replay
    from backend.app.t02.gate import observer_drill
    from unittest.mock import patch
    public = replay(Snapshots().initial(5598799))
    sample = replay(observer_drill(Snapshots()))
    candidate = sample.candidate
    location = candidate.question_id
    source = canonical_json(candidate.model_dump())
    if not (location == "q_location" and public.decision.question_id is None):
        raise RuntimeError("Reproduction mismatch: check 29")
    date = ranker.date_control(["o1"])
    full = ["L0","LN","T","R"]
    ordered = []
    totals = Counter()
    for length in (4,5):
        for seq in product(full, repeat=length):
            if set(seq) != set(full):
                continue
            for questions in ((candidate,date),(date,candidate)):
                try:
                    scores,order = ranker.compare(questions,list(seq),["o1"])
                except ValueError as error:
                    if "MatrixRow" not in str(error):
                        raise
                    outcome = "MatrixRow"
                else:
                    if not (order == [location]):
                        raise RuntimeError("Reproduction mismatch: check 46")
                    if not ({s.question_id:s.min_informative_gain for s in scores} == {location:1,"q_date":0}):
                        raise RuntimeError("Reproduction mismatch: check 47")
                    for s in scores:
                        for row in s.branch_matrix:
                            positive = row.branch_id in {"LOCATED","BOUNDED_NEGATIVE"}
                            expected = set(full) - ({"LN"} if positive else set())
                            if not (set(row.remaining_actions) == expected):
                                raise RuntimeError("Reproduction mismatch: check 52")
                            if not (len(row.remaining_actions)==len(expected)==row.remaining_cost):
                                raise RuntimeError("Reproduction mismatch: check 53")
                            if not (row.gain == int(positive)):
                                raise RuntimeError("Reproduction mismatch: check 54")
                    outcome = "valid"
                # Hypothesis derived from the R12 matrix contract, checked per input.
                if "--order-test" in sys.argv:
                    first=list(dict.fromkeys(seq))
                    if not ((outcome=="valid") == (first==full)):
                        raise RuntimeError("Reproduction mismatch: check 59")
                totals[f"len{length}_{outcome}"] += 1
                ordered.append([seq,questions[0].question_id,outcome])
    info,other = candidate.informative_branches,candidate.fallback_branches
    if not (len(info)==2 and len(other)==5):
        raise RuntimeError("Reproduction mismatch: check 63")
    for mask in range(1,128):
        change = dict(informative_branches=[b for j,b in enumerate(info) if not (mask >> j & 1)],
                      fallback_branches=[b for j,b in enumerate(other,2) if not (mask >> j & 1)])
        try:
            ranker.compare([candidate.model_copy(update=change)],full,["o1"])
        except ValueError as error:
            if "MISSING_REQUIRED_BRANCH" not in str(error):
                raise
            totals["omissions_rejected"]+=1
        else:
            raise AssertionError(mask)
    bad = dict(candidate.model_dump(),question_id="q_date")
    audit = {}
    with patch.object(t02,"fixture",lambda _:canonical_json(dict(note_id=sample.review.note_id,candidates=[bad]))):
        injected = replay(sample.review,audit=audit)
    print(json.dumps(dict(input_fingerprint=sample.review.input_fingerprint,
              candidate_sha256=sha256(source.encode()).hexdigest(),counts=totals,
              alias_state=injected.handoff.state,alias_winner=injected.decision.question_id,
              alias_check=audit["t02"]["checks"][0].get("code"),rows=ordered)))


def main():
    path=Path(__file__).resolve()
    root=path.parents[1]
    out=Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=False)
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(("OPENAI_","CROSSING_","PYTHON"))}
    summaries=[]
    for ref in REVISIONS:
        with TemporaryDirectory() as temp:
            raw=subprocess.check_output(["git","archive","--format=zip",ref,"--",
                                         "backend","scripts","fixtures","rules"],cwd=root)
            with ZipFile(BytesIO(raw)) as z:
                z.extractall(temp)
            args=[sys.executable,"-I","-X","utf8",str(path),"--probe"]
            if not __debug__:
                args.insert(1,"-O")
            if ref==REVISIONS[-1]:
                args.append("--order-test")
            result=subprocess.check_output(args,cwd=temp,env=env)
            obj=json.loads(result)
            (out/(ref+".json")).write_bytes(result)
            del obj["rows"]
            obj.update(rev=ref,evidence_sha256=sha256(result).hexdigest())
            summaries.append(obj)
            print(ref,obj["counts"],obj["alias_state"],obj["alias_check"])
    for key in ("input_fingerprint","candidate_sha256"):
        if not (len({o[key] for o in summaries})==1):
            raise RuntimeError("Reproduction mismatch: check 109")
    for i,item in enumerate(summaries):
        target = [(48,0,0,480),(48,0,480,0),(2,46,20,460)][i]
        keys = ["len4_valid","len4_MatrixRow","len5_valid","len5_MatrixRow"]
        counts = item["counts"]
        if tuple(counts.get(k,0) for k in keys)!=target or counts["omissions_rejected"]!=127:
            raise RuntimeError("The replay differs from the archived measurements")
        expected = ("ASK","q_date","ACCEPTED") if i==0 else ("WAIT",None,"RESERVED_DIAGNOSTIC_ID")
        if tuple(item[k] for k in ("alias_state","alias_winner","alias_check"))!=expected:
            raise RuntimeError("Diagnostic alias result differs")
    (out/"summary.json").write_text(json.dumps(summaries,indent=2),encoding="utf8")


if __name__ == "__main__":
    if len(sys.argv)<2:
        raise SystemExit("Usage: python scripts/paper_replay.py NEW_OUTPUT_DIRECTORY")
    if sys.argv[1] == "--probe":
        probe()
    else:
        main()
