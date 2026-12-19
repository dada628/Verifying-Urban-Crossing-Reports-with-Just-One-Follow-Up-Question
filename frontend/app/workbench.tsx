"use client";
import {useMode, Steps, Tasks, Switch, Incoming, sourceLabel, timeLabel} from "./presentation";
import {describeCase} from "./case-guidance";
import {fieldInstruction} from "./field-note";

import { useEffect, useRef, useState } from "react";
import {Pipeline} from "./pipeline";
import type {StageEvent,ReviewInput} from "../src/types/contracts";
import {useDesk} from "./evidence-desk";
import Disclosure from "./disclosure";
import Transfer from "./transfer";
import Workflow from "./workflow";
import ReplyPanel from "./reply-panel";
import { RankPanel, LocationCheck } from "./rank-panel";
import CoordinateMap from "./coordinate-map";
import {AtlasHeader, CaseStepper, Glyph, Sheet, type Navigate} from "./atlas-ui";
import {IntakeDrawer,CustomDesk} from "./custom-desk";
import type {Intake} from "./custom-stream";
import { read, routeId, message, type Entry, type View } from "./read";
import { stateLabels } from "../src/types/state-labels";
import { actionRules, type ActionLine } from "../src/types/contracts";

const caseLabel=(id:string,audit:boolean)=>!audit&&id.startsWith("CN-")?"中文 "+id.slice(3):"#"+id;
const events = {opened:"首报", closed:"关帖记录", commented:"评论", reopened:"重开", hidden:"隐藏记录", recorded_edit:"地图编辑记录"};
const icons = {
  queue:"M8 5h13M8 12h13M8 19h13M3 5h.3M3 12h.3M3 19h.3",
  pin:"M19 10c0 5-7 12-7 12S5 15 5 10a7 7 0 1 1 14 0M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  file:"M14 3H5v18h14V8zM14 3v6h5M9 13h6m-6 4h4",
  copy:"M9 9h11v12H9zM15 6V3H4v13h2",
  image:"M3 4h18v16H3zM3 17l6-6 4 4 3-3 5 5M16 8h.1",
  clock:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
  arrow:"M9 6l6 6-6 6",
};
function Icon({name}:{name:keyof typeof icons}) {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d={icons[name]}/></svg>;
}
function Time({utc}:{utc:string}) {
  const {audit}=useMode();
  return <time dateTime={utc}>{!audit?timeLabel(utc):utc.replace("T"," ").replace("Z"," UTC")}</time>;
}
const levels = {REPORTER_CLAIM:"报料主张", STATUS_EVENT:"状态历史", RECORDED_EDIT:"编辑历史", VERIFIED_MATERIAL:"已核材料"};
const kinds = {REPORTED_ABSENCE:"原位未见", POSITION_CLUE:"位置", WORKS_CLUE:"施工与可见性",
  OTHER:"现场变化", NOTE_STATUS_EVENT:"仅供回放", RECORDED_EDIT:"仅供回放"};
const pending: Record<string,string> = {nearby_identity:"附近是否为同一设施", site_visibility:"观察范围",
  duration:"变化时长", construction_status:"施工情况", attachment_content:"附件内容",
  final_layout:"最终布局", position:"具体位置", existence:"设施是否存在"};

