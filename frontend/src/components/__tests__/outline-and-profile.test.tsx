// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Page from "../../app/page";
import { streamTutorTurn } from "../../lib/sse";
import type { LongTermProfilePublic, PreviewPathPublic } from "../../types/tutor";
import { fixture } from "./studioFixture";

vi.mock("../../lib/sse");

const empty: LongTermProfilePublic = {
  profile_id: "default", declared_level: "beginner", effective_level: "beginner", ability_theta: -0.6,
  prior_knowledge: "", courses_completed_count: 0, total_independent_evals: 0,
  dominant_error_type: null, error_distribution: {}, updated_at: null,
};
const saved: LongTermProfilePublic = { ...empty, effective_level: "intermediate", ability_theta: 0.421,
  prior_knowledge: "已学基础", courses_completed_count: 2, total_independent_evals: 8, dominant_error_type: "application" };
const [a, b] = fixture().mastery_path.modules[0].knowledge_points;
const draft: PreviewPathPublic = {
  draft_id: "draft", title: "初稿", learning_goal: "目标", source_filename: "教材", source_format: "text",
  chunk_count: 1, learner_level: "beginner", prior_knowledge: "",
  modules: [
    { id: "m1", name: "第一模块", order: 1, objective: "目标一", knowledge_points: [a, b] },
    { id: "m2", name: "第二模块", order: 2, objective: "目标二", knowledge_points: [
      { ...a, id: "c", name: "节点c", prerequisite_ids: ["a", "b"] },
    ] },
  ],
};
const profile = vi.fn<() => Promise<Response>>();
const reset = vi.fn<() => Promise<Response>>();
const preview = vi.fn<(input: unknown) => Promise<Response>>();
const commit = vi.fn<(body: unknown) => Promise<Response>>();
let course: ReturnType<typeof fixture>;

beforeEach(() => {
  history.replaceState(null, "", "/");
  vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches: true }));
  vi.mocked(streamTutorTurn).mockReset();
  profile.mockReset().mockImplementation(async () => Response.json(empty));
  reset.mockReset().mockImplementation(async () => Response.json(empty));
  preview.mockReset().mockImplementation(async () => Response.json(draft));
  course = fixture();
  course.active_quiz = null;
  course.messages = [];
  course.session.interaction_state = "idle";
  commit.mockReset().mockImplementation(async () => Response.json(course));
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    if (path === "/api/v1/courses") return Response.json([
      { status:"ready", title:"历史课程甲", course_id:"c", path_id:"p", path_progress_pct:35 },
      { status:"ready", title:"缺少路径", course_id:"d", path_id:null },
      { status:"failed", title:"失败课程", course_id:"e", path_id:"f" },
    ]);
    if (path === "/api/v1/learner-profile" && !init.method) return profile();
    if (init.method === "POST") {
      if (path === "/api/v1/learner-profile/reset") return reset();
      if (path === "/api/v1/courses/preview-path") return preview(
        init.body instanceof FormData ? init.body : JSON.parse(String(init.body)));
      if (path === "/api/v1/courses/commit-path") return commit(JSON.parse(String(init.body)));
    }
    if (path.endsWith("/health")) return Response.json({ status: "ok" });
    if (path === "/api/v1/paths/p" || path.endsWith("/messages")) return Response.json(course);
    return Response.json([]);
  });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

async function openDraft() {
  render(<Page/>);
  fireEvent.click(await screen.findByText("粘贴文本"));
  change("教材原文", "教材内容");
  change("学习目标", "目标");
  click("预览学习路径");
  await screen.findByText("学习路径预览");
}

it("prefills history, retains it on failure and locks reset until the defaults return", async () => {
  profile.mockResolvedValueOnce(Response.json(saved));
  reset.mockResolvedValueOnce(new Response("", { status: 503 }));
  render(<Page/>);
  const card = within(await screen.findByRole("region", { name: "长期学习档案" }));
  for (const text of ["有一定基础", "+0.42", "8 次", "2 门", "场景应用偏差"]) expect(card.getByText(text)).toBeTruthy();
  expect(screen.getByDisplayValue("已学基础")).toBeTruthy();
  expect(screen.getByRole("button", { name: "有一定基础", pressed: true })).toBeTruthy();
  expect(document.querySelectorAll(".ticks i")).toHaveLength(41);
  click("重置档案");
  click("取消");
  expect(reset).not.toHaveBeenCalled();
  click("重置档案");
  click("确认重置");
  await screen.findByText(/重置档案失败/);
  let release!: () => void;
  reset.mockImplementationOnce(() => new Promise(resolve => { release = () => resolve(Response.json(empty)); }));
  click("重置档案");
  click("确认重置");
  click("确认重置");
  expect(reset).toHaveBeenCalledTimes(2);
  await act(async () => release());
  expect(screen.queryByText("长期学习档案")).toBeNull();
  expect(screen.getByRole("button", { name: "基础入门", pressed: true })).toBeTruthy();
  expect(screen.getByLabelText<HTMLInputElement>("前置背景").value).toBe("");
});

