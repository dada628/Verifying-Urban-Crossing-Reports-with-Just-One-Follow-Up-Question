import {stream, verifyTrace} from "./stage-stream";
import type {StageEvent,FieldSheet} from "../src/types/contracts";
import {digest} from "./digest";
import {validPin} from "./geography";
import { matchesRanking } from "./ranking";
import type { ReviewInput, Handoff, TextExtraction, VisualReport, Proof } from "../src/types/contracts";
import { actionRules, configHash, t02Rules, type T02View, type ActionPlan } from "../src/types/contracts";

type Badge = { source_tag: ReviewInput["source_tag"]; mode: "offline_replay" };
export type Entry = Badge & {case_id: string; checkpoint: string; title: string};
export type View = {sheets?:FieldSheet[]|null;trace:StageEvent[]; snapshot: ReviewInput; handoff: Handoff; extraction: TextExtraction; vision: VisualReport; proof:Proof; plan:ActionPlan; t02:T02View; draft_fingerprint: string; cache_key: string};

function matchesGate(s:ReviewInput,h:Handoff,a:ActionPlan,r:T02View,t:TextExtraction) {
  const g=r?.gate, proof=g?.proof, same=(x:unknown,y:unknown)=>JSON.stringify(x)===JSON.stringify(y);
  if (!g || r.prompt_version!=="t02-1.1" || (r.mode==="live_model"?r.fixture_calls!==0:r.mode!=="offline_replay" || r.network_calls!==0) || r.sent!==0 || r.replies!==0 ||
      r.catalog_hash!==t02Rules.digest || g.input_fingerprint!==s.input_fingerprint ||
      g.source_tag!==s.source_tag || g.cutoff_utc!==s.cutoff_utc || g.note_id!==s.note_id ||
      g.asked_count!==s.asked_count || g.remaining!==1-s.asked_count || !same(g.declared,s.responder_context)) return false;
  const prior={EVIDENCE:"EVIDENCE_BLOCKED",DIRECT:"DIRECT_ACTION_IDENTIFIED",OBSTRUCTION:"HIGH_OBSTRUCTION_RISK",CONTINUE:""}[a.gate];
  if ((prior && g.reason!==prior) || (g.reason==="ELIGIBLE")!==!!(g.verified && g.remaining && !prior)) return false;
  if (g.reason!=="ELIGIBLE") return !h.question && !r.candidates.length && !r.fixture_calls && !r.network_calls && !r.prompt_hash && !r.checks.length;
  const east=t.observations.some(o=>o.kind==="POSITION_CLUE" && o.refs.some(x=>x.quote.includes("往东")));
  if (!proof || !proof.on_site || !proof.can_identify || proof.observed_at<g.window_start ||
      proof.observed_at>proof.visible_at || proof.visible_at>s.cutoff_utc || proof.note_id!==s.note_id ||
      proof.cutoff_utc!==s.cutoff_utc || proof.source_tag!==s.source_tag || proof.input_fingerprint!==s.input_fingerprint ||
      !["verified","verified_on_site"].includes(g.declared.observation_capability) ||
      !same(proof.coordinates,s.coordinates) || !same(proof.object_refs,s.object_refs) ||
      g.sector!==(east?"east":"around") || (proof.sector!=="around" && proof.sector!==g.sector) ||
      proof.radius_m<g.radius_m || g.radius_m!==30 || !r.prompt_hash || r.candidates.length>3 ||
      r.checks.filter(x=>x.code==="ACCEPTED").length!==r.candidates.length ||
      new Set(r.candidates.map(q=>q.question_id)).size!==r.candidates.length ||
      new Set(r.candidates.map(q=>q.missing_fact)).size!==r.candidates.length) return false;
  if (r.candidates.length===0) return !h.question && h.state==="WAIT";
  const candidate=r.candidates.find(q=>q.question_id===a.ranking?.winner), draft=h.question;
  if (r.fixture_calls===undefined||r.network_calls===undefined||r.fixture_calls+Math.min(1,r.network_calls)!==1 || !r.output_hash || !!draft!==!!candidate ||
      (draft && (!candidate || draft.question_id!==candidate.question_id || draft.zh!==candidate.zh || draft.en!==candidate.en ||
      !same(draft.input_hints_zh,candidate.input_hints_zh) || !same(draft.input_hints_en,candidate.input_hints_en)))) return false;
  const direction=t.observations.filter(o=>o.kind==="POSITION_CLUE" && o.refs.some(x=>x.quote.includes("往东")));
  return r.candidates.every(q=>{
    const works=q.missing_fact==="works_scope", origin=q.missing_fact==="crossing_coverage";
    const required=t.observations.filter(o=>o.kind===(works?"WORKS_CLUE":"REPORTED_ABSENCE"));
    if (!required.length || (origin && (east || s.object_refs.length)) ||
        !t.unknowns.includes(works?"construction_status":origin?"site_visibility":"nearby_identity")) return false;
    const ids=[...required,...direction].map(o=>o.id);
    return q.evidence_refs.length===ids.length && ids.every(id=>q.evidence_refs.includes(id) && a.support_refs.includes(id)) &&
      t02Rules.forms.some(f=>f.sector===g.sector && f.catalog===q.catalog_id && f.missing_fact===q.missing_fact &&
        f.question_id===q.question_id && f.question_id!=="q_works" && f.requirement===q.responder_requirement &&
        same(q.input_hints_zh,f.input_hints_zh) && same(q.input_hints_en,f.input_hints_en) &&
        f.pair[0]===q.zh && f.pair[1]===q.en && same([...f.INFORMATIVE].sort(),[...q.informative_branches].sort()) &&
        same([...f.DEGRADED_FALLBACK].sort(),[...q.fallback_branches].sort()));
  });
}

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
  return entry.source_tag === "SYNTHETIC_DRILL" ? entry.case_id+"-drill" : entry.case_id;
}

