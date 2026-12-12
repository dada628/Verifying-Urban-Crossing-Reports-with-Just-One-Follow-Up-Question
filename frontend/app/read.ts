import type { ReviewInput, Handoff, TextExtraction, VisualReport, Proof } from "../src/types/contracts";
import { actionRules, configHash, type ActionPlan } from "../src/types/contracts";

type Badge = { source_tag: ReviewInput["source_tag"]; mode: "offline_replay" };
export type Entry = Badge & {case_id: string; checkpoint: string; title: string};
export type View = {snapshot: ReviewInput; handoff: Handoff; extraction: TextExtraction; vision: VisualReport; proof:Proof; plan:ActionPlan; draft_fingerprint: string; cache_key: string};

function matchesPlan(s:ReviewInput,h:Handoff,p:Proof,v:VisualReport,t:TextExtraction,a:ActionPlan) {
  if (!a || a.rule_version!==actionRules.rule_version || a.config_sha256!==configHash ||
      a.input_fingerprint!==s.input_fingerprint || a.note_id!==s.note_id || a.cutoff_utc!==s.cutoff_utc ||
      a.state!==h.state || a.reason!==h.reason_codes[0] ||
      JSON.stringify(a.support_refs)!==JSON.stringify(p.support_refs)) return false;
  const direct=h.state==="DIRECT";
  const stage = p.manual || p.error==="EVIDENCE_CONFLICT" ? "EVIDENCE" :
    direct ? "DIRECT" : a.high_obstruction_risk ? "OBSTRUCTION" : "CONTINUE";
  const ids=a.lines.map(x=>x.action);
  return JSON.stringify(ids)===JSON.stringify(p.pending_actions) &&
    a.gate===stage && (stage!=="OBSTRUCTION" || (h.state==="WAIT" && a.reason==="HIGH_OBSTRUCTION_RISK")) &&
    (direct ? ids.length===1 && ["L0","LN"].includes(ids[0]) :
      JSON.stringify(ids)===JSON.stringify(actionRules.actions.map(u=>u.id))) &&
    a.lines.every(l=>actionRules.actions.some(u=>u.id===l.action && u.cost===l.cost)) &&
    a.total_cost===a.lines.reduce((sum,l)=>sum+l.cost,0) &&
    (a.direct_refs.length>0)===direct && a.direct_refs.every(id=>p.support_refs.includes(id)) &&
    a.high_obstruction_risk===(a.risks.length>0) &&
    t.obstruction_hint===a.risks.some(r=>r.observation_id!==null) &&
    v.visual_obstruction_signal===a.risks.some(r=>r.cue_id!==null) &&
    a.risks.every(r=>r.cue_id!==null ?
      r.observation_id===null && r.segment_id===null &&
      v.output?.visual_cues.some(c=>c.cue_id===r.cue_id && c.obstruction_detected && c.finding_kind===r.reason) :
      p.links.some(link=>link.observation_id===r.observation_id && link.segment_id===r.segment_id));
}

function matchesChain(s:ReviewInput,h:Handoff,t:TextExtraction,p:Proof) {
  if (!p || (p.manual && (h.state!=="WAIT" || h.question || !p.error))) return false;
  const active=t.observations.filter(o=>o.kind!=="NOTE_STATUS_EVENT" && o.kind!=="RECORDED_EDIT");
  const ids=active.map(o=>o.id);
  const refs=active.flatMap(o=>o.refs.map(ref=>({...ref,id:o.id})));
  const projection=s.allowed_segments.filter(seg=>refs.some(r=>r.segment_id===seg.segment_id)).map(s=>s.segment_id);
  return new Set(ids).size===ids.length && JSON.stringify(ids)===JSON.stringify(p.support_refs) &&
    JSON.stringify(projection)===JSON.stringify(h.evidence) &&
    JSON.stringify(p.visual_support_refs)===JSON.stringify(h.visual_evidence) &&
    p.links.length===refs.length && p.links.every((row,i)=>row.observation_id===refs[i].id &&
      row.segment_id===refs[i].segment_id && row.quote===refs[i].quote &&
      s.allowed_segments.some(seg=>seg.segment_id===row.segment_id &&
        seg.visible_at_utc===row.visible_at_utc && row.visible_at_utc<=s.cutoff_utc));
}

export function routeId(entry: Entry) {
  return entry.source_tag === "SYNTHETIC_DRILL" ? "5587611-drill" : entry.case_id;
}

