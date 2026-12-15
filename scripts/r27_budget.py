"""Transport-free reservation test harness. Integer units of 10^-8 of one currency."""
import re
import sqlite3
import time
from contextlib import contextmanager

from scripts.r27_gate import ARMS


class Budget:
    """One file for one experiment. Split both caps evenly, never borrow or refund."""
    def __init__(self, path, requests, ceiling, worst, clock=time.monotonic_ns):
        if any(type(n) is not int or not 0 < n < 2**60 for n in (requests, ceiling, worst)):
            raise ValueError("CAP")
        self.calls, self.fee = requests // len(ARMS), ceiling // len(ARMS)
        self.path, self.worst, self.clock = path, worst, clock
        if not self.calls or self.fee < worst:
            raise ValueError("INSUFFICIENT")
        with self.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS policy (calls,fee,worst,stopped)")
            row = db.execute("SELECT calls,fee,worst FROM policy").fetchone()
            if row is None:
                db.execute("INSERT INTO policy VALUES(?,?,?,0)", (requests, ceiling, worst))
            elif row != (requests, ceiling, worst):
                raise ValueError("CAP_CHANGED")
            db.execute("""CREATE TABLE IF NOT EXISTS holds (
                rid TEXT PRIMARY KEY, arm TEXT, event TEXT, stage TEXT, started INTEGER,
                deadline INTEGER, outcome TEXT, paid INTEGER)""")

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def reserve(self, rid, arm, event, stage):
        # Event is the same frozen input fingerprint across arms. A repair is another call.
        if not all(re.fullmatch("[0-9a-f]{64}", k) for k in (rid, event)):
            raise ValueError("ID")
        if arm not in ARMS or stage not in ("T01", "T02", "T05", "B2"):
            raise ValueError("SCOPE")
        if (stage == "B2") != (arm == "B2") or (stage == "T05" and arm == "Text-Only"):
            raise ValueError("SCOPE")
        now = self.clock()
        with self.transaction() as db:
            if db.execute("SELECT stopped FROM policy").fetchone()[0]:
                raise ValueError("HALTED")
            if db.execute("SELECT count(*) FROM holds WHERE arm=?", (arm,)).fetchone()[0] >= min(
                    self.calls, self.fee // self.worst):
                raise ValueError("CAP")
            if db.execute("SELECT 1 FROM holds WHERE outcome IS NULL").fetchone():
                raise ValueError("PENDING_CHARGE")
            rows = db.execute("SELECT stage,started,outcome FROM holds WHERE arm=? AND event=? ORDER BY rowid",
                              (arm, event)).fetchall()
            same = [r for r in rows if r[0] == stage]
            if rows and rows[-1][2] not in ("OK", "FORMAT"):
                raise ValueError("TERMINAL")
            if rows and rows[-1][2] == "FORMAT" and not same:
                raise ValueError("REPAIR_SCOPE")
            if same and (len(same) != 1 or rows[-1] != same[0] or same[0][2] != "FORMAT" or arm == "B2"):
                raise ValueError("REPLAY")
            # A previous FORMAT followed by a call already spent this run's only repair.
            # Inspect persisted rows so opening a new connection cannot replenish it.
            if same and any(r[2] == "FORMAT" for r in rows[:-1]):
                raise ValueError("REPAIR_EXHAUSTED")
            end = (rows[0][1] if rows else now) + 8_000_000_000
            if stage == "T05":
                end = min(end, (same[0][1] if same else now) + 3_000_000_000)
            if self.clock() >= end:
                raise ValueError("TIMEOUT")
            db.execute("INSERT INTO holds VALUES(?,?,?,?,?,?,NULL,NULL)", (rid, arm, event, stage, now, end))
            return end

    def finish(self, rid, outcome, paid):
        if outcome not in {"OK", "FORMAT", "TIMEOUT", "CANCELLED", "INVALID"}:
            raise ValueError("OUTCOME")
        with self.transaction() as db:
            row = db.execute("SELECT deadline FROM holds WHERE rid=? AND outcome IS NULL", (rid,)).fetchone()
            if not row:
                raise ValueError("NO_PENDING")
            if self.clock() >= row[0]:
                outcome = "TIMEOUT"
            valid = type(paid) is int and 0 <= paid < 2**63
            if not valid or paid > self.worst:
                db.execute("UPDATE policy SET stopped=1")
                outcome = "BILLING_STOP"
            db.execute("UPDATE holds SET outcome=?,paid=? WHERE rid=?", (outcome, paid if valid else None, rid))
            return outcome