function TextEvidence({view}:{view:View}) {
  const {snapshot,extraction:t}=view;
  return <details className="t01">
    <summary>逐字核对 · {t.observations.length} 条观察
      <span>{t.obstruction_hint ? "有遮挡线索" : view.proof.manual ? "遮挡情况待核" : "未提及明确遮挡"}</span>
    </summary>
    {t.observations.map(o=><div key={o.id} data-kind={o.kind}>
      <b>{o.id} · {levels[o.source_level]}</b>　{view.proof.manual ? "冻结原文，待人工核验" : kinds[o.kind]}
      {o.refs.map((ref,i)=>{
        const seg=snapshot.allowed_segments.find(s=>s.segment_id===ref.segment_id)!;
        return <a href={"#ref-"+seg.segment_id} key={i}>
          <q>{ref.quote || events[seg.event]}</q>
          <small>↗ {seg.segment_id}　<Time utc={seg.visible_at_utc}/></small>
        </a>;
      })}
    </div>)}
    <p>仍待核实　{t.unknowns.map(k=>pending[k] ?? k).join("、")}</p>
  </details>;
}
function VisualEvidence({entry,view,toggle,photo,selected}:{entry:Entry;view:View;toggle:()=>void;photo:boolean;selected:string}) {
  const {audit}=useMode();
  const v=view.vision, out=v.output, drill=entry.source_tag==="SYNTHETIC_DRILL";
  const [broken,setBroken]=useState(false);
  return <div className="vision" data-visual={v.status}>
    <div className="photo"><Icon name="image"/>图像线索<span>{v.status==="absent"?"无附件 · 仅核对文本":
      out?!audit?"图片仅作参考，需人工核实":v.mode==="live_model"?"模型线索 · 待人工复核":"离线夹具 · 待人工复核":v.reason==="NO_CACHED_IMAGE"?"公开链接 · 无离线缓存":"附件不可用"}</span></div>
    {v.status==="unavailable" && <p className="fallback">图片暂不可用，已切换纯文本核验</p>}
    <div id="panel-1" role="tabpanel" aria-labelledby="tab-1" hidden={!photo}>
    {photo&&!out&&<p>{audit?"当前截点没有已核可用图片。请查阅原始文本。":"当时没有可用图片，请查看报料原文。"}</p>}
    {out && <div className="visual-card">
      <div className="visual-head"><strong>{drill?"遮挡演练":"中文演练"} · 原创示意图</strong>
        <b data-risk={v.visual_obstruction_signal}>{v.visual_obstruction_signal?"遮挡待复核":"未提示遮挡"}</b></div>
      <div className="preview">{broken ? <p>预览加载失败。<button onClick={()=>setBroken(false)}>重新读取附件</button></p> :
        <img src={"/api/cases/"+routeId(entry)+"/visual-preview/"+v.image_sha256}
          alt={drill?"脚手架和围挡的模拟盲区":"高校路口磨损标线示意图"} onError={()=>setBroken(true)}/>}
        {!broken&&<span>{audit?out.visual_cues.map(c=>c.cue_id).join(" · ")+"　VISUAL_CANDIDATE · 待人工复核":"图片线索 · 请人工核实"}</span>}</div>
      <div className="visual-body">
        {out.visual_cues.map(c=><p id={"cue-"+c.cue_id} key={c.cue_id} data-selected={selected===c.cue_id} tabIndex={-1}>
          <b>{audit?c.cue_id+" · 视觉候选":"图片线索"}</b>　{c.summary}</p>)}
        <small>局限　{out.image_limitations.join("、")}</small>
        <small>{audit?"演练设定可见时间":"演练记录时间"}　<Time utc={v.visible_at_utc!}/></small>
      </div>
    </div>}
    </div>
    {audit&&entry.case_id==="5587611" && <button className="switch-vision" onClick={toggle}>
      {drill?"返回公开原案":"查看独立遮挡演练"}</button>}
  </div>;
}
function EvidencePath({view}:{view:View}) {
  const p=view.proof;
  return <details className="proof" open={p.manual}>
    <summary>核对证据链 <small>{p.links.length} 条原文引用</small></summary>
    <div className="chain-head">原文　→　观察　→　决策支持　→　草稿</div>
    {p.links.map((r,i)=><a key={i} href={"#ref-"+r.segment_id} data-obs={r.observation_id}>
      <strong>{r.segment_id} → {r.observation_id} → {p.support_refs.includes(r.observation_id)?r.observation_id:""} → {r.segment_id}</strong>
      <Time utc={r.visible_at_utc}/><span>{r.quote}</span></a>)}
    <small>{p.distance_m===null?"按报错点核验，未绑定地图对象":
      "关联对象距原点 "+p.distance_m.toFixed(2)+" 米 · 邻域校验通过"}</small>
  </details>;
}

const riskNames: Record<string,string> = {
  SCAFFOLD:"脚手架", BARRIER:"施工围挡", TEMPORARY_PATH:"临时行人通道", SIGHT_BLOCKED:"视线受阻",
  LOW_QUALITY:"画面覆盖不足", SCAFFOLDING_OR_BARRIER:"疑似脚手架或围挡",
};
const [origin,nearby]=actionRules.actions;
function task(line:ActionLine) {
  const unit=actionRules.actions.find(u=>u.id===line.action)!;
  const scope = unit.id==="L0" ? "（≤ "+origin.max_m+" 米）" :
    unit.id==="LN" ? "（大于 "+origin.max_m+" 米，至多 "+nearby.max_m+" 米）" : "";
  return unit.task+scope;
}

function ActionLedger({view,focus,choose}:{view:View;focus:string;choose:(id:string)=>void}) {
  const a=view.plan, p=view.proof;
  const gates={DIRECT:"核验地点明确",OBSTRUCTION:"遮挡风险高，暂缓补问",
    EVIDENCE:p.manual?"抽取失效，转人工":"图文冲突，转人工",CONTINUE:"进入补问条件检查"};
  const refs=a.direct_refs.length ? a.direct_refs : a.support_refs;
  return <div className="ledger" data-gate={a.gate}>
    <h2><Icon name="queue"/>核验动作<small>合计 <b>{a.total_cost}</b> 个工作单元</small></h2>
    {a.lines.map(l=><button className="unit" key={l.action} data-action={l.action} aria-pressed={l.action===focus} onClick={()=>choose(l.action)}>
      <code>{l.action}</code><span>{view.t02.gate.sector==="east"&&l.action==="LN"?"限标注点以东 · ":""}{task(l)}</span><strong>× {l.cost}</strong>
    </button>)}
    <div className="route-evidence">
      <strong>{gates[a.gate]}</strong>
      {refs.map(id=><a key={id} href={"#ref-"+p.links.find(r=>r.observation_id===id)!.segment_id}>{id} ↗</a>)}
    </div>
    {a.high_obstruction_risk && <div className="risk-links">
      {a.risks.map((r,i)=><a key={i} href={r.cue_id?"#cue-"+r.cue_id:"#ref-"+r.segment_id}>
        {r.cue_id?"图示候选":"原文"} · {riskNames[r.reason]} {r.cue_id??r.segment_id} ↗</a>)}
    </div>}
    <details><summary>复算依据 · {a.rule_version}</summary>
      <p>{a.lines.map(l=>l.action+" × "+l.cost).join(" + ")} = {a.total_cost}。同一动作只计一次，数值表示核验工作量。</p>
      <code>{a.reason}</code><code>{a.config_sha256}</code>
    </details>
  </div>;
}

