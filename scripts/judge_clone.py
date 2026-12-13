"""Time an independent Git checkout including dependency acquisition."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from judge import isolate, now, ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cold", action="store_true")
    mode.add_argument("--wheels", type=Path)
    mode.add_argument("--installed", action="store_true")
    args = parser.parse_args()
    path = args.target.resolve()
    wheels = args.wheels.resolve() if args.wheels else None
    isolate()
    start = time.monotonic()
    path.mkdir(parents=True, exist_ok=False)
    repo = path/"repo"
    if args.cold:
        os.environ.update(PIP_NO_CACHE_DIR="1", npm_config_cache=str(path/"npm"),
                          PLAYWRIGHT_BROWSERS_PATH=str(path/"browsers"))
    if args.installed:
        for dep in (".venv", "backend/.venv", "frontend/node_modules"):
            if not (ROOT/dep).is_dir():
                parser.error("需先安装 " + dep)
    events = []

    def step(label, cmd, cwd=ROOT):
        event = dict(stage=label, start=now(), code=1)
        events.append(event)
        before = time.monotonic()
        try:
            event["code"] = subprocess.call(cmd, cwd=cwd)
        finally:
            event.update(seconds=round(time.monotonic()-before, 3), end=now())
            print(event, flush=True)
            report = dict(events=events, wall=round(time.monotonic()-start, 3),
                          mode="cold" if args.cold else "offline" if wheels else "installed")
            (path/"trial.json").write_text(json.dumps(report, indent=2))
        if event["code"]:
            raise SystemExit(event["code"])

    step("clone", ["git", "clone", "--local", "--no-hardlinks", "--quiet", ROOT, repo])
    step("HEAD", ["git", "rev-parse", "HEAD"], repo)
    if args.installed:
        for dep in (".venv", "backend/.venv", "frontend/node_modules"):
            if dep == "frontend/node_modules":
                # Turbopack deliberately ignores modules linked outside the cloned root.
                step("copy frontend", [sys.executable, "-c",
                     "import shutil,sys; shutil.copytree(sys.argv[1],sys.argv[2],symlinks=True,ignore=shutil.ignore_patterns('.cache'))",
                     ROOT/dep, repo/dep])
            elif os.name == "nt":
                os.environ.update(REHEARSAL_SRC=str(ROOT/dep), REHEARSAL_DEST=str(repo/dep))
                step(dep, ["powershell.exe", "-NoProfile", "-Command",
                     "$ErrorActionPreference='Stop';New-Item -ItemType Junction -Path $env:REHEARSAL_DEST -Target $env:REHEARSAL_SRC|Out-Null"])
            else:
                (repo/dep).symlink_to(ROOT/dep, target_is_directory=True)
    clean = [sys.executable, "-c", "import subprocess,sys;v=subprocess.check_output(['git','status','--porcelain']);print(v);sys.exit(bool(v))"]
    step("before", clean, repo)
    cmd = [sys.executable, "-X", "utf8", repo/"scripts/judge.py"]
    if wheels or args.installed:
        cmd += ["--wheels", wheels or path]
    try:
        step("judge", cmd, path)
    finally:
        step("after", clean, repo)
    print("PASS", path, round(time.monotonic()-start, 3))


if __name__ == "__main__":
    main()
