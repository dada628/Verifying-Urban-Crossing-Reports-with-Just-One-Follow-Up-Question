"""Run only offline suites, serializing browser owners. Logs are private until scrubbed."""
from pathlib import Path
import subprocess
import time
import json
from datetime import datetime, timezone
import sys
from judge import isolate, ROOT

OUT = ROOT/"artifacts/r24raw"
BACK = "backend/.venv/Scripts/python.exe"
WEB = ".venv/Scripts/python.exe"
PY = sys.executable


def execute(name, *cmd):
    path = OUT/(name+".log")
    start = time.monotonic()
    begin = datetime.now(timezone.utc).isoformat()
    print("START",name,begin,flush=True)
    with path.open("xb") as stream:
        result = subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT)
    record = dict(command=list(cmd),start=begin,end=datetime.now(timezone.utc).isoformat(),
                  wall=round(time.monotonic()-start,3),code=result.returncode)
    (OUT/(name+".json")).write_text(json.dumps(record,ensure_ascii=False),encoding="utf8")
    print("END",name,record["wall"],record["code"],flush=True)
    return result.returncode


def run():
    isolate()
    OUT.mkdir(parents=True,exist_ok=True)
    codes=[]
    for mode,args in (("cold",["--cold"]),("cache",["--wheels","artifacts/r23-wheels"]),("installed",["--installed"])):
        codes.append(execute(mode,PY,"-X","utf8","scripts/judge_clone.py","artifacts/R24 "+mode,*args))
    codes.append(execute("verify",PY,"scripts/check_judge_run.py",*["artifacts/R24 "+k for k in ("cold","cache","installed")]))
    codes.append(execute("unpack",PY,"-m","zipfile","-e","artifacts/R23-offline.zip","artifacts/R24 zip"))
    if not codes[-1]:
        codes.append(execute("rehearsal",PY,"-X","utf8","artifacts/R24 zip/scripts/judge.py","--wheels","artifacts/r23-wheels"))
    codes.append(execute("history",WEB,"-X","utf8","scripts/verify_replay.py","--m5","--mode","offline",
                         "--git-export","--faults","--history","--out","artifacts/R24-history"))
    codes.append(execute("probe",WEB,"-X","utf8","scripts/probe_judge.py"))
    return int(any(codes))


if __name__=="__main__":
    sys.exit(run())
