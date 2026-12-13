"""Synthetic different-day supplement, isolated history, idempotent duplicate."""
if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    from scripts.verify_r14 import main,start,command,apply,H,tables,TemporaryDirectory,Path,patch,FULL
    with TemporaryDirectory() as tmp, patch.object(main,"DATABASE",Path(tmp)/"r20.sqlite"):
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(main.DATABASE)) as db:
            for migration in sorted(main.SQL.parent.glob("*.sql")):
                db.executescript(migration.read_text("utf8"))
        lock=start()
        earlier=apply(command(lock,"ANSWER",H[0]))
        text="2026 年 10 月 23 日，前述有误，原点仍有同一处过街点。"
        cmd=command(lock,"SUPPLEMENT",text)
        after=apply(cmd)
        before=tables()
        assert apply(cmd)==after and before==tables()
        last=after.steps[-1]
        print(H[0],text,earlier.steps[-1].state.total_cost,last.event.reply.result.kind,last.state.phase,last.state.total_cost,last.restored_action_ids)
        assert last.state.phase=="WAIT" and last.state.pending_actions==FULL
        assert last.restored_action_ids==["LN"] and last.state.asked_count==1
        assert last.event.reply.result.kind=="CONFLICT"
        print("PASS duplicate idempotent, 4-3-4, different observation dates, offline")
