"use client";

import {createContext, useContext, useEffect, useState, type ReactNode} from "react";
import {actionRules} from "../src/types/contracts";
import type {View} from "./read";

const Mode = createContext<{audit:boolean;change:(active:boolean)=>void}>({audit:false,change:()=>{}});
export const useMode = () => useContext(Mode);
const preference = "crossing.view";
export function Presentation({children}:{children:ReactNode}) {
  const [audit,set]=useState(false);
  useEffect(()=>{
    try {set(localStorage.getItem(preference)==="audit");} catch {/* Storage can be disabled. */}
  },[]);
  function change(active:boolean) {
    set(active);
    try {localStorage.setItem(preference,active?"audit":"friendly");} catch {/* Keep the in-memory choice. */}
  }
  return <Mode.Provider value={{audit,change}}>
    <div data-view-mode={audit?"audit":"friendly"}>{children}</div>
  </Mode.Provider>;
}

export function Switch() {
  const {audit,change}=useMode();
  return <div className="view-switch" role="group" aria-label="显示方式">
    <button aria-pressed={!audit} onClick={()=>change(false)}>直观模式</button>
    <button aria-pressed={audit} onClick={()=>change(true)}>技术审计</button>
  </div>;
}

export const verdict={WAIT:"先不打扰，现场核查",ASK:"建议补问 1 句 · 未发送",DIRECT:"线索明确，直接交接"};
export const sourceLabel={OSM_HOLDOUT:"独立留出案例",OSM_BENCHMARK:"真实路网案例",DOMAIN_EXTENSION_DEMO:"国内城市场景 · 模拟",SYNTHETIC_DRILL:"互动演练示例"};
export const timeLabel=(utc:string)=>utc.slice(0,16).replace("T"," ")+" 世界时";
export const taskLabel:Record<string,string>={L0:"原点核查",LN:"周边搜寻",T:"施工排查",R:"历史核对"};

// Bind translations to exact visible text. An unseen comment never inherits a case-level translation.
const translations=new Map([
  ["Crossing island removed - is this temporary or permanent?","过街安全岛被拆了，是临时拆除，还是永久取消？"],
  ["no traffic island here, can see new asphalt","这里没有安全岛，能看到新铺的沥青。"],
  ["No crossing here","这里没有过街点。"],
  ["Crossing does not exist","这里没有过街设施。"],
  ["scaffolding over the pavement on the south side","南侧人行道上方搭了脚手架。"],
  ["I can't see any markings where a crossing *used* to be","我在原来的过街点看不到任何标线。"],
  ["Crossing set back from junction","过街点和路口之间隔了一段距离。"],
  ["Is there a pedestrian crossing (with at least kerb modifications and/or tactile paving) on Avenue Road at its junction with Outer Circle?","在 Avenue Road 与 Outer Circle 的交叉口，是否有人行过街设施，例如降低的路缘石或盲道铺装？"],
]);
export const translated=(text:string)=>translations.get(text);

// Project only the visible record and the live action list. Notes do not establish ground truth.
export function Incoming({snapshot,actions,east,later,expanded,reply,withdrawn,located,question,risk,manual}:{
  snapshot:View["snapshot"];actions:readonly string[];east:boolean;later:boolean;expanded:boolean;
  reply?:string;withdrawn:boolean;located:boolean;question:boolean;risk:boolean;manual:boolean;
}){
  const source=snapshot.allowed_segments.find(item=>item.text);
  if(!source)return null;
  const reading=translated(source.text);
  const around=east?"沿东侧 30 米找同一处设施":"在周边 30 米内找同一处设施";
  const first=expanded?"先查原点，再查路口东北侧":located?"先去回复给出的点位核对":
    actions.includes("L0")?"先检查原标注点 5 米内":actions.includes("LN")?around:
    actions.includes("T")?"先到现场核对施工遮挡":"先核对历史记录";
  const next=withdrawn?"旧定位已撤回，恢复搜寻。":
    reply==="BOUNDED_NEGATIVE"?"查过的范围暂缓搜寻，记录当时未见。":
    located?"暂缓沿街搜寻，其他核验照常。":
    reply==="PARTIAL"?"只看清了一部分，查找范围不变。":
    reply==="WRONG_OBJECT"||reply==="CONFLICT"?"这条回复不能缩小查找范围。":
    expanded?"后续有人提到这个方向，位置仍待核实。":
    manual?"请按原文逐项人工核对。":
    risk?"留意被挡住的地方，未看清的路段仍要查。":
    question?"本次演练已确认目击者能核查"+(east?"东侧":"周边")+"。":
    actions.length===1?"位置线索足够交接，现场仍需确认。":"到场情况还不清楚，先按原文查。";
  return <div className="incoming">
    <div><a href={(later?"#B-":"#ref-")+source.segment_id} aria-label={reading?"查看报错原文和译文":"查看报错原文"}>
      <span>{reading?"报错原文 · 译文":"报错原文"} ↗</span>
      <p>{reading||source.text}</p></a></div>
    <div className="next-brief">
      <strong>{first}</strong>
      <p>{!located&&actions.includes("L0")&&actions.includes("LN")&&!expanded?"再"+around+"。":""}{next}</p>
    </div>
  </div>;
}

