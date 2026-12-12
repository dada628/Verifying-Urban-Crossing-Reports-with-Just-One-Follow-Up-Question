"use client";

import { useState } from "react";
import CoordinateMap from "./coordinate-map";
import type { ReviewInput, Segment } from "../src/types/contracts";
import island from "../../fixtures/replay/4927158-A.json";
import location from "../../fixtures/replay/5598799.json";
import offset from "../../fixtures/replay/5522687.json";
import works from "../../fixtures/replay/5587611.json";
import junction from "../../fixtures/replay/5625401.json";

const events: Record<Segment["event"], string> = {
  opened: "首报", commented: "评论", closed: "关帖记录", reopened: "重开记录",
  hidden: "隐藏记录", recorded_edit: "地图编辑记录",
};

// JSON imports widen enum fields to string. Only these frozen first-round inputs
// omit source_tag and have an unknown responder and unverified photo links.
type FrozenInput = Omit<typeof island, "object_refs"> & Pick<ReviewInput, "object_refs">;

function benchmark(input: FrozenInput): ReviewInput {
  if (input.responder_context.observation_capability !== "unknown" ||
      input.attachment_refs.some(ref => ref.status !== "not_verified")) {
    throw new Error("冻结输入的答复资格或附件状态不符");
  }
  const isEvent = (value: string): value is Segment["event"] => Object.hasOwn(events, value);
  return {
    ...input,
    source_tag: "OSM_BENCHMARK",
    responder_context: { observation_capability: "unknown" },
    attachment_refs: input.attachment_refs.map(({ url }) => ({ url, status: "not_verified" })),
    allowed_segments: input.allowed_segments.map(segment => {
      if (!isEvent(segment.event)) throw new Error("冻结输入的事件类型无效");
      return { ...segment, event: segment.event };
    }),
  };
}

const cases = [
  { title: "过街岛变动", input: island },
  { title: "原位未见过街点", input: location },
  { title: "过街点与路口偏移", input: offset },
  { title: "施工区域过街点", input: works },
  { title: "路口过街设施核对", input: junction },
].map(({ title, input }) => ({ title, input: benchmark(input) }));
const formatUtc = (value: string) => value.replace("T", " ").replace("Z", " UTC");

export default function Workbench() {
  const [selected, selectCase] = useState(cases[0]);
  const { input, title } = selected;
  const { lat, lon } = input.coordinates;
  return (
    <>
      <header className="mast">
        <div className="brand flex items-center gap-4">
          <span className="crosswalk" aria-hidden="true" />
          <strong>只补问一句</strong>
          <span className="subtitle">城市过街设施报错高可信核验工作台</span>
          <span className="offline ml-auto">离线浏览</span>
        </div>
      </header>
      <main>
        <nav aria-label="核验案例">
          <h2>公开案例</h2>
          <div className="choices">
            {cases.map((item) => (
              <button key={item.input.note_id} aria-current={item === selected ? "true" : undefined}
                onClick={() => selectCase(item)}>
                <span className="block font-mono text-sm">#{item.input.note_id}</span>
                {item.title}
              </button>
            ))}
          </div>
          <details>
            <summary>中文迁移演练</summary>
            <p>计划接入地铁围挡改道与高校路口标线磨损两个模拟场景。</p>
          </details>
        </nav>
        <article data-note-id={input.note_id}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h1>{title}</h1>
            <span className="font-mono text-sm text-teal-800">OSM #{input.note_id}</span>
          </div>
          <CoordinateMap lat={lat} lon={lon} />
          <div className="legend flex flex-wrap justify-between gap-1">
            <span>坐标示意 · 5 米与 30 米范围</span>
            <span className="font-mono">{lat}, {lon}</span>
          </div>
          <h2>原文证据</h2>
          {input.allowed_segments.map((segment) => (
            <section key={segment.segment_id}>
              <div className="flex flex-wrap items-center gap-x-3">
                <strong>{events[segment.event]}</strong>
                <time dateTime={segment.visible_at_utc}>{formatUtc(segment.visible_at_utc)}</time>
              </div>
              <blockquote lang="en">{segment.text}</blockquote>
            </section>
          ))}
        </article>
        <aside>
          <h2>核验进度</h2>
          <dl>
            <dt>可见证据截至</dt>
            <dd className="font-mono">{formatUtc(input.cutoff_utc)}</dd>
            <dt>关联对象</dt>
            <dd>{input.object_refs.join("、") || "原报错点"}</dd>
            <dt>现场照片</dt>
            <dd>{input.attachment_refs.length ? "仅有链接，尚未核验" : "未附照片"}</dd>
          </dl>
          <h2>人工交接</h2>
          <p>当前可查阅冻结原文和报错坐标，尚未生成核验草稿。</p>
        </aside>
      </main>
      <footer>
        <a href="https://www.openstreetmap.org/copyright" rel="noreferrer" target="_blank">
          © OpenStreetMap contributors · ODbL
        </a>
      </footer>
    </>
  );
}
