// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Page from "../../app/page";
import { fixture, quiz, state } from "./studioFixture";
import type { BranchPublic, RemediationFrame, SelectKpResponse } from "../../types/tutor";

function frame(origin: string, target: string): RemediationFrame {
  return { origin_kp_id: origin, prereq_kp_id: target, reason: "consecutive_failures",
    initial_stage: "covered", trigger_detail: "连续作答有误", pushed_at: "2026-01-01T00:00:00Z" };
}

function gap(id: string, target: string | null): BranchPublic {
  return {
    id, session_id: "s", parent_thread_id: "main", kp_id: "a", status: "resolved_merged",
    anchor_type: "text", anchor: { message_id: "msg", block_id: "body", start: 0, end: 2,
      prefix: "", text: "讲解", suffix: "" }, title: "旁问" + id,
    takeaway: { resolved: true, one_line_summary: "收获" + id, clarified_points: [],
      exposed_misconceptions: [], prereq_gap_kp_id: target },
    message_count: 0, created_at: "", updated_at: "", resolved_at: "",
  };
}

let data: ReturnType<typeof fixture>;
let branches: BranchPublic[];
let posts: Array<[string, object]>;
function selection(stack: RemediationFrame[]): SelectKpResponse {
  const active_kp_id = stack.at(-1)?.prereq_kp_id ?? "a";
  return {
    session: { ...data.session, active_kp_id, mode: stack.length ? "remediation" : "study", remediation_stack: stack },
    path_id: "p", active_kp_id, current_kp_id: "a",
    kp_states: data.kp_states.map(k => ({ ...k, mastery_score: 0.6, state_version: 2 })),
    course_completed: false, path_progress_pct: 25, all_remaining_deferred: false,
  };
}

beforeEach(() => {
  history.replaceState(null, "", "/?path=p");
  vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches: true }));
  data = fixture();
  data.messages[0].blocks = [];
  data.messages[0].content_md = "讲解";
  data.session.interaction_state = "idle";
  data.active_quiz = null;
  const module = data.mastery_path.modules[0];
  const [a, b] = module.knowledge_points;
  a.prerequisite_ids = ["b"];
  b.prerequisite_ids = ["c"];
  module.knowledge_points = [a];
  data.mastery_path.modules.push({ ...module, id: "prior", name: "前置单元", order: 2,
    knowledge_points: [b, ...["c","d"].map(id => ({ ...a, id, name: "节点" + id, prerequisite_ids: [] }))] });
  data.kp_states.push(...["c","d"].map(kp_id => ({ ...state, kp_id })));
  posts = [];
  branches = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    if (path.endsWith("/health")) return Response.json({ status: "ok" });
    if (path.endsWith("/branches")) return Response.json(branches);
    if (path.includes("/remediation/")) {
      const body = JSON.parse(String(init.body));
      posts.push([path, body]);
      const stack = data.session.remediation_stack ?? [];
      const result = selection(path.endsWith("/pop") ? stack.slice(0, -1)
        : [...stack, frame(data.session.active_kp_id!, body.prereq_kp_id)]);
      data.session = result.session;
      return Response.json(result);
    }
    return Response.json(data);
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  history.replaceState(null, "", "/");
});

it("restores a nested stack across modules and cancels one frame per click", async () => {
  data.session = selection([frame("a", "b"), frame("b", "c")]).session;
  const { container } = render(<Page/>);
  const trail = await screen.findByLabelText("补学回溯");
  expect(trail.textContent).toMatch(/主线「节点a」.*补学「节点b」.*正在补「节点c」/);
  expect(screen.getAllByText("待回弹")).toHaveLength(2);
  expect(screen.getByText("补学中").closest("button")?.textContent).toContain("节点c");
  const back = within(trail).getByRole("button", { name: "返回原知识点" });
  fireEvent.click(back);
  fireEvent.click(back);
  await screen.findByText("正在补「节点b」");
  expect(posts).toEqual([["/api/v1/sessions/s/remediation/pop", { action: "cancel" }]]);
  expect(container.querySelector(".context h2")?.textContent).toBe("节点b");
  expect(screen.getByText("60%")).toBeTruthy();
  fireEvent.click(back);
  await waitFor(() => expect(screen.queryByLabelText("补学回溯")).toBeNull());
  expect(container.querySelector(".context h2")?.textContent).toBe("节点a");
  expect(screen.queryByText("待回弹")).toBeNull();
  expect(posts).toHaveLength(2);
});

