// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Page from "../../app/page";
import type { RetentionPublic, ReviewQueueResponse, ReviewTaskPublic } from "../../types/tutor";
import { fixture } from "./studioFixture";

const future = "2030-06-15T12:00:00Z";
const past = "2025-05-04T12:00:00Z";
let data: ReturnType<typeof fixture>;
let queue: ReviewQueueResponse;
const post = vi.fn<(path: string, body: object) => Response | Promise<Response>>();
const read = vi.fn<() => Response | Promise<Response>>();

function task(id: string, due: boolean, rate: number): ReviewTaskPublic {
  return { kp_id: id, kp_name: "节点" + id, kp_type: "concept", module_name: "单元",
    learning_stage: id === "b" ? "mastered" : "covered", mastery_score: id === "b" ? 1 : 0,
    due_at: due ? past : future, is_due: due, forgetting_risk: 1 - rate, retrievability: rate,
    priority: 1, reason: due ? "已到期 2 天，当前记忆保持率 " + Math.round(rate * 100) + "%" : "还有 2 天到期" };
}

function retention(item: ReviewTaskPublic): RetentionPublic {
  return { stability_days: 3, difficulty: 0.45, desired_retention: queue.desired_retention,
    retrievability: item.retrievability, forgetting_risk: item.forgetting_risk, is_due: item.is_due,
    next_review_at: item.due_at, last_review_at: past, review_count: 3, lapse_count: 1 };
}

beforeEach(() => {
  history.replaceState(null, "", "/?path=p");
  vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches: true }));
  data = fixture();
  data.active_quiz = null;
  data.messages = [];
  data.session.interaction_state = "idle";
  queue = { path_id: "p", desired_retention: 0.9, due_count: 1,
    items: [task("b", true, 0.74), task("a", false, 0.864)] };
  data.kp_states = data.kp_states.map(k => ({ ...k, retention: retention(queue.items.find(t => t.kp_id === k.kp_id)!) }));
  read.mockReset().mockImplementation(() => Response.json(queue));
  post.mockReset().mockImplementation(() => Response.json(queue));
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    if (path.endsWith("/health")) return Response.json({ status: "ok" });
    if (path.endsWith("/branches")) return Response.json([]);
    if (path === "/api/v1/paths/p/review-queue") return read();
    if (init.method === "POST") return post(path, JSON.parse(String(init.body)));
    return Response.json(data);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows only due items, retains the mastered mark and focuses a review via select-kp", async () => {
  post.mockImplementation(() => Response.json({ ...data, session: { ...data.session, active_kp_id: "b" },
    path_id: "p", current_kp_id: "b", active_kp_id: "b" }));
  render(<Page/>);
  const toggle = await screen.findByText("到期复习（1）");
  expect(toggle.closest("details")?.open).toBe(false);
  fireEvent.click(toggle);
  const list = within(screen.getByRole("navigation", { name: "到期复习" }));
  expect(list.getAllByRole("button")).toHaveLength(1);
  expect(list.getByText("已到期 2 天")).toBeTruthy();
  expect(list.getByText("74%")).toBeTruthy();
  const node = screen.getByText("待复习").closest("button")!;
  expect(within(node).getByRole("img", { name: "已掌握" }).classList.contains("mastered")).toBe(true);
  fireEvent.click(list.getByRole("button", { name: /节点b/ }));
  await screen.findByText("现已到期");
  expect(post).toHaveBeenCalledWith("/api/v1/paths/p/select-kp", { kp_id: "b", action: "focus" });
  expect(read).toHaveBeenCalledTimes(2);
  fireEvent.click(toggle);
  expect(toggle.closest("details")?.open).toBe(false);
});

it("preserves server risk order and locks the queue during an unfinished quiz", async () => {
  data.active_quiz = fixture().active_quiz;
  data.session.interaction_state = "awaiting_quiz";
  queue.items[1] = task("a", true, 0.83);
  queue.due_count = 2;
  render(<Page/>);
  fireEvent.click(await screen.findByText("到期复习（2）"));
  const buttons = within(screen.getByRole("navigation", { name: "到期复习" })).getAllByRole("button");
  expect(buttons.map(b => b.firstElementChild?.textContent)).toEqual(["节点b", "节点a"]);
  expect(buttons.every(b => b.hasAttribute("disabled"))).toBe(true);
  fireEvent.click(buttons[0]);
  expect(post).not.toHaveBeenCalled();
});

