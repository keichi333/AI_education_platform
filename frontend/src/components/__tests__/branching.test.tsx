// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Page from "../../app/page";
import { applyBranchHighlights, captureSelectionAnchor, locateAnchor } from "../../lib/textAnchor";
import type { BranchPublic, CreateBranchRequest, TextAnchor, TurnRequest, WidgetAnchor } from "../../types/tutor";
import { fixture, state } from "./studioFixture";
import MarkdownMath from "../common/MarkdownMath";

vi.mock("../visuals/SandboxWidgetViewer", () => ({
  default: ({ onOpenBranchFromWidget }: { onOpenBranchFromWidget?: (a: WidgetAnchor) => void }) =>
    <section data-message-id="msg" data-block-id="experiment">
      <button onClick={() => onOpenBranchFromWidget?.({ message_id: "msg", block_id: "experiment",
        widget_title: "实验", params_snapshot: { speed: 4, enabled: true } })}>带参数旁问</button>
    </section>,
}));

const anchor: TextAnchor = { message_id: "msg", block_id: "body", text: "甲", start: 1, end: 2, prefix: "前", suffix: "后" };
function branch(id: string, input: CreateBranchRequest): BranchPublic {
  return { ...input, id, title: "旁问" + id, session_id: "s", parent_thread_id: input.parent_thread_id ?? "main",
    status: "open", takeaway: null, message_count: 0, created_at: "", updated_at: "", resolved_at: null };
}
function select(el: Element, start = 0, end = el.firstChild!.textContent!.length) {
  const range = document.createRange();
  range.setStart(el.firstChild!, start);
  range.setEnd(el.firstChild!, end);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent.mouseUp(el);
}

let data: ReturnType<typeof fixture>;
let items: BranchPublic[];
let turns: TurnRequest[];
let inputs: CreateBranchRequest[];
let resolutions: string[];
beforeEach(() => {
  data = fixture();
  data.messages[0].content_md = "前甲后";
  items = [];
  turns = [];
  inputs = [];
  resolutions = [];
  history.replaceState(null, "", "/?path=p");
  vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches: true }));
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    const body = init.body && JSON.parse(String(init.body));
    if (path.endsWith("/health")) return Response.json({ status: "ok" });
    if (path.endsWith("/branches")) {
      if (!body) return Response.json(items);
      inputs.push(body);
      const b = branch(String(items.length + 1), body);
      items.push(b);
      return Response.json(b);
    }
    if (path.endsWith("/resolve")) {
      resolutions.push(path + "/" + body.action);
      const b = items.find(item => item.id === path.split("/").at(-2))!;
      return Response.json({ branch: { ...b, status: "resolved_merged", takeaway: {
        resolved: true, one_line_summary: "收获" + b.id, exposed_misconceptions: [],
        clarified_points: [], prereq_gap_kp_id: null,
      } }, kp_state: { ...state, state_version: 2, active_misconceptions: [
        { id: "g", tag: "g", description: "回流误解", resolved: false, detected_at: "" },
      ] } });
    }
    if (path.endsWith("/turn")) {
      turns.push(body);
      const n = turns.length;
      const event = (name: string, payload: object) => "event: " + name + "\ndata: " +
        JSON.stringify({ turn_id: "t" + n, message_id: "reply" + n, ...payload }) + "\n\n";
      return new Response(event("turn_started", { request_id: body.request_id, kp_id: "a" }) +
        event("token", { seq: 1, delta: "解答" + n }) +
        event("done", { persisted: true, decision: null }), { headers: { "Content-Type": "text/event-stream" } });
    }
    if (url.endsWith("messages?thread_id=1")) return Response.json({ ...data, messages: [
      { ...data.messages[0], blocks: [], id: "history", thread_id: "1", content_md: "历史追问" },
    ] });
    return Response.json(data);
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  history.replaceState(null, "", "/");
});

it("uses exact offsets first, then adjacent context among repeated matches", () => {
  expect(locateAnchor("乙甲前甲后", anchor)).toEqual({ start: 1, end: 2 });
  expect(locateAnchor("甲乙前甲后", anchor)).toEqual({ start: 3, end: 4 });
  expect(locateAnchor("无", anchor)).toBeNull();
});

