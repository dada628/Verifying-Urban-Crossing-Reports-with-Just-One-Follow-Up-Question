"use client";
import {fieldPocket} from "./field-pocket";
import {useMode, timeLabel, verdict, Tasks} from "./presentation";
import {Glyph,useModalDialog} from "./atlas-ui";
import {useEffect,useRef,useState,type FormEvent,type ClipboardEvent} from "react";
import {SiteCheck} from "./site-check";
import CoordinateMap from "./coordinate-map";
import {modeLabel,names,review,type Intake,type Pin,type Snapshot,type Progress,type Result} from "./custom-stream";

const stages=["冻结首报与截点","回查文本原句","检查照片来源","核对风险与观察资格","核对补问条件","生成双语交接"];
const reasons:Record<string,string>={
  HIGH_OBSTRUCTION_RISK:"视线受阻，暂停补问并保留全部任务",
  DIRECT_ACTION_IDENTIFIED:"已明确现场位置，直接交接核验",
  RESPONDER_CAPABILITY_UNKNOWN:"缺少到场凭据，暂不补问",
  EVIDENCE_BLOCKED:"证据不足，保留原文转人工",
};
const feedback:Record<string,string>={
  MODEL_KEY_MISSING:"未配置密钥，已按本地规则核验。",NOT_AUTHORIZED:"服务端未授权在线调用，已使用本地规则。",
  MODEL_TIMEOUT:"辅助请求超时，已保留原文和待核任务。",MODEL_INVALID_OUTPUT_EXHAUSTED:"格式修复未成功，请按首报核验。",
  BUDGET_EXHAUSTED:"调用额度已用完，请按现有证据核验。",PHOTO_LOW_QUALITY:"照片细节不足，请人工核实。",
  NO_CACHED_IMAGE:"外部照片未读取，请人工核实。"
};
const today=()=>new Date().toISOString().slice(0,10);
function save(result:Result,lang:"zh"|"en",kind:"json"|"md"|"txt"){
  const link=document.createElement("a");
  const value=kind==="json"?JSON.stringify(result,null,2):kind==="txt"?"\uFEFF"+fieldPocket(result,lang):result.T04[lang].markdown;
  link.href=URL.createObjectURL(new Blob([value],{type:kind==="json"?"application/json":kind==="txt"?"text/plain;charset=utf-8":"text/markdown;charset=utf-8"}));
  link.download=kind==="txt"?(lang==="zh"?"过街点现场核验单":"Crossing-field-sheet")+".txt":"custom-"+result.T04.receipt.run+"-"+lang+"."+kind;
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1500);
}