const cards:Record<string,[string,string,string,string]>={
  L0:["核查原点","查看标注点是否还有斑马线或安全岛。","原位","M12 22S4 15 4 9a8 8 0 0 1 16 0c0 6-8 13-8 13ZM15 9a3 3 0 1 1-6 0 3 3 0 1 1 6 0"],
  LN:["搜寻周边","沿相邻路段找一找，过街点是否移了位置。","沿街","M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM15 15l6 6"],
  T:["排查施工遮挡","记下围挡、脚手架和看不清的区域。","视线","M2 6h20v9H2zM5 15v5m14-5v5M3 14l6-8m0 9 7-9m0 9 6-7"],
  R:["核对历史变更","对照旧记录，分清临时改道与永久拆除。","时间","M3 11a9 9 0 1 1 2 7M3 4v7h7m2-4v6l4 2"],
};
type Tasks={actions:readonly string[];paused?:boolean;restored?:boolean;focus?:string;preview?:(id:string)=>void;choose:(id:string)=>void;east?:boolean};
export function Tasks({actions,paused,restored,focus,choose,east,preview}:Tasks){
  return <section className="patrol" aria-label="现场巡检任务">
    <h2>现场巡检任务 <small aria-live="polite">{actions.length} 项待核</small></h2>
    {actionRules.actions.map(unit=>{
      const id=unit.id, hold=paused&&id==="LN", back=restored&&id==="LN";
      if(!hold&&!actions.includes(id))return null;
      const [title,body,tag,path]=cards[id];
      return <button key={id} data-action={id} data-change={hold?"paused":back?"restored":"active"}
        onPointerMove={e=>{if(!hold&&e.pointerType==="mouse")preview?.(id)}} onMouseLeave={()=>preview?.("")}
          onFocus={()=>preview?.(id)} onBlur={()=>preview?.("")}
          aria-pressed={id===focus} disabled={hold} onClick={()=>choose(id)}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d={path}/></svg>
        <span><b>{id==="LN"&&east?"向东搜寻":title}<span className="task-radius">{"max_m" in unit?" "+unit.max_m+" 米":""}</span></b>
          <small>{back?"证据失效 · 已恢复排查":hold?"暂时省去，出现反证时恢复":id==="LN"&&east?"只在标注点以东查找同一处过街设施。":body}</small>
        </span><em>{hold?"已省去":back?"已恢复":id==="LN"&&east?"东侧":tag}</em>
      </button>;
    })}
  </section>;
}

export function Steps({view,reason}:{view:View;reason:string}){
  const a=view.snapshot.allowed_segments;
  const source=a.find(s=>s.text);
  const first=source?.text??"仅有事件记录，需人工核查。";
  const lines=[
    ["报错人怎么说",translated(first)??first],
    ["为何这样决定",reason],
    ["给现场的建议",view.proof.manual?"原文已保留，请人工核对所有任务。":view.handoff.question?"若现场被挡住、有人认错路口，保留全部任务，记下看不清的位置。":
      view.plan.gate==="OBSTRUCTION"?"先查看围挡和视线盲区，记录查不到的位置。":view.handoff.next_actions[0]??view.handoff.target],
  ];
  return <section className="plain-steps">
    <ol>{lines.map(([name,value],i)=><li key={name}><b>{name}</b><p>{i===0&&source?<a href={"#ref-"+source.segment_id}>{value}</a>:value}</p></li>)}</ol>
    <details><summary>查看核验步骤和耗时</summary>
      <ul>{view.trace.filter((_,i)=>i%2===1).map((row,i)=>
        <li key={row.stage}>{["确认可见时间","核对报料原文","检查图片线索","检查发问条件","比较候选问句","生成交接单"][i]}
          <span>{{completed:"完成",blocked:"已拦截",error:"异常",skipped:"已跳过",started:"进行中"}[row.status]} · {row.elapsed_ms.toFixed(1)} 毫秒</span></li>)}</ul>
      <p>{view.vision.output?"图像只提供线索，需人工复核。":view.vision.status==="absent"?"没有附图，仅核对文字。":"图片暂不可用，仅核对文字。"}</p>

    </details>
  </section>;
}
