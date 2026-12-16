"""Offline jury rehearsal. Bootstrap uses only the Python standard library."""
import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BIN = "Scripts/python.exe" if os.name == "nt" else "bin/python"
BACK, WEB = ROOT/"backend/.venv"/BIN, ROOT/".venv"/BIN
FRONT = ROOT/"frontend"
LOCKS = ("backend/requirements.lock", "backend/requirements-test.lock", "scripts/browser.lock",
         "frontend/package.json", "frontend/package-lock.json", "backend/requirements-workbench.lock",
         "backend/requirements-workbench-test.lock")


def isolate():
    for name in list(os.environ):
        if name.upper().startswith(("OPENAI_", "CROSSING_", "PYTHONPATH", "PYTHONOPTIMIZE", "NODE_OPTIONS")):
            del os.environ[name]
    os.environ.update(CROSSING_MODEL_MODE="offline", NEXT_TELEMETRY_DISABLED="1",
                      PYTHONUTF8="1", PYTHONUNBUFFERED="1", NO_PROXY="127.0.0.1,localhost",
                      PLAYWRIGHT_NODEJS_PATH=shutil.which("node") or "node")
    os.chdir(ROOT)


def ports():
    for port in (3000, 8000):
        with socket.socket() as s:
            if os.name == "nt":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind(("127.0.0.1", port))
            except OSError as e:
                raise RuntimeError(f"端口 {port} 被占用，请先结束上次演练。未终止其他进程") from e


def run(*cmd, cwd=ROOT):
    subprocess.run(cmd, cwd=cwd, check=True)


def precheck():
    if sys.version_info[:2] != (3, 12) or not __debug__:
        raise RuntimeError("请用 Python 3.12（不要使用 -O）")
    for tool, major in (("node", "24"), ("npm.cmd" if os.name == "nt" else "npm", "11")):
        exe = shutil.which(tool)
        if not exe:
            raise RuntimeError("缺少 " + tool)
        version = subprocess.check_output([exe, "--version"], text=True).strip()
        print(tool, version)
        if version.lstrip("v").split(".")[0] != major:
            raise RuntimeError(f"使用 {tool} {major}.x")
    for base in (ROOT, FRONT, ROOT/"backend"):
        if any(f.is_file() and f.name != ".env.example" for f in base.glob(".env*")):
            raise RuntimeError("发现环境文件。为避免 Next 自动读取，请在干净 Git 副本中复跑")
    manifest = json.loads((ROOT/"scripts/judge-lock.json").read_text())
    if set(manifest) != set(LOCKS):
        raise RuntimeError("依赖锁列表不完整")
    for name, digest in manifest.items():
        if hashlib.sha256((ROOT/name).read_bytes().replace(b"\r\n", b"\n")).hexdigest() != digest:
            raise RuntimeError("依赖锁变动，请核对 Git 版本 " + name)
    ports()


def dependencies(py, lock, args):
    if not py.exists():
        target = py.parents[1]
        if target.exists():
            raise RuntimeError("虚拟环境不完整，请换干净目录 " + str(target))
        run(sys.executable, "-m", "venv", target)
    # scripts/dev creates a runtime-only environment. Reconcile test pins even then.
    source = ["--no-index", "--find-links", args.wheels] if args.wheels else []
    run(py, "-m", "pip", "install", "--disable-pip-version-check", "--only-binary=:all:",
        "--timeout", "12", "--retries", "1", *source, "-r", lock)
    run(py, "-m", "pip", "check", "--disable-pip-version-check")
    run(py, "-c", """from importlib.metadata import version
from pathlib import Path
import sys
assert sys.version_info[:2]==(3,12)
def check(path):
    for line in path.read_text().splitlines():
        if line.startswith('-r '):
            check(path.parent/line[3:])
        elif '==' in line and ('win32' not in line or sys.platform=='win32'):
            name,pin=line.split(';')[0].strip().split('==')
            assert version(name)==pin, (name,version(name),pin)
check(Path(sys.argv[1]))""", lock)