it("shows retention separately and reschedules future and due nodes with one settings write", async () => {
  let finish!: () => void;
  post.mockImplementation(() => new Promise<Response>(resolve => {
    finish = () => {
      queue = { ...queue, desired_retention: 0.85, due_count: 0,
        items: queue.items.map(t => ({ ...t, is_due: false, due_at: "2030-07-20T12:00:00Z" })) };
      resolve(Response.json(queue));
    };
  }));
  const { container } = render(<Page/>);
  await screen.findByText("到期复习（1）");
  expect(Number(document.querySelector(".retention-curve circle")?.getAttribute("cy"))).toBeCloseTo(4 + 24 * .136);
  expect(screen.getByText("记忆保持率").nextElementSibling?.textContent).toBe("86%");
  expect(screen.getByText("已复习次数").nextElementSibling?.textContent).toBe("3 次");
  expect(container.querySelector("time")?.dateTime).toBe(future);
  const button = screen.getByRole("button", { name: "85%" });
  fireEvent.click(button);
  fireEvent.click(button);
  expect(button.hasAttribute("disabled")).toBe(true);
  expect(post).toHaveBeenCalledTimes(1);
  expect(post).toHaveBeenCalledWith("/api/v1/paths/p/review-settings", { desired_retention: 0.85 });
  await act(async () => finish());
  await waitFor(() => expect(container.querySelector("time")?.dateTime).toBe("2030-07-20T12:00:00Z"));
  expect(button.getAttribute("aria-pressed")).toBe("true");
  expect(screen.queryByText(/到期复习|待复习/)).toBeNull();
});

it("ignores a delayed queue read after a newer settings response", async () => {
  let release!: () => void;
  const old = Response.json(queue);
  read.mockImplementationOnce(() => new Promise<Response>(resolve => { release = () => resolve(old); }));
  render(<Page/>);
  await waitFor(() => expect(read).toHaveBeenCalled());
  queue = { ...queue, desired_retention: 0.95, due_count: 2, items: [queue.items[0], task("a", true, 0.86)] };
  fireEvent.click(screen.getByRole("button", { name: "95%" }));
  await screen.findByText("现已到期");
  await act(async () => release());
  expect(screen.getByText("到期复习（2）")).toBeTruthy();
  expect(screen.getByRole("button", { name: "95%" }).getAttribute("aria-pressed")).toBe("true");
});

it("applies only the selected preset, locks both controls and ignores the older queue", async () => {
  let release!: () => void;
  const stale = Response.json(queue);
  read.mockImplementationOnce(() => new Promise(resolve => { release = () => resolve(stale); }));
  const { container } = render(<Page/>);
  await waitFor(() => expect(read).toHaveBeenCalled());
  const group = within(screen.getByRole("group", { name: "复习策略" }));
  expect(group.getAllByRole("button").map(b => b.textContent)).toEqual(["日常长期","考前冲刺","理科推理","记忆强化"]);
  const sprint = group.getByRole("button", { name: "考前冲刺" });
  const due = "2030-06-10T12:00:00Z";
  queue = { ...queue, strategy_id: "exam_sprint", desired_retention: 0.95,
    items: queue.items.map(item => item.kp_id === "a" ? { ...item, due_at: due } : item) };
  fireEvent.click(sprint);
  fireEvent.click(screen.getByRole("button", { name: "85%" }));
  expect(post).toHaveBeenCalledTimes(1);
  expect(post).toHaveBeenCalledWith("/api/v1/paths/p/review-settings", { strategy_id: "exam_sprint" });
  await waitFor(() => expect(sprint.getAttribute("aria-pressed")).toBe("true"));
  await act(async () => release());
  expect(container.querySelector("time")?.dateTime).toBe(due);
  expect(sprint.getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("button", { name: "95%", pressed: true })).toBeTruthy();
});

it("uses the server preset list and displays off-grid retention before manual tuning", async () => {
  queue = { ...queue, strategy_id: "science_reasoning", desired_retention: 0.88,
    available_strategies: [{ id: "science_reasoning", name: "推理训练", description: "", desired_retention: 0.88 }] };
  render(<Page/>);
  await screen.findByText("目标保持率 88%");
  expect(screen.getByRole("button", { name: "推理训练", pressed: true })).toBeTruthy();
  expect(screen.queryByText("考前冲刺")).toBeNull();
  queue = { ...queue, desired_retention: 0.9 };
  fireEvent.click(screen.getByRole("button", { name: "90%" }));
  await screen.findByRole("button", { name: "90%", pressed: true });
  expect(post).toHaveBeenCalledWith("/api/v1/paths/p/review-settings", { desired_retention: 0.9 });
  expect(screen.getByRole("button", { name: "推理训练", pressed: true })).toBeTruthy();
});

it("hides absent metrics and tolerates a failed background read", async () => {
  data.kp_states[0].retention = null;
  read.mockRejectedValue(new Error("offline"));
  render(<Page/>);
  await waitFor(() => expect(read).toHaveBeenCalled());
  expect(screen.getByText("量化掌握度")).toBeTruthy();
  expect(screen.queryByText(/记忆保持率|下次复习|已复习次数|到期复习/)).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("keeps the previous target and enables retry when saving fails", async () => {
  post.mockResolvedValue(new Response("", { status: 503 }));
  render(<Page/>);
  await screen.findByText("到期复习（1）");
  const button = screen.getByRole("button", { name: "95%" });
  fireEvent.click(button);
  await screen.findByText(/复习设置未能/);
  expect(button.hasAttribute("disabled")).toBe(false);
  expect(screen.getByRole("button", { name: "90%" }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByText("到期复习（1）")).toBeTruthy();
});
