"use client";
import {useEffect,useMemo,useRef,useState} from "react";
import type {Map as MapInstance} from "leaflet";
import {actionRules} from "../src/types/contracts";
import {geometry,local,type Coordinates,type Point,type Area} from "./geography";

type Props={
  pin:Coordinates; pending:string[]; east:boolean; expanded:boolean;
  priority:Point|null; withdrawn:boolean; streets:boolean; active:string;
  risk:boolean; image:boolean; scope:string;
};
const blue="#175ac8",teal="#00837a",amber="#bd5705",muted="#77899d";
const reduce=()=>matchMedia("(prefers-reduced-motion: reduce)").matches;

function Diagram({area:g,data:p,zoom}:{area:Area;data:Props;zoom:number}){
  const path=(points:Point[])=>"M"+points.map(pt=>local(g,pt).join(",")).join("L")+"Z";
  const near=p.pending.includes("L0"),far=p.pending.includes("LN");
  const span=g.far*1.4/zoom;
  const unit=span/44;
  const [dx,dy]=p.expanded?local(g,g.aim):[0,0];
  return <svg className="schematic" role="img" aria-label="离线相对方位示意图，北朝上"
    viewBox={[dx-span,dy-span,span*2,span*2].join(" ")}>
    <g fill="none" stroke="#b1c5dc" strokeWidth=".12" strokeDasharray=".8 1">
      <path d="M0 -100V100M-180 0H180"/>
      <path d={path(g.outer)}/>
    </g>
    <path d={p.east?path(g.eastRing):path(g.outer)+path(g.inner)} fillRule="evenodd"
      stroke={far?blue:muted} strokeWidth=".4" strokeDasharray="1.2 .9" fill={far?blue:"none"} fillOpacity=".12"/>
    <path d={path(g.inner)} stroke={near?teal:muted} strokeWidth=".4" fill={near?teal:"none"} fillOpacity=".24"/>
    {p.expanded&&<path d={path(g.focus)} stroke={amber} strokeWidth=".45" fill="#ffbf52" fillOpacity=".43"/>}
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
  const {lat,lon}=p.pin;
  const g=useMemo(()=>geometry({lat,lon},actionRules),[lat,lon]);
  const root=useRef<HTMLDivElement>(null);
  const instance=useRef<MapInstance|null>(null);
  const [source,setSource]=useState<"local"|"osm">("local");
  const [status,setStatus]=useState("loading");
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
    setStatus("loading");setZoom(1);
    const close=()=>{
      dead=true;clearTimeout(timer);observer?.disconnect();
      map?.remove();instance.current=null;reset.current=()=>{};
    };
    const failed=()=>{if(!dead){setStatus("failed");close();}};
    let timer=setTimeout(failed,4500);
    void import("leaflet").then(L=>{
      if(dead)return;
      if(!L.Browser.svg)throw Error("NO_VECTOR_LAYER");
      const m=map=L.map(el,{center:g.center,zoom:18,maxZoom:22,minZoom:15,zoomSnap:.1,
        zoomAnimation:false,markerZoomAnimation:false,fadeAnimation:false,
        scrollWheelZoom:false,attributionControl:false,keyboard:true});
      instance.current=m;
      const fit=()=>{
        m.invalidateSize({animate:false});
        m.fitBounds(g.outer,{padding:[28,28],animate:false});
      };
      reset.current=fit;
      fit();
      observer=new ResizeObserver(()=>{if(!dead)m.invalidateSize({animate:false});});
      observer.observe(el);
      const tile=L.tileLayer(street?"https://tile.openstreetmap.org/{z}/{x}/{y}.png":"/survey-grid.svg",
        {maxNativeZoom:street?19:22,maxZoom:22,crossOrigin:"anonymous",referrerPolicy:"origin",noWrap:true,keepBuffer:0});
      tile.on("tileerror",()=>queueMicrotask(failed));
      tile.on("loading",()=>{clearTimeout(timer);timer=setTimeout(failed,4500);});
      tile.on("load",()=>{if(!dead){clearTimeout(timer);setStatus("ready");}});
      tile.addTo(m);
      const layer=(points:Point[]|Point[][],color:string,fillOpacity:number,css:string,dashArray?:string)=>
        L.polygon(points,{color,weight:2,fillOpacity,dashArray,interactive:false,className:css,smoothFactor:0}).addTo(m);
      if(east)layer(g.outer,muted,0,"reference-ring","2 6");
      layer(east?g.eastRing:[g.outer,g.inner],far?blue:muted,far?.12:0,"nearby-ring","7 5");
      layer(g.inner,near?teal:muted,near?.25:0,"pin-ring");
      if(expanded)layer(g.focus,amber,.27,"extension-ring");
      L.marker(g.center,{keyboard:false,interactive:false,icon:L.divIcon({className:"origin-pin",
        iconSize:[24,32],iconAnchor:[12,32],html:'<span></span>'})}).addTo(m);
      if(north!==undefined&&west!==undefined){
        L.circleMarker([north,west],{radius:6,weight:2,color:"white",fillColor:amber,fillOpacity:1,
          className:"priority-pin"}).addTo(m).bindTooltip("优先核验 · 演练",{permanent:true,direction:"right"});
      }
      L.control.scale({imperial:false}).addTo(m);
      if(expanded){
        const z=m.getZoom()+.35;
        if(reduce())m.setView(g.aim,z,{animate:false});
        else m.flyTo(g.aim,z,{duration:.6});
      }
    }).catch(failed);
    return ()=>{if(!dead)close();};
  },[g,street,retry,expanded,east,near,far,north,west]);

  return <div className="survey" data-scope={p.scope} data-source={fallback?"svg":street?"osm":"grid"}
    data-map={status} data-sector={expanded?"expanded":east?"east":"around"} data-pending={p.pending.join(",")}>
    <div className="map-frame">
      <div ref={root} className="coordinate-map" aria-label="地理核验范围，方向键平移，加减键缩放" hidden={fallback}/>
      {fallback&&<>
        <Diagram area={g} data={p} zoom={zoom}/>
        <div className="svg-zoom">{[1,-1].map(k=><button key={k} aria-label={k>0?"放大":"缩小"}
          onClick={()=>setZoom(x=>Math.min(3,Math.max(.6,x+.2*k)))}>{k>0?"+":"−"}</button>)}</div>
      </>}
      <div className="north" aria-label="北朝上">N<span>▲</span></div>
      <button className="recenter" onClick={()=>{setZoom(1);reset.current();}}>回到报错点</button>
      <div className="map-label" role="status">{fallback?"离线 SVG · 相对方位":street?"在线街道 · 仅供定位":"本地坐标网格"}
        {p.active&&" · "+p.active}</div>
      {street&&!fallback&&<a className="osm" href="https://www.openstreetmap.org/copyright" rel="noreferrer" target="_blank">© OpenStreetMap contributors</a>}
    </div>
    <div className="map-key">
      <span data-on={near}>L0 · {g.near} m{!near&&" 参考"}</span>
      <span data-on={far}>LN · {g.near}–{g.far} m{east&&" 东侧"}{!far&&" 非待核"}</span>
      {p.risk&&<b>施工遮挡待核</b>}{p.image&&<b>图像待核</b>}
      {fallback&&<button onClick={()=>attempt(v=>v+1)}>重试底图</button>}
      {p.streets&&<button onClick={()=>setSource(street?"local":"osm")}>{street?"本地网格":"在线街道图 ↗"}</button>}
    </div>
    {fallback&&<p role="status">底图不可用，已切换方位示意。网格不表示道路。</p>}
    {expanded&&<p className="extension">东北方位示意 · 黄色区域用于聚焦，非实测边界。请分开核对两处设施。</p>}
    {p.priority&&<p>演练优先点　{p.priority.join(", ")} · 暂核销 LN</p>}
    {p.withdrawn&&<p>已撤回优先位置 · 恢复邻近查找 LN</p>}
  </div>;
}
