import type {Result} from "./custom-stream";

// The final tasks are the server's own projection. Do not infer a new region
// from the report, or parse user-authored Markdown to find a section boundary.
export function fieldPocket(result:Result,lang:"zh"|"en"){
  const s=result.snapshot, tasks=result.T04[lang].tasks;
  const say=(zh:string,en:string)=>lang==="zh"?zh:en;
  const lines=[
    say("过街点现场核验单 · 未发送","Crossing field checks · unsent"),
    say("报错点","Report pin")+"  "+s.pin.lat+", "+s.pin.lon,
    s.observed?say("填报观察日期 ","Reported observation date ")+s.observed:
      say("首报时间 ","Reported at ")+s.cutoff_utc,
    say("待核任务","Field checks")+"  "+tasks.length,
    "",
    ...tasks.map((task,i)=>"□ "+(i+1)+". "+task.text),
  ];
  if(result.gate.risks.length)lines.push("",say(
    "有遮挡线索。请从安全位置记录看不到的路段。",
    "Visibility may be limited. From a safe position record the stretches you cannot see."));
  if(tasks.some(t=>t.action==="LN"))lines.push("",say(
    "如果报错指向圈外，先复核坐标，把圈外位置单独记下。",
    "If the report points outside the search area, recheck the pin and note the other location separately."));
  lines.push("",say("现场记录","Field notes"),
    say("核验日期  __________","Checked on  __________"),
    say("坐标或路口侧  __________","Coordinates or junction side  __________"),
    say("看到的设施与状态  __________","What was visible and its condition  __________"),
    say("走过的范围  __________","Area checked  __________"),
    say("遮挡或未查路段  __________","Obstructions or unchecked stretches  __________"),
    "",say("未查到的路段仍需核验。仅凭没看到，不能认定设施已撤除。",
           "Keep unchecked areas on the list. Not seeing a crossing does not establish removal."));
  if(s.photo||s.external_media)lines.push(say("附件需另行人工查看。","Review any attachments separately."));
  if(s.kind==="OSM_NOTE")lines.push("© OpenStreetMap contributors · https://www.openstreetmap.org/note/"+s.note_id);
  lines.push("",say("报错原文 · 仅供核对","Original report · for reference"));
  for(const segment of s.segments)lines.push(...segment.text.split(/\r\n?|\n/).map(line=>"│ "+line));
  return lines.join("\r\n")+"\r\n";
}
