import {Presentation} from "./presentation";
import { list, message, read, type Entry, type View } from "./read";
import Workbench from "./workbench";

export const dynamic = "force-dynamic";

export default async function Page({searchParams}:{searchParams:Promise<Record<string,string|string[]|undefined>>}) {
  let entries: Entry[] = [];
  const params=await searchParams;
  const wanted=params.case??params.case_id??params.note_id;
  let first:Entry|undefined;
  let initial: View | null = null;
  let issue = "";
  try {
    entries = await list();
    first=entries.find(e=>e.case_id===wanted)??entries.find(e=>e.case_id==="CN-01")??entries[0];
    initial = await read(first);
  } catch (error) {
    issue = message(error);
  }
  return <Presentation><Workbench first={first} entries={entries} initial={initial} issue={issue} /></Presentation>;
}
