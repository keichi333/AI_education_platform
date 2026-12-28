// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Page from "../../app/page";
import FeynmanDiffView from "../feynman/FeynmanDiffView";
import type { FeynmanDiffPayload } from "../../types/tutor";
import { fixture, quiz } from "./studioFixture";

const svg = (text: string) => `<svg viewBox="0 0 100 40" onload="bad()">
  <script>bad()</script><image href="https://invalid.test/x"/>
  <defs><marker id="arrow"/></defs><path marker-end="url(#arrow)"/><text>${text}</text></svg>`;
const diff: FeynmanDiffPayload = {
  title: "本次复述", summary: "诊断摘要", verdict: "partial",
  covered_points: ["第一步"], missing_points: ["第二步"], misconceptions: [],
  learner_model_svg: svg("原模型"), standard_model_svg: svg("标准模型"),
};

function setup(assisted = false) {
  const data = fixture();
  data.session.interaction_state = "awaiting_retell";
  data.active_quiz = { ...quiz, assessment_kind: "feynman", question_type: "feynman_retell",
    message_id: "prompt", assistance_used: assisted };
  const m = { ...data.messages[0], blocks: [], content_md: "原讲解" };
  data.messages = [m, { ...m, id: "other", kp_id: "b", content_md: "其他知识点" },
    { ...m, id: "prompt", content_md: "复述任务" }, { ...m, id: "later", content_md: "追问回复" }];
  const fetcher = vi.fn(async (url: string, _init?: RequestInit) => {
    if (url.endsWith("/health")) return Response.json({ status: "ok" });
    if (url.endsWith("/branches")) return Response.json([]);
    if (url.endsWith("/peek")) return Response.json({ quiz_id: "q", assistance_used: true });
    return Response.json(data);
  });
  vi.stubGlobal("fetch", fetcher);
  return { data, fetcher };
}

beforeEach(() => {
  history.replaceState(null, "", "/?path=p");
  vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches: true }));
});
afterEach(() => {
  cleanup();
  history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
});

it("masks only previous explanations of the same KP, unlocking once after the server confirms", async () => {
  const { fetcher } = setup();
  render(<Page/>);
  const source = (await screen.findByText("原讲解")).closest("article")!;
  expect(source.hidden).toBe(true);
  for (const text of ["其他知识点", "复述任务", "追问回复"]) {
    expect(screen.getByText(text).closest("article")!.hidden).toBe(false);
  }
  let finish!: (response: Response) => void;
  fetcher.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  const peek = screen.getByText("需要参考？查看原讲解");
  fireEvent.click(peek);
  fireEvent.click(peek);
  expect(source.hidden).toBe(true);
  expect(fetcher.mock.calls.filter(([url]) => url.endsWith("/peek"))).toEqual([
    [expect.stringMatching(/\/api\/v1\/quizzes\/q\/peek$/), expect.objectContaining({ method: "POST" })],
  ]);
  finish(Response.json({ quiz_id: "q", assistance_used: true }));
  await screen.findByText("已查看原讲解，本次复述将记为受助练习");
  expect(source.hidden).toBe(false);
  expect(screen.queryByText("需要参考？查看原讲解")).toBeNull();
});

it("does not reveal the original on a rejected peek", async () => {
  const { fetcher } = setup();
  render(<Page/>);
  const button = await screen.findByText("需要参考？查看原讲解");
  fetcher.mockResolvedValueOnce(Response.json({message:"未获确认"}, {status:409}));
  fireEvent.click(button);
  await screen.findByText("未获确认");
  expect(screen.getByText("原讲解").closest("article")!.hidden).toBe(true);
});

it("restores assisted recall from the server without another peek", async () => {
  const { fetcher } = setup(true);
  render(<Page/>);
  await screen.findByText(/本次复述将记为受助练习/);
  expect(screen.getByText("原讲解").closest("article")!.hidden).toBe(false);
  expect(fetcher.mock.calls.some(([url]) => url.endsWith("/peek"))).toBe(false);
});

it("sanitizes and scopes both diagrams and centers just the learner diagram on a correct retell", () => {
  const { container, rerender } = render(<FeynmanDiffView messageId="m" blockId="fig" payload={diff}/>);
  expect(container.querySelectorAll(".model-grid figure")).toHaveLength(2);
  expect(container.querySelector("script, image, [onload]")).toBeNull();
  for (const [i, role] of ["learner","standard"].entries()) {
    const diagram = container.querySelectorAll(".model-picture svg")[i];
    expect(diagram.querySelector("marker")?.id).toBe("svg-fig:" + role + "-arrow");
    expect(diagram.querySelector("path")?.getAttribute("marker-end")).toBe("url(#svg-fig:" + role + "-arrow)");
  }
  expect(screen.queryByText("需修正")).toBeNull();
  rerender(<FeynmanDiffView messageId="m" blockId="fig" payload={{
    ...diff, verdict: "correct", standard_model_svg: null, missing_points: [], summary: String.raw`理解 \(a+b\)`,
  }}/>);
  expect(container.querySelector("p .katex")).toBeTruthy();
  expect(container.querySelector(".model-grid figure:only-child")).toBeTruthy();
  expect(screen.queryByText("待补充")).toBeNull();
});

