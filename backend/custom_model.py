"""Per-submission consent and metering for the shared T01/T05 transport."""
import asyncio
from contextlib import closing
from decimal import Decimal
from http.client import HTTPSConnection
import os
import re
import sqlite3
from urllib.parse import urlsplit

from backend.app import t01, t05
from backend.app.model_adapter import ModelAdapter
from backend.app.routing import preflight
from backend.app.t01.validation import merge
from backend.app.validator import Rejected, text_input, visual_input
from backend.custom_input import clean_jpeg, Invalid


def eligibility(env):
    def field(name):
        return env.get("CROSSING_CUSTOM_"+name, "")
    if env.get("CROSSING_MODEL_MODE") != "online":
        return "OFFLINE_SELECTED"
    if not env.get("OPENAI_API_KEY", "").strip():
        return "MODEL_KEY_MISSING"
    if field("AUTHORIZED") != "YES":
        return "NOT_AUTHORIZED"
    try:
        ep = urlsplit(env.get("OPENAI_BASE_URL",""))
        local = ep.hostname in ("localhost","127.0.0.1","::1")
        if (not ep.hostname or ep.username is not None or ep.query or ep.fragment or ep.port == 0
                or not (ep.scheme=="https" or local and ep.scheme=="http")
                or ep.hostname.endswith((".invalid",".example",".test"))
                or (field("PROVIDER")=="loopback") != local):
            return "INVALID_ENDPOINT"
    except ValueError:
        return "INVALID_ENDPOINT"
    if (env.get("CROSSING_JSON_MODE")!="json_object" or field("CAPABILITIES")!="text,vision,json"
            or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,48}",field("PROVIDER"))
            or any(not v.strip() or re.search(r"[<>{}\s]|placeholder|example|dummy|changeme",v,re.I)
                   for v in (env["OPENAI_API_KEY"],env.get("OPENAI_MODEL",""),env.get("OPENAI_VISION_MODEL","")))):
        return "MODEL_NOT_CONFIGURED"
    if (not re.fullmatch("[A-Z]{3}",field("CURRENCY"))
            or not re.fullmatch("[1-9][0-9]{0,5}",field("MAX_REQUESTS"))
            or not re.fullmatch("[1-9][0-9]{0,4}",field("MAX_TOKENS"))
            or any(not re.fullmatch(r"\d{1,8}(\.\d{1,8})?",field(k)) for k in ("MAX_COST","MAX_PER_REQUEST"))
            or not 0 < Decimal(field("MAX_PER_REQUEST")) <= Decimal(field("MAX_COST"))):
        return "BUDGET_REQUIRED"
    return "READY"


def claim(db, run):
    db.execute("""CREATE TABLE IF NOT EXISTS custom_meter(
        run TEXT PRIMARY KEY, requests INTEGER, currency TEXT, reserved INTEGER)""")
    db.execute("INSERT INTO custom_meter VALUES (?,0,'',0)", (run,))


class Session:
    def __init__(self, form, review, snapshot, database):
        self.form, self.review, self.snapshot = form, review, snapshot
        self.path = database.with_name(database.name+".custom.sqlite3")
        self.reason = eligibility(os.environ) if form.allow_model else "LOCAL_ONLY"
        self.mode, self.cues, self.attempts = "offline", [], []
        self.adapter = ModelAdapter("custom", reserve=self.reserve)
        self.adapter.scope=(form.run,review.note_id,review.cutoff_utc,review.input_fingerprint)
        self.enabled = self.reason == "READY"
        if self.enabled:
            self.adapter.max_tokens = int(os.environ["CROSSING_CUSTOM_MAX_TOKENS"])

    def reserve(self, seconds):
        """Charge a conservative ceiling even on disconnect. Never refund ambiguous submissions."""
        get = lambda key: os.environ["CROSSING_CUSTOM_"+key]
        unit = int(Decimal(get("MAX_PER_REQUEST")) * 10**8)
        cap = int(Decimal(get("MAX_COST")) * 10**8)
        with closing(sqlite3.connect(self.path,timeout=min(seconds,1))) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.adapter.guard(self.form.run,self.review)
            if db.execute("SELECT 1 FROM custom_runs WHERE id=?",(self.form.run,)).fetchone():
                raise Invalid("CASE_SWITCH_CANCELLED")
            count, spent, other = db.execute("""SELECT sum(requests),sum(reserved),
                count(*) FILTER (WHERE requests>0 AND currency<>?) FROM custom_meter""",
                (get("CURRENCY"),)).fetchone()
            if other or count >= int(get("MAX_REQUESTS")) or spent + unit > cap:
                raise Invalid("BUDGET_EXHAUSTED")
            if db.execute("""UPDATE custom_meter SET requests=requests+1,currency=?,
                    reserved=reserved+? WHERE run=?""",(get("CURRENCY"),unit,self.form.run)).rowcount!=1:
                raise Invalid("BUDGET_EXHAUSTED")

    def request(self, task, baseline):
        a, r = self.adapter, self.review
        a.guard(self.form.run,r)
        if task=="T01":
            prompt = t01.messages(r)
            model = os.environ["OPENAI_MODEL"]
        else:
            data = clean_jpeg(self.form,self.snapshot["photo"])
            url = r.attachment_refs[0].url
            meta = dict(note_id=r.note_id, cutoff_utc=r.cutoff_utc, attachment_url=url,
                        visible_at_utc=r.allowed_segments[0].visible_at_utc,
                        taken=self.form.taken, text_summary=dict(scope=baseline.scope,
                        kinds=[o.kind for o in baseline.observations],obstruction_hint=baseline.obstruction_signal))
            prompt = t05.messages(meta,data,"image/jpeg")
            model = os.environ["OPENAI_VISION_MODEL"]
        raw = a.complete(model,prompt,{},a.check(a.until),HTTPSConnection)
        if task=="T05":
            result = visual_input(r,raw,url)
            if any(c.finding_kind=="LOW_QUALITY" for c in result.visual_cues):
                raise Invalid("PHOTO_LOW_QUALITY")
        else:
            result = merge(text_input(r,raw))
            before, after = preflight(r,baseline), preflight(r,result)
            if (before[0] != after[0] or {o.kind for o in baseline.observations}
                    - {o.kind for o in result.observations}
                    or {i.reason for i in before[3]} - {i.reason for i in after[3]}):
                raise Invalid("EVIDENCE_DRIFT")
        a.check(a.until)
        return result

    async def step(self, task, facts):
        a = self.adapter
        a.begin(task)
        try:
            value = await asyncio.wait_for(asyncio.to_thread(self.request,task,facts),a.check(a.until))
            a.check(a.until)
            self.mode, self.reason = a.mode, "OK"
            return value
        except asyncio.CancelledError:
            a.cancel()
            raise
        except TimeoutError:
            a.interrupt()
            self.reason="MODEL_TIMEOUT"
        except Rejected as exc:
            self.reason=exc.code
        except Invalid as exc:
            if str(exc)=="CASE_SWITCH_CANCELLED":
                raise
            self.reason=str(exc)
        except Exception as exc:
            self.reason=("MODEL_INVALID_OUTPUT_EXHAUSTED" if str(exc)=="MODEL_INVALID_OUTPUT_EXHAUSTED"
                         else "MODEL_FAILURE")
        finally:
            self.attempts.extend(row.model_dump() for row in a.receipts())
        self.mode = "manual" if task=="T01" else "text_only"
        return None

    def report(self):
        a=self.adapter
        return dict(mode=self.mode,reason=self.reason,transport=a.mode if self.attempts else "none",
                    attempts=self.attempts, tokens=list(a.usage), billing=None)
