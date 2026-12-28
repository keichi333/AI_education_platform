// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Page from "../../app/page";
import type { SessionAnalyticsPublic } from "../../types/tutor";
import { fixture, profile } from "./studioFixture";

function report(): SessionAnalyticsPublic {
  return {
    session_id: "s", path_id: "p", course_title: "测试课程", learner_level: "beginner", path_progress_pct: 0,
    summary: { total_turns: 0, completed_turns: 0, total_llm_calls: 0, total_retries: 0,
      median_first_token_ms: null, median_duration_ms: null, independent_attempts: 0, independent_successes: 0,
      independent_success_rate: 0, assisted_attempts: 0, branch_count: 0, resolved_branch_count: 0,
      remediation_push_count: 0, remediation_pop_count: 0, due_review_count: 0 },
    distributions: { decision_sources: {}, actions: {}, student_intents: {}, visual_modes: {} },
    kp_snapshots: [], turn_timeline: [],
  };
}

let data: SessionAnalyticsPublic;
const api = vi.fn<(route: string) => Response | Promise<Response>>();
beforeEach(() => {
  history.replaceState(null, "", "/?path=p");
  vi.stubGlobal("matchMedia", () => Object.assign(new EventTarget(), { matches: true }));
  data = report();
  api.mockReset().mockImplementation(() => Response.json(data));
  vi.stubGlobal("fetch", async (url: string) => {
    const { pathname, search } = new URL(url);
    if (/\/(analytics|export)$/.test(pathname)) return api(pathname + search);
    if (pathname.endsWith("/health")) return Response.json({ status: "ok" });
    if (pathname.endsWith("/branches")) return Response.json([]);
    return Response.json(fixture());
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

async function open() {
  const { container } = render(<Page/>);
  const button = await screen.findByRole("button", { name: "教学观测" });
  const modal = container.querySelector<HTMLDialogElement>(".observatory")!;
  modal.showModal = () => { modal.open = true; };
  modal.close = () => { modal.open = false; };
  fireEvent.click(button);
  return screen.getByRole("dialog", { name: "教学观测" });
}

it("loads on open, handles empty metrics, refreshes and closes by button or backdrop", async () => {
  const dialog = await open();
  const ui = within(dialog);
  await ui.findByText(/尚无教学轮次/);
  expect(api).toHaveBeenCalledWith("/api/v1/sessions/s/analytics");
  expect(ui.getByText("总轮次").nextElementSibling?.textContent).toBe("0");
  expect(dialog.textContent).not.toMatch(/NaN|Infinity|undefined/);
  fireEvent.click(ui.getByText("刷新"));
  await waitFor(() => expect(api).toHaveBeenCalledTimes(2));
  fireEvent.click(ui.getByLabelText("关闭教学观测"));
  expect(dialog.hasAttribute("open")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "教学观测" }));
  fireEvent.click(dialog);
  expect(dialog.hasAttribute("open")).toBe(false);
});

it("shows profile history, error shares and BKT, then clears a null profile on refresh", async () => {
  data.learner_diagnostics = profile;
  data.kp_snapshots = [{ kp_id: "a", name: "节点a", type: "concept", learning_stage: "covered",
    mastery_score: 0, bkt_p_mastery: 0.72, retrievability: null, qualitative_verified: false, is_due: false,
    independent_attempts: 3, assisted_attempts: 1, active_misconception_count: 0 }];
  const ui = within(await open());
  const block = within(await ui.findByRole("region", { name: "动态学生画像" }));
  for (const label of ["+0.42","25%","结构性理解偏差","场景应用偏差","75%"]) {
    expect(block.getAllByText(label).length).toBeGreaterThan(0);
  }
  fireEvent.click(block.getByText("最近层次调整"));
  expect(block.getByText("独立评测表现提升")).toBeTruthy();
  expect(block.getByText("θ +0.29")).toBeTruthy();
  expect(ui.getByText("BKT 估计 72%")).toBeTruthy();
  data.learner_diagnostics = null;
  fireEvent.click(ui.getByText("刷新"));
  await waitFor(() => expect(ui.queryByText("动态学生画像")).toBeNull());
  expect(ui.getByText("知识点表现")).toBeTruthy();
});

it("counts two cancellations and one automatic return as three stack exits", async () => {
  data.summary.remediation_push_count = 4;
  data.summary.remediation_pop_count = 3;
  const ui = within(await open());
  const metric = (await ui.findByText("前置补学")).parentElement!;
  expect(within(metric).getByText("4")).toBeTruthy();
  expect(within(metric).getByText("已退栈 3")).toBeTruthy();
  expect(metric.textContent).not.toContain("已回弹");
});

it("reports independent evidence, paired bars, decisions, intents and the audit row", async () => {
  Object.assign(data.summary, { total_turns: 1, completed_turns: 1, median_first_token_ms: 213,
    independent_attempts: 4, independent_successes: 3, independent_success_rate: 0.75, assisted_attempts: 1 });
  data.distributions = { actions: { POP_QUIZ: 1 }, decision_sources: { llm_planner: 1 },
    student_intents: { request_practice: 1 }, visual_modes: { none: 1 } };
  data.kp_snapshots = [{ kp_id: "k", name: "换算", type: "procedure", learning_stage: "mastered",
    mastery_score: 0.95, retrievability: 0.68, qualitative_verified: false, is_due: true,
    independent_attempts: 4, assisted_attempts: 1, active_misconception_count: 0 }];
  data.turn_timeline = [{ seq: 1, turn_id: "t", thread_id: "branch", kp_id: "k", kp_name: "换算",
    intent: "message", action: "POP_QUIZ", decision_source: "llm_planner", student_intent: "request_practice",
    visual_mode: "none", target_difficulty: "easy", scaffolding_level: "low", first_token_ms: 213,
    total_duration_ms: 456, llm_call_count: 2, retry_count: 1, status: "completed", created_at: "" }];
  const ui = within(await open());
  await ui.findByText("75%");
  for (const value of ["独立 4 · 受助 1","95%","68%","待复习"]) expect(ui.getByText(value)).toBeTruthy();
  for (const label of ["随堂练习","模型规划","主动练习"]) expect(ui.getAllByText(label)).toHaveLength(2);
  const table = within(ui.getByRole("table"));
  for (const header of table.getAllByRole("columnheader")) {
    expect(header.matches("thead > tr > th.audit-sticky[scope=col]")).toBe(true);
  }
  for (const value of ["旁问 1","213 ms","456 ms","2 / 1","基础巩固"]) expect(table.getByText(value)).toBeTruthy();
});

it.each([
  ["json", 'attachment; filename="research.json"', "research.json"],
  ["csv", "attachment; filename=f.csv; filename*=UTF-8''%E8%AF%BE.csv", "课.csv"],
  ["csv", "", "tutor-session-s.csv"],
])("downloads %s with a safe filename and releases the blob (%s)", async (format, header, name) => {
  const ui = within(await open());
  await ui.findByText("总轮次");
  api.mockReturnValueOnce(new Response("data", { headers: { "Content-Disposition": header } }));
  const revoke = vi.fn();
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL = vi.fn(() => "blob:tutor");
    static revokeObjectURL = revoke;
  });
  let filename = "";
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function(this: HTMLAnchorElement) {
    filename = this.download;
  });
  const button = ui.getByText("导出 " + format.toUpperCase());
  fireEvent.click(button);
  fireEvent.click(button);
  await waitFor(() => expect(revoke).toHaveBeenCalledWith("blob:tutor"));
  expect(filename).toBe(name);
  expect(api).toHaveBeenCalledTimes(2);
  expect(api).toHaveBeenLastCalledWith("/api/v1/sessions/s/export?format=" + format);
});

it("offers retry after a read error and keeps the report on failed export", async () => {
  api.mockRejectedValueOnce(new Error("offline"));
  const ui = within(await open());
  await ui.findByText(/未能加载教学观测/);
  fireEvent.click(ui.getByText("刷新"));
  await ui.findByText("总轮次");
  api.mockReturnValueOnce(new Response("", { status: 503 }));
  fireEvent.click(ui.getByText("导出 CSV"));
  await ui.findByText(/导出 CSV 失败/);
  expect(ui.getByText("总轮次")).toBeTruthy();
});
