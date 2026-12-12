"""This module is invoked only after the current revision and receipt have been verified."""
import json
import re
from ..archives import archive_history
from ..snapshot_builder import SnapshotBuilder
from ..snapshots import LATER
from ..schemas import ReviewInput,Handoff
from ..t03.binding import check
from .contracts import HistoryDiff,Difference


def extend(store,a):
    frozen=ReviewInput.from_benchmark(json.loads(store.checked(LATER)))
    check(a.note_id==frozen.note_id,"NO_HISTORY")
    history=archive_history(a,json.loads(store.checked(f"cases/dev_benchmarks/{a.note_id}.json")),[],store.captures)
    b=SnapshotBuilder(history).build(frozen.cutoff_utc)
    check(b==frozen and b.input_fingerprint==store.manifest["later_fingerprint"]
          and b.cutoff_utc>a.cutoff_utc and b.allowed_segments[:len(a.allowed_segments)]==a.allowed_segments
          and b.object_refs==a.object_refs and b.coordinates==a.coordinates,"HISTORY_INVALID")
    return b


def expand(packet,proof):
    draft=packet.handoff.model_dump()
    for link in proof.links:
        position=re.fullmatch(r"NE of the junctions? with (.+?) and (.+?)\?",link.quote)
        if position:
            area="／".join(position.groups())+" 路口东北侧"
            draft["target"]+="、"+area
            draft["next_actions"].append("分别核对原点与"+area+"是否为同一过街设施，记录位置和观察日期")
            draft["unknowns"].append(area+"是否为同一设施")
        if "final_layout" in packet.extraction.unknowns and "unsure" in link.quote.lower():
            draft["unknowns"].append("施工结束后的永久过街样态")
    return Handoff.model_validate(draft)


def compare(a,b):
    x,y=a.draft.handoff,b.draft.handoff
    old,new=a.packet,b.packet
    extra=new.review.allowed_segments[len(old.review.allowed_segments):]
    fresh=[s.segment_id for s in extra]
    refs=[i for i in fresh if i in y.evidence]
    changes=[]
    def row(field,before,after,reason,ids=None):
        changes.append(Difference(field=field,before=before,after=after,reason=reason,
                                  refs=refs if ids is None else ids))
    def events(p):
        return [s.segment_id for s in p.review.allowed_segments]
    row("timeline",events(old),events(new),"按可见时间追加，空正文只进时间线",fresh)
    row("evidence",x.evidence,y.evidence,"仅保留已校验的现场主张与线索")
    row("observations",old.decision.support_refs,new.decision.support_refs,"通过观察编号回查逐字引文")
    row("target",[x.target],[y.target],"位置询问扩展待查范围，尚需核实对象",
        [l.segment_id for l in b.proof.links if l.segment_id in refs and l.quote.endswith("?")])
    row("risks",[r.reason for r in a.plan.risks],[r.reason for r in b.plan.risks],
        "已有遮挡风险，未见不能直接排除设施",[r.segment_id for r in b.plan.risks if r.segment_id])
    row("unknowns",x.unknowns,y.unknowns,"新增证据仍有未决事实")
    row("tasks",x.next_actions,y.next_actions,"按实际范围细化同类动作，去重计费")
    row("decision",[x.state,*x.reason_codes],[y.state,*y.reason_codes],"依据与风险变化后重新判定")
    left,right=old.decision.pending_actions,new.decision.pending_actions
    restored=[i for i in right if i in old.decision.withdrawn_action_ids and i not in left]
    return HistoryDiff(changes=changes,retained_actions=[i for i in left if i in right],
        added_actions=[i for i in right if i not in left and i not in restored],
        withdrawn_actions=[i for i in left if i not in right],restored_actions=restored,
        before_cost=a.plan.total_cost,after_cost=b.plan.total_cost,cost_delta=b.plan.total_cost-a.plan.total_cost,
        inputs=[p.review.input_fingerprint for p in (old,new)],drafts=[a.draft_fingerprint,b.draft_fingerprint])
