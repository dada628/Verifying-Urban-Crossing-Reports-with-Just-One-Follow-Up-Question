import type {Entry,View} from "./read";
import type {useDesk} from "./evidence-desk";
import {stateLabels} from "../src/types/state-labels";

const causes: Record<string,string> = {
  EVIDENCE_DEGRADED: "抽取未通过校验，已保留当前截点的可信原文。",
  EVIDENCE_CONFLICT: "图文线索存在差异，请人工核对拍摄时间、位置和视角。",
  KEY_BRANCH_UNVERIFIED: "原位未见过街岛，附近设施与变化原因仍需核实。",
  T02_NO_VALID_CANDIDATE: "暂无可用补问，请按完整范围人工核验。",
  RESPONDER_UNVERIFIED: "报料人的现场观察范围未核实，暂不追问。",
  HIGH_OBSTRUCTION_RISK: "现场存在遮挡风险，保留全部核验动作。",
  DIRECT_ACTION_IDENTIFIED: "已有明确的现场核查地点，可交由人工复核。",
  QUESTION_WORTH_ASKING: "观察资格通过，已拟好一条补问，等待人工确认。",
};

// The view reads only validated records. It cannot choose a question, remove a task
// or authorize a later record. It describes what the server already returned.
type RecordView=Pick<ReturnType<typeof useDesk>,"handoff"|"status"|"last"|"b"|"plan"|"actions"|"snapshot">;
export function describeCase(entry:Entry,view:View,desk:RecordView){
  const {handoff:h,last,b,status,plan,actions,snapshot:s}=desk;
  const east=view.t02.gate.sector==="east";
  const illustration:"metro"|"campus"|undefined=s.source_tag!=="DOMAIN_EXTENSION_DEMO"?undefined:
    entry.case_id==="CN-01"?"metro":entry.case_id==="CN-02"?"campus":undefined;
  const phase=status?.phase??h.state;
  const dual=entry.checkpoint==="A";
  const expanded=!!b&&/东北(方|侧)/.test(h.target)&&b.proof.links.some(l=>/\bNE\b|north.?east/i.test(l.quote));
  const price=status?.total_cost??plan.total_cost;
  const title=status?({LOCKED:"问句已锁定",AWAITING_REPLY:"等待答复",PRIORITIZED:"优先核验",WAIT:"待人工取证",SELECTED:"问句已选"})[status.phase]:stateLabels[h.state];
  const reason=plan.high_obstruction_risk&&plan.gate==="OBSTRUCTION"?"现场有遮挡，保留全部排查范围。":
    !b&&view.t02.gate.reason==="RESPONDER_CAPABILITY_UNKNOWN"?"不确定报料人是否到过现场，先不追问。":
    causes[h.reason_codes[0]]??"请按清单到现场核对。";
  const auditReason=status?(last?.withdrawal?"已撤回旧依据，恢复完整核验。":status.reason):causes[h.reason_codes[0]];
  const plainReason=!status?h.question?.zh??h.target:
    last?.withdrawal?(status.reason==="WRONG_OBJECT"?"对方认错了路口。撤回旧定位，恢复周边搜寻。":"原来的位置依据已失效，恢复周边搜寻。"):
    status.phase==="PRIORITIZED"?"先按回复核查，周边搜寻暂缓。":
    status.phase==="WAIT"?"回答不足以缩小范围，按完整清单核查。":"仅作演练，收到答复前保留所有任务。";
  const caption=entry.title==="地铁口过街改道"?"地铁口的斑马线去哪了？":entry.title;
  const due=actions.length;
  const nextTitle=last?.withdrawal?"恢复周边搜寻":status?.phase==="PRIORITIZED"?"暂缓周边搜寻":
    status?.phase==="WAIT"?"保留全部核验任务":status?title:
    h.question?"建议补问一句":h.state==="DIRECT"?"可以直接交接":"先去现场核实";
  const benefit=view.plan.ranking?.scores.find(score=>score.question_id===h.question?.question_id)?.min_informative_gain;
  const summary=status?.reason==="LOCATED"?"先去回复给出的点位核对，原点仍要查。":
    status?.reason==="BOUNDED_NEGATIVE"?"保留原点核查，记录这次在已查范围内未见设施。":
    status?.reason==="PARTIAL"?"目击者没看全，遮挡处和周边都要查。":
    status?.reason==="WRONG_OBJECT"?"对方说的是另一个路口，原来这处仍要查。":
    b&&expanded?"还要核对路口东北侧的施工和临时通道。":
    !status&&!h.question?reason:plainReason;
  const reasoning=benefit&&h.question?.question_id==="q_location"?
    (view.t02.gate.proof
      ? "演练另有到场记录，确认这位目击者能查看"+(east?"标注点以东":"标注点周边")+view.t02.gate.radius_m+" 米内的区域。只凭留言，仍需查完整范围。"
      : "缺少到场记录时，仍需查完整范围。")+
    "答复能确定位置或证实已查遍，才暂缓搜寻。":reason;

  return {east,illustration,phase,dual,expanded,price,title,auditReason,plainReason,caption,
    due,nextTitle,benefit,summary,reasoning} as const;
}