it("uses the visible KaTeX node after MathML and restores the original node", () => {
  const { container } = render(<MarkdownMath messageId="msg" blockId="body" content={"前".repeat(40) + "$x$" + "后".repeat(40)}/>);
  const el = container.querySelector(".katex-html .mathnormal")!;
  const original = el.firstChild;
  select(el);
  const a = captureSelectionAnchor(container)!;
  expect(a).toMatchObject({ start: 40, end: 41, text: "x", prefix: "前".repeat(24), suffix: "后".repeat(24) });
  const undo = applyBranchHighlights(container, [branch("k", { kp_id: "a", anchor_type: "text", anchor: a })], vi.fn());
  expect(el.querySelector("span.branch-mark")?.textContent).toBe("x");
  undo();
  expect(el.firstChild).toBe(original);
});

it("captures and highlights a sentence across KaTeX without duplicating MathML in the text or context", () => {
  const { container } = render(<MarkdownMath messageId="msg" blockId="body"
    content="前 $a$。输入 $x$：补光小时数。后 $b$"/>);
  const formula = container.querySelectorAll(".katex")[1];
  const left = formula.previousSibling!;
  const right = formula.nextSibling!;
  const visible = formula.querySelector(".katex-html .mathnormal")!;
  const original = visible.firstChild;
  const before = container.cloneNode(true);
  const range = document.createRange();
  range.setStart(left, 1);
  range.setEnd(right, "：补光小时数".length);
  const selection = window.getSelection()!;
  selection.removeAllRanges();
  selection.addRange(range);
  const a = captureSelectionAnchor(container)!;
  const text = "输入 x：补光小时数";
  expect(a).toMatchObject({ text, prefix: "前 a。", suffix: "。后 b", start: 4, end: 4 + text.length });
  const undo = applyBranchHighlights(container, [branch("k", { kp_id: "a", anchor_type: "text", anchor: a })], vi.fn());
  expect(Array.from(container.querySelectorAll(".branch-mark"), el => el.textContent)).toEqual(["输入 ", "x", "：补光小时数"]);
  expect(container.querySelector("math .branch-mark")).toBeNull();
  expect(visible.querySelector(".branch-mark")?.textContent).toBe("x");
  undo();
  expect(container.isEqualNode(before)).toBe(true);
  expect(formula.previousSibling).toBe(left);
  expect(visible.firstChild).toBe(original);
  expect(formula.nextSibling).toBe(right);
});

it("maps parent element boundaries around a formula and ignores MathML-only selections", () => {
  const { container } = render(<MarkdownMath messageId="msg" blockId="body" content="输入 $x$：补光小时数"/>);
  const formula = container.querySelector(".katex")!;
  const range = document.createRange();
  range.selectNode(formula);
  const selection = window.getSelection()!;
  selection.removeAllRanges();
  selection.addRange(range);
  expect(captureSelectionAnchor(container)).toMatchObject({ start: 3, end: 4, text: "x" });
  range.selectNodeContents(formula.querySelector("math")!);
  expect(captureSelectionAnchor(container)).toBeNull();
});

it("wraps mixed HTML and SVG text safely, including overlapping marks and cleanup", () => {
  const { container } = render(<div data-message-id="msg" data-block-id="body">
    <strong>前甲</strong><svg><text>乙后</text></svg>
  </div>);
  const html = container.querySelector("strong")!.firstChild;
  const svg = container.querySelector("text")!.firstChild;
  const b = branch("1", { kp_id: "a", anchor_type: "text", anchor: { ...anchor, text: "甲乙", end: 3 } });
  const open = vi.fn();
  const undo = applyBranchHighlights(container, [b, { ...b, id: "2" }], open);
  expect(container.querySelector("span.branch-mark")?.textContent).toBe("甲");
  const mark = container.querySelector("tspan.branch-mark")!;
  expect(mark.namespaceURI).toBe("http://www.w3.org/2000/svg");
  fireEvent.click(mark);
  expect(open).toHaveBeenCalledWith(b);
  undo();
  expect(container.querySelector("strong")!.firstChild).toBe(html);
  expect(container.querySelector("text")!.firstChild).toBe(svg);
  expect(container.querySelector(".branch-mark")).toBeNull();
});