export function IntakeDrawer({close,start,previous}:{previous?:Intake|null;close:()=>void;start:(v:Intake)=>void}){
  const {audit}=useMode();
  const modal=useModalDialog();
  const [osm,switchTo]=useState(false), [note,setNote]=useState("");
  const [text,setText]=useState(""), [observed,date]=useState("");
  const [lat,y]=useState(""),[lon,x]=useState("");
  const [photo,setPhoto]=useState(""),[taken,setTaken]=useState("");
  const [permission,consent]=useState(false),[busy,reading]=useState(false),[warning,warn]=useState("");
  const [permit,authorize]=useState(false);
  const [online,allow]=useState(false);
  const serial=useRef(0);
  useEffect(()=>()=>{serial.current++;},[]);
  const valid=!!lat&&!!lon&&Math.abs(Number(lat))<85&&Math.abs(Number(lon))<=180;
  const pin=valid?{lat:Number(lat),lon:Number(lon)}:{lat:31.2304,lon:121.4737};
  function pick(p:Pin){y(String(p.lat));x(String(p.lon));}
  // A user paste is local. Do not read the OS clipboard or geolocate on mount.
  function coordinates(e:ClipboardEvent<HTMLInputElement>){
    const fields=e.clipboardData.getData("text/plain").trim().split(/(?:[,，]|\s)+/);
    if(fields.length!==2||!fields.every(x=>/^[+-]?\d+(?:\.\d+)?$/.test(x)))return;
    const [a,b]=fields.map(Number);
    if(Math.abs(a)>=85||Math.abs(b)>180)return;
    e.preventDefault();
    pick({lat:a,lon:b});
  }
  const missing=osm?(!note.trim()?"填写编号或链接":""):busy?"正在读取照片":warning?"请检查照片":
    !text.trim()?"填写报错原话":!observed?"选择观察日期":!valid?"标出报错位置":
    photo&&!taken?"填写拍摄日期":photo&&!permission?"请确认照片使用权":"";
  function choose(f?:File){
    const id=++serial.current;
    warn("");setPhoto("");setTaken("");consent(false);reading(false);
    if(!f)return;
    if(!["image/png","image/jpeg"].includes(f.type)||f.size>4194304){warn("请使用 4 MB 以内的 JPEG 或 PNG 图片。");return;}
    const reader=new FileReader();reading(true);
    reader.onerror=()=>{if(id===serial.current){warn("无法读取照片。");reading(false);}};
    reader.onload=async()=>{
      if(id!==serial.current)return;
      const img=new Image();
      try{
        img.src=String(reader.result);
        await img.decode();
        if(id!==serial.current)return;
        if(Math.min(img.width,img.height)<64||img.width*img.height>12500000)throw Error();
        setPhoto(img.src);
      }catch{if(id===serial.current)warn("照片无法解码或尺寸不符合要求，请重新选择。");}
      finally{if(id===serial.current)reading(false);}
    };
    reader.readAsDataURL(f);
  }
  function fill(form:Intake){
    choose();allow(false);authorize(false);
    switchTo(form.kind==="OSM_NOTE");
    setNote(form.kind==="OSM_NOTE"?form.note:"");
    if(form.kind==="MANUAL"){
      setText(form.text);date(form.observed);pick(form);
      setPhoto(form.photo);setTaken(form.taken);consent(form.permission);
    }
  }
  function submit(e:FormEvent){
    e.preventDefault();
    if(missing)return;
    if(osm){start({allow_model:permit,kind:"OSM_NOTE",note:note.trim()});return;}
    start({allow_model:permit,kind:"MANUAL",text,observed,...pin,photo,taken,permission});
  }
  return <dialog className="intake" ref={modal} aria-labelledby="intake-title" onCancel={close}>
    <form onSubmit={submit}>
      <div className="intake-head"><div>{audit&&<small>独立核验 · 不计入评测</small>}<h2 id="intake-title">{!audit&&<Glyph name="note" size={22}/>}{audit?"新建／导入报错":"新建报错"}</h2></div>
        <button type="button" aria-label="关闭录入" onClick={close}>×</button></div>
      <div className="intake-body">
        {!audit&&<div className="intake-tip"><b>把报错整理成现场核验单</b>
          <p>填好描述、日期和位置，系统就能列出要核对的地方。不会向报料人发送消息。</p>
        </div>}
        {!audit&&<div className="example-fill"><b>试填示例</b>
          <button type="button" data-example="works" onClick={()=>fill({kind:"MANUAL",text:"地铁口施工，围挡挡住了原来的斑马线，临时通道通往路口东侧。请核对过街点是否移位。",observed:"2026-12-10",lat:31.23456,lon:121.45676,photo:"",taken:"",permission:false})}>中文施工围挡</button>
          <button type="button" data-example="note" onClick={()=>fill({kind:"OSM_NOTE",note:"5522687"})}>公开报错 #5522687</button>
          {previous&&<button type="button" data-example="last" onClick={()=>fill(previous)}>继续编辑上一条</button>}
        </div>}
        <div className="switch-kind">{["手动填写",audit?"导入 OSM Note":"导入公开报错"].map((s,i)=>
          <button type="button" key={s} aria-pressed={osm===!!i} onClick={()=>{authorize(false);switchTo(!!i);}}>{s}</button>)}</div>
        {osm?<><label>公开报错编号或链接<input required maxLength={180} value={note} onChange={e=>setNote(e.target.value)} placeholder="例如 5522687"/></label>
          <p>只读取 OpenStreetMap 的首条公开报错。后续评论、关单记录和外部附件不进入首判。</p></>:
        <>
          <label>现场描述<textarea required maxLength={4000} rows={3} value={text} onChange={e=>setText(e.target.value)}
            placeholder="描述过街点的位置、可见标线与施工遮挡。请勿填写个人联系方式。"/></label>
          <label>观察日期<input type="date" required max={today()} value={observed} onChange={e=>date(e.target.value)}/></label>
          {!audit&&<div className="coord-heading"><b>报错位置</b><small>可粘贴一对坐标，纬度在前</small></div>}
          <div className="pair">
            <label>纬度<input type="number" required step="any" min="-84.9999999" max="84.9999999" onPaste={coordinates} value={lat} onChange={e=>y(e.target.value)} placeholder="−85 至 85"/></label>
            <label>经度<input type="number" required step="any" min="-180" max="180" onPaste={coordinates} value={lon} onChange={e=>x(e.target.value)} placeholder="−180 至 180"/></label>
          </div>
          <p>{valid?"点击地图调整报错点。":"填写坐标或在地图上点选。下方是上海示例，尚未选点。"}</p>
          <label className="agree"><input type="checkbox" checked={online} onChange={e=>allow(e.target.checked)}/>使用街道底图，向 OpenStreetMap 请求当前区域地图</label>
          <CoordinateMap key={String(online)} pin={pin} pending={valid?["L0","LN"]:[]} expanded={false} east={false}
            risk={false} image={false} priority={null} withdrawn={false} streets={online} onPick={pick} scope="editor" active={valid?"已选点":"示例"}/>
          <label>{photo?"替换照片":"现场照片（选填）"}<input type="file" accept="image/jpeg,image/png" onChange={e=>{choose(e.target.files?.[0]);e.target.value="";}}/></label>
          <small>{audit?"限一张 JPEG 或 PNG，最多 4 MB。":"限一张 .jpg 或 .png 图片，最大 4 兆。"}请先移除定位、遮挡人脸与车牌。默认仅在本地处理。</small>
          {warning&&<p role="alert">{warning} <button type="button" onClick={()=>choose()}>取消附件</button></p>}
          {photo&&<div className="photo-fields">
            <img src={photo} alt="所选现场照片预览"/>
            <button type="button" onClick={()=>choose()}>移除照片</button>
            <label>拍摄日期<input type="date" required max={observed||today()} value={taken} onChange={e=>setTaken(e.target.value)}/></label>
            <label className="agree"><input type="checkbox" required checked={permission} onChange={e=>consent(e.target.checked)}/>我有权使用该照片，已核对隐私及日期。</label>
          </div>}
        </>}
        <label className="agree model-consent"><input data-consent="model" type="checkbox" checked={permit}
          onChange={e=>authorize(e.target.checked)}/>允许本次将首报、位置及所选照片的脱敏副本交给已配置的模型辅助核验，可能产生费用。</label>
        <small>默认使用本地规则。未授权或配置不完整时不会调用模型。请先遮挡人脸和车牌。</small>
      </div>
      <div className="intake-foot"><button type="button" onClick={close}>取消</button>
        {!audit&&<small role="status" className="intake-progress">{missing||"可生成核验单"}</small>}
        <button className="primary-live" type="submit" disabled={!!missing}>{busy&&!osm?"读取照片中…":"开始核验"}</button></div>
    </form>
  </dialog>;
}

