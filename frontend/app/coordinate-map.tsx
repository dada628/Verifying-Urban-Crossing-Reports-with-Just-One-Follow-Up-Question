"use client";
import {Glyph} from "./atlas-ui";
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
  studio?:boolean;illustrated?:"metro"|"campus";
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

// Leaflet positions tags in map space. Reserve the controls, the pin and the
// visible task area in screen space. Zooming back in brings the labels back.
function placeMapLabels(el:HTMLElement){
  const frame=el.closest<HTMLElement>(".map-frame");
  if(!frame)return;
  const bounds=el.getBoundingClientRect();
  const tray=el.closest("article")?.querySelector<HTMLElement>(".atlas-tray");
  const bottom=tray&&!el.closest('[data-large="true"]')?Math.min(bounds.bottom,tray.getBoundingClientRect().top):bounds.bottom;
  const reserved=Array.from(frame.querySelectorAll(
    ".origin-pin,.map-mode,.north,.map-enlarge,.recenter,.leaflet-bar,.leaflet-tooltip,.map-label,.map-caution,.map-tip,.osm"
  ),item=>item.getBoundingClientRect()).filter(rect=>rect.width>0);
  const labels=Array.from(el.querySelectorAll<HTMLElement>(".atlas-label,.metro-tag,.ruler-label"));
  const visible=labels.map(item=>{
    const box=item.getBoundingClientRect();
    const clear=box.left>=bounds.left+2&&box.right<=bounds.right-2&&box.top>=bounds.top+2&&box.bottom<=bottom-2&&
      !reserved.some(rect=>Math.min(box.right,rect.right)>Math.max(box.left,rect.left)&&
        Math.min(box.bottom,rect.bottom)>Math.max(box.top,rect.top));
    if(clear)reserved.push(box);
    return clear;
  });
  labels.forEach((item,i)=>{item.style.visibility=visible[i]?"":"hidden"});
}

