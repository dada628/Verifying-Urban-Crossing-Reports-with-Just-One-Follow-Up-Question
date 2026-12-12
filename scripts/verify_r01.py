"""Probe both running local services and the initial server-rendered case."""

import json
import sqlite3
from contextlib import closing
from html import unescape
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def get(url: str) -> str:
    with urlopen(url, timeout=15) as response:
        print(f"GET {url} -> {response.status}")
        if response.status != 200 or response.url != url:
            raise RuntimeError("Unexpected HTTP status or redirect")
        return response.read().decode("utf-8")


def main():
    health = get("http://127.0.0.1:8000/api/health")
    print(health)
    if json.loads(health) != {"status": "ok", "database": "sqlite"}:
        raise RuntimeError("Unexpected health response")

    database = ROOT / "backend/audit.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        started = db.execute(
            "SELECT occurred_at_utc FROM audit_events WHERE event = ? ORDER BY id DESC LIMIT 1",
            ("service_started",),
        ).fetchone()
        if not started:
            raise RuntimeError("Missing persistent startup event")
        print("SQLite service_started", started[0])

    page = unescape(get("http://127.0.0.1:3000/"))
    fixture = ROOT / "fixtures/replay/4927158-A.json"
    case = json.loads(fixture.read_bytes())
    required = ['data-note-id="4927158"', 'aria-current="true"', '2026-09-23T09:34:44Z']
    required.extend(segment["text"] for segment in case["allowed_segments"])
    for value in required:
        if value not in page:
            raise RuntimeError(f"Missing default-case content: {value}")
    forbidden = ("限行", "方向", "无障碍", "标签争议", "Cringle", "Moat Street",
                 "road work", "temporary pedestrian paths", "eventually become")
    for value in forbidden:
        if value in page:
            raise RuntimeError(f"Out-of-scope or future content: {value}")
    print("PASS #4927158 A | 2 visible segments | scope and future-text checks")


if __name__ == "__main__":
    main()