it("opens a branch from the second inline SVG in a completed history message", async () => {
  const { data, fetcher } = setup();
  data.session.interaction_state = "idle";
  data.active_quiz = null;
  data.messages[0].blocks = [{ block_id: "fig", type: "feynman_diff", schema_version: 1, payload: {...diff} }];
  const { container } = render(<Page/>);
  const label = await screen.findByText("标准模型");
  const range = document.createRange();
  range.selectNodeContents(label);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent.mouseUp(label);
  fetcher.mockImplementationOnce(async (_, init) => Response.json({
    ...JSON.parse(String(init?.body)), id: "b", status: "open", title: "模型", message_count: 0,
  }));
  fireEvent.click(screen.getByText("发起旁问"));
  await screen.findByText("展开全页");
  const call = fetcher.mock.calls.find(([url, init]) => url.endsWith("/branches") && init?.method === "POST");
  expect(JSON.parse(String(call?.[1]?.body))).toMatchObject({
    anchor_type: "text", anchor: { message_id: "msg", block_id: "fig", text: "标准模型" },
  });
  await waitFor(() => expect(container.querySelector("tspan.branch-mark")?.textContent).toBe("标准模型"));
  const mark = container.querySelector("tspan.branch-mark");
  fireEvent.click(screen.getByLabelText("放大图解"));
  expect(container.querySelector(".model-grid")?.getAttribute("data-expanded")).toBe("true");
  expect(container.querySelector("tspan.branch-mark")).toBe(mark);
  fireEvent.click(screen.getByLabelText("恢复图解大小"));
  expect(container.querySelector("tspan.branch-mark")).toBe(mark);
});

it("puts one prompt before a run of masked cards and never reveals them before the inline peek succeeds", async () => {
  const { data, fetcher } = setup();
  data.messages.splice(1, 0, { ...data.messages[0], id: "adjacent", content_md: "第二条讲解" });
  const { container } = render(<Page/>);
  const button = await screen.findByRole("button", { name: "查看原讲解（计为受助）" });
  const bar = button.closest(".recall-placeholder")!;
  expect(container.querySelectorAll(".recall-placeholder")).toHaveLength(1);
  expect(bar.nextElementSibling?.getAttribute("data-message-id")).toBe("msg");
  expect(container.querySelector('article[data-message-id="later"]')?.getAttribute("data-clarification")).toBe("true");
  let confirm!: (response: Response) => void;
  fetcher.mockReturnValueOnce(new Promise(resolve => { confirm = resolve; }));
  fireEvent.click(button);
  expect((button as HTMLButtonElement).disabled).toBe(true);
  expect((bar.nextElementSibling as HTMLElement).hidden).toBe(true);
  confirm(Response.json({ quiz_id: "q", assistance_used: true }));
  await waitFor(() => expect(container.querySelector(".recall-placeholder")).toBeNull());
  expect(screen.getByText("第二条讲解").closest("article")!.hidden).toBe(false);
});

it("renders mentor action semantics and a collapsed decision separately from the student's bubble", async () => {
  const { data } = setup(true);
  data.messages[0].decision = { action: "SOCRATIC_QUESTION", decision_source: "llm_planner",
    rationale: "根据当前学习目标追问", scaffolding_level: "low", target_difficulty: "medium",
    allowed_actions: ["SOCRATIC_QUESTION"], visual_mode: "none", kp_id: "a", turn_id: "turn" };
  data.messages.splice(1, 0, { ...data.messages[0], role: "user", id: "student", content_md: "我的理解", decision:null });
  render(<Page/>);
  const article = (await screen.findByText("原讲解")).closest("article")!;
  expect(article.dataset.action).toBe("SOCRATIC_QUESTION");
  expect(article.querySelector(".action-pill")?.textContent).toBe("引导提问");
  expect(article.querySelector("details")!.open).toBe(false);
  expect(article.querySelector("summary")?.textContent).toBe("决策依据");
  expect(screen.getByText("我的理解").closest("article")?.className).toBe("student");
});
