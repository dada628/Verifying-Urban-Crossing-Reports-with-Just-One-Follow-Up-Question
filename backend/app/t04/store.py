"""Use the authorized parent again on every read, confirmation and public export."""
from contextlib import closing
from dataclasses import dataclass
from ..schemas import ReviewPacket
import sqlite3
from .. import disclosure,workflow
from ..schemas import canonical_json as encode,sha256_json as digest
from ..t03.binding import check
from . import render
from .contracts import TransferCommand,TransferView


def block(s):
    # Keep original punctuation and line breaks while disabling Markdown/HTML markup.
    return "\n".join("    "+line for line in s.split("\n"))


def markdown(sheet, draft_fingerprint=None, *, original=False):
    h=sheet.handoff
    fields=dict(note_id=h.note_id,cutoff_utc=h.cutoff_utc,source_tag=sheet.source,
                input_fingerprint=sheet.input_fingerprint,draft_fingerprint=draft_fingerprint or digest(h),
                state=h.state,pending_actions=",".join(sheet.pending_actions),total_cost=sheet.total_cost,
                evidence_refs=",".join(h.evidence+h.visual_evidence))
    title="Traceability" if sheet.language=="en" else "核验指纹与依据"
    body=legacy_markdown(sheet) if original else field_markdown(sheet)
    return body+"\n## "+title+"\n\n"+ "".join(
        f"    {name} = {value}\n" for name,value in fields.items())


def field_markdown(sheet):
    """Lead with the active plan. Withdrawn coordinates stay in the history only."""
    h=sheet.handoff
    en=sheet.language=="en"
    def tr(zh,eng):
        return eng if en else zh
    title=f"# {tr('现场核验交接单','Field verification')} · #{h.note_id}"
    status=tr("已在本地确认","Confirmed locally") if sheet.confirmed else tr("草稿","Draft")
    pin=f"{sheet.coordinates.lat}, {sheet.coordinates.lon}"
    if sheet.objects:
        pin+=" · "+", ".join(sheet.objects)
    version=f"{h.state} · {h.cutoff_utc} · {sheet.source} · v{sheet.revision}"
    note=sheet.status_text
    if any(row.withdrawn for row in sheet.drill_history):
        wrong=sheet.drill_history[-1].kind=="WRONG_OBJECT"
        note=(tr("对方更正为另一处设施。","The correction identifies a different crossing.") if wrong else
              tr("原来的定位依据已失效。","The previous location is no longer supported."))
        note+=tr(" 撤回优先定位，恢复周边搜寻。"," Withdraw the earlier priority and restore nearby search.")
    elif sheet.drill_history and sheet.drill_history[-1].kind=="LOCATED":
        note=tr("先核对答复中的位置，暂缓沿路搜寻。","Check the reported location first. Defer the wider search.")
    elif sheet.drill_history and sheet.drill_history[-1].kind=="BOUNDED_NEGATIVE":
        note=tr("仅暂缓已完整查过的范围。","Defer only the area that was fully checked.")
    who=tr("接手人","Assigned to")
    where=tr("报错点","Report pin")
    tag=tr("演练","Practice") if sheet.drill_history or sheet.source!="OSM_BENCHMARK" else tr("公开报错","Public note")
    rows=[title, f"{tag} · {status} · {who}  {h.assignee_role}",
          f"**{h.target}**",f"{where}  {pin}",note,
          "## "+tr("核验任务","Checks")+f" · {len(sheet.pending_actions)} "+tr("项待核","pending")]
    for i,task in enumerate(h.next_actions,1):
        code,sep,body=task.partition(" · ")
        rows.append(f"{i}. "+(body if sep and code in sheet.pending_actions else task))
    rows.extend([*supporting_details(sheet),tr("核验记录","Record")+" · "+version+
                 " · "+tr("成本","Cost")+f" {sheet.total_cost}",sheet.status_text])
    return "\n\n".join(rows)+"\n"