function Qualification({view,toggle}:{view:View;toggle:()=>void}) {
  const r=view.t02, g=r.gate;
  const explanations:Record<string,string>={
    ELIGIBLE:"已核对演练凭据", RESPONDER_CAPABILITY_UNKNOWN:"缺少本人到场依据",
    HIGH_OBSTRUCTION_RISK:"遮挡风险高，暂停补问", DIRECT_ACTION_IDENTIFIED:"已有明确动作，跳过补问",
    EVIDENCE_BLOCKED:"证据待人工复核", NO_ANSWER_BUDGET:"发问次数已用尽",
    RESPONDER_RANGE_INSUFFICIENT:"观察范围不足", RESPONDER_OBJECT_MISMATCH:"目标对象不一致",
    RESPONDER_TIME_MISMATCH:"观察时段不符",
  };
  return <div className="qualification" data-reason={g.reason}>
    <h2>观察资格<small>已发问 {g.asked_count} / 1</small></h2>
    <p>{explanations[g.reason]}　·　内部候选 {r.candidates.length} 条</p>
    {g.proof && <p>模拟到场 · {g.sector==="east"?"东侧":"周边"} {g.radius_m} 米　<Time utc={g.proof.observed_at}/></p>}
    <code>{g.reason}</code>
    {r.candidates.map(q=><p key={q.question_id}>{q.question_id} · 校验通过　{q.evidence_refs.map(id=>
      <a key={id} href={"#ref-"+view.proof.links.find(l=>l.observation_id===id)?.segment_id}>{id}</a>)}</p>)}
    {r.checks.filter(c=>c.code!=="ACCEPTED").map(c=><code key={c.index}>已拦截 · {c.code}</code>)}
    <small>离线生成 {r.fixture_calls} 次　在线调用 {r.network_calls} 次　收到答复 {r.replies} 条</small>
    {g.note_id===5598799 && <button className="switch-vision" onClick={toggle}>
      {g.source_tag==="SYNTHETIC_DRILL"?"返回公开原案":"查看合格观察者演练"}</button>}
  </div>;
}

