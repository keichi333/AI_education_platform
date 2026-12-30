// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Page from "../../app/page";
import { requestQuizHint } from "../../lib/api";
import { streamThread } from "../../lib/streamThread";
import type { ChatMessagePublic, PublicDecisionSummary } from "../../types/tutor";
import { fixture, quiz } from "./studioFixture";

const explain: PublicDecisionSummary = {
  turn_id:"turn", kp_id:"a", action:"EXPLAIN_CONCEPT", visual_mode:"none", scaffolding_level:"low",
  target_difficulty:"easy", decision_source:"fallback", allowed_actions:[], rationale:"讲解",
};
const parts = ["关注条件 \\(x>0\\)", "比较两个条件", "先列式再代入"];
const chunks = vi.fn<() => Promise<Response>>();
const levels: number[] = [];
let data: ReturnType<typeof fixture>;
beforeEach(() => {
  history.replaceState(null, "", "/?path=p");
  vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches:true }));
  data = fixture();
  levels.length = 0;
  chunks.mockReset().mockImplementation(async () => Response.json({
    course_id:"c", missing_ids:[], chunks:[
      { chunk_id:"one", heading:"切片标题", page_or_section:"第 2 页", text:"原文正文" },
      { chunk_id:"two", heading:"后续", page_or_section:"第 3 页", text:"第二段" },
    ],
  }));
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    if (path.endsWith("/health")) return Response.json({ status:"ok" });
    if (path.endsWith("/branches")) return Response.json([]);
    if (path.endsWith("/review-queue")) return Response.json({ path_id:"p", items:[], desired_retention:.9, due_count:0 });
    if (path.endsWith("/peek")) return Response.json({ quiz_id:"q", assistance_used:true });
    if (path.endsWith("/chunks")) return chunks();
    if (path.endsWith("/hint")) {
      const level = init.body ? JSON.parse(String(init.body)).level : 1;
      levels.push(level);
      return Response.json({ quiz_id:"q", hint_level:level, max_hints:3, hints_given:parts.slice(0,level),
        hint_text:parts[level-1], assistance_used:true, has_more_hints:level<3 });
    }
    return Response.json(data);
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); history.replaceState(null, "", "/"); });

function lesson() {
  data.session.interaction_state = "idle";
  data.active_quiz = null;
  data.messages[0] = { ...data.messages[0], decision:explain, blocks:[], content_md:"讲解", source_chunk_ids:["one","two"] };
}

it("locks pending requests, sends explicit levels and only displays unlocked hints", async () => {
  data.active_quiz = { ...quiz, hints_given:["预存"], hint_text:"预存" };
  const { container } = render(<Page/>);
  const first = await screen.findByText("需要提示 (1/3)");
  expect(screen.queryByText("预存")).toBeNull();
  fireEvent.click(first);
  expect(screen.getByText("获取提示中…").hasAttribute("disabled")).toBe(true);
  fireEvent.click(first);
  for (const n of [2,3]) fireEvent.click(await screen.findByText(`更进一步提示 (${n}/3)`));
  const last = await screen.findByText("已展示全部提示 (3/3)");
  expect(last.hasAttribute("disabled")).toBe(true);
  fireEvent.click(last);
  expect(levels).toEqual([1,2,3]);
  expect([...container.querySelectorAll(".hint li strong")].map(el => el.textContent))
    .toEqual(["01 轻点拨","02 核心线索","03 分步拆解"]);
  expect(container.querySelector(".hint .katex")).toBeTruthy();
  expect(screen.getByText(parts[1])).toBeTruthy();
  expect(screen.getByText(parts[2])).toBeTruthy();
  expect(screen.getByText("FSRS-6")).toBeTruthy();
});

it("supports legacy single hints, a lower server limit and a bodyless request", async () => {
  await requestQuizHint("old");
  expect(fetch).toHaveBeenCalledWith(expect.stringMatching(/old\/hint$/), { method:"POST", cache:"no-store" });
  data.active_quiz = { ...quiz, assistance_used:true, hint_text:"旧提示", max_hints:1 };
  render(<Page/>);
  await screen.findByText("旧提示");
  expect(screen.getByText("已展示全部提示 (1/1)").hasAttribute("disabled")).toBe(true);
});

