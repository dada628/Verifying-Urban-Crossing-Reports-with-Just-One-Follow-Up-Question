"""Local workbench health and SQLite audit baseline."""

import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict

DATABASE = Path(__file__).resolve().parent / "audit.sqlite3"


@asynccontextmanager
async def lifespan(app: FastAPI):
    with closing(sqlite3.connect(DATABASE)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY,
                occurred_at_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
                event TEXT NOT NULL
            )
        """)
        connection.execute("INSERT INTO audit_events (event) VALUES (?)", ("service_started",))
    yield


app = FastAPI(title="只补问一句", lifespan=lifespan)


class Health(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    status: Literal["ok"]
    database: Literal["sqlite"]


@app.get("/api/health")
def health() -> Health:
    try:
        with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True, timeout=1)) as connection:
            connection.execute("SELECT id FROM audit_events ORDER BY id DESC LIMIT 1").fetchone()
    except sqlite3.Error as error:
        raise HTTPException(status_code=503, detail="审计库不可用") from error
    return Health(status="ok", database="sqlite")