def legacy_markdown(sheet):
    en=sheet.language=="en"
    def label(zh,eng):
        return eng if en else zh
    h=sheet.handoff
    loc=sheet.coordinates
    lines=[f"# {label('现场核验交接单','Field verification')} · #{h.note_id}",
        f"{h.state} · {h.cutoff_utc} · {sheet.source} · v{sheet.revision}",
        label("已在本地确认","Confirmed locally") if sheet.confirmed else label("草稿","Draft"),
        sheet.status_text, h.assignee_role,
        f"**{h.target}**",f"{loc.lat}, {loc.lon}"+(" · "+", ".join(sheet.objects) if sheet.objects else ""),
        "## "+label("核验任务","Checks")+f" · {label('成本','Cost')} {sheet.total_cost}",
        *["- "+x for x in h.next_actions], *supporting_details(sheet)]
    return "\n\n".join(lines)+"\n"


def supporting_details(sheet):
    en=sheet.language=="en"
    def label(zh,eng):
        return eng if en else zh
    h=sheet.handoff
    lines=["## "+label("完成判据","Completion criteria"),*h.completion_checks,
        "## "+label("未确认项","Open issues"),*["- "+x for x in h.unknowns],
        "## "+label("重开条件","When to reopen"),h.reopen_when]
    if h.question:
        q=h.question
        lines.extend(["## "+label("唯一补问 · 未发送","Single question · unsent")+" · "+q.question_id,q.en if en else q.zh,
                      *["- "+hint for hint in (q.input_hints_en if en else q.input_hints_zh)]])
    if sheet.drill_history:
        lines+=["## "+label("模拟答复 · 已用 1 次预算","Simulated replies · one question used")]
        for f in sheet.drill_history:
            lines.append(f"{f.visible_at_utc} · {f.kind} · "+(
                label("已撤回，原依据仅供追溯","Withdrawn. Historical basis only.") if f.withdrawn else f.explanation))
            if f.quote:
                lines.append(block(f.quote))
    lines.append("## "+label("原始依据","Source evidence"))
    for p in sheet.evidence_index:
        lines.append(" · ".join([p.segment_id,p.visible_at_utc,", ".join(c.observation_id for c in p.citations)]))
        lines.extend(block(c.quote) for c in p.citations)
    if sheet.visual_index:
        lines+=["## "+label("图像候选 · 示意资料，待核实","Visual candidates · illustration, verify on site")]
        lines.extend(f"{v.cue_id} · {v.visible_at_utc} · {v.summary}" for v in sheet.visual_index)
    lines.append(label("来源","Source")+" · "+("© OpenStreetMap contributors · ODbL" if
        sheet.source=="OSM_BENCHMARK" else label("本地演练","Local exercise")))
    return lines


@dataclass(frozen=True)
class Certified:
    packet: ReviewPacket

    @property
    def draft_fingerprint(self):
        return self.packet.handoff.draft_fingerprint


def parent(db,sid,review,cmd,stream=None):
    flow=None
    if stream:
        run,packet=stream
        check(cmd.scope=="base" and not cmd.lock_id and not cmd.workflow_id and not cmd.state_hash
              and packet.review==review,"STREAM_SCOPE_MISMATCH")
        return Certified(packet),None,digest(["stream",run,review.input_fingerprint,packet.handoff.draft_fingerprint])
    if cmd.scope in ("locked","later"):
        a,r=disclosure.current(db,(sid,str(review.note_id)),review)
        check(a and r and cmd.lock_id==r.lock_id,"CURRENT_LOCK_REQUIRED")
        if cmd.scope=="later":
            check(db.execute("SELECT 1 FROM disclosures WHERE lock_id=?",(r.lock_id,)).fetchone(),
                  "REVEAL_REQUIRED")
            a=disclosure.disclose(db,disclosure.Snapshots(),a,r).later
        binding=[r.record_hash,digest(a)]
    else:
        a=disclosure.assess(disclosure.Snapshots(),review)
        binding=[review.input_fingerprint,a.draft_fingerprint,a.rule_version,a.prompt_version]
        if cmd.scope=="flow":
            check(cmd.workflow_id,"FLOW_REQUIRED")
            flow=workflow.rebuild(db,review,cmd.workflow_id)
            check(flow.steps[-1].state_hash==cmd.state_hash,"FLOW_ADVANCED")
            binding.append(cmd.state_hash)
    check(bool(cmd.lock_id)==(cmd.scope in ("locked","later")) and
          bool(cmd.workflow_id)==bool(cmd.state_hash)==bool(flow),"WRONG_CHANNEL")
    return a,flow,digest([cmd.scope,*binding])