export default function CoordinateMap(p:Props){
  const {audit}=useMode();
  const studio=!!p.studio&&!audit;
  const [grid,showGrid]=useState(false);
  const [large,enlarge]=useState(false);
  const [artFailed,setArtFailed]=useState(false);
  const illustrated=studio&&p.illustrated&&!grid&&!artFailed?p.illustrated:null;
  const {lat,lon}=p.pin;
  const g=useMemo(()=>geometry({lat,lon},actionRules),[lat,lon]);
  const root=useRef<HTMLDivElement>(null);

  const [source,setSource]=useState<"local"|"osm">(p.streets&&!p.preferGrid?"osm":"local");
  const camera=useRef<{center:Point;zoom:number;key:string}|null>(null);
  const picker=useRef(p.onPick),pinClick=useRef(p.onPin);
  useEffect(()=>{picker.current=p.onPick;pinClick.current=p.onPin?()=>{enlarge(false);p.onPin?.()}:undefined;});
  const [delay,setDelay]=useState<number|null>(null);
  const [status,setStatus]=useState("loading");
  const [failure,report]=useState("");
  const [retry,attempt]=useState(0);
  const [zoom,setZoom]=useState(1);
  const usingDiagram=useRef(false);
  const reset=useRef(()=>{});
  const {expanded,east}=p;
  const near=p.pending.includes("L0"),far=p.pending.includes("LN");
  const north=p.priority?.[0],west=p.priority?.[1];
  const street=source==="osm"&&p.streets;
  const fallback=status==="failed"||status==="delayed";
  useEffect(()=>{
    if(!large||!studio)return;
    const others=Array.from(document.querySelectorAll<HTMLElement>(
      ".atlas-top,.atlas-tray,.atlas>aside,.skip,.atlas-custom+footer,.custom-atlas .context,.custom-atlas .source-live,.custom-atlas .edit-live"
    ));
    const wasInert=others.map(el=>el.inert);
    others.forEach(el=>{el.inert=true;});
    const escape=(e:KeyboardEvent)=>{if(e.key==="Escape")enlarge(false)};
    window.addEventListener("keydown",escape);
    return ()=>{
      window.removeEventListener("keydown",escape);
      others.forEach((el,i)=>{el.inert=wasInert[i]});
    };
  },[large,studio]);
  useEffect(()=>{
    const el=root.current!;
    let dead=false,observer:ResizeObserver|undefined,map:MapInstance|undefined;
    const start=performance.now();
    usingDiagram.current=false;
    setStatus("loading");setZoom(1);
    const key=[lat,lon,expanded,east,studio,studio&&street].join("|");
    if(camera.current?.key!==key)camera.current=null;
    let unsubscribe: (()=>void)|undefined;
    let frame=0;
    const arrange=()=>{
      if(!studio||dead)return;
      cancelAnimationFrame(frame);
      frame=requestAnimationFrame(()=>{if(!dead)placeMapLabels(el)});
    };
    const close=()=>{
      dead=true;clearTimeout(timer);cancelAnimationFrame(frame);observer?.disconnect();
      unsubscribe?.();map?.remove();reset.current=()=>{};
    };
    const failed=(why:string)=>{
      if(dead)return;
      report(why);
      if(street){
        setDelay(Math.round(performance.now()-start));
        if(retry===0||studio){setSource("local");close();return;}
      }
      setStatus("failed");close();
    };
    // Keep a generous window for the real local tiles, but show a usable
    // diagram early enough for input and painting on slower mobile engines.
    const diagramAfterMs=800;
    const stopLocalAfterMs=6450;
    const firstTimeoutMs=street?1450:diagramAfterMs;
    const timeout=()=>{
      if(dead)return;
      if(street){failed("加载超时");return;}
      // Keep this generation alive while the diagram is usable. A late
      // import or SVG can finish without a retry.
      setStatus("delayed");
      timer=setTimeout(()=>failed("本地图层加载超时"),stopLocalAfterMs-diagramAfterMs);
    };
    let timer=setTimeout(timeout,firstTimeoutMs);
    const disconnect=()=>{if(street)failed("网络断开");};
    window.addEventListener("offline",disconnect);
    if(street&&!navigator.onLine)disconnect();
    void import("leaflet").then(L=>{
      if(dead)return;
      if(!L.Browser.svg)throw Error("NO_VECTOR_LAYER");
      const m=map=L.map(el,{center:g.center,zoom:18,maxZoom:22,minZoom:15,zoomSnap:.1,
        zoomAnimation:false,markerZoomAnimation:false,fadeAnimation:false,
        scrollWheelZoom:false,attributionControl:false,keyboard:true});

      const tray=studio?el.closest("article")?.querySelector<HTMLElement>(".atlas-tray"):null;
      const margin=()=>{
        if(!tray||tray.offsetHeight===0||el.closest('[data-large="true"]'))return 0;
        return Math.max(0,el.getBoundingClientRect().bottom-tray.getBoundingClientRect().top);
      };
      const fit=()=>{
        m.invalidateSize({animate:false});
        if(studio){
          const w=el.clientWidth,h=el.clientHeight;
          const compact=h<500;
          // Keep the visible sector clear of the controls and the task strip.
          const side=Math.round(Math.max(36,Math.min(w*.18,146)));
          const top=compact?44:Math.round(h*.13);
          const bottom=Math.round(Math.max(compact?48:h*.115,margin()+26));
          el.closest<HTMLElement>(".survey")?.style.setProperty("--map-guard",Math.round(margin())+"px");
          const dial=!street&&!illustrated&&!east;
          const points=dial?g.outer.map(([y,x]):Point=>[lat+(y-lat)*1.16,lon+(x-lon)*1.16]):g.outer;
          m.fitBounds(points,{paddingTopLeft:[side,top],paddingBottomRight:[side+(east?Math.round(w*.12):0),bottom],animate:false});
        }else m.fitBounds(g.outer,{padding:[28,28],animate:false});
      };
      reset.current=fit;
      const saved=camera.current;
      if(saved)m.setView(saved.center,saved.zoom,{animate:false});else fit();
      const remember=()=>{
        if(dead)return;
        const pos=m.getCenter();
        camera.current={key,center:[pos.lat,pos.lng],zoom:m.getZoom()};
        arrange();
      };
      remember();
      m.on("moveend zoomend",remember);
      unsubscribe=()=>{m.off("moveend zoomend",remember);};
      m.on("click",e=>picker.current?.({lat:+e.latlng.lat.toFixed(7),lon:+e.latlng.wrap().lng.toFixed(7)}));
      let width=el.clientWidth,height=el.clientHeight,inset=margin();
      el.closest<HTMLElement>(".survey")?.style.setProperty("--map-guard",Math.round(inset)+"px");
      observer=new ResizeObserver(()=>{
        if(!dead&&(width!==el.clientWidth||height!==el.clientHeight||Math.abs(inset-margin())>1)){
          width=el.clientWidth;height=el.clientHeight;inset=margin();
          if(studio){fit();arrange();}else m.invalidateSize({animate:false});
        }
      });
      observer.observe(el);
      if(tray)observer.observe(tray);
      const tile=L.tileLayer(street?"https://tile.openstreetmap.org/{z}/{x}/{y}.png":"/survey-grid.svg",
        {maxNativeZoom:street?19:22,maxZoom:22,crossOrigin:"anonymous",referrerPolicy:"origin",noWrap:true,keepBuffer:0});
      tile.on("tileerror",()=>queueMicrotask(()=>failed("瓦片未加载")));
      let initial=true;
      tile.on("loading",()=>{if(!initial&&!dead){clearTimeout(timer);timer=setTimeout(timeout,firstTimeoutMs);}});
      tile.on("load",()=>{
        if(dead)return;
        clearTimeout(timer);
        // A user already zooming the diagram should not lose their place.
        if(usingDiagram.current){
          // Leaflet still reads its map after firing "load". Only dispose once
          // the tile callback returns, and only if this generation is current.
          queueMicrotask(()=>{if(!dead){setStatus("failed");close();}});
          return;
        }
        initial=false;
        setStatus("ready");
        arrange();
      });
      tile.addTo(m);
      if(illustrated){
        // The illustration belongs only to a simulated site. Anchor to the same geodesic
        // radius as the search area, so panning and zooming cannot move the pin.
        const widthMetres=288;
        const offset=(eastM:number,southM:number):Point=>[
          lat-southM*(g.outer[0][0]-lat)/g.far,
          lon+eastM*(g.outer[30][1]-lon)/g.far
        ];
        const r=widthMetres/2;
        const bounds=L.latLngBounds(offset(-r,r),offset(r,-r));
        L.imageOverlay(illustrated==="metro"?"/metro-plan.svg":"/campus-plan.svg",bounds,{pane:"tilePane",className:"metro-art",zIndex:5,
          interactive:false,alt:"街区演练示意，非真实道路"}).on("error",()=>{if(!dead)setArtFailed(true)}).addTo(m);
        if(illustrated==="metro")L.marker(offset(-22.3,-16),{interactive:false,keyboard:false,icon:L.divIcon({
          className:"metro-tag",iconSize:[112,28],iconAnchor:[82,17],
          html:'<span><svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><rect x="4" y="2" width="12" height="13" rx="3"/><path d="M4 9h12M7 15l-2 3m8-3 2 3M7 12h.1m5.9 0h.1"/></svg></span>地铁 3 号口'
        })}).addTo(m);
        if(illustrated==="campus")L.marker(offset(17,17),{interactive:false,keyboard:false,icon:L.divIcon({
          className:"metro-tag",iconSize:[98,28],iconAnchor:[49,-7],
          html:'<span><svg width="17" height="17" viewBox="0 0 20 20" stroke="white" fill="none" stroke-width="1.6"><path d="M2 8h16l-8-5-8 5zm3 0v8m5-8v8m5-8v8M2 17h16"/></svg></span>高校北门'
        })}).addTo(m);
      }else if(studio&&!street&&!east){
        const a=(g.outer[0][0]-lat)*1.24,b=(g.outer[30][1]-lon)*1.24;
        L.imageOverlay("/survey-dial.svg",[[lat-a,lon-b],[lat+a,lon+b]],{pane:"tilePane",zIndex:5,
          className:"survey-dial",interactive:false,alt:"相对方位刻度"}).addTo(m);
      }
      const layer=(points:Point[]|Point[][],color:string,fillOpacity:number,css:string,dashArray?:string)=>
        L.polygon(points,{color,weight:2,fillOpacity,dashArray,interactive:false,className:css,smoothFactor:0}).addTo(m);
      if(east&&!studio)layer(g.outer,muted,0,"reference-ring","2 6");
      if(!studio||far||near&&p.pending.length>1)layer(east?g.eastRing:[g.outer,g.inner],far?blue:muted,far?.12:0,"nearby-ring",far?undefined:"7 5");
      const tag=(where:Point,caption:string)=>{
        L.marker(where,{interactive:false,keyboard:false,icon:L.divIcon({
          className:"ruler-label",html:caption,iconSize:[46,20],iconAnchor:[23,10]
        })}).addTo(m);
      };
      if(studio){
        const stamp=(pt:Point,css:string,text:string,width:number,offset:number=0)=>{
          L.marker(pt,{interactive:false,keyboard:false,icon:L.divIcon({
            className:"atlas-label "+css,html:text,iconSize:[width,26],iconAnchor:[width/2,13+offset]
          })}).addTo(m);
        };
        if(far)stamp(g.outer[east?20:90],"far-label",(east?"东侧 ":"周边 ")+g.far+" 米",82);
        if(near)stamp(g.inner[60],"near-label","原点 "+g.near+" 米",72,-15);
        if(east&&far&&!p.priority)L.polyline([g.inner[30],g.outer[30]],{interactive:false,color:"#2b6ade",
          weight:2,dashArray:"4 6",className:"east-line"}).addTo(m);
        if(east&&far&&!p.priority)stamp(g.outer[30],"east-arrow","",14);
      }else{
        tag(g.outer[30],g.far+" m");
        tag(g.inner[60],g.near+" m");
      }
      layer(east?g.eastPin:g.inner,near?teal:muted,near?.25:0,"pin-ring");
      if(expanded){
        layer(g.focus,amber,.27,"extension-ring");
        tag(studio?g.outer[15]:g.aim,studio?"东北侧":"方位参考");
      }
      L.marker(g.center,{keyboard:!!pinClick.current,interactive:!!pinClick.current,title:"回到报错原文",
        icon:L.divIcon({className:"origin-pin",
        iconSize:studio?[40,48]:[24,32],iconAnchor:studio?[20,46]:[12,29],html:'<span></span>'})}).addTo(m).on("click",()=>pinClick.current?.());
      if(north!==undefined&&west!==undefined){
        if(studio)L.polyline([g.center,[north,west]],{interactive:false,color:amber,weight:2,dashArray:"5 4"}).addTo(m);
        L.circleMarker([north,west],{radius:studio?9:6,weight:studio?3:2,color:"white",fillColor:amber,fillOpacity:1,
          className:"priority-pin"}).addTo(m).bindTooltip(studio?"先核对这里":"优先核验 · 演练",{permanent:true,direction:studio?"top":"right",offset:studio?[0,-10]:[0,0]});
      }
      L.control.scale({imperial:false}).addTo(m);
      if(expanded&&!saved&&!studio){
        const z=m.getZoom()-.34;
        if(reduce())m.setView(g.aim,z,{animate:false});
        else m.flyTo(g.aim,z,{duration:.6});
      }
    }).catch(()=>failed("地图初始化失败"));
    return ()=>{window.removeEventListener("offline",disconnect);if(!dead)close();};
  },[g,street,retry,expanded,east,near,far,north,west,lat,lon,studio,illustrated,p.pending.length]);
  useEffect(()=>{
    if(p.active||p.task)reset.current();
    if(studio&&root.current)placeMapLabels(root.current);
  },[p.active,p.task,studio]);

  function link(id:string){
    p.onTask?.(id);
    requestAnimationFrame(()=>{
      if(!root.current?.isConnected||large)return;
      const button=document.querySelector<HTMLButtonElement>('.patrol button[data-action="'+id+'"]');
      if(!button||button.disabled)return;
      button.focus({preventScroll:true});
      const rect=button.getBoundingClientRect();
      if(rect.top<66||rect.bottom>window.innerHeight-78)button.scrollIntoView({block:"center"});
    });
  }
  const instruction=p.task==="LN"?(east?"仅查东侧 ":"沿相邻路段 ")+g.far+" 米，找同一处过街设施":
    p.task==="L0"?"核查原点 "+g.near+" 米内的过街设施":
    p.task==="T"?(expanded?"核查东北侧的施工遮挡":"记录围挡和看不清的区域"):"对照旧记录，核实是否临时改道";
  return <div className="survey" data-large={studio&&large} data-illustrated={!!illustrated&&!fallback} data-scope={p.scope} data-task={p.task} data-fallback-ms={delay??undefined} data-source={fallback?"svg":street?"osm":"grid"}
    data-linked={!!p.onTask&&!audit} data-map={status} data-sector={expanded?"expanded":east?"east":"around"} data-pending={p.pending.join(",")}>
    <div className="map-frame" onClick={e=>{
      if(audit||!p.onTask||!(e.target instanceof Element))return;
      const key=e.target.matches(".pin-ring")?"L0":e.target.matches(".nearby-ring")?"LN":e.target.matches(".extension-ring")?"T":"";
      if(p.pending.includes(key))link(key);
    }}>
      <div key={source+retry} ref={root} className="coordinate-map" aria-label="地理核验范围，上下左右键平移，加减键缩放" aria-hidden={fallback} inert={fallback} hidden={status==="failed"}/>
      {studio&&p.illustrated&&!fallback&&!artFailed&&<div className="map-mode art-mode" role="group" aria-label="地图显示">
        <button type="button" aria-pressed={!grid} onClick={()=>showGrid(false)}><Glyph name="map" size={16}/>街区示意</button>
        <button type="button" aria-pressed={grid} onClick={()=>showGrid(true)}><Glyph name="grid" size={16}/>方位网格</button>
      </div>}
      {studio&&<button type="button" aria-label={large?"退出大图":"查看大图"} title={large?"退出大图":"查看大图"}
        className="map-enlarge" aria-pressed={large} onClick={()=>enlarge(!large)}><Glyph name={large?"norm":"focus"} size={19}/></button>}
      {p.streets&&<div className="map-mode" role="group" aria-label="切换地图">
        <button type="button" aria-pressed={street&&!fallback} onClick={()=>{report("");setDelay(null);attempt(v=>v+1);setSource("osm");}}>街道底图</button>
        <button type="button" aria-pressed={!street||fallback} onClick={()=>{report("");setDelay(null);setSource("local");attempt(v=>v+1);}}>离线方位网格</button>
      </div>}
      {(p.risk||p.image)&&<span className="map-caution">{[p.risk?"遮挡待核":"",p.image?(studio?"图片仅供参考":"图像待核"):""].filter(Boolean).join(" · ")}</span>}
      {fallback&&<>
        <Diagram area={g} data={p} zoom={zoom}/>
        <div className="svg-zoom">{[1,-1].map(k=><button key={k} aria-label={k>0?"放大":"缩小"}
          onClick={()=>{usingDiagram.current=true;setZoom(x=>Math.min(3,Math.max(.6,x+.2*k)));}}>{k>0?"+":"−"}</button>)}</div>
      </>}
      <div className="north" aria-label="北朝上">{studio?<><b>N</b><svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 0L5 21l7-4 7 4Z" fill="#F05D43"/><path d="M12 0v17l7 4Z" fill="#992f23"/></svg></>:<>{audit?"N":"北"}<span>▲</span></>}</div>
      <button type="button" className="recenter" aria-label="回到报错点" title="回到报错点" onClick={()=>{setZoom(1);reset.current();}}>{studio?<Glyph name="target" size={21}/>:"回到报错点"}</button>
      {!audit&&p.task&&<div className="map-tip">
        {studio?<button type="button" data-map-task={p.task} onClick={()=>{if(p.task)link(p.task)}}>{instruction}<Glyph name="right" size={14}/></button>:instruction}
      </div>}
      <div className="map-label" role="status">{fallback?(audit?"离线 SVG · 相对方位":"离线方位示意"):street?"在线街道 · 仅供定位":illustrated?"演练示意 · 非实景":artFailed?"示意图加载失败 · 已切换网格":failure&&studio?"底图不可用 · 已切换网格":"本地坐标网格"}
        {p.active&&" · "+(audit?p.active:"已选证据")}{p.task&&" · "+(audit?p.task:taskLabel[p.task])}</div>
      {street&&!fallback&&<a className="osm" href="https://www.openstreetmap.org/copyright" rel="noreferrer" target="_blank">© OpenStreetMap contributors</a>}
    </div>
    <div className="map-key">
      {!studio&&(!audit&&p.onTask?<>{p.pending.map(id=><button type="button" data-map-task={id} key={id} aria-pressed={p.task===id}
        onClick={()=>link(id)}>{id==="LN"?(east?"东侧 ":"周边 ")+g.far+" 米":id==="L0"?"原点 "+g.near+" 米":taskLabel[id]}</button>)}
        {!far&&p.withdrawn===false&&p.priority&&<span>周边暂缓</span>}</>:<>
      <span data-on={near}>{audit?"L0 · "+g.near+" m":"原点 "+g.near+" 米"}{!near&&" 参考"}</span>
      <span data-on={far}>{audit?"LN · "+g.near+"–"+g.far+" m":"周边 "+g.near+"–"+g.far+" 米"}{east&&" 东侧"}{!far&&" 非待核"}</span></>)}
      {p.risk&&<b>施工遮挡待核</b>}{p.image&&<b>图像待核</b>}
      {fallback&&<button type="button" onClick={()=>attempt(v=>v+1)}>重试底图</button>}
      {p.streets&&(failure||fallback)&&(!studio||fallback)&&<button type="button" onClick={()=>{report("");setDelay(null);setSource(fallback?"local":"osm");attempt(v=>v+1);}}>{fallback?"本地网格":"在线街道图 ↗"}</button>}
    </div>
    {!studio&&failure&&<p role="status">{failure}，已切换方位示意。网格不表示道路。</p>}
    {!studio&&expanded&&<p className="extension">东北方位示意 · 黄色区域用于聚焦，非实测边界。请分开核对两处设施。</p>}
    {!studio&&p.priority&&<p>演练优先点　{p.priority.join(", ")} · {audit?"暂核销 LN":"暂缓周边搜寻"}</p>}
    {!studio&&p.withdrawn&&<p>已撤回优先位置 · {audit?"恢复邻近查找 LN":"恢复周边搜寻"}</p>}
  </div>;
}