function Detail({entry,view,toggle,navigation}:{entry:Entry;view:View;toggle:()=>void;navigation:Navigate}) {
  const [panel,openPanel]=useState<"why"|"draft"|"question"|null>(null);
  // Evidence opens above its caller. Keep the original dialog and its scroll position.
  const [sourceOpen,showSources]=useState(false);
  const [compact,collapse]=useState(false);
  const {audit,change}=useMode();
  const [en,setEn]=useState(false);
  const desk=useDesk(view);
  const [slot,mount]=useState<HTMLDivElement|null>(null);
  const [hover,preview]=useState("");
  const [highlight,mark]=useState("");
  const pointTo=(id:string)=>{
    mark(id);
    preview("");
    const map=document.querySelector(".survey");
    const rect=map?.getBoundingClientRect();
    if(rect&&(rect.top<0||rect.bottom>window.innerHeight))map?.scrollIntoView({block:"center"});
  };
  const {snapshot:s,handoff:h,plan,actions,b,status,last}=desk;
  const focus=actions.some(x=>x===(hover||highlight))?hover||highlight:"";
  useEffect(()=>{mark("");preview("")},[s.input_fingerprint,status,desk.selected]);
  const {lat,lon}=s.coordinates;
  const [copied,setCopied]=useState("");
  const {east,illustration,phase,dual,expanded,price,title,auditReason,plainReason,caption,
    due,nextTitle,benefit,summary,reasoning}=describeCase(entry,view,desk);
  useEffect(()=>{openPanel(null);showSources(false)},[audit,b]);
  function readSource(){
    desk.showPhoto(false);
    if(!audit)showSources(true);
    else requestAnimationFrame(()=>document.querySelector<HTMLElement>("article blockquote")?.scrollIntoView({block:"center"}));
  }
  const failure=view.proof.error??view.trace[9].fallback??view.trace[1].fallback;
  const [opened,setOpened]=useState(!view.proof.manual&&!failure);
  const manualEntry=!audit&&!b&&!status&&(view.proof.manual||!!failure);
  const recoveryText=failure==="MODEL_INVALID_OUTPUT_EXHAUSTED"?"AI 两次返回格式有误，原话和任务已保留。":
    failure==="MODEL_TIMEOUT"?"AI 未能及时回复。原话和待核任务已保留。":
    failure==="MODEL_KEY_MISSING"?"未配置密钥，当前使用离线回放。":"";
  async function copy() {
    try {
      if(!audit){
        const question=h.question;
        await navigator.clipboard.writeText([
          "现场核验草稿 · 未发送",sourceLabel[s.source_tag]+" · "+timeLabel(h.cutoff_utc),h.target,lat+", "+lon,
          ...h.next_actions.map((task,i)=>(i+1)+". "+fieldInstruction(task,false)),
          ...(question?[en?question.en:question.zh,...(en?question.input_hints_en:question.input_hints_zh)]:[]),
          ...h.completion_checks.map(check=>fieldInstruction(check,false)),h.reopen_when,
          ...s.allowed_segments.filter(x=>h.evidence.includes(x.segment_id)).map(x=>timeLabel(x.visible_at_utc)+"　"+x.text)
        ].join("\n"));
      }else await navigator.clipboard.writeText(["#"+entry.case_id, entry.source_tag,view.trace[0].adapter,h.cutoff_utc,
        h.state+" · "+stateLabels[h.state],view.proof.error,h.assignee_role,h.target,
        ...(h.question?["补问草稿 · 未发送",h.question.zh,...h.question.input_hints_zh,h.question.en,...h.question.input_hints_en]:[]),
        ...h.next_actions,
        "待核工作量 "+view.plan.total_cost+" 单元 · "+view.plan.rule_version+" · "+view.plan.reason,
        ...view.plan.lines.map(l=>l.action+" "+task(l)+" × "+l.cost),
        ...view.plan.risks.map(r=>riskNames[r.reason]+" · "+(r.cue_id??r.segment_id)),
        "未确认项　"+h.unknowns.join("、"),"完成判据　"+h.completion_checks.join("、"),"重开条件　"+h.reopen_when,
        ...s.allowed_segments.filter(x=>h.evidence.includes(x.segment_id)).map(x=>x.segment_id+" "+x.visible_at_utc+" "+x.text),
        ...(view.vision.output?.visual_cues.map(c=>c.cue_id+" 视觉候选 · 示意图 "+c.summary)??[]),
        view.draft_fingerprint].filter(Boolean).join("\n"));
      setCopied("已复制");
    } catch {setCopied("请手动选择草稿复制");}
  }
  const sources=<>
      {desk.toolbar}
      {desk.timeline}
      <VisualEvidence entry={entry} view={view} toggle={toggle} photo={desk.photo} selected={desk.selected}/>
  </>;
  const draft=opened && !status && <div className="draft">
        <h2>{audit?"人工核验草稿":"交接前请核对 · 未发送"}{!b&&<button className="copy" onClick={copy}><Icon name="copy"/>{copied||"复制草稿"}</button>}</h2>
        <dl><dt>接手人</dt><dd>{audit?h.assignee_role:h.assignee_role.replace("OSM 编辑者","地图编辑者")}</dd><dt>核验范围</dt><dd>{h.target}</dd></dl>
        {h.question && <ReplyPanel en={en} setEn={setEn} view={view} route={routeId(entry)}/>}
        <h3>下一步动作</h3>
        <ol>{h.next_actions.map((a,i)=><li key={a}><span>{i+1}</span>{audit?a:fieldInstruction(a,false)}</li>)}</ol>
        <h3>完成判据</h3>
        {h.completion_checks.map(check=><p key={check} className={check.startsWith("现场注意事项")?"field-note":undefined}>{audit?check:fieldInstruction(check,false)}</p>)}
        <h3>未确认项</h3><p>{h.unknowns.join("、")}</p>
        <h3>重开条件</h3><p>{h.reopen_when}</p>
        <div className="refs">原文依据 {h.evidence.map(id=><a href={(b?"#B-":"#ref-")+id} key={id}>{audit?id:"第 "+(s.allowed_segments.findIndex(x=>x.segment_id===id)+1)+" 条原话"}</a>)}</div>
        {!!h.visual_evidence.length && <div className="refs visual-refs">{audit?"视觉候选":"图片线索"}
          {h.visual_evidence.map((id,i)=><a href={"#cue-"+id} key={id}>{audit?id:"图片 "+(i+1)}</a>)}<small>示意图 · 仅供复核</small></div>}
        {audit&&!b&&<EvidencePath view={view}/>}
        {audit&&!b&&<details className="trace"><summary>查看指纹与判定依据</summary>
          <p>{view.trace[0].adapter} · {h.reason_codes[0]}</p><p>输入指纹</p><code data-audit="input">{s.input_fingerprint}</code><p>草稿指纹</p><code data-audit="draft">{view.draft_fingerprint}</code>
          <p>运行编号</p><code data-audit="run">{view.trace[0].run_id}</code>
          <p>业务截点</p><code data-audit="cutoff">{s.cutoff_utc}</code>
          <p>资料来源</p><code data-audit="source">{s.source_tag}</code>
          <p>截点缓存键</p><code>{view.cache_key}</code>
          <p>T05 · {view.vision.reason} · {view.vision.origin}</p>
          {view.vision.image_sha256 && <code>{view.vision.image_sha256}</code>}
        </details>}
      </div>;
  return <div className={audit?"scene":"scene atlas"} onClick={e=>{
    if(!audit&&(e.target as Element).closest(".go-back"))showSources(false);
    const jumped=desk.visit(e);
    if(!audit&&jumped)showSources(true);
  }}>
    {audit&&<div className="context" tabIndex={-1}>
      <strong>{caseLabel(entry.case_id,true)}</strong><span>{s.source_tag==="OSM_BENCHMARK"?"国际公开基准":s.source_tag==="SYNTHETIC_DRILL"?"独立合成演练":"中文迁移演示"}</span>
      <span><Icon name="clock"/> {(b?"B":entry.checkpoint)+" · "+s.cutoff_utc}</span>
      <b>{title}</b><span>{dual?desk.seal.stage:view.sheets?"模型辅助 · 人工复核":"本地回放"}</span>
    </div>}
    <article data-note-id={entry.case_id} aria-label="核验范围">
      {audit&&<>
        <div className="case-meta"><b>{caseLabel(entry.case_id,true)}</b><span>{entry.source_tag}</span></div>
        <h1>{entry.title}</h1>{b&&<div className="revealed-target">{h.target}</div>}
        <div className="cut"><Icon name="clock"/>截点 {b?"B":entry.checkpoint}<Time utc={s.cutoff_utc}/></div>
        {opened&&!b&&!status&&view.t02.candidates.length>1&&<RankPanel view={view}/>}
      </>}
      <div className="location">
        {audit&&<h2><Icon name="pin"/>{s.source_tag==="DOMAIN_EXTENSION_DEMO"?"模拟坐标":"报错坐标"}<small>{lat}, {lon}</small></h2>}
        <CoordinateMap key={String(!!b)} pin={s.coordinates} scope={s.input_fingerprint}
          onTask={id=>{collapse(false);mark(id)}} task={focus} onPin={readSource} studio illustrated={illustration}
          pending={actions} east={view.t02.gate.sector==="east"} expanded={expanded} priority={desk.priority}
          withdrawn={!!last?.withdrawal} streets={s.source_tag==="OSM_BENCHMARK"&&(!dual||!!b)}
          active={desk.selected} risk={plan.high_obstruction_risk} image={!!view.vision.output}/>
        {audit&&s.object_refs.length>0 && <p>关联对象　{s.object_refs.join("、")}</p>}
      </div>
      {!audit&&<div className="atlas-tray" id="tasks" data-compact={compact}>
        <div className="tray-top">
          <h2><Glyph name="checks" size={19}/>现场核验清单 <span aria-live="polite">{due} 项待核</span></h2>
          <small className="tray-caption">点选任务，在地图上查看</small>
          <button aria-label={compact?"展开核验清单":"收起核验清单"} aria-expanded={!compact} onClick={()=>collapse(!compact)}>
            <span>{compact?"展开":"收起"}</span><Glyph name="down" size={16}/>
          </button>
        </div>
        <div hidden={compact}>
          <Tasks actions={actions} east={east} focus={focus} preview={preview} choose={pointTo}
            paused={status?.discharged_actions.includes("LN")} restored={last?.restored_action_ids.includes("LN")}/>
        </div>
      </div>}
      {audit&&sources}
      {audit&&!b&&<TextEvidence key={view.cache_key} view={view}/>}

      {audit&&!b&&!status&&<Qualification view={view} toggle={toggle}/>}
      {audit&&opened&&!b&&!status&&view.t02.candidates.length<=1&&<RankPanel view={view}/>}
    </article>
    <aside id="task-desk" tabIndex={-1} data-state={phase}>
      {!audit&&<div className="context report-head" tabIndex={-1}>
        <div className="report-top">
          <span className="source-kind" data-source={s.source_tag}><Glyph name={s.source_tag==="OSM_BENCHMARK"?"flag":"compass"} size={16}/>
            {s.source_tag==="OSM_BENCHMARK"?"公开报错":s.source_tag==="DOMAIN_EXTENSION_DEMO"?"中文演练":"模拟演练"}</span>
          <CaseStepper {...navigation}/>
        </div>
        <h1>{caption}</h1>
        <Incoming snapshot={s} actions={actions} east={east} later={!!b} expanded={expanded}
          reply={status?.reason} withdrawn={!!last?.withdrawal} located={!!desk.priority}
          question={!!h.question} risk={plan.gate==="OBSTRUCTION"} manual={view.proof.manual}/>
        {b&&<div className="revealed-target">{expanded&&<b>新增东北侧排查范围</b>} {h.target}
          {expanded&&<p>黄色区域只标出方位，现场需分开核对两处设施。</p>}</div>}
      </div>}
      <div className="state" id="decision" tabIndex={-1} aria-live="polite" data-question={!audit&&!status?h.question?.question_id:undefined}><div>
        {audit?<b>{phase}</b>:<Glyph name={status?"refresh":h.question?"chat":h.state==="DIRECT"?"checks":"marker"} size={19}/>}
        <strong>{audit?title:nextTitle}</strong><small>{price} 项待核</small>
        {!audit&&!status&&h.question&&<span className="not-sent">未发送</span>}
        {!audit&&<button type="button" className="why-link" onClick={()=>openPanel("why")}><Glyph name="help" size={15}/>为什么</button>}
        </div><p>{audit?auditReason:manualEntry&&recoveryText&&view.proof.manual?recoveryText:summary}</p>
        {manualEntry&&<div className="guard-notice">
          {!view.proof.manual&&recoveryText&&<span>{recoveryText}</span>}
          <button type="button" aria-haspopup="dialog" onClick={()=>{setOpened(true);openPanel("draft")}}>
            <Glyph name="file" size={16}/>查看人工核验草稿
          </button>
        </div>}
        {!audit&&!status&&h.question&&<div className="question-help">
          <button onClick={()=>openPanel("question")}>中英文与填答提示 <Glyph name="right" size={14}/></button>
          {!!benefit&&<span>回答明确可少查 {benefit} 项</span>}
        </div>}
      </div>
      <div ref={mount} className="quick-slot"/>
      {dual&&audit&&<a className="review-entry" href="#review-lock">{b?"查看首判与历史对照":desk.seal.stage+" · 进入审阅"} <Icon name="arrow"/></a>}
      {!audit&&<>
        {opened&&!b&&!status&&view.t02.candidates.length>1&&<RankPanel view={view}/>}
        {s.note_id===5598799&&<button className="switch-vision" onClick={toggle}>{entry.source_tag==="SYNTHETIC_DRILL"?"返回公开原案":"查看合格观察者演练"}</button>}
        {entry.case_id==="5587611"&&<button className="switch-vision" onClick={toggle}>{entry.source_tag==="SYNTHETIC_DRILL"?"返回公开原案":"查看独立遮挡演练"}</button>}
        {!h.question&&!status&&<div className="field-plan">
          <h2>交给现场核验员</h2>
          {!b&&<p>{h.target}</p>}
          <ol>{h.next_actions.map((text,i)=><li key={i}><span>{i+1}</span>{text.replace(/^(L0|LN|T|R) · /,"")}</li>)}</ol>
        </div>}
        <div className="atlas-links">
          <button onClick={()=>showSources(true)}><Glyph name={view.vision.output?"photo":"clock"} size={16}/>{view.vision.output?"原话与照片":"报错记录"}</button>
          {draft&&!manualEntry&&<button onClick={()=>openPanel("draft")}><Glyph name="file" size={16}/>核验草稿</button>}
        </div>
        {sourceOpen&&<Sheet title="报错记录" close={()=>{showSources(false);if(desk.selected)desk.back()}} kind="sources-sheet">
          <div className="source-scope">{sourceLabel[s.source_tag]} · {timeLabel(s.cutoff_utc)}<p>{lat}, {lon}</p></div>
          {sources}
        </Sheet>}
        {panel==="why"&&<Sheet title="为什么这样处理" close={()=>openPanel(null)} kind="reason-sheet">
          {status?<div className="reason-live"><p>{plainReason}</p><p>只允许补问一次。收到的答复会和首次报错一起交给核验人员。</p></div>:b?<p className="reason-live">{h.target}</p>:<>
            <Steps view={view} reason={reasoning}/>
            {opened&&<LocationCheck view={view}/>}
          </>}
          <button className="audit-link" onClick={()=>change(true)}><Glyph name="code" size={16}/>查看技术审计 <Glyph name="right" size={15}/></button>
        </Sheet>}
        {panel==="question"&&h.question&&!status&&<Sheet title="补问与填答提示" close={()=>openPanel(null)} kind="answer-sheet">
          <ReplyPanel en={en} setEn={setEn} view={view} route={routeId(entry)}/>
        </Sheet>}
        {panel==="draft"&&draft&&<Sheet title="核验草稿" close={()=>openPanel(null)} kind="draft-sheet">{draft}</Sheet>}
      </>}
      {audit&&!b&&!status&&<Pipeline rows={view.trace} view={view}/>}
      {audit&&opened&&!status&&!b&&<ActionLedger view={view} focus={focus} choose={pointTo}/>}
      {audit&&(b||status)&&<div className="current-plan">
        <b>当前待核 · 成本 {price}</b>
        {actions.map(id=><button type="button" key={id} aria-pressed={focus===id} onClick={()=>pointTo(id)}>{id}　{actionRules.actions.find(x=>x.id===id)?.task}</button>)}
        {last?.draft.filter(d=>!actionRules.actions.some(a=>d===a.task)).map((d,i)=><p key={i}>{d}</p>)}
      </div>}
      {audit && failure && !b && <div className="guard-notice" role="status">
        <strong>{failure==="MODEL_KEY_MISSING"?"未配置密钥，已启用离线确定性回放":
          failure==="MODEL_TIMEOUT"?"模型响应超时，已保留可信原文和待核任务":
          failure==="MODEL_INVALID_OUTPUT_EXHAUSTED"?"AI 输出格式无效，修复次数已用尽":
          view.proof.manual?"未能核实提取结果，已保留原文":"线索需复核"}</strong>
        {audit&&<code>{failure} {view.proof.field==="$"?"":view.proof.field}</code>}
        {!opened && !status && <button onClick={()=>setOpened(true)}>查看人工核验草稿</button>}
      </div>}
      {audit&&draft}
    {h.question?.question_id==="q_location" && <Workflow slot={slot} language={{en,setEn}} view={view} route={routeId(entry)} onFlow={desk.setFlow}/>}
      {audit&&opened&&!b&&!status&&view.sheets&&<details className="trace" data-sheets>
        <summary>本次核验交接 · 中文 / English</summary>
        {view.sheets.map(z=><section key={z.language} lang={z.language}>
          <h3>{z.status_text} · {z.pending_actions.join(" / ")} · {z.total_cost}</h3>
          <p>{z.handoff.target}</p>
          {z.handoff.next_actions.map(a=><p key={a}>{a}</p>)}
          {z.evidence_index.map(p=><a key={p.segment_id} href={"#ref-"+p.segment_id}>{p.segment_id} · {p.visible_at_utc} </a>)}
        </section>)}
      </details>}
      {(!dual||view.sheets&&!b)&&(!view.sheets||opened)&&(!h.question||(!audit&&h.question.question_id!=="q_location"))&&<div className="paper-area"><Transfer run={view.sheets?view.trace[0].run_id:undefined} route={routeId(entry)} context={{scope:"base"}} fingerprint={view.snapshot.input_fingerprint}/></div>}
      {!audit&&b&&desk.seal.laterLock&&<div className="paper-area"><Transfer key={desk.seal.laterLock}
        route={routeId(entry)} context={{scope:"later",lock_id:desk.seal.laterLock}} fingerprint={s.input_fingerprint}/></div>}
      {audit&&<section className="audit-summary">
        <h2>规则依据与指纹</h2>
        <p>{plan.rule_version} · {plan.reason} · {s.source_tag}</p>
        <code>{s.input_fingerprint}</code><code>{b?.draft_fingerprint??view.draft_fingerprint}</code>
        <p>原文 → 观察 → 决策 → 交接</p>
        {(b?.proof??view.proof).links.map((r,i)=><a key={i} href={(b?"#B-":"#ref-")+r.segment_id}>
          {r.segment_id} → {r.observation_id} → {(b?.proof??view.proof).support_refs.includes(r.observation_id)?r.observation_id:"未引用"} → {r.segment_id}</a>)}
        <details><summary>本次计算记录</summary><pre>{JSON.stringify({plan,proof:b?.proof??view.proof,
          ...(!b?{stages:view.trace,gate:view.t02.gate,visual:view.vision.status}:{}),
          actions,withdrawn_action_ids:status?.withdrawn_action_ids},null,2)}</pre></details>
      </section>}
    </aside>
    {dual&&<Disclosure slot={slot} view={view} update={desk.setSeal}/>}
  </div>;
}