def assemble(a,flow,origin,revision,wording,confirmed,*,legacy=False,original=False):
    zh,en,audit=render(a.packet,a.packet.handoff if isinstance(a,Certified) else a.draft.handoff,flow,revision=revision,confirmed=confirmed,brief=wording=="brief")
    source=a.packet.handoff if isinstance(a,Certified) else a.draft.handoff
    def document(sheet):
        if legacy:
            return legacy_markdown(sheet)
        if original:
            return markdown(sheet,source.draft_fingerprint,original=True)
        return markdown(sheet,source.draft_fingerprint)
    content=dict(zh=zh.model_dump(mode="json"),en=en.model_dump(mode="json"),
                 markdown_zh=document(zh),markdown_en=document(en),wording=wording,origin_hash=origin,
                 audit_hash=digest(audit))
    return TransferView(**content,digest=digest(content))


def write(db,sid,v,source):
    db.execute("""INSERT INTO transfer_versions(session_id,origin,revision,confirmed,wording,
               source_hash,rewrite_hash,digest,document) VALUES(?,?,?,?,?,?,?,?,?)""",
               (sid,v.origin_hash,v.zh.revision,v.zh.confirmed,v.wording,source,
                digest(v.zh.handoff),v.digest,encode(v)))


def execute(db,sid,review,cmd,stream=None):
    a,flow,origin=parent(db,sid,review,cmd,stream)
    row=db.execute("""SELECT revision,wording,confirmed,source_hash,rewrite_hash,digest,document
               FROM transfer_versions WHERE session_id=? AND origin=?
               ORDER BY revision DESC,confirmed DESC LIMIT 1""",(sid,origin)).fetchone()
    rev,style,confirmed=row[:3] if row else (1,"standard",0)
    v=assemble(a,flow,origin,rev,style,bool(confirmed))
    def matches(doc):
        return row[3:]==(a.draft_fingerprint,digest(doc.zh.handoff),doc.digest,encode(doc))
    if row and not matches(v):
        old=assemble(a,flow,origin,rev,style,bool(confirmed),legacy=True)
        check(matches(old) or matches(assemble(a,flow,origin,rev,style,bool(confirmed),original=True)),
              "TRANSFER_CORRUPT")
        # A previous confirmation never authorizes changed document bytes.
        check(cmd.operation=="read","PREVIEW_REQUIRED")
        v=assemble(a,flow,origin,rev+1,style,False)
        write(db,sid,v,a.draft_fingerprint)
        return v
    if cmd.operation=="read":
        if not row:
            write(db,sid,v,a.draft_fingerprint)
        return v
    check(row,"PREVIEW_REQUIRED")
    if cmd.operation=="confirm" and confirmed:
        check(cmd.expected in (v.digest,assemble(a,flow,origin,rev,style,False).digest),"STALE_TRANSFER")
        return v
    check(cmd.expected==v.digest,"STALE_TRANSFER")
    if cmd.operation=="export":
        check(confirmed,"CONFIRM_REQUIRED")
        key=(sid,origin,rev)
        hashes=(digest(v.zh),digest(v.en),digest(v.markdown_zh),digest(v.markdown_en))
        db.execute("INSERT OR IGNORE INTO transfer_exports VALUES(?,?,?,?,?,?,?,?)",(*key,1,*hashes))
        check(db.execute("""SELECT zh_json,en_json,zh_md,en_md FROM transfer_exports
            WHERE session_id=? AND origin=? AND revision=?""",key).fetchone()==hashes,"EXPORT_MISMATCH")
        return v
    if cmd.operation=="edit":
        check(cmd.wording,"MISSING_WORDING")
        if cmd.wording==style:
            return v
        rev,style=rev+1,cmd.wording
    v=assemble(a,flow,origin,rev,style,cmd.operation=="confirm")
    write(db,sid,v,a.draft_fingerprint)
    return v


def submit(path,sid,review,body,stream=None):
    cmd=TransferCommand.model_validate(body)
    check(sid and (cmd.operation=="edit")==bool(cmd.wording),"INVALID_TRANSFER")
    with closing(sqlite3.connect(path,timeout=6)) as db,db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        return execute(db,sid,review,cmd,stream)