def frontend(args):
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not (FRONT/"node_modules").exists():
        run(npm, "ci", "--no-audit", "--no-fund", "--fetch-retries=1",
            *(["--offline"] if args.wheels else []), cwd=FRONT)
    run(npm, "ls", "--depth=0", cwd=FRONT)
    packages = json.loads((FRONT/"package-lock.json").read_text())["packages"]
    for key in ("dependencies", "devDependencies"):
        for name in packages[""][key]:
            rel = "node_modules/" + name
            if json.loads((FRONT/rel/"package.json").read_text())["version"] != packages[rel]["version"]:
                raise RuntimeError("前端依赖版本不符 " + name)


def workbench(out, serve):
    from r20 import browser_run, services, sync_playwright
    with services("offline") as db:
        with build_opener(ProxyHandler({})).open("http://127.0.0.1:3000", timeout=15) as res:
            if res.status != 200:
                raise RuntimeError("前端健康检查失败")
        print("READY http://127.0.0.1:3000  offline / 临时 SQLite", flush=True)
        if serve:
            print("Ctrl+C 结束演练", flush=True)
            while True:
                time.sleep(1)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                cases = ["4927158", "5598799", "5598799-drill", "CN-01"]
                for width in (1440, 390):
                    rows = browser_run(browser, db, "offline", cases, width, out, {})
                    if len(rows) != len(cases) or any(r["status"] != "PASS" for r in rows):
                        raise RuntimeError(f"浏览器 {width} 验收失败，请查 receipt.json")
            finally:
                browser.close()


def now():
    return datetime.now(timezone.utc).isoformat()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wheels", type=Path, help="离线 wheel 目录，须同时具备 npm 与浏览器缓存")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.wheels:
        args.wheels = args.wheels.resolve(strict=True)
    isolate()
    if args.worker:
        workbench(args.worker, args.serve)
        return 0
    start = time.monotonic()
    out = ROOT/"artifacts"/("judge-"+uuid4().hex[:10])
    out.mkdir(parents=True)
    print("OUTPUT", out, sys.version, flush=True)
    steps = []

    def step(name, func, *params):
        item = dict(stage=name, start=now(), code=1)
        steps.append(item)
        t = time.monotonic()
        try:
            func(*params)
            item["code"] = 0
        except subprocess.CalledProcessError as exc:
            item["code"] = exc.returncode
            raise
        except KeyboardInterrupt:
            item["code"] = 130
            raise
        finally:
            item.update(end=now(), seconds=round(time.monotonic()-t, 3))
            record = dict(steps=steps, seconds=round(time.monotonic()-start, 3), mode="offline")
            (out/"timing.json").write_text(json.dumps(record, indent=2), encoding="utf8")
            print(item, flush=True)

    try:
        step("environment", precheck)
        step("backend", dependencies, BACK, LOCKS[-1], args)
        step("playwright", dependencies, WEB, LOCKS[2], args)
        step("npm", frontend, args)
        if not args.wheels and not args.serve:
            step("chromium", run, WEB, "-m", "playwright", "install", "chromium")
        step("build", run, shutil.which("npm.cmd" if os.name == "nt" else "npm"), "--prefix", FRONT, "run", "build")
        step("serve" if args.serve else "workbench", run, WEB, Path(__file__).resolve(),
             "--worker", out, *(["--serve"] if args.serve else []))
        step("release", ports)
        step("A-B", run, BACK, "scripts/verify_replay.py", "--case", "4927158")
        step("rules", run, BACK, "-m", "scripts.verify_r12", "--out", out/"rules")
        step("development", run, BACK, "-m", "scripts.verify_r21", "--out", out/"dev")
        step("read-only", run, BACK, "scripts/check_r22.py", "docs/开发记录/24轮/第22轮/开发验证")
    except KeyboardInterrupt:
        print("已中断。请确认端口释放后重新启动")
        return 130
    except Exception as e:
        print("FAIL", steps[-1]["stage"], str(e), "请查 README 排障，保留本次日志，换干净副本重试")
        return 1
    print("PASS offline", round(time.monotonic()-start, 3), "seconds", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