it("does not overwrite input when a saved profile arrives late", async () => {
  let release!: () => void;
  profile.mockImplementationOnce(() => new Promise(resolve => { release = () => resolve(Response.json(saved)); }));
  render(<Page/>);
  fireEvent.click(await screen.findByText("基础扎实"));
  change("前置背景", "手动输入");
  await act(async () => release());
  expect(screen.getByRole("button", { name: "基础扎实", pressed: true })).toBeTruthy();
  expect(screen.getByDisplayValue("手动输入")).toBeTruthy();
});

it("commits reordered modules, cleaned dependencies and remaining skips, then opens the workspace", async () => {
  await openDraft();
  expect(preview).toHaveBeenCalledWith({ raw_text: "教材内容", learning_goal: "目标", learner_level: "beginner", prior_knowledge: "" });
  change("课程标题", "修订课程");
  click("大纲");
  const first = within(screen.getByRole("region", { name: "第一模块" }));
  fireEvent.click(first.getByText("下移"));
  expect(screen.getAllByRole("region")[0].getAttribute("aria-label")).toBe("第二模块");
  fireEvent.click(first.getByText("上移"));
  expect(screen.queryByText(/已调整模块顺序/)).toBeNull();
  fireEvent.click(first.getByText("下移"));
  fireEvent.change(screen.getByDisplayValue("节点a"), { target: { value: "修订名称" } });
  for (const box of first.getAllByRole("checkbox")) fireEvent.click(box);
  fireEvent.click(first.getAllByText("移除")[1]);
  expect(screen.getByText("先修 · 修订名称")).toBeTruthy();
  expect(screen.getByText(/已调整模块顺序.*已移除 1 个知识点.*已勾选 1 个跳过项/)).toBeTruthy();
  const modules = [
    { ...draft.modules[1], order: 1, knowledge_points: [{ ...draft.modules[1].knowledge_points[0], prerequisite_ids: ["a"] }] },
    { ...draft.modules[0], order: 2, knowledge_points: [{ ...a, name: "修订名称" }] },
  ];
  course.mastery_path.modules = modules;
  course.session.active_kp_id = course.mastery_path.current_kp_id = "c";
  course.kp_states = [{ ...course.kp_states[1], kp_id: "a" }, { ...course.kp_states[0], kp_id: "c" }];
  click("确认并开始学习");
  await screen.findByRole("heading", { level: 2, name: "节点c" });
  expect(location.search).toBe("?path=p");
  expect(commit).toHaveBeenCalledWith({ draft_id: "draft", title: "修订课程", pre_mastered_kp_ids: ["a"], modules });
  await waitFor(() => expect(streamTutorTurn).toHaveBeenCalledTimes(1));
});

it("drops empty modules, protects the final point and avoids a start turn for a completed course", async () => {
  const done = fixture();
  done.course_completed = true;
  done.session.active_kp_id = done.mastery_path.current_kp_id = null;
  done.session.interaction_state = "completed";
  commit.mockResolvedValueOnce(Response.json(done));
  await openDraft();
  click("大纲");
  fireEvent.click(screen.getAllByText("移除")[0]);
  fireEvent.click(screen.getAllByText("移除")[0]);
  expect(screen.queryByRole("region", { name: "第一模块" })).toBeNull();
  expect(screen.getByText("移除").hasAttribute("disabled")).toBe(true);
  fireEvent.click(screen.getByRole("checkbox"));
  click("确认并开始学习");
  await screen.findByText("课程已完成");
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 10)); });
  expect(streamTutorTurn).not.toHaveBeenCalled();
});

it("retains edits on validation failure and permits regeneration or return after expiration", async () => {
  commit.mockResolvedValueOnce(Response.json({ detail: "先修冲突" }, { status: 422 }))
    .mockResolvedValueOnce(Response.json({}, { status: 404 }));
  await openDraft();
  change("课程标题", "  ");
  click("确认并开始学习");
  expect(commit).not.toHaveBeenCalled();
  change("课程标题", "修订");
  click("确认并开始学习");
  await screen.findByText(/校验未通过.*先修冲突/);
  expect(screen.getByDisplayValue("修订")).toBeTruthy();
  click("确认并开始学习");
  await screen.findByText(/草稿已过期/);
  expect(screen.getByText("重新生成学习路径")).toBeTruthy();
  click("返回修改教材");
  expect(screen.getByDisplayValue("教材内容")).toBeTruthy();
  expect(screen.getByDisplayValue("目标")).toBeTruthy();
  expect(screen.queryByText("长期学习档案")).toBeNull();
});