function SheetPreview({data,lang,close}:{data:Result;lang:"zh"|"en";close:()=>void}){
  const sheet=useModalDialog();
  const [pocket,setPocket]=useState(false);
  // The preview and the download share the same projection, including the quoted report.
  const parts=data.T04[lang].markdown.split("\n");
  const marker=lang==="zh"?"## 核验依据与版本":"## Source and version";
  const end=parts.lastIndexOf(marker);
  const body=end<0?parts:parts.slice(0,end);
  return <dialog className="sheet-preview" ref={sheet} aria-label="现场核验单预览" onCancel={close}>
    <div className="sheet-tools"><strong>交接预览</strong>
      <button className="primary-live" onClick={()=>save(data,lang,pocket?"txt":"md")}>
        {pocket?(lang==="zh"?"保存现场版 TXT":"Save field TXT"):"保存当前核验单"}
      </button>
      <button aria-label="关闭预览" onClick={close}>关闭</button>
    </div>
    <div className="pocket-download" lang={lang}>
      <div role="group" aria-label={lang==="zh"?"选择核验单版本":"Choose a format"}>
        <button type="button" aria-pressed={!pocket} onClick={()=>setPocket(false)}>
          {lang==="zh"?"完整版":"Full"}
        </button>
        <button type="button" data-pocket={lang} aria-pressed={pocket} onClick={()=>setPocket(true)}>
          {lang==="zh"?"现场版":"Field"}
        </button>
      </div>
      <span role="status">{pocket?(lang==="zh"?"附现场记录栏 · TXT":"Fill in field notes · TXT"):
        (lang==="zh"?"含来源与版本 · Markdown":"With sources · Markdown")}</span>
    </div>
    {pocket?<pre tabIndex={0} lang={lang} className="pocket-preview">{fieldPocket(data,lang)}</pre>:
    <div className="sheet-copy" lang={lang}>
      {body.map((line,i)=>line.startsWith("# ")?<h2 key={i}>{line.slice(2)}</h2>:
        line.startsWith("## ")?<h3 key={i}>{line.slice(3)}</h3>:
        line.startsWith("    ")?<blockquote key={i}>{line.slice(4)}</blockquote>:
        line?<p key={i} className={/^\d+\. /.test(line)?"sheet-task":undefined}>{line}</p>:null)}
      {end>=0&&<details className="sheet-version"><summary>{marker.slice(3)}</summary>
        <pre>{parts.slice(end+1).join("\n").trim()}</pre>
      </details>}
    </div>}
  </dialog>;
}

