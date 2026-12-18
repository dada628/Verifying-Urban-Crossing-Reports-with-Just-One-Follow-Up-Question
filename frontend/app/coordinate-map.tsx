"use client";
import {useMode, taskLabel} from "./presentation";
import {useEffect,useMemo,useRef,useState} from "react";
import type {Map as MapInstance} from "leaflet";
import {actionRules} from "../src/types/contracts";
import {geometry,local,type Coordinates,type Point,type Area} from "./geography";

type Props={
  pin:Coordinates; pending:string[]; east:boolean; expanded:boolean;
  priority:Point|null; withdrawn:boolean; streets:boolean; active:string;
  risk:boolean; image:boolean; scope:string;
  onPick?:(point:Coordinates)=>void; onPin?:()=>void; task?:string;
  preferGrid?:boolean;onTask?:(id:string)=>void;
};
const blue="#175ac8",teal="#00837a",amber="#bd5705",muted="#77899d";
const reduce=()=>matchMedia("(prefers-reduced-motion: reduce)").matches;

function Diagram({area:g,data:p,zoom}:{area:Area;data:Props;zoom:number}){
  const path=(points:Point[])=>"M"+points.map(pt=>local(g,pt).join(",")).join("L")+"Z";
  const near=p.pending.includes("L0"),far=p.pending.includes("LN");
  const span=g.far*(p.expanded?1.64:1.4)/zoom;
  const unit=span/44;
  const [dx,dy]=p.expanded&&zoom>1?local(g,g.aim):[0,0];
  return <svg className="schematic" role="img" aria-label="离线相对方位示意图，北朝上"
    viewBox={[dx-span,dy-span,span*2,span*2].join(" ")}>
    <g fill="none" stroke="#b1c5dc" strokeWidth=".12" strokeDasharray=".8 1">
      <path d="M0 -100V100M-180 0H180"/>
      <path d={path(g.outer)}/>
    </g>
    <path className="nearby-ring" d={p.east?path(g.eastRing):path(g.outer)+path(g.inner)} fillRule="evenodd"
      stroke={far?blue:muted} strokeWidth=".4" strokeDasharray={far?undefined:"1.2 .9"} fill={far?blue:"none"} fillOpacity=".12"/>
    <path className="pin-ring" d={path(p.east?g.eastPin:g.inner)} stroke={near?teal:muted} strokeWidth=".4" fill={near?teal:"none"} fillOpacity=".24"/>
    {p.expanded&&<path className="extension-ring" d={path(g.focus)} stroke={amber} strokeWidth=".45" fill="#ffbf52" fillOpacity=".43"/>}
    {p.priority&&<circle cx={local(g,p.priority)[0]} cy={local(g,p.priority)[1]} r={1.9} stroke="white" strokeWidth=".55" fill={amber}/>}
    <g transform={'scale('+unit+')'}>
      <path d="M0 0 Q-6 -6 -3 -9 A4 4 0 0 1 3 -9 Q6 -6 0 0" fill={blue} stroke="white" strokeWidth=".5"/>
      <circle cy="-6.5" r="1.5" fill="white"/>
    </g>
    <g transform={'translate('+(dx-span*.85)+' '+(dy+span*.88)+')'} fill="#24486c">
      <path d={'M0 -1V0h'+g.near+'v-1'} stroke="currentColor" strokeWidth={unit*.45} fill="none"/>
      <text y={-unit*2} fontSize={unit*3}>{g.near} m</text>
    </g>
  </svg>;
}

