"use client";

import {useEffect, useRef, useState, type ReactNode} from "react";
import type {Entry} from "./read";
import {useMode} from "./presentation";
import Guide from "./guide";

const paths = {
  map: "M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2zM9 3v16m6-14v16",
  layers: "M2 8l10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5",
  library:"M3 5h7l2 3h9v11H3zM7 12h9m-9 3h5",
  guide: "M12 6C9 4 5 4 2 5v14q5-2 10 0 5-2 10 0V5c-3-1-7-1-10 1v13",
  plus:"M12 5v14M5 12h14",
  code:"M7 6l-5 6 5 6M17 6l5 6-5 6M14 3l-4 18",
  x:"M6 6l12 12M18 6L6 18",
  left:"M15 6l-6 6 6 6",
  right:"M9 6l6 6-6 6",
  down:"M6 9l6 6 6-6",
  next:"M4 12h16m-6-6 6 6-6 6",
  flag:"M5 21V4c4-3 9 3 15 0v10c-6 3-11-3-15 0",
  out:"M10 5H4v15h15v-6M14 4h6v6M10 14L20 4",
  target:"M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0ZM12 1v4m0 14v4M1 12h4m14 0h4M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z",
  focus:"M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6",
  norm:"M3 9h6V3m6 0v6h6m0 6h-6v6m-6 0v-6H3",
  checks:"M9 3H5a2 2 0 0 0-2 2v15h18V5a2 2 0 0 0-2-2h-4M9 2h6v4H9zM7 12l3 3 6-6",
  file:"M6 2h9l5 5v15H4V2h2zm8 0v6h6m-12 4h8m-8 4h6",
  chat:"M7 19l-4 3V6a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3zM8 9h8m-8 4h5",
  help:"M22 12A10 10 0 1 1 2 12a10 10 0 1 1 20 0ZM9 9a3 3 0 1 1 5 2.3c-1 .8-2 1.2-2 2.7M12 17h.01",
  clock:"M21 12a9 9 0 1 1-9-9 9 9 0 0 1 9 9ZM12 7v5l3 2",
  marker:"M20 10c0 5-8 12-8 12s-8-7-8-12a8 8 0 1 1 16 0ZM15 10a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  note:"M13 4H4v16h16v-9M10 14l.6-3.6L19 2l3 3-8.5 8.5z",
  refresh:"M20 6v5h-5M4 18v-5h5M20 11a8 8 0 0 0-14-5M4 13a8 8 0 0 0 14 5",
  tick:"M4 12l5 5L20 6",
  grid:"M3 3h18v18H3zM9 3v18m6-18v18M3 9h18M3 15h18",
  photo:"M3 4h18v16H3zM3 17l6-6 4 4 3-3 5 5M16 8h.1",
  compass:"M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM15.8 8.2l-2.1 5.5-5.5 2.1 2.1-5.5z",
};
export function Glyph({name,size=18}:{name:keyof typeof paths;size?:number}){
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]}/></svg>;
}

// React can remove a dialog before the passive effect closes it. In that
// case native focus restoration has already been lost. Return only to the
// connected opener, never to a previous case or through another open sheet.
export function useModalDialog(){
  const ref=useRef<HTMLDialogElement>(null);
  useEffect(()=>{
    const dialog=ref.current!;
    const opener=document.activeElement;
    dialog.showModal();
    return ()=>{
      dialog.close();
      if(opener instanceof HTMLElement && opener.isConnected && document.activeElement===document.body){
        opener.focus({preventScroll:true});
      }
    };
  },[]);
  return ref;
}

export function Sheet({title,close,children,kind=""}:{title:string;close:()=>void;children:ReactNode;kind?:string}){
  const ref=useModalDialog();
  return <dialog ref={ref} className={"atlas-sheet "+kind} aria-label={title} onCancel={close}
    onClick={e=>{if(e.target===e.currentTarget)close()}}>
    <div className="sheet-inner">
      <div className="atlas-sheet-heading"><h2>{title}</h2><button type="button" aria-label="关闭面板" onClick={close}><Glyph name="x" size={21}/></button></div>
      {children}
    </div>
  </dialog>;
}

export type Navigate={cases:Entry[];current?:Entry;choose:(entry:Entry)=>void};
export function CaseStepper({cases,current,choose}:Navigate){
  const index=cases.findIndex(x=>x.case_id===current?.case_id);
  if(index<0||cases.length<2)return null;
  return <div className="case-stepper" aria-label="切换案例" role="group">
    <button aria-label="上一个案例" onClick={()=>choose(cases[(index+cases.length-1)%cases.length])}><Glyph name="left" size={16}/></button>
    <span>{index+1} / {cases.length}</span>
    <button aria-label="下一个案例" onClick={()=>choose(cases[(index+1)%cases.length])}><Glyph name="right" size={16}/></button>
  </div>;
}

function Cases({cases,current,choose}:Navigate){
  const groups=[
    ["DOMAIN_EXTENSION_DEMO","中文演练","使用模拟报错熟悉操作"],
    ["OSM_BENCHMARK","公开报错","来自 OpenStreetMap 的历史记录"],
    ["SYNTHETIC_DRILL","对照演练","了解系统如何选出一个问题"]
  ];
  return <div className="atlas-cases">
    {groups.map(([type,title,hint])=><div key={type} className="case-family">
      <h3>{title} <small>{hint}</small></h3>
      {cases.filter(item=>item.source_tag===type).map(item=><button key={item.case_id} data-id={item.case_id}
        aria-current={current?.case_id===item.case_id&&current.source_tag===type?"true":undefined} onClick={()=>choose(item)}>
        <Glyph name={item.checkpoint==="A"?"clock":type==="SYNTHETIC_DRILL"?"layers":type==="DOMAIN_EXTENSION_DEMO"?"map":"marker"}/>
        <strong>{item.title}</strong>
        <small>{item.case_id}</small><Glyph name="right" size={16}/>
      </button>)}
    </div>)}
  </div>;
}