function matchesImage(s: ReviewInput, h: Handoff, v: VisualReport) {
  if (!v || v.note_id!==s.note_id || v.cutoff_utc!==s.cutoff_utc || v.source_tag!==s.source_tag ||
      v.input_fingerprint!==s.input_fingerprint || v.mode!=="offline_replay") return false;
  const out=v.output;
  if (!out) return v.status!=="verified" && !v.visual_obstruction_signal && !h.visual_evidence.length;
  return v.status==="verified" && !!v.visible_at_utc && v.visible_at_utc<=s.cutoff_utc &&
    !!v.image_sha256 && /^[a-f0-9]{64}$/.test(v.image_sha256) &&
    out.note_id===s.note_id && out.cutoff_utc===s.cutoff_utc &&
    out.overall_obstruction_detected===v.visual_obstruction_signal &&
    out.visual_cues.some(c=>c.obstruction_detected)===v.visual_obstruction_signal &&
    !!out.visual_cues.length && out.visual_cues.length===h.visual_evidence.length &&
    out.visual_cues.every((cue,i)=>cue.source_level==="VISUAL_CANDIDATE" && cue.cue_id===h.visual_evidence[i] &&
      s.attachment_refs.some(a=>a.status==="verified" && a.url===cue.attachment_url));
}

async function get<T>(route: string, signal?: AbortSignal): Promise<T> {
  const base = typeof window === "undefined" ? "http://127.0.0.1:8000" : "";
  const res = await fetch(base + "/api/cases" + route, {
    cache: "no-store", signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(8000)]) : AbortSignal.timeout(8000),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail ?? "UNAVAILABLE");
  }
  return res.json();
}

export async function list() {
  const items = await get<Entry[]>("");
  if (!Array.isArray(items) || !items.length) throw new Error("EMPTY_CATALOG");
  return items;
}

export async function read(entry: Entry, signal?: AbortSignal): Promise<View> {
  const path = "/" + encodeURIComponent(routeId(entry));
  const [a,b] = await Promise.all([
    get<Badge & {snapshot: ReviewInput; cache_key: string}>(path + "/snapshot",signal),
    get<Badge & Omit<View,"snapshot"> & {input_fingerprint: string}>(path + "/handoff",signal),
  ]);
  const s = a.snapshot, h = b.handoff, t = b.extraction;
  if (!s.allowed_segments.length) throw new Error("EMPTY_SNAPSHOT");
  if (String(s.note_id) !== entry.case_id || s.note_id !== h.note_id || s.cutoff_utc !== h.cutoff_utc ||
      !t || s.note_id !== t.note_id || s.cutoff_utc !== t.cutoff_utc ||
      !t.observations.every(o => o.refs.length && o.refs.every(ref => s.allowed_segments.some(seg =>
        seg.segment_id === ref.segment_id && (ref.quote.trim() ? seg.text.includes(ref.quote) :
          o.kind === "NOTE_STATUS_EVENT" && !seg.text && !ref.quote && ["closed","reopened"].includes(seg.event))))) ||
      !matchesChain(s,h,t,b.proof) || !matchesImage(s,h,b.vision) || !matchesPlan(s,h,b.proof,b.vision,t,b.plan) ||
      !a.cache_key || a.cache_key !== b.cache_key ||
      s.input_fingerprint !== b.input_fingerprint || s.source_tag !== entry.source_tag ||
      [a,b,entry].some(x => x.mode !== "offline_replay" || x.source_tag !== s.source_tag) ||
      !h.evidence.every(id => s.allowed_segments.some(segment => segment.segment_id === id))) {
    throw new Error("MISMATCH");
  }
  return {snapshot:s, handoff:h, extraction:t, vision:b.vision, proof:b.proof, plan:b.plan, draft_fingerprint:b.draft_fingerprint,cache_key:a.cache_key};
}

export function message(error: unknown) {
  switch (error instanceof Error ? error.message : "") {
    case "EMPTY_CATALOG": return "暂无可用案例，请检查案例目录后重试。";
    case "EMPTY_SNAPSHOT": return "当前截点没有可读原文，请检查快照后重试。";
    case "SNAPSHOT_MISSING": return "未找到本地快照。请恢复对应的冻结文件后重试，或切换其他案例。";
    case "SNAPSHOT_INVALID": return "快照未通过校验，请恢复原始文件后重试。";
    case "T01_INVALID": return "文本证据未通过校验，请检查抽取记录后重试。";
    case "AUDIT_UNAVAILABLE": return "本地审计库不可用，请检查数据库后重试。";
    case "EVIDENCE_INVALID": return "证据或动作计划校验失败，请核对本地规则和冻结输入。";
    case "MISMATCH": return "原文与草稿的来源或版本不一致，请重新读取。";
    default: return "暂时无法连接核验服务，请检查本地服务后重试。";
  }
}