it("loads ordered citations on demand, retries, caches and closes on Escape or outside click", async () => {
  lesson();
  chunks.mockRejectedValueOnce(new Error("offline"));
  render(<Page/>);
  const trigger = await screen.findByText("原文 · 2");
  expect(chunks).not.toHaveBeenCalled();
  fireEvent.click(trigger);
  expect(screen.getByText("正在加载原文…")).toBeTruthy();
  fireEvent.click(await screen.findByText("重试"));
  await screen.findByText("切片标题");
  expect(fetch).toHaveBeenCalledWith(expect.stringMatching(/courses\/c\/chunks\?ids=one%2Ctwo$/), expect.anything());
  const dialog = screen.getByRole("dialog", { name:"教材原文" });
  expect(dialog.textContent).toMatch(/第 2 页.*原文正文.*第 3 页.*第二段/);
  fireEvent.keyDown(document, { key:"Escape" });
  expect(dialog.isConnected).toBe(false);
  fireEvent.click(trigger);
  await screen.findByText("原文正文");
  expect(chunks).toHaveBeenCalledTimes(2);
  fireEvent.click(document.body);
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByText("教材原文"));
  await waitFor(() => expect(chunks).toHaveBeenCalledTimes(3));
  fireEvent.click(screen.getByLabelText("关闭原文"));
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("never cites a quiz, incomplete explanation or retell prompt, even with stale ids", async () => {
  const m = data.messages[0];
  data.messages = [
    { ...m, decision:{ ...explain, action:"POP_QUIZ" }, source_chunk_ids:[] },
    { ...m, id:"later", decision:{ ...explain, turn_id:"later" }, blocks:[], status:"streaming", source_chunk_ids:["one"] },
    { ...m, id:"retell", decision:{ ...explain, turn_id:"retell", action:"FEYNMAN_RETELL" }, blocks:[], source_chunk_ids:["one"] },
    { ...m, id:"quiz2", decision:{ ...explain, turn_id:"quiz2", action:"POP_QUIZ" }, blocks:[], source_chunk_ids:["one"] },
  ];
  render(<Page/>);
  await screen.findByText("需要提示 (1/3)");
  expect(document.querySelector(".citation-trigger")).toBeNull();
});

it("renders an anchored companion and keeps sources masked until confirmed peek", async () => {
  lesson();
  data.session.interaction_state = "awaiting_retell";
  data.active_quiz = { ...quiz, assessment_kind:"feynman", question_type:"feynman_retell", message_id:"prompt" };
  data.messages.push({ ...data.messages[0], id:"prompt", decision:{ ...explain, turn_id:"prompt", action:"FEYNMAN_RETELL" },
    content_md:"复述任务", source_chunk_ids:[], blocks:[{
      block_id:"peer", type:"feynman_persona", schema_version:1, payload:{
        persona_name:"同伴甲", stance:"刚开始学习", confused_statement:"困惑 \\(x^2\\)", guiding_prompt:"能讲给我听吗？",
      },
    }] });
  data.messages.unshift({ ...data.messages[0], id:"past", decision:null, kp_id:"b", source_chunk_ids:[], blocks:[{
    block_id:"diff", type:"feynman_diff", schema_version:1, payload:{
      title:"先前复述", summary:"诊断", covered_points:[], missing_points:[], misconceptions:[],
      learner_model_svg:"<svg viewBox='0 0 20 20'/>", standard_model_svg:null,
    },
  }] });
  const { container } = render(<Page/>);
  await screen.findByText("同伴甲");
  for (const text of ["刚开始学习","能讲给我听吗？","先前复述"]) expect(screen.getByText(text)).toBeTruthy();
  expect(container.querySelector('[data-message-id="prompt"][data-block-id="peer"] .katex')).toBeTruthy();
  expect(container.querySelector(".citation-trigger")).toBeNull();
  fireEvent.click(screen.getByText("需要参考？查看原讲解"));
  await screen.findByText("教材原文");
  expect(screen.getByText("原文 · 2")).toBeTruthy();
  expect(container.querySelector(".persona-card")).toBeTruthy();
});

it("publishes source ids at SSE completion without refreshing", async () => {
  const messages: ChatMessagePublic[] = [];
  const base = { turn_id:"turn", message_id:"m" };
  const events = [
    ["turn_started",{ ...base, request_id:"r", kp_id:"a" }],
    ["done",{ ...base, decision:explain, persisted:true, source_chunk_ids:["s"] }],
  ];
  vi.mocked(fetch).mockResolvedValueOnce(new Response(events.map(([event, value]) =>
    `event: ${event}\ndata: ${JSON.stringify(value)}\n\n`).join("")));
  await streamThread({ request_id:"r", intent:"start" }, {
    sessionId:"s", kpId:"a", count:0, signal:new AbortController().signal, pending:vi.fn(),
    messages:change => { const next = change(messages); messages.splice(0,messages.length,...next); },
  });
  expect(messages[0]).toMatchObject({ status:"completed", source_chunk_ids:["s"] });
});