export default function CoordinateMap(p:Props){
  const {audit}=useMode();
  const {lat,lon}=p.pin;
  const g=useMemo(()=>geometry({lat,lon},actionRules),[lat,lon]);
  const root=useRef<HTMLDivElement>(null);

  const [source,setSource]=useState<"local"|"osm">(p.streets&&!p.preferGrid?"osm":"local");
  const camera=useRef<{center:Point;zoom:number;key:string}|null>(null);
  const picker=useRef(p.onPick),pinClick=useRef(p.onPin);
  useEffect(()=>{picker.current=p.onPick;pinClick.current=p.onPin;});
  const [delay,setDelay]=useState<number|null>(null);
  const [status,setStatus]=useState("loading");
  const [failure,report]=useState("");
  const [retry,attempt]=useState(0);
  const [zoom,setZoom]=useState(1);
  const reset=useRef(()=>{});
  const {expanded,east}=p;
  const near=p.pending.includes("L0"),far=p.pending.includes("LN");
  const north=p.priority?.[0],west=p.priority?.[1];
  const street=source==="osm"&&p.streets;
  const fallback=status==="failed";
  useEffect(()=>{
    const el=root.current!;
    let dead=false,observer:ResizeObserver|undefined,map:MapInstance|undefined;
    const start=performance.now();
    setStatus("loading");setZoom(1);
    const key=[lat,lon,expanded,east].join("|");
    if(camera.current?.key!==key)camera.current=null;
    let unsubscribe: (()=>void)|undefined;
    const close=()=>{
      dead=true;clearTimeout(timer);observer?.disconnect();
      unsubscribe?.();map?.remove();reset.current=()=>{};
    };
    const failed=(why:string)=>{
      if(dead)return;
      report(why);
      if(street){
        setDelay(Math.round(performance.now()-start));
        if(retry===0&&map){setSource("local");close();return;}
      }
      setStatus("failed");close();
    };
    const timeout=()=>failed("加载超时");
    let timer=setTimeout(timeout,1450);
    const disconnect=()=>{if(street)failed("网络断开");};
    window.addEventListener("offline",disconnect);
    if(street&&!navigator.onLine)disconnect();
    void import("leaflet").then(L=>{
      if(dead)return;
      if(!L.Browser.svg)throw Error("NO_VECTOR_LAYER");
      const m=map=L.map(el,{center:g.center,zoom:18,maxZoom:22,minZoom:15,zoomSnap:.1,
        zoomAnimation:false,markerZoomAnimation:false,fadeAnimation:false,
        scrollWheelZoom:false,attributionControl:false,keyboard:true});

      const fit=()=>{
        m.invalidateSize({animate:false});
        m.fitBounds(g.outer,{padding:[28,28],animate:false});
      };
      reset.current=fit;
      const saved=camera.current;
      if(saved)m.setView(saved.center,saved.zoom,{animate:false});else fit();
      const remember=()=>{
        if(dead)return;
        const pos=m.getCenter();
        camera.current={key,center:[pos.lat,pos.lng],zoom:m.getZoom()};
      };
      remember();
      m.on("moveend zoomend",remember);
      unsubscribe=()=>{m.off("moveend zoomend",remember);};
      m.on("click",e=>picker.current?.({lat:+e.latlng.lat.toFixed(7),lon:+e.latlng.wrap().lng.toFixed(7)}));
      let width=el.clientWidth;
      observer=new ResizeObserver(()=>{
        if(!dead&&width!==el.clientWidth){width=el.clientWidth;m.invalidateSize({animate:false});}
      });
      observer.observe(el);
      const tile=L.tileLayer(street?"https://tile.openstreetmap.org/{z}/{x}/{y}.png":"/survey-grid.svg",
        {maxNativeZoom:street?19:22,maxZoom:22,crossOrigin:"anonymous",referrerPolicy:"origin",noWrap:true,keepBuffer:0});
      tile.on("tileerror",()=>queueMicrotask(()=>failed("瓦片未加载")));
      let initial=true;
      tile.on("loading",()=>{if(!initial&&!dead){clearTimeout(timer);timer=setTimeout(timeout,1450);}});
      tile.on("load",()=>{if(!dead){initial=false;clearTimeout(timer);setStatus("ready");}});
      tile.addTo(m);
      const layer=(points:Point[]|Point[][],color:string,fillOpacity:number,css:string,dashArray?:string)=>
        L.polygon(points,{color,weight:2,fillOpacity,dashArray,interactive:false,className:css,smoothFactor:0}).addTo(m);
      if(east)layer(g.outer,muted,0,"reference-ring","2 6");
      layer(east?g.eastRing:[g.outer,g.inner],far?blue:muted,far?.12:0,"nearby-ring",far?undefined:"7 5");
      const tag=(where:Point,caption:string)=>{
        L.marker(where,{interactive:false,keyboard:false,icon:L.divIcon({
          className:"ruler-label",html:caption,iconSize:[46,20],iconAnchor:[23,10]
        })}).addTo(m);
      };
      tag(g.outer[30],g.far+" m");
      tag(g.inner[60],g.near+" m");
      layer(east?g.eastPin:g.inner,near?teal:muted,near?.25:0,"pin-ring");
      if(expanded){
        layer(g.focus,amber,.27,"extension-ring");
        tag(g.aim,"方位参考");
      }
      L.marker(g.center,{keyboard:!!pinClick.current,interactive:!!pinClick.current,title:"回到报错原文",
        icon:L.divIcon({className:"origin-pin",
        iconSize:[24,32],iconAnchor:[12,29],html:'<span></span>'})}).addTo(m).on("click",()=>pinClick.current?.());
      if(north!==undefined&&west!==undefined){
        L.circleMarker([north,west],{radius:6,weight:2,color:"white",fillColor:amber,fillOpacity:1,
          className:"priority-pin"}).addTo(m).bindTooltip("优先核验 · 演练",{permanent:true,direction:"right"});
      }
      L.control.scale({imperial:false}).addTo(m);
      if(expanded&&!saved){
        const z=m.getZoom()-.34;
        if(reduce())m.setView(g.aim,z,{animate:false});
        else m.flyTo(g.aim,z,{duration:.6});
      }
    }).catch(()=>failed("地图初始化失败"));
    return ()=>{window.removeEventListener("offline",disconnect);if(!dead)close();};
  },[g,street,retry,expanded,east,near,far,north,west,lat,lon]);
  useEffect(()=>{if(p.active||p.task)reset.current();},[p.active,p.task]);

  function link(id:string){
    p.onTask?.(id);
    document.querySelector<HTMLButtonElement>('.patrol button[data-action="'+id+'"]')?.focus({preventScroll:true});
  }
  return <div className="survey" data-scope={p.scope} data-task={p.task} data-fallback-ms={delay??undefined} data-source={fallback?"svg":street?"osm":"grid"}
    data-linked={!!p.onTask&&!audit} data-map={status} data-sector={expanded?"expanded":east?"east":"around"} data-pending={p.pending.join(",")}>
    <div className="map-frame" onClick={e=>{
      if(audit||!p.onTask||!(e.target instanceof Element))return;
      const key=e.target.matches(".pin-ring")?"L0":e.target.matches(".nearby-ring")?"LN":e.target.matches(".extension-ring")?"T":"";
      if(p.pending.includes(key))link(key);
    }}>
      <div key={source+retry} ref={root} className="coordinate-map" aria-label="地理核验范围，上下左右键平移，加减键缩放" aria-hidden={fallback} inert={fallback} hidden={fallback}/>
      {p.streets&&<div className="map-mode" role="group" aria-label="切换地图">
        <button type="button" aria-pressed={street&&!fallback} onClick={()=>{report("");setDelay(null);attempt(v=>v+1);setSource("osm");}}>街道底图</button>
        <button type="button" aria-pressed={!street||fallback} onClick={()=>{report("");setDelay(null);setSource("local");attempt(v=>v+1);}}>离线方位网格</button>
      </div>}
      {(p.risk||p.image)&&<span className="map-caution">{[p.risk?"遮挡待核":"",p.image?"图像待核":""].filter(Boolean).join(" · ")}</span>}
      {fallback&&<>
        <Diagram area={g} data={p} zoom={zoom}/>
        <div className="svg-zoom">{[1,-1].map(k=><button key={k} aria-label={k>0?"放大":"缩小"}
          onClick={()=>setZoom(x=>Math.min(3,Math.max(.6,x+.2*k)))}>{k>0?"+":"−"}</button>)}</div>
      </>}
      <div className="north" aria-label="北朝上">{audit?"N":"北"}<span>▲</span></div>
      <button type="button" className="recenter" onClick={()=>{setZoom(1);reset.current();}}>回到报错点</button>
      {!audit&&p.task&&<div className="map-tip">{p.task==="LN"?(east?"仅查东侧 ":"沿相邻路段 ")+g.far+" 米":p.task==="L0"?"核查原点 "+g.near+" 米":p.task==="T"?(expanded?"核查东北侧施工遮挡":"现场记录遮挡和盲区，边界待核"):"对照原点的历史记录"}</div>}
      <div className="map-label" role="status">{fallback?(audit?"离线 SVG · 相对方位":"离线方位示意"):street?"在线街道 · 仅供定位":"本地坐标网格"}
        {p.active&&" · "+(audit?p.active:"已选证据")}{p.task&&" · "+(audit?p.task:taskLabel[p.task])}</div>
      {street&&!fallback&&<a className="osm" href="https://www.openstreetmap.org/copyright" rel="noreferrer" target="_blank">© OpenStreetMap contributors</a>}
    </div>
    <div className="map-key">
      {!audit&&p.onTask?<>{p.pending.map(id=><button type="button" data-map-task={id} key={id} aria-pressed={p.task===id}
        onClick={()=>link(id)}>{id==="LN"?(east?"东侧 ":"周边 ")+g.far+" 米":id==="L0"?"原点 "+g.near+" 米":taskLabel[id]}</button>)}
        {!far&&p.withdrawn===false&&p.priority&&<span>周边暂缓</span>}</>:<>
      <span data-on={near}>{audit?"L0 · "+g.near+" m":"原点 "+g.near+" 米"}{!near&&" 参考"}</span>
      <span data-on={far}>{audit?"LN · "+g.near+"–"+g.far+" m":"周边 "+g.near+"–"+g.far+" 米"}{east&&" 东侧"}{!far&&" 非待核"}</span></>}
      {p.risk&&<b>施工遮挡待核</b>}{p.image&&<b>图像待核</b>}
      {fallback&&<button type="button" onClick={()=>attempt(v=>v+1)}>重试底图</button>}
      {p.streets&&(failure||fallback)&&<button type="button" onClick={()=>{report("");setDelay(null);setSource(fallback?"local":"osm");attempt(v=>v+1);}}>{fallback?"本地网格":"在线街道图 ↗"}</button>}
    </div>
    {failure&&<p role="status">{failure}，已切换方位示意。网格不表示道路。</p>}
    {expanded&&<p className="extension">东北方位示意 · 黄色区域用于聚焦，非实测边界。请分开核对两处设施。</p>}
    {p.priority&&<p>演练优先点　{p.priority.join(", ")} · {audit?"暂核销 LN":"暂缓周边搜寻"}</p>}
    {p.withdrawn&&<p>已撤回优先位置 · {audit?"恢复邻近查找 LN":"恢复周边搜寻"}</p>}
  </div>;
}
