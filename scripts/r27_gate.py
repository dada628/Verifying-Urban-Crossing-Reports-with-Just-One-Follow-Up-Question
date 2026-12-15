"""R27 read-only eligibility checks. Never construct an adapter or log config values."""
import argparse
import ipaddress
import json
import os
import re
import subprocess
import sys
from decimal import Decimal
from urllib.parse import urlsplit

from scripts.fresh_sampling import ROOT, PIN, P, pin_check, FEATURES, LOW, HIGH

ARMS = ("Main", "B1", "B2", "No-Gain-Ranker", "Text-Only")


def remote(value):
    try:
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        if (parsed.scheme != "https" or "." not in host or parsed.username is not None
                or parsed.query or parsed.fragment or parsed.port == 0
                or host.endswith((".invalid", ".local", ".localhost", ".example", ".test"))
                or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host)):
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return True
    except ValueError:
        return False


def present(value):
    return bool(value.strip()) and not re.search(
        r"[<>{}\s]|placeholder|example|your[-_]|changeme|dummy|^test$|^none$", value, re.I)


def config(scope, env, local):
    if scope not in ("m5", "formal"):
        raise ValueError("SCOPE")
    def get(k):
        return env.get(k, "").strip()
    def setting(k):
        return get("R27_" + scope.upper() + "_" + k)
    def amount(k):
        x = setting(k)
        return bool(re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,8})?", x)) and Decimal(x) > 0
    return {
        "LOCAL_ENV": local,
        "AUTHORIZED": setting("AUTHORIZED") == "YES",
        "ONLINE": get("CROSSING_MODEL_MODE") == "online",
        "PROVIDER": present(get("R27_PROVIDER")) and remote(get("OPENAI_BASE_URL")),
        "KEY": present(get("OPENAI_API_KEY")),
        "TEXT_MODEL": present(get("OPENAI_MODEL")),
        "VISION_MODEL": present(get("OPENAI_VISION_MODEL")),
        "CAPABILITIES": {"text", "vision", "json"} <= set(get("R27_CAPABILITIES").split(","))
                        and get("CROSSING_JSON_MODE") == "json_object",
        "REQUEST_LIMIT": bool(re.fullmatch("[1-9][0-9]{0,7}", setting("MAX_REQUESTS"))),
        "FEE_LIMIT": amount("MAX_COST") and amount("MAX_PER_REQUEST")
                     and Decimal(setting("MAX_PER_REQUEST")) <= Decimal(setting("MAX_COST"))
                     and bool(re.fullmatch("[A-Z]{3}", setting("CURRENCY"))),
    }


def local_env():
    files = [f for f in (ROOT / ".env", ROOT / "backend/.env") if f.is_file()]
    env = dict(os.environ)
    if len(files) != 1:
        return env, False
    # Plain values only. Refuse duplicates, interpolation and ambiguous precedence.
    seen = set()
    try:
        for line in files[0].read_text("utf-8-sig").splitlines():
            k, sep, v = line.strip().partition("=")
            k, v = k.strip(), v.strip()
            if not k.startswith(("R27_", "OPENAI_", "CROSSING_")):
                continue
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                v = v[1:-1]
            if not sep or k in seen or "$" in v or env.get(k, v) != v:
                return {}, False
            env[k] = v
            seen.add(k)
    except (OSError, UnicodeError):
        return {}, False
    return env, all(k in seen for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL",
                                       "OPENAI_VISION_MODEL"))


def formal_ready(code, row):
    return (code == 0 and row.get("status") == "PASS" and row.get("protocol") == PIN
            and row.get("complete") is True and row.get("blockers") == []
            and row.get("overlap") == 0 and 25 <= row.get("selected", 0) <= 30
            and all(lo <= row.get("slices", {}).get(k, -1) <= min(hi, row["selected"])
                    for k,lo,hi in zip(FEATURES,LOW,HIGH,strict=True))
            and bool(re.fullmatch("[a-f0-9]{64}", row.get("manifest", ""))))


def inspect(scope):
    env, local = local_env()
    checks = config(scope, env, local)
    result = dict(scope=scope, checks=checks, requests=0, billing=None, read_only=True)
    try:
        pin_check()
        checks["PRODUCTION_PINS"] = True
        result.update(protocol=PIN, pins=len(P["sha256"]))
    except (ValueError, OSError):
        checks["PRODUCTION_PINS"] = False
    if scope == "formal":
        process = subprocess.run([sys.executable, "-X", "utf8", "scripts/verify_holdout_fresh.py"],
                                 cwd=ROOT, capture_output=True)
        try:
            row = json.loads(process.stdout)
        except ValueError:
            row = {}
        checks["SEALED_R26"] = formal_ready(process.returncode, row)
        result.update(exit_r26=process.returncode, selected=row.get("selected"),
                      reasons=[s for s in row.get("blockers", []) if re.fullmatch("[A-Z_]+", s)])
    blockers = [k for k, ok in checks.items() if not ok]
    return dict(result, blockers=blockers, status="BLOCKED" if blockers else "PREREQUISITES_ONLY")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("scope", choices=["m5", "formal"])
    receipt = inspect(parser.parse_args().scope)
    print(json.dumps(receipt, indent=2))
    sys.exit(2 if receipt["blockers"] else 0)