function matchesImage(s: ReviewInput, h: Handoff, v: VisualReport) {
  if (!v || v.note_id!==s.note_id || v.cutoff_utc!==s.cutoff_utc || v.source_tag!==s.source_tag ||
      v.input_fingerprint!==s.input_fingerprint || !["live_model","offline_replay"].includes(v.mode)) return false;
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

async function get<T>(route: string, signal?: AbortSignal,run?:string,onReceipt?:(value:string|null)=>void): Promise<T> {
  const base = typeof window === "undefined" ? "http://127.0.0.1:8000" : "";
  const res = await fetch(base + "/api/cases" + route, {
    headers:run?{"X-Review-Run":run}:undefined, cache: "no-store", signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(8000)]) : AbortSignal.timeout(8000),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail ?? "UNAVAILABLE");
  }
  onReceipt?.(res.headers.get("x-trace-digest"));
  return res.json();
}

export async function list() {
  const items = await get<Entry[]>("");
  if (!Array.isArray(items) || !items.length) throw new Error("EMPTY_CATALOG");
  return items;
}

export async function read(entry: Entry, signal?: AbortSignal, update?:(rows:StageEvent[])=>void,
                           frozen?:(s:ReviewInput)=>void): Promise<View> {
  const path = "/" + encodeURIComponent(routeId(entry));
  const a=await get<Badge & {snapshot: ReviewInput; cache_key: string}>(path+"/snapshot",signal);
  const {input_fingerprint:fp,source_tag:tag,...rest}=a.snapshot;
  if (!a.snapshot.allowed_segments.length) throw Error("EMPTY_SNAPSHOT");
  if (String(rest.note_id)!==entry.case_id||tag!==entry.source_tag||!validPin(rest.coordinates)||
    rest.allowed_segments.some(x=>x.visible_at_utc>rest.cutoff_utc)||
    await digest(tag==="OSM_BENCHMARK"?rest:{...rest,source_tag:tag})!==fp) throw Error("MISMATCH");
  frozen?.(a.snapshot);
  const timeout=AbortSignal.timeout(12000);
  const {rows:trace,receipt}=await stream(typeof window==="undefined"?"http://127.0.0.1:8000":"",routeId(entry),a.snapshot,
    signal?AbortSignal.any([signal,timeout]):timeout,update);
  let trusted=false;
  const b=await get<{mode:string;source_tag:Badge["source_tag"]} & Omit<View,"snapshot"|"trace"> & {input_fingerprint:string}>(path+"/handoff",signal,trace[0].run_id,value=>{trusted=value===receipt;});
  const s = a.snapshot, h = b.handoff, t = b.extraction;
  if (s.note_id !== h.note_id || s.cutoff_utc !== h.cutoff_utc ||
      !t || s.note_id !== t.note_id || s.cutoff_utc !== t.cutoff_utc ||
      !t.observations.every(o => o.refs.length && o.refs.every(ref => s.allowed_segments.some(seg =>
        seg.segment_id === ref.segment_id && (ref.quote.trim() ? seg.text.includes(ref.quote) :
          o.kind === "NOTE_STATUS_EVENT" && !seg.text && !ref.quote && ["closed","reopened"].includes(seg.event))))) ||
      !matchesChain(s,h,t,b.proof) || !matchesImage(s,h,b.vision) || !matchesPlan(s,h,b.proof,b.vision,t,b.plan) ||
      !matchesGate(s,h,b.plan,b.t02,t) || !matchesRanking(b.plan,b.t02) ||
      await digest(b.t02.candidates)!==b.plan.ranking?.candidate_hash || !a.cache_key || a.cache_key !== b.cache_key ||
      s.input_fingerprint !== b.input_fingerprint || s.source_tag !== entry.source_tag ||
      b.source_tag!==s.source_tag||b.mode!==b.t02.mode||(!b.proof.manual&&b.mode!==b.vision.mode)||
      (b.mode==="live_model" ? b.sheets?.length!==2||b.sheets.some((z,i)=>
        z.language!==["zh","en"][i]||z.input_fingerprint!==fp||z.handoff.state!==h.state||
        z.handoff.cutoff_utc!==s.cutoff_utc||z.total_cost!==b.plan.total_cost||
        JSON.stringify(z.pending_actions)!==JSON.stringify(b.proof.pending_actions)||
        z.evidence_index.some(p=>!h.evidence.includes(p.segment_id)||
          !s.allowed_segments.some(x=>x.segment_id===p.segment_id&&p.visible_at_utc===x.visible_at_utc&&
            p.citations.every(c=>x.text.includes(c.quote))))) : !!b.sheets)||
      [a,entry].some(x => x.mode !== "offline_replay" || x.source_tag !== s.source_tag) ||
      !h.evidence.every(id => s.allowed_segments.some(segment => segment.segment_id === id))) {
    throw new Error("MISMATCH");
  }
  const view={trace,sheets:b.sheets,snapshot:s, handoff:h, extraction:t, vision:b.vision, proof:b.proof, plan:b.plan, t02:b.t02, draft_fingerprint:b.draft_fingerprint,cache_key:a.cache_key};
  verifyTrace(trace,view);
  if(!trusted)throw Error("MISMATCH");
  return view;
}

export function message(error: unknown) {
  switch (error instanceof Error ? error.message : "") {
    case "INTERRUPTED": return "核验流中断。请保留原文，重新读取后再使用核验结果。";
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