it("rejects student, incomplete teacher, quiz and cross-block selections", async () => {
  data.messages.push({ ...data.messages[0], id: "u", blocks: [], role: "user", content_md: "学生" },
    { ...data.messages[0], id: "incomplete", blocks: [], status: "streaming", content_md: "流式" });
  render(<Page/>);
  for (const text of ["学生", "流式", "测试题干"]) {
    select(await screen.findByText(text));
    expect(screen.queryByText("发起旁问")).toBeNull();
  }
  const range = document.createRange();
  range.setStart(screen.getByText("前甲后").firstChild!, 0);
  range.setEnd(screen.getByText("学生").firstChild!, 1);
  const selection = window.getSelection()!;
  selection.removeAllRanges();
  selection.addRange(range);
  expect(captureSelectionAnchor(document.body)).toBeNull();
});

async function ask(n: number) {
  const card = within(document.querySelector(".branch-card, .branch-full") as HTMLElement);
  fireEvent.change(card.getByLabelText("旁问内容"), { target: { value: "疑问" + n } });
  fireEvent.click(card.getByLabelText("发送旁问"));
  const reply = await card.findByText("解答" + n);
  // Streaming text can paint before the done event enables selection.
  await waitFor(() => expect(card.queryByRole("progressbar")).toBeNull());
  return reply;
}

it("keeps the quiz draft, opens a compact branch, nests in full view and merges back to each source", async () => {
  const { container } = render(<Page/>);
  const answer = await screen.findByLabelText("你的答案") as HTMLTextAreaElement;
  fireEvent.change(answer, { target: { value: "未提交" } });
  select(screen.getByText("前甲后"), 1, 2);
  fireEvent.click(screen.getByText("发起旁问"));
  await screen.findByText("展开全页");
  expect(inputs[0]).toEqual({ parent_thread_id: "main", kp_id: "a", anchor_type: "text", anchor });
  await ask(1);
  expect(turns[0]).toMatchObject({ compact: true, thread_id: "1" });
  expect(container.querySelector("main")?.textContent).not.toContain("解答1");
  fireEvent.click(screen.getByText("展开全页"));
  expect(screen.getByText("解答1")).toBeTruthy();
  const reply = await ask(2);
  expect(turns[1]).toMatchObject({ compact: false, thread_id: "1" });
  select(reply);
  fireEvent.click(screen.getByText("发起旁问"));
  fireEvent.click(await screen.findByText("展开全页"));
  expect(inputs[1]).toMatchObject({ parent_thread_id: "1", anchor: { message_id: "reply2" } });
  expect(screen.getByLabelText("旁问路径").textContent).toMatch(/主线.*旁问1.*旁问2/);
  await ask(3);
  fireEvent.click(screen.getByText("懂了，回主线"));
  await screen.findByText("收获2");
  expect(container.querySelector(".branch-flash")?.textContent).toBe("解答2");
  fireEvent.click(screen.getByText("懂了，回主线"));
  await screen.findByText("收获1");
  expect(resolutions).toEqual(["/api/v1/sessions/s/branches/2/resolve/merge", "/api/v1/sessions/s/branches/1/resolve/merge"]);
  expect(container.querySelector(".branch-flash")?.textContent).toBe("甲");
  expect(screen.getByLabelText("你的答案")).toBe(answer);
  expect(answer.value).toBe("未提交");
  fireEvent.click(screen.getByText("学习状态"));
  expect(screen.getByText("回流误解")).toBeTruthy();
  fireEvent.click(container.querySelector(".branch-mark")!);
  expect(screen.getByText("解答1")).toBeTruthy();
  expect(screen.queryByLabelText("旁问内容")).toBeNull();
});

it("passes the widget snapshot and returns to the exact experiment", async () => {
  data.messages[0].blocks.push({ type: "interactive_widget", block_id: "experiment", schema_version: 1, payload: {} });
  const { container } = render(<Page/>);
  fireEvent.click(await screen.findByText("带参数旁问"));
  fireEvent.click(await screen.findByText("展开全页"));
  expect(inputs[0]).toMatchObject({ anchor_type: "widget", anchor: { block_id: "experiment",
    params_snapshot: { speed: 4, enabled: true } } });
  fireEvent.click(screen.getByText("回到原文"));
  expect(container.querySelector(".branch-flash")?.getAttribute("data-block-id")).toBe("experiment");
});

