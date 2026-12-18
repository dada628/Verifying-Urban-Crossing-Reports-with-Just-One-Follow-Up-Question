import {useEffect,useState} from "react";

const paths=[
  ["CN-01","有目击者时，问哪一句","演练定位、遮挡和认错路口","M4 4h16v12H9l-5 4zM9 8a3 3 0 115 2l-2 1m0 2v1"],
  ["4927158","先锁判断，再看后续","回到当时，找出新增排查区","M12 3a9 9 0 1 1-8 5M3 3v5h5m4-1v5l4 2"],
  ["CN-25","三个问题，为什么选它","比较省下的任务和回答难度","M4 20V9h4v11zm6 0V4h4v16zm6 0v-7h4v7z"],
  ["new","整理我的报错","输入原文和地点，导出现场核验单","M5 5h8M5 5v15h14v-8M10 15l1-4 8-8 3 3-8 8z"]
];
export default function Guide({current,go}:{current?:string;go:(id:string)=>void}){
  const [closed,fold]=useState(false);
  useEffect(()=>{try{fold(localStorage.getItem("crossing.guide")==="closed")}catch{}},[]);
  function toggle(){
    fold(!closed);
    try{localStorage.setItem("crossing.guide",closed?"open":"closed")}catch{}
  }
  return <section className="guide" aria-label="快速体验">
    <div><strong>把地图报错变成现场核验单</strong><span>30 秒快速体验</span>
      <button aria-expanded={!closed} onClick={toggle}>{closed?"展开导览  ﹀":"收起导览  ︿"}</button></div>
    {!closed&&<div className="paths">{paths.map(([id,title,hint,d])=>
      <button key={id} data-go={id} aria-current={id===current?"step":undefined} onClick={()=>go(id)}>
        <svg viewBox="0 0 24 24" aria-hidden><path d={d}/></svg>
        <span><b>{title}</b><small>{hint}</small></span><i aria-hidden="true">{id==="new"?"＋":"↗"}</i>
      </button>)}</div>}
  </section>;
}
