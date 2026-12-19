import type {FieldSheet} from "../src/types/contracts";
import {taskLabel} from "./presentation";

// Only translate the program's instructions. Leave quotes and geographic names intact.
export function fieldInstruction(text:string,en:boolean){
  const words:Record<string,string>=en?{L0:"Original pin",LN:"Nearby search",T:"Construction",R:"History"}:taskLabel;
  return text.replace(/^(L0|LN|T|R) · /,(_,id)=>words[id]+" · ")
    .replace("已核销邻近查找 LN","暂缓周边搜寻").replace("已核销 LN","暂缓周边搜寻")
    .replace("恢复邻近查找 LN","恢复周边搜寻").replace("Nearby search LN","Nearby search")
    .replace("nearby search LN","nearby search").replace("LN is discharged","Nearby search is deferred");
}

// An optional plain-text field copy. The signed Markdown and JSON remain unchanged.
export function fieldNote(sheet:FieldSheet){
  if(!sheet.confirmed)throw Error("Unconfirmed handover");
  const {handoff:h,coordinates:p,drill_history:history}=sheet;
  const en=sheet.language==="en";
  const t=(zh:string,english:string)=>en?english:zh;
  const origin=sheet.source==="OSM_BENCHMARK"?t("公开报错","Public report"):t("本地演练","Local exercise");
  const time=(s:string)=>s.slice(0,16).replace("T"," ")+" UTC";
  const lines=[
    t("现场核验单","Field verification")+" · #"+h.note_id,
    origin+" · "+time(h.cutoff_utc)+" · "+t("已在本地确认","Confirmed locally")+" · v"+sheet.revision,
    "",h.target,t("报错点","Reported location")+"  "+p.lat+", "+p.lon,
    h.assignee_role+" · "+sheet.status_text
  ];
  if(history.some(f=>f.withdrawn))lines.push(t("旧定位已撤回，请恢复周边搜寻。","Previous location withdrawn. Resume the nearby search."));
  lines.push("",t("现场要查什么","Field checks")+" · "+sheet.pending_actions.length+t(" 项待核"," pending"));
  h.next_actions.forEach((text,i)=>lines.push((i+1)+". "+fieldInstruction(text,en)));
  if(h.question)lines.push("",t("唯一补问草稿 · 未发送","One question · unsent"),
    en?h.question.en:h.question.zh,...(en?h.question.input_hints_en:h.question.input_hints_zh));
  lines.push("",t("记录与复查","What to record and when to review"),
    ...h.completion_checks.map(text=>fieldInstruction(text,en)),h.reopen_when);
  if(h.unknowns.length)lines.push("",t("还需确认","Open questions"),...h.unknowns.map(item=>"• "+item));
  if(history.length)lines.push("",t("模拟答复 · 未对外发问","Simulated replies · not sent"));
  for(const row of history){
    lines.push(time(row.visible_at_utc)+" · "+(row.withdrawn?t("已撤回，仅供追溯","Withdrawn, for reference only"):fieldInstruction(row.explanation,en)));
    if(row.quote)lines.push("    "+row.quote.replaceAll("\n","\n    "));
  }
  lines.push("",t("原文依据","Source evidence"));
  for(const item of sheet.evidence_index)
    lines.push(time(item.visible_at_utc),...item.citations.map(c=>"    "+c.quote.replaceAll("\n","\n    ")));
  for(const item of sheet.visual_index)
    lines.push(time(item.visible_at_utc)+" · "+t("图片线索，需人工核实","Image clue, verify on site"),item.summary);
  lines.push("",t("仅供核验。完整记录可从更多格式中获取。","For field use. See More formats for the full record."));
  return lines.join("\r\n")+"\r\n";
}
