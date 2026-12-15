import {actionRules} from "../src/types/contracts";

export type Pin={lat:number;lon:number};
export type Intake={kind:"OSM_NOTE";note:string}|{kind:"MANUAL";text:string;observed:string;photo:string;taken:string;permission:boolean}&Pin;
export type Snapshot={source_tag:"CUSTOM_LIVE_INPUT";kind:Intake["kind"];note_id:string|number;cutoff_utc:string;
  pin:Pin;input_fingerprint:string;observed:string|null;segments:{segment_id:string;visible_at_utc:string;text:string}[];
  photo:{width:number;height:number;taken:string;sha256:string}|null;external_media:boolean;unverified_objects:string[]};
type Sheet={language:"zh"|"en";markdown:string;tasks:{action:string;cost:number;text:string}[]};
type Rank={state:"WAIT"|"DIRECT";total_cost:number;actions:string[];reason:string;calls:number;candidates:unknown[];matrix:unknown[]};
export type Result={
  snapshot:Snapshot;T01:{manual:boolean;observations:{id:string;refs:{segment_id:string;quote:string}[]}[]};
  T05:{reason:string;candidate_count:number;model_calls:number};
  gate:{reason:string;risks:{reason:string}[];asked_count:number};rank:Rank;
  T04:{zh:Sheet;en:Sheet;receipt:Rank&{run:string;source_tag:string;cutoff_utc:string;input_fingerprint:string;digest:string}};
};
export const names=["start","snapshot","T01","T05","gate","rank","T04"] as const;
export type Progress={stage:typeof names[number];ms:number};
const explain:Record<string,string>={
  TEXT_PRIVACY:"原文为空或包含疑似隐私字段。请先删除敏感内容。",NOTE_ID:"请输入正整数编号或标准 OpenStreetMap Note 链接。",
  NOTE_TIMEOUT:"公开接口响应超时，请稍后重试。",NOTE_FETCH:"无法连接公开接口，可改用手动填写。",
  NOTE_MISSING:"没有找到这条公开报错。",NOTE_HTTP:"公开接口暂不可用，请稍后重试。",
  PRIVATE_METADATA:"照片含定位或身份元数据，请先移除。",PERMISSION:"请确认照片使用权限。",
  PHOTO_TYPE_OR_SIZE:"请选择 4 MB 以内的 JPEG 或 PNG。",DIMENSIONS:"请使用单幅图片，短边至少 64 像素，总像素不超过 1250 万。",
  PHOTO_TIME:"照片日期与记录不符，或晚于观察日期。",PHOTO_DECODE:"图片解码失败，请重新选择。",
  DATE:"请核对观察日期和拍摄日期。",STALE_RUN:"该运行已取消或提交。",
};
function error(code:string){return new Error(explain[code]??"核验未完成，请检查输入后重试。");}
function requireValid(value:unknown): asserts value {
  if(!value)throw new Error("回执与当前输入不一致，已停止展示。");
}
function verify(result:Result,run:string,form:Intake){
  const {snapshot:s,gate:g,rank:r,T04:out,T01:text,T05:vision}=result;
  const receipt=out.receipt;
  requireValid(s.source_tag==="CUSTOM_LIVE_INPUT"&&s.kind===form.kind&&receipt.source_tag===s.source_tag&&
    receipt.run===run&&s.input_fingerprint===receipt.input_fingerprint&&s.cutoff_utc===receipt.cutoff_utc&&
    /^sha256:[0-9a-f]{64}$/.test(s.input_fingerprint)&&s.segments.length===1&&s.segments[0].visible_at_utc===s.cutoff_utc);
  if(form.kind==="MANUAL")requireValid(s.pin.lat===form.lat&&s.pin.lon===form.lon&&s.segments[0].text===form.text&&!!s.photo===!!form.photo);
  else requireValid(String(s.note_id)===form.note.trim().match(/(?:^|\/note\/)(\d+)/)?.[1]);
  requireValid(text.observations.every(o=>o.refs.length&&o.refs.every(ref=>ref.segment_id===s.segments[0].segment_id&&s.segments[0].text.includes(ref.quote))));
  requireValid(!vision.candidate_count&&!vision.model_calls&&g.asked_count===0&&g.reason!=="ELIGIBLE"&&
    !r.calls&&!r.matrix.length&&!r.candidates.length&&receipt.state===r.state&&receipt.reason===r.reason&&
    receipt.actions.join()===r.actions.join()&&receipt.total_cost===r.total_cost);
  const catalog=actionRules.actions;
  requireValid(new Set(r.actions).size===r.actions.length&&
    r.actions.reduce((v,id)=>v+(catalog.find(x=>x.id===id)?.cost??NaN),0)===r.total_cost&&
    (r.state==="DIRECT"?r.actions.length===1&&g.reason==="DIRECT_ACTION_IDENTIFIED":
      r.state==="WAIT"&&r.actions.length===catalog.length));
  for(const key of ["zh","en"] as const){
    const sheet=out[key];
    requireValid(sheet.language===key&&sheet.tasks.map(x=>x.action).join()===r.actions.join()&&
      sheet.tasks.every(t=>catalog.some(x=>x.id===t.action&&x.cost===t.cost)&&sheet.markdown.includes(t.text))&&
      sheet.markdown.includes(s.input_fingerprint)&&sheet.markdown.includes(s.cutoff_utc));
  }
}
export async function review(run:string,form:Intake,signal:AbortSignal,update:(row:Progress,s?:Snapshot)=>void){
  const res=await fetch("/api/custom/review",{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({...form,run}),signal,cache:"no-store"});
  if(!res.ok||!res.body)throw error(res.status===413?"PHOTO_TYPE_OR_SIZE":"INPUT");
  requireValid(res.headers.get("content-type")?.startsWith("text/event-stream"));
  const reader=res.body.getReader(),decoder=new TextDecoder("utf-8",{fatal:true});
  const frames:Record<string,unknown>={};
  let buf="",i=0,last=0;
  try{
    while(true){
      const {done,value}=await reader.read();
      buf+=decoder.decode(value,{stream:!done});
      let n;
      while((n=buf.indexOf("\n\n"))!==-1){
        const line=buf.slice(0,n);buf=buf.slice(n+2);
        requireValid(line.startsWith("data: ")&&!signal.aborted);
        const msg=JSON.parse(line.slice(6));
        requireValid(msg.run===run);
        if(msg.stage==="error")throw error(msg.data.code);
        requireValid(i<names.length&&msg.seq===i&&msg.stage===names[i++]&&Number.isFinite(msg.ms)&&msg.ms>=last);
        last=msg.ms;
        if(msg.stage!=="start"){
          frames[msg.stage]=msg.data;
          update({stage:msg.stage,ms:msg.ms},msg.stage==="snapshot"?msg.data:undefined);
        }
      }
      if(done)break;
    }
    requireValid(!buf&&i===names.length);
    const result=frames as Result;
    verify(result,run,form);
    return result;
  }finally{await reader.cancel().catch(()=>{});}
}