export function AtlasHeader({cases,current,choose,create,mode,offline}:Navigate&{create:()=>void;mode:string;offline:boolean}){
  const {change}=useMode();
  const [panel,open]=useState<"library"|"guide"|null>(null);
  const close=()=>open(null);
  const go=(item:Entry)=>{close();choose(item)};
  return <header className="atlas-top">
    <div className="atlas-logo">
      <svg width="38" height="38" viewBox="0 0 40 40" aria-hidden="true">
        <rect width="40" height="40" rx="12" fill="currentColor"/>
        <path d="M6 29l6-15h4l-4 15zm9 0 3-15h4l-1 15zm9 0V14h4l2 15z" fill="white"/>
        <circle cx="29.5" cy="9.5" r="3" fill="#c2f583"/>
      </svg><strong>只补问一句</strong>
    </div>
    <div className="atlas-nav">
      <button className="home-link" aria-current={current?"page":undefined} onClick={()=>{
        if(!current){const entry=cases.find(x=>x.case_id==="CN-01")??cases[0];if(entry)choose(entry);}
        else {
          document.getElementById("task-desk")?.scrollTo(0,0);
          document.querySelector<HTMLButtonElement>(".atlas .recenter")?.click();
          window.scrollTo(0,0);
        }
      }}><Glyph name="map"/>过街报错核验</button>
      <button onClick={()=>open("library")} aria-haspopup="dialog" aria-label="案例库" data-library><Glyph name="layers"/>案例库<Glyph name="down" size={14}/></button>
      <button onClick={()=>open("guide")} aria-haspopup="dialog" aria-label="使用指南" data-help><Glyph name="guide"/><span>使用指南</span></button>
    </div>
    <div className="atlas-tools">
      <span className="mode-indicator" data-offline={offline}>{mode}</span>
      <button className="enter-audit" aria-label="技术审计" title="切换到技术审计" onClick={()=>change(true)}><Glyph name="code"/><span>技术审计</span></button>
      <button className="new-case intake-open" aria-haspopup="dialog" data-go="new" onClick={create}><Glyph name="plus" size={19}/>新建报错</button>
    </div>
    {panel==="library"&&<Sheet title="选择核验案例" close={close} kind="library-sheet"><Cases cases={cases} current={current} choose={go}/></Sheet>}
    {panel==="guide"&&<Sheet title="使用指南" close={close} kind="guide-sheet">
      <p className="guide-intro">收到一条过街报错后，先看地图上的查找范围。试选一种目击者回复，再把更新后的清单交给现场核验员。</p>
      <Guide current={current?.case_id??"new"} go={id=>{
        close();
        if(id==="new")create();
        else {const entry=cases.find(x=>x.case_id===id);if(entry)go(entry)}
      }}/>
      <div className="guide-end"><span>{mode} · 不会对外发送或改图</span>
        <button onClick={()=>change(true)}><Glyph name="code"/>查看技术审计</button></div>
    </Sheet>}
  </header>;
}

// Small pictograms describe the reply, not the result of a workflow transition.
export function ReplyArt({type}:{type:"locate"|"blocked"|"reverse"}){
  return <svg className="reply-art" aria-hidden="true" viewBox="0 0 56 48" fill="none" strokeLinecap="round" strokeLinejoin="round">
    {type==="locate"?<>
      <path d="M4 35l7-16 12 4 15-6 9 4 5 17-15-3-13 6z" fill="#d4f0e5" stroke="#6ebfa9" strokeWidth="1.4"/>
      <path d="M14 26l12 5 16-7M10 31l15 5 20-7" stroke="white" strokeWidth="3"/>
      <ellipse cx="28" cy="33" rx="7.5" ry="2.6" fill="#409c89" opacity=".32"/>
      <path d="M28 33C25 30 16 22 16 16a12 12 0 0 1 24 0c0 6-9 14-12 17Z" fill="#07977c"/>
      <circle cx="28" cy="16" r="5" fill="white"/>
    </>:type==="blocked"?<>
      <ellipse cx="28" cy="39" rx="23" ry="3" fill="#f8e7ce"/>
      <path d="M14 12v26M42 12v26M9 38h10m18 0h10" stroke="#8a693f" strokeWidth="3"/>
      <rect x="6" y="14" width="44" height="15" rx="2.5" fill="#fff6dc"/>
      <path d="M7 28v-8l5-6h7L9 28zm10 0 10-14h7L24 28zm15 0 10-14h7L39 28z" fill="#f6a239"/>
      <rect x="6" y="14" width="44" height="15" rx="2.5" stroke="#cb781d" strokeWidth="1.5"/>
      <path d="M22 9l-2-4m8 3V3m6 6 2-4" stroke="#ed982e" strokeWidth="2"/>
    </>:<>
      <path d="M6 35l5-16 13 3 12-4 10 3 5 16-15-2-11 5z" fill="#e2e8ff" stroke="#91a4dd" strokeWidth="1.4"/>
      <path d="M29 35H19a10 10 0 0 1 0-20h4m-5-6 6 6-6 6" stroke="#5876d7" strokeWidth="3"/>
      <path d="M37 31c-3-3-11-10-11-16a11 11 0 1 1 22 0c0 6-8 13-11 16Z" fill="#5876d7"/>
      <path d="M34 12l6 6m0-6-6 6" stroke="white" strokeWidth="2.5"/>
    </>}
  </svg>;
}