export function CustomDesk({form,edit,clear,status}:{form:Intake;status:(value:string)=>void;edit:()=>void;clear:()=>void}){
  const {audit}=useMode();
  const [showSheet,show]=useState(false);
  const [result,set]=useState<Result|null>(null),[error,fail]=useState("");
  const [rows,progress]=useState<Progress[]>([]),[snapshot,keep]=useState<Snapshot|null>(null);
  const [hover,preview]=useState("");
  const [task,select]=useState(""),[lang,language]=useState<"zh"|"en">("zh");
  const [retry,again]=useState(0),[jump,focus]=useState("");
  const active=useRef<(()=>void)|null>(null);
  const started=useRef("");
  useEffect(()=>{
    const control=new AbortController(),run=crypto.randomUUID().replaceAll("-","");
    started.current=run;
    status("核验准备中");set(null);progress([]);keep(null);fail("");select("");focus("");
    const purge=()=>{control.abort();void fetch("/api/custom/"+run,{method:"DELETE",keepalive:true}).catch(()=>{});};
    active.current=purge;
    addEventListener("pagehide",purge);
    const timeout=setTimeout(()=>{purge();fail("响应超时，保留可见首报供人工核验。");},18000);
    void review(run,form,control.signal,(row,s)=>{
      if(!control.signal.aborted){progress(old=>[...old,row]);if(s)keep(s);}
    }).then(r=>{if(!control.signal.aborted){set(r);status(modeLabel(r.T05.model));}}).catch(e=>{
      if(!control.signal.aborted)fail(e instanceof TypeError?"连接中断，请检查本地服务。":e.message);
    }).finally(()=>clearTimeout(timeout));
    return ()=>{clearTimeout(timeout);removeEventListener("pagehide",purge);purge();};
  },[form,retry,status]);
  useEffect(()=>{if(error)status("核验中断");},[error,status]);
  const s=snapshot;
  const pinBack=()=>{focus("report");document.getElementById("custom-original")?.focus();};
  function locateSource(id:string){
    focus(id);select("");
    document.querySelector<HTMLElement>(".custom-scene .survey .coordinate-map")?.focus({preventScroll:true});
    document.querySelector(".custom-scene .survey")?.scrollIntoView({block:"center"});
  }
  return <div className={"scene custom-scene"+(audit?"":" custom-atlas atlas")}>
    <div className="context"><strong>{audit?"自主录入":"我的核验单"}</strong><span>{audit?"CUSTOM_LIVE_INPUT":"仅本地"}</span><span>{form.kind==="MANUAL"?"中文手动报错":"公开报错首报"}</span>
      <button onClick={clear}>清除并返回</button></div>
    <article data-run={started.current} data-fingerprint={s?.input_fingerprint}>
      <div className="case-meta"><b>独立工作区</b><span>不计入基准或实答评测</span></div>
      <h1>{form.kind==="MANUAL"?"现场报错核验":"公开报错核验"+(s?" #"+s.note_id:"")}</h1>
      {s&&<>
        <div className="cut">{audit?"首报截点":"首报时间"} <time>{audit?s.cutoff_utc:timeLabel(s.cutoff_utc)}</time></div>
        <div className="location"><h2>报错点<small>{s.pin.lat}, {s.pin.lon}</small></h2>
          <CoordinateMap studio pin={s.pin} pending={result?.rank.actions??[]} expanded={false} east={false} priority={null}
            withdrawn={false} streets preferGrid={form.kind==="MANUAL"} scope={s.input_fingerprint}
            risk={!!result?.gate.risks.length} image={false} active={jump} task={hover||task} onTask={select} onPin={pinBack}/>
          {form.kind==="MANUAL"&&<small>手动位置默认不联网。切换街道底图会向 OpenStreetMap 请求当前区域地图。</small>}
        </div>
        <section className="source-live" tabIndex={-1} id="custom-original">
          <h2>首报原文 <small>{audit?"report · ":""}{s.observed??timeLabel(s.cutoff_utc)}</small></h2>
          <blockquote>{s.segments[0].text}</blockquote>
          {s.external_media&&<small>原文链接未访问，附件内容待核实。</small>}
          {s.unverified_objects.length>0&&<p>待核对象　{s.unverified_objects.join("、")}</p>}
          {audit?result?.T01.observations.map(o=><button key={o.id} onClick={()=>locateSource(o.id)}>{o.id+" · "}{o.refs[0]?.quote} ↗</button>):
            <button onClick={()=>locateSource("report")}><Glyph name="target" size={16}/>在地图上定位</button>}
        </section>
        {s.photo&&form.kind==="MANUAL"&&<figure className="live-preview">
          <img src={form.photo} alt="本地上传照片，内容待人工核验"/>
          <figcaption>人工核图 · {s.photo.taken} · {s.photo.width} × {s.photo.height}　{result?.T05.model_calls?"图像线索须人工复核。":"暂无模型图像线索。"}</figcaption>
        </figure>}
      </>}
      {!s&&!error&&<div className="waiting" role="status">正在读取首报…</div>}
      <div className="edit-live"><button onClick={edit}>{audit?"新建另一条":"编辑或新建报错"}</button></div>
    </article>
    <aside id="task-desk" tabIndex={-1} data-state={result?.rank.state}>
      <div className="state" id="decision" tabIndex={-1}><div>{audit&&<b>{result?.rank.state??(error?"中断":"核验中")}</b>}
        <strong>{result?(audit?"人工核验草稿":verdict[result.rank.state]):error?"核验未完成":"正在核验"}</strong><small>{result&&result.rank.total_cost+" 项待核"}</small></div>
        <p>{result?reasons[result.gate.reason]??"保留原文，交给现场核验员。":error?"请检查原文与位置后重试。":"正在整理报错与现场任务…"}</p></div>
      {result&&<div className="save-first">
        <button onClick={()=>show(true)} className="primary-live">查看现场核验单 <span aria-hidden="true">↗</span></button>
        <small>可导出给同伴 · {lang==="zh"?"中文":"English"}</small>
        {showSheet&&<SheetPreview data={result} lang={lang} close={()=>show(false)}/>}
      </div>}
      {result&&<SiteCheck form={form} result={result} audit={audit} key={result.T04.receipt.run}/>}
      {result&&<section className="model-record" data-mode={result.T05.model.mode} role="status">
        <b>{modeLabel(result.T05.model)}</b>
        {audit&&<small>文本请求 {result.T05.model.attempts.length-result.T05.model_calls} 次 · 视觉请求 {result.T05.model_calls} 次</small>}
        {result.T05.candidates.map(c=><p key={c.cue_id}>待核图像线索 · {c.summary}。请现场确认。</p>)}
        {!(["OK","LOCAL_ONLY","OFFLINE_SELECTED"].includes(result.T05.model.reason))&&<>
          <p>{feedback[result.T05.model.reason]??"辅助核验未通过，已保留可信首报及人工任务。"}</p>
          <button onClick={()=>document.getElementById("manual-draft")?.focus()}>查看人工核验草稿</button>
        </>}
        {audit&&<code>{result.T05.model.reason}</code>}
      </section>}
      {!audit&&result?<details className="custom-explainer">
        <summary>为什么这样处理</summary><section className="plain-steps">
        <ol>
          <li><b>读到了什么</b><p><a href="#custom-original">{result.snapshot.segments[0].text}</a></p></li>
          <li><b>为何这样决定</b><p>{reasons[result.gate.reason]}</p></li>
          <li><b>给现场的建议</b><p>{result.T04.zh.tasks[0]?.text}</p></li>
        </ol>
        <details><summary>查看核验过程</summary>
          <ul>{stages.map((title,i)=><li key={title}>{title}<span>{rows[i]?.ms} 毫秒</span></li>)}</ul>
          <p>照片仅供核验参考，不能单独定案。</p>
        </details>
      </section></details>:<section className="live-flow" aria-live="polite">
        <h2>执行进度 <small>累计耗时</small></h2>
        {stages.map((title,i)=><div key={title} data-done={!!rows[i]}><span>{rows[i]?"✓":i+1}　{title}</span>
          <small>{rows[i]?rows[i].ms+" ms":"…"}</small></div>)}
      </section>}
      {error?<div className="edit-live" role="alert"><p>{error}</p>
        <p>不采纳未完成的判定。人工核对原位、邻近范围、施工遮挡和历史变化。</p>
        <button onClick={()=>again(retry+1)}>重试核验</button></div>:
      !result?<div className="edit-live"><button onClick={()=>{active.current?.();fail("已取消本轮核验。");}}>取消核验</button></div>:
      <section id="manual-draft" tabIndex={-1} className="live-draft">
        <p>{audit?"到场资格未知 · 已发问 0 / 1 · 未发送":"核验单留在本机，未向报料人发送消息。"}</p>
        {audit&&<small>{result.gate.reason} · {result.T05.reason}</small>}
        <div className="switch-kind">{(["zh","en"] as const).map(k=><button key={k} aria-pressed={lang===k} onClick={()=>language(k)}>{k==="zh"?"中文":"English"}</button>)}</div>
        {!audit&&lang==="zh"?<Tasks actions={result.rank.actions} focus={hover||task} preview={preview} choose={id=>{
          select(id);document.querySelector(".survey")?.scrollIntoView({block:"center"});
        }}/>:<>
        <h2>{lang==="zh"?"待核任务":"Field checks"}<small>× {result.rank.total_cost}</small></h2>
        {result.T04[lang].tasks.map(t=><button data-action={t.action} aria-pressed={task===t.action} key={t.action}
          onClick={()=>{select(t.action);document.querySelector(".survey")?.scrollIntoView({block:"center"});}}>
          {audit&&<b>{t.action}</b>}<span>{t.text}</span></button>)}</>}
        <button className="source-link" onClick={pinBack}>返回原文{audit?" report":""} ↗</button>
        <div className="live-save"><button className="primary-live" onClick={()=>save(result,lang,"md")}>导出 Markdown</button>
          <button onClick={()=>save(result,lang,"json")}>{audit?"JSON":"导出数据"}</button></div>
        {audit&&<details><summary>查看核验回执</summary><code>{result.T04.receipt.run}</code><code>{result.T04.receipt.input_fingerprint}</code></details>}
      </section>}
    </aside>
  </div>;
}