const competition:Entry={case_id:"CN-25",checkpoint:"T0",title:"三类补问如何取舍",
  mode:"offline_replay",source_tag:"SYNTHETIC_DRILL"};

export default function Workbench({entries,first,initial,issue}:{first?:Entry;entries:Entry[];initial:View|null;issue:string}) {
  const {audit}=useMode();
  const [drawer,open]=useState(false);
  const [submission,advance]=useState(0);
  const [customMode,setCustomMode]=useState("核验准备中");
  const [custom,loadCustom]=useState<Intake|null>(null);
  const [entry,setEntry]=useState<Entry|undefined>(first);
  const returnCase=useRef(first);
  const [view,setView]=useState(initial);
  const [error,setError]=useState(issue);
  const [rows,progress]=useState<StageEvent[]>([]);
  const [frozen,preserve]=useState<ReviewInput|null>(null);
  const request=useRef<AbortController|null>(null);
  useEffect(()=>()=>request.current?.abort(),[]);
  async function select(next:Entry) {
    loadCustom(null);open(false);
    request.current?.abort();
    const current=new AbortController();
    request.current=current;
    progress([]); preserve(null);
    setEntry(next); setView(null); setError("");
    try {
      const data=await read(next,current.signal,x=>{if(!current.signal.aborted) progress(x);},
        s=>{if(!current.signal.aborted) preserve(s);});
      if(!current.signal.aborted) setView(data);
    } catch(e) {if(!current.signal.aborted) setError(message(e));}
  }
  const mode=(view?.trace??rows)[0]?.adapter;
  const navigation:Navigate={cases:[...entries.filter(x=>x.source_tag==="DOMAIN_EXTENSION_DEMO"),
    ...entries.filter(x=>x.source_tag!=="DOMAIN_EXTENSION_DEMO"),competition],current:entry,choose:next=>{
    window.scrollTo(0,0);
    if(view&&entry&&routeId(next)===routeId(entry)){
      document.getElementById("task-desk")?.scrollTo(0,0);return;
    }
    void select(next);
  }};
  return <>
    {drawer&&<IntakeDrawer previous={custom} close={()=>open(false)} start={data=>{
      request.current?.abort();progress([]);preserve(null);setView(null);setError("");setEntry(undefined);
      if(entry)returnCase.current=entry;
      advance(n=>n+1);setCustomMode("核验准备中");loadCustom(data);open(false);window.scrollTo(0,0);
    }}/>}
    <a className="skip" href={audit?"#task-desk":"#decision"}>跳至核验操作</a>
    {!audit?<AtlasHeader {...navigation} create={()=>open(true)} offline={mode==="offline"}
      mode={custom?customMode:mode==="local"?"本机模型":mode==="online"?"在线模型":mode==="missing_key"?"无密钥 · 离线回放":mode?"离线演示":"核验准备中"}/>:
    <header><div className="brand"><span className="crosswalk"/><strong>只补问一句</strong>
      <span className="subtitle">过街设施核验工作台</span>
      <span className="offline">{custom?customMode:mode==="local"?"本机兼容模型":mode==="online"?"在线模型":mode?"离线确定性回放":"核验准备中"} <small>{mode==="missing_key"?"缺少密钥":mode==="offline"?"免 Key":view?.proof.manual?"转人工":""}</small></span><Switch/></div></header>
    }
    <main className={audit?undefined:custom?"atlas-custom":"atlas-main"}>
      {audit&&<nav aria-label="案例列表">
        <h2><Icon name="queue"/>核验案例<small>{entries.length} 例</small></h2>
        <button className="intake-open" onClick={()=>open(true)} aria-haspopup="dialog">＋ 新建／导入报错</button>
        <select aria-label="切换案例" value={entry?.case_id??""} onChange={e=>select([...entries,competition].find(x=>x.case_id===e.target.value)!)}>
          {custom&&<option value="" disabled>当前自主录入</option>}
          {entries.map(x=><option key={x.case_id} value={x.case_id}>{caseLabel(x.case_id,audit)}　{x.title}</option>)}
          <option value={competition.case_id}>合成演练 · {competition.title}</option>
        </select>
        {["OSM_BENCHMARK","DOMAIN_EXTENSION_DEMO"].map(tag=>
          <div className="group" key={tag}><h3>{tag==="OSM_BENCHMARK"?"国际公开基准":"中文迁移演示"}</h3>
          {entries.filter(x=>x.source_tag===tag).map(x=>
            <button key={x.case_id} data-id={x.case_id} aria-current={x.case_id===entry?.case_id?"true":undefined} onClick={()=>select(x)}>
              <span>{caseLabel(x.case_id,audit)} <em>{tag==="OSM_BENCHMARK"?"OSM":"演示"}</em></span><strong>{x.title}</strong><Icon name="arrow"/>
            </button>)}</div>)}
        <div className="group"><h3>独立演练 · 不计入评测</h3>
          <button data-id={competition.case_id} aria-current={entry?.case_id===competition.case_id?"true":undefined}
            onClick={()=>select(competition)}><span>{caseLabel(competition.case_id,audit)} <em>合成</em></span>
            <strong>{competition.title}</strong><Icon name="arrow"/></button>
        </div>
      </nav>}
      {custom?<CustomDesk status={setCustomMode} key={submission} form={custom} edit={()=>open(true)} clear={()=>{
        window.scrollTo(0,0);
        const origin=returnCase.current??navigation.cases[0];
        if(origin)void select(origin);else location.reload();
      }}/>:entry && view ? <Detail key={routeId(entry)} entry={entry} view={view} navigation={navigation} toggle={()=>{
        const original=entries.find(x=>x.case_id===entry.case_id)!;
        select(entry.source_tag==="SYNTHETIC_DRILL" ? original :
          {...original,source_tag:"SYNTHETIC_DRILL",title:entry.case_id==="5598799"?"观察资格 · 合成演练":"施工遮挡 · 独立演练"});
      }}/> :
        <div className="notice" role={error?"alert":"status"}>
          <h2>{entry?caseLabel(entry.case_id,audit):"案例目录"}　{error?"读取失败":"已切换案例，正在读取快照与草稿…"}</h2>
          {!error&&entry&&<>{audit?<Pipeline rows={rows}/>:<p>已完成 {Math.floor(rows.length/2)} / 6 步核查</p>}<button onClick={()=>{
            request.current?.abort();progress([]);setError("已取消本轮核验。");
          }}>取消本轮核验</button></>}
          {error&&frozen&&<div className="raw-safe"><b>仅保留已核原文 · 转人工核验</b>
            <p>核对原位、邻近范围、现场时段与施工遮挡。暂不采纳本次计算结果。</p>
            {frozen.allowed_segments.map(x=><p key={x.segment_id}>{x.visible_at_utc}　{x.text}</p>)}</div>}
          {error && <><p>{error}</p><button onClick={()=>entry?select(entry):location.reload()}>重新读取</button></>}
        </div>}
    </main>
    {(audit||custom)&&<footer><span>仅供人工核验，不自动改图或关单。</span><a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap contributors · ODbL</a></footer>}
  </>;
}