it("offers only real ancestors including mastered ones, and pushes from the expanded branch", async () => {
  branches = [gap("1","b"), gap("2","c"), gap("3","d"), gap("4","absent"), gap("5","a"),
    gap("6",null), { ...gap("7","b"), status: "open" }];
  const { container } = render(<Page/>);
  fireEvent.click(await screen.findByText("旁问分支 (7)"));
  expect(screen.getAllByText(/^去补前置/)).toHaveLength(2);
  expect(screen.getByText("去补前置：节点b")).toBeTruthy();
  fireEvent.click(screen.getByText("旁问2"));
  await screen.findByText("去补前置：节点c");
  fireEvent.click(screen.getByText("展开全页"));
  const push = await screen.findByText("去补前置：节点c");
  fireEvent.click(push);
  fireEvent.click(push);
  await screen.findByLabelText("补学回溯");
  expect(container.querySelector(".branch-page")).toBeNull();
  expect(container.querySelector(".context h2")?.textContent).toBe("节点c");
  expect(posts).toEqual([["/api/v1/sessions/s/remediation/push", {
    prereq_kp_id: "c", reason: "branch_prereq_gap", trigger_detail: "收获2",
  }]]);
});

it("hides targets already on the stack when reviewing the origin", async () => {
  data.session = { ...selection([frame("a","b")]).session, active_kp_id: "a" };
  branches = [gap("1","b"),gap("2","c")];
  render(<Page/>);
  fireEvent.click(await screen.findByText("旁问分支 (2)"));
  expect(screen.queryByText("去补前置：节点b")).toBeNull();
  expect(screen.getByText("去补前置：节点c")).toBeTruthy();
});

it("does not offer a sixth level even when the target is a valid prerequisite", async () => {
  const points = data.mastery_path.modules[0].knowledge_points;
  const chain = ["z", "y", "x", "w", "v", "a"];
  const stack = chain.slice(0, -1).map((origin, i) => {
    const target = chain[i + 1];
    points.push({ ...points[0], id: origin, name: origin, prerequisite_ids: [target] });
    data.kp_states.push({ ...state, kp_id: origin });
    return frame(origin, target);
  });
  data.session = selection(stack).session;
  branches = [gap("1","b")];
  render(<Page/>);
  fireEvent.click(await screen.findByText("旁问分支 (1)"));
  expect(screen.queryByText(/^去补前置/)).toBeNull();
  expect(screen.getByText("返回原知识点")).toBeTruthy();
});

it("blocks return and push during an unfinished main quiz", async () => {
  data.session = { ...selection([frame("a","b")]).session, interaction_state: "awaiting_quiz" };
  data.active_quiz = { ...quiz, kp_id: "b" };
  branches = [gap("1","c")];
  render(<Page/>);
  fireEvent.click(await screen.findByText("旁问分支 (1)"));
  expect(screen.queryByText(/^去补前置/)).toBeNull();
  const back = screen.getByText("返回原知识点") as HTMLButtonElement;
  expect(back.disabled).toBe(true);
  fireEvent.click(back);
  expect(posts).toHaveLength(0);
});

it("shows a rejected push and restores the original state without a phantom frame", async () => {
  branches = [gap("1","b")];
  render(<Page/>);
  fireEvent.click(await screen.findByText("旁问分支 (1)"));
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ message: "当前会话已锁定" }, { status: 409 }));
  fireEvent.click(screen.getByText("去补前置：节点b"));
  await screen.findByText("当前会话已锁定");
  expect(screen.queryByLabelText("补学回溯")).toBeNull();
});

it("applies automatic push and return immediately on state_update before done", async () => {
  branches = [gap("1","c")];
  const { container } = render(<Page/>);
  await screen.findByText("讲解");
  let emit!: (name: string, payload: object) => void;
  let end!: () => void;
  vi.mocked(fetch).mockImplementationOnce(async (_, init) => {
    const { request_id } = JSON.parse(String(init?.body));
    return new Response(new ReadableStream({
      start(stream) {
        emit = (name, payload) => {
          const json = JSON.stringify({ turn_id: "t", ...payload });
          stream.enqueue(new TextEncoder().encode("event: " + name + "\ndata: " + json + "\n\n"));
        };
        emit("turn_started", { request_id, message_id: "m", kp_id: "a" });
        end = () => stream.close();
      },
    }), { headers: { "Content-Type": "text/event-stream" } });
  });
  fireEvent.click(screen.getByText("继续下一步教学"));
  const update = (stack: RemediationFrame[]) => {
    const { session, ...progress } = selection(stack);
    emit("state_update", { ...progress, session_interaction_state: session.interaction_state, remediation_stack: stack });
  };
  await act(async () => update([frame("a","b")]));
  const trail = await screen.findByLabelText("补学回溯");
  expect(trail.textContent).toContain("正在补「节点b」");
  expect(container.querySelector(".context h2")?.textContent).toBe("节点b");
  expect((screen.getByText("返回原知识点") as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByText("旁问分支 (1)"));
  expect(screen.queryByText(/^去补前置/)).toBeNull();
  await act(async () => update([]));
  expect(screen.queryByLabelText("补学回溯")).toBeNull();
  expect(container.querySelector(".context h2")?.textContent).toBe("节点a");
  await act(async () => {
    emit("done", { message_id: "m", decision: null, persisted: true });
    end();
  });
  await screen.findByText("去补前置：节点c");
});