it("keeps source on preview errors and retries a failed commit without duplicating writes", async () => {
  profile.mockRejectedValueOnce(new Error("offline"));
  preview.mockResolvedValueOnce(Response.json({ detail: "教材拆解失败" }, { status: 422 }));
  commit.mockRejectedValueOnce(new Error("offline"));
  render(<Page/>);
  fireEvent.click(await screen.findByText("粘贴文本"));
  change("教材原文", "原文");
  change("学习目标", "目标");
  click("预览学习路径");
  await screen.findByText("教材拆解失败");
  expect(screen.getByDisplayValue("原文")).toBeTruthy();
  click("预览学习路径");
  await screen.findByText("学习路径预览");
  fireEvent.change(screen.getByDisplayValue("节点a"), { target: { value: " " } });
  click("确认并开始学习");
  expect(commit).not.toHaveBeenCalled();
  fireEvent.change(screen.getAllByLabelText("知识点名称")[0], { target: { value: "保留修改" } });
  click("确认并开始学习");
  await screen.findByText(/未能创建课程/);
  expect(screen.getByDisplayValue("保留修改")).toBeTruthy();
  const retry = screen.getByRole("button", { name: "确认并开始学习" });
  fireEvent.click(retry);
  expect(retry.hasAttribute("disabled")).toBe(true);
  fireEvent.click(retry);
  await screen.findByText("切换课程");
  expect(commit).toHaveBeenCalledTimes(2);
});

it("regenerates a changed goal with the original file, retaining inherited ability", async () => {
  profile.mockResolvedValueOnce(Response.json(saved));
  render(<Page/>);
  await screen.findByText("长期学习档案");
  const file = new File(["教材"], "教材.md");
  fireEvent.change(screen.getByLabelText("选择教材"), { target: { files: [file] } });
  change("学习目标", "目标");
  click("预览学习路径");
  await screen.findByText("学习路径预览");
  change("学习目标", "新目标");
  preview.mockResolvedValueOnce(Response.json({ ...draft, draft_id: "new", learning_goal: "新目标" }));
  click("重新生成学习路径");
  await screen.findByText("确认并开始学习");
  const form = preview.mock.calls[1][0] as FormData;
  expect(form.get("learning_goal")).toBe("新目标");
  expect(form.get("file")).toBe(file);
  expect(form.get("prior_knowledge")).toBe("已学基础");
  expect(form.has("learner_level")).toBe(false);
  expect(commit).not.toHaveBeenCalled();
});

it("lists only resumable courses with a spine and restores the selected path", async () => {
  render(<Page/>);
  const library = await screen.findByRole("region", { name: "继续学习" });
  expect(within(library).getAllByRole("button")).toHaveLength(1);
  expect(library.querySelector("svg.book")).toBeTruthy();
  expect(within(library).getByText("35%")).toBeTruthy();
  fireEvent.click(within(library).getByText("历史课程甲"));
  await screen.findByText("切换课程");
  expect(location.search).toBe("?path=p");
});

it("shares graph edits, focus and skips with the outline and restores removed edges", async () => {
  await openDraft();
  const focus = () => document.querySelector(".focus strong")?.textContent;
  expect(focus()).toBe("节点a");
  click("节点a");
  change("知识点名称", "修订");
  fireEvent.click(screen.getByRole("checkbox"));
  expect(focus()).toBe("节点b");
  expect(screen.getByText("33%")).toBeTruthy();
  click("移除");
  click("节点c");
  expect(screen.getByText("先修 · 节点b")).toBeTruthy();
  change("知识点名称", "保留");
  click("撤销");
  expect(screen.getByDisplayValue("修订")).toBeTruthy();
  expect(screen.getByRole<HTMLInputElement>("checkbox").checked).toBe(true);
  click("大纲");
  expect(screen.getByText("先修 · 修订、节点b")).toBeTruthy();
  expect(screen.getByDisplayValue("保留")).toBeTruthy();
  click("路线图");
  expect(document.querySelectorAll(".network > svg > path")).toHaveLength(2);
  expect(focus()).toBe("节点b");
});

it("restores a whole module, its skip state and math references without reverting later edits", async () => {
  await openDraft();
  click("节点c");
  fireEvent.click(screen.getByRole("checkbox"));
  click("移除");
  expect(screen.queryByRole("button", { name: /第二模块/ })).toBeNull();
  change("知识点名称", "函数 \\(f(x)\\)");
  fireEvent.click(screen.getByText("撤销"));
  expect(document.querySelector(".topic small .katex")).toBeTruthy();
  expect(screen.getByRole<HTMLInputElement>("checkbox").checked).toBe(true);
  fireEvent.click(screen.getByText("大纲"));
  const region = within(screen.getByRole("region", { name: "第二模块" }));
  const collapse = region.getByRole("button", { expanded: true });
  fireEvent.click(collapse);
  expect(region.queryByRole("checkbox")).toBeNull();
  fireEvent.click(within(screen.getByRole("navigation", { name: "模块导航" })).getByText(/第二模块/));
  expect(region.getByRole<HTMLInputElement>("checkbox").checked).toBe(true);
});
