"""One run, one clock and one JSON repair ticket. No provider response is logged."""
import json
import os
import socket
from contextvars import ContextVar
from http.client import HTTPConnection, HTTPException
from threading import Event, RLock
from time import monotonic, perf_counter
from typing import Literal
from dataclasses import dataclass
from urllib.parse import urlsplit

from pydantic import Field

from .schemas import canonical_json, sha256_json
from .schemas.common import Contract

current = ContextVar("adapter", default=None)


@dataclass(frozen=True)
class Capabilities:
    text: bool
    vision: bool
    json_object: bool

    @classmethod
    def configured(cls):
        return cls(bool(os.getenv("OPENAI_MODEL")), bool(os.getenv("OPENAI_VISION_MODEL")),
                   os.getenv("CROSSING_JSON_MODE", "json_object") != "prompt")


class Attempt(Contract):
    task: Literal["T01", "T05", "T02", "T03", "B2"]
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    remaining_ms: int = Field(ge=0, le=8000)
    repair: bool
    outcome: Literal["RECEIVED", "FORMAT_ERROR", "MODEL_TIMEOUT", "MODEL_FAILURE",
                     "MODEL_INVALID_OUTPUT_EXHAUSTED", "CASE_SWITCH_CANCELLED"]


class ModelAdapter:
    def __init__(self, route="", clock=monotonic, *, reserve=None, max_tokens=None):
        self.route, self.clock = route, clock
        self.reserve, self.max_tokens = reserve, max_tokens
        self.usage = []
        self.capabilities = Capabilities.configured()
        self.timer = perf_counter if clock is monotonic else clock
        self.requested = os.getenv("CROSSING_MODEL_MODE") == "online"
        if os.getenv("CROSSING_CUSTOM_ONLY") == "YES" and route != "custom":
            self.requested = False
        self.missing = self.requested and not os.getenv("OPENAI_API_KEY", "").strip()
        self.live = self.requested and not self.missing
        self.scope = self.start = self.connection = None
        self.cancelled = Event()
        self.lock = RLock()
        self.committed = self.repaired = False
        self.calls = []
        self.task = "T01"
        self.until = None

    @property
    def mode(self):
        if not self.live:
            return "missing_key" if self.missing else "offline"
        return "local" if urlsplit(os.getenv("OPENAI_BASE_URL", "")).hostname in (
            "localhost", "127.0.0.1", "::1") else "online"

    def guard(self, run, review):
        if self.cancelled.is_set() or self.scope != (
                run, review.note_id, review.cutoff_utc, review.input_fingerprint):
            raise ValueError("CASE_SWITCH_CANCELLED")

    def cancel(self):
        with self.lock:
            if self.committed:
                return False
            self.cancelled.set()
            self.interrupt()
            return True

    def interrupt(self):
        sock = getattr(self.connection, "sock", None)
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def begin(self, stage):
        self.task = "T02" if stage == "rank" else stage
        if self.start is None:
            self.epoch = self.timer()
            self.start = self.clock()
        self.until = self.start + 8
        if stage == "T05":
            self.until = min(self.until, self.clock() + 3)

    def advance(self, steps):
        token = current.set(self)
        try:
            return next(steps)
        finally:
            current.reset(token)

    def check(self, until):
        if self.cancelled.is_set():
            raise ValueError("CASE_SWITCH_CANCELLED")
        remaining = until - self.clock()
        if remaining <= 0:
            raise TimeoutError
        return remaining

    def complete(self, model, prompt, log, timeout, tls):
        from .t01.validation import strict_object
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if key and not model and self.start is not None:
            raise ValueError("MODEL_NOT_CONFIGURED")
        if not key or not model:
            raise ValueError("MISSING_MODEL_CONFIG")
        ep = urlsplit(os.getenv("OPENAI_BASE_URL", ""))
        local = ep.hostname in ("127.0.0.1", "::1", "localhost")
        if (not ep.hostname or ep.hostname == "example.invalid" or ep.username is not None
                or ep.query or ep.fragment or not (ep.scheme == "https" or local and ep.scheme == "http")):
            raise ValueError("INVALID_ENDPOINT")
        # Legacy one-shot callers supply their own cap and validate their own output.
        bound = self.start is not None
        if not bound:
            self.begin("T01")
        task = self.task
        until = min(self.until, self.clock() + timeout)
        repair = False
        while True:
            self.check(until)
            body = dict(model=model, messages=prompt, temperature=0)
            if self.max_tokens is not None:
                body["max_tokens"] = self.max_tokens
            if self.capabilities.json_object:
                body["response_format"] = {"type": "json_object"}
            log.update(provider_host=ep.hostname, request_hash=sha256_json(body))
            if self.reserve:
                self.reserve(self.check(until))
                self.check(until)
            transport = HTTPConnection if ep.scheme == "http" else tls
            conn = transport(ep.hostname, ep.port, timeout=self.check(until) if bound else timeout)
            started = self.timer()
            record = Attempt(task=task, start_ms=max(0, round((started-self.epoch)*1000)),
                             end_ms=0, remaining_ms=min(3000 if task == "T05" else 8000,round(self.check(until)*1000)),
                             repair=repair, outcome="MODEL_FAILURE")
            with self.lock:
                self.check(until)
                self.connection = conn
                self.calls.append(record)
                self.usage.append(None)
                log.update(transport_attempted=True, requests=log.get("requests", 0)+1)
            try:
                conn.request("POST", ep.path.rstrip("/") + "/chat/completions",
                             canonical_json(body).encode(),
                             {"Content-Type": "application/json", "Authorization": "Bearer " + key})
                self.check(until)
                response = conn.getresponse()
                log["http_status"] = response.status
                if response.status != 200:
                    raise ValueError("MODEL_HTTP_ERROR")
                raw = response.read(65537)
                self.check(until)
                reply = strict_object(raw.decode())
                usage = reply.get("usage")
                if isinstance(usage, dict):
                    count = usage.get("total_tokens")
                    if type(count) is int and 0 <= count <= 10**8:
                        self.usage[-1] = count
                choice = reply["choices"][0]
                if choice.get("finish_reason") != "stop":
                    raise ValueError("INCOMPLETE_RESPONSE")
                content = choice["message"]["content"]
                if bound:
                    json.loads(content)
                self.check(until)
                record.outcome = "RECEIVED"
                return content
            except (json.JSONDecodeError, UnicodeDecodeError):
                if not bound:
                    raise
                if self.repaired:
                    record.outcome = "MODEL_INVALID_OUTPUT_EXHAUSTED"
                    raise ValueError(record.outcome) from None
                self.repaired = repair = True
                record.outcome = "FORMAT_ERROR"
                prompt = [dict(prompt[0], content=prompt[0]["content"] +
                               "\n仅修复 JSON 格式。使用同一输入，按原契约返回一个对象。"), *prompt[1:]]
            except TimeoutError:
                record.outcome = "MODEL_TIMEOUT"
                raise
            except (HTTPException, OSError, TypeError, IndexError, KeyError, AttributeError):
                raise ValueError("MODEL_FAILURE") from None
            finally:
                conn.close()
                with self.lock:
                    if self.connection is conn:
                        self.connection = None
                    if self.cancelled.is_set():
                        record.outcome = "CASE_SWITCH_CANCELLED"
                    elif self.clock() >= until:
                        record.outcome = "MODEL_TIMEOUT"
                    record.end_ms = round((self.timer()-self.epoch)*1000)

    def receipts(self):
        """Publish only when the owning stage has ended, including a timed-out join."""
        with self.lock:
            rows = []
            for attempt in self.calls:
                if attempt.task != self.task:
                    continue
                row = attempt.model_copy()
                # A worker can still hold its socket when the stage has already
                # stopped waiting. The transport's finally block also holds lock.
                pending = self.connection is not None and attempt is self.calls[-1]
                expired = row.outcome == "MODEL_FAILURE" and self.clock() >= self.until
                if not row.end_ms and (pending or expired):
                    self.interrupt()
                    row.end_ms = round((self.timer()-self.epoch)*1000)
                    row.outcome = "CASE_SWITCH_CANCELLED" if self.cancelled.is_set() else "MODEL_TIMEOUT"
                rows.append(row)
            return rows
