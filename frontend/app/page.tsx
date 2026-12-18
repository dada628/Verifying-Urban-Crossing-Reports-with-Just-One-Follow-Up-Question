import {Presentation} from "./presentation";
import { list, message, read, type Entry, type View } from "./read";
import Workbench from "./workbench";

export const dynamic = "force-dynamic";

export default async function Page() {
  let entries: Entry[] = [];
  let initial: View | null = null;
  let issue = "";
  try {
    entries = await list();
    initial = await read(entries[0]);
  } catch (error) {
    issue = message(error);
  }
  return <Presentation><Workbench entries={entries} initial={initial} issue={issue} /></Presentation>;
}