it("opens a single narrow-screen drawer during retell and keeps a draft on expansion", async () => {
  vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches: false }));
  data.session.interaction_state = "awaiting_retell";
  data.active_quiz = null;
  data.messages[0].blocks = [];
  const { container } = render(<Page/>);
  const text = await screen.findByText("前甲后");
  const drawer = container.querySelector<HTMLDialogElement>("dialog.right")!;
  drawer.showModal = () => { drawer.open = true; };
  drawer.close = () => { drawer.open = false; };
  select(text);
  fireEvent.click(await screen.findByText("发起旁问"));
  await waitFor(() => expect(drawer.open).toBe(true));
  fireEvent.change(screen.getByLabelText("旁问内容"), { target: { value: "草稿" } });
  fireEvent.click(screen.getByText("展开全页"));
  expect(drawer.open).toBe(false);
  expect(screen.getAllByLabelText("旁问内容")).toHaveLength(1);
  expect(screen.getByDisplayValue("草稿")).toBeTruthy();
  await ask(1);
  expect(turns[0].thread_id).toBe("1");
});

it("recovers only the affected thread after a truncated stream", async () => {
  const { container } = render(<Page/>);
  select(await screen.findByText("前甲后"));
  fireEvent.click(await screen.findByText("发起旁问"));
  const input = await screen.findByLabelText("旁问内容");
  vi.mocked(fetch).mockResolvedValueOnce(new Response("", { headers: { "Content-Type": "text/event-stream" } }));
  fireEvent.change(input, { target: { value: "待重试" } });
  fireEvent.click(screen.getByLabelText("发送旁问"));
  await screen.findByText("历史追问");
  expect(screen.getByDisplayValue("待重试")).toBeTruthy();
  expect(container.querySelector("main")?.textContent).not.toContain("历史追问");
  expect(screen.getByText("测试题干")).toBeTruthy();
});

it("restores saved SVG marks, lazily loads history and reveals the hidden step on return", async () => {
  data.messages[0].blocks.push({ type: "step_svg", block_id: "pic", schema_version: 1, payload: {
    title: "图解", alt: "说明", steps: [{ step: 1, say: "一" }, { step: 2, say: "二" }],
    svg: '<svg viewBox="0 0 80 40"><text data-step="2">前甲后</text></svg>',
  } });
  items.push(branch("1", { kp_id: "a", anchor_type: "text", anchor: { ...anchor, block_id: "pic" } }));
  const { container } = render(<Page/>);
  await waitFor(() => expect(container.querySelector("tspan.branch-mark")).toBeTruthy());
  fireEvent.click(screen.getByText("旁问分支 (1)"));
  fireEvent.click(screen.getByText("旁问1"));
  await screen.findByText("历史追问");
  fireEvent.click(screen.getByText("展开全页"));
  fireEvent.click(screen.getByText("回到原文"));
  expect(container.querySelector("tspan.branch-flash")).toBeTruthy();
  expect(container.querySelector(".st-off")).toBeNull();
});

it("links active and hovered rail cards to their own marks without remounting the source", async () => {
  const a = branch("1", { kp_id:"a", anchor_type:"text", anchor });
  const b = branch("2", { kp_id:"a", anchor_type:"text", anchor:{ ...anchor, start:2, end:3, text:"后" } });
  items.push(a,b);
  const { container } = render(<Page/>);
  await waitFor(() => expect(container.querySelectorAll(".branch-mark")).toHaveLength(2));
  const mark = (id: string) => container.querySelector('.branch-mark[data-branch-id="' + id + '"]')!;
  const m1 = mark("1"), m2 = mark("2");
  fireEvent.click(m1);
  await screen.findByRole("button", {name:"展开全页"});
  expect(m1.classList.contains("branch-mark-active")).toBe(true);
  const row = screen.getByText("旁问2").closest("button")!;
  fireEvent.mouseEnter(row);
  expect(m2.classList.contains("branch-mark-active")).toBe(true);
  fireEvent.mouseLeave(row);
  expect(m2.classList.contains("branch-mark-active")).toBe(false);
  fireEvent.focus(row);
  expect(m2.classList.contains("branch-mark-active")).toBe(true);
  fireEvent.blur(row);
  fireEvent.click(screen.getByText("学习状态"));
  expect(container.querySelector(".branch-mark-active")).toBeNull();
  expect(mark("1")).toBe(m1);
});
