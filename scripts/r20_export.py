"""Fresh tracked sources, offline locked front-end install and reused Python environments."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4
from zipfile import ZipFile


def exported(out,args):
    root=Path.cwd()
    commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    workspace=root/"artifacts"/("workbench-m1-r20-"+uuid4().hex[:10])
    workspace.mkdir(parents=True)
    print("EXPORT",commit,workspace,flush=True)
    (out/"commit.txt").write_text(commit+"\n",encoding="ascii")
    archive=workspace.with_suffix(".zip")
    subprocess.run(["git","archive",commit,"-o",archive],check=True)
    with ZipFile(archive) as files:
        files.extractall(workspace)
    for rel in (".venv","backend/.venv"):
        path=workspace/rel
        if os.name=="nt":
            subprocess.run(["powershell.exe","-NoProfile","-Command",
                "New-Item -ItemType Junction -Path $env:R20_LINK -Target $env:R20_TARGET | Out-Null; if (!$?) { exit 1 }"],
                check=True,env=dict(os.environ,R20_LINK=str(path),R20_TARGET=str(root/rel)))
        else:
            path.symlink_to(root/rel,target_is_directory=True)
    env={k:v for k,v in os.environ.items() if not k.startswith(("OPENAI_","CROSSING_MODEL_","PYTHONPATH"))}
    env.update(NEXT_TELEMETRY_DISABLED="1",PYTHONUNBUFFERED="1")
    def run(*cmd):
        print("RUN",*cmd,flush=True)
        subprocess.run(cmd,cwd=workspace,env=env,check=True)
    npm=shutil.which("npm.cmd" if os.name=="nt" else "npm")
    run(npm,"--prefix","frontend","ci","--offline","--no-audit","--no-fund")
    py=workspace/("backend/.venv/Scripts/python.exe" if os.name=="nt" else "backend/.venv/bin/python")
    run(py,"-m","scripts.sync_contracts","--check")
    run(npm,"--prefix","frontend","run","typecheck")
    run(py,"-m","pytest","-q","backend/tests","--tb=short")
    flags=["--m5","--mode",args.mode,"--seed",str(args.seed),"--out",out/"receipts"]
    if args.case:
        flags+=["--case",args.case]
    if args.width:
        flags+=["--width",str(args.width)]
    if args.faults:
        flags+=["--faults"]
    rc=subprocess.run([sys.executable,"-X","utf8","scripts/verify_replay.py",*flags],cwd=workspace,
                      env={k:v for k,v in os.environ.items() if k!="PYTHONPATH"}).returncode
    if args.history:
        run(sys.executable,"-X","utf8","scripts/r20_export.py")
    return rc


if __name__=="__main__":
    from verify_r17 import local_server,ROOT
    assert __debug__ and ROOT.name.startswith("workbench-m1-r20-") and not (ROOT/".git").exists()
    from r20 import require_ports
    require_ports()
    # Legacy scripts assume backend/audit.sqlite3, so keep them inside this disposable export.
    with local_server():
        for tag in ["r05","r06","r09","r10","r11","r12","r13","r14","r15","r16","m1","r07","r08"]:
            extra=["--export",str(ROOT)] if tag in ("m1","r07","r08") else []
            print("RUN",tag,flush=True)
            subprocess.run([sys.executable,"-X","utf8","scripts/browser_"+tag+".py",*extra],check=True)
        for tag in ("r17","r18"):
            print("RUN",tag,flush=True)
            subprocess.run([sys.executable,"-X","utf8","scripts/verify_"+tag+".py"],check=True)
    print("PASS serial R04-R18")
