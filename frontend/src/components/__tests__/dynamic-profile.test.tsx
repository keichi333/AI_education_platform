// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import LearnerStatusPanel from "../status/LearnerStatusPanel";
import { fixture, profile } from "./studioFixture";

afterEach(cleanup);

function panel(data: ReturnType<typeof fixture>) {
  return <LearnerStatusPanel data={data} busy={false} select={vi.fn()} reviewQueue={undefined}
    savingReview={false} reviewError="" setReviewTarget={vi.fn()} setReviewStrategy={vi.fn()}/>;
}

it("separates BKT from graded mastery and shows both upward and downward adjustments", () => {
  const data = fixture();
  data.session.diagnostics = profile;
  data.kp_states[0] = { ...data.kp_states[0], bkt_p_mastery: 0.837 };
  const { rerender } = render(panel(data));
  expect(screen.getByText("基础入门 → 有一定基础")).toBeTruthy();
  for (const [label, value] of [
    ["能力估计 θ", "+0.42"], ["脚手架依赖度", "25%"], ["主要错因", "结构性理解偏差"],
    ["元认知校准度", "0%"], ["BKT 估计", "84%"], ["量化掌握度", "0%"],
  ]) expect(screen.getByText(label).nextElementSibling?.textContent).toBe(value);
  data.session.diagnostics = { ...profile, declared_level: "advanced", ability_theta: -0.3,
    metacognitive_calibration: null, dominant_error_type: "deviation" };
  rerender(panel(data));
  expect(screen.getByText("基础扎实 → 有一定基础")).toBeTruthy();
  expect(screen.getByText("-0.30")).toBeTruthy();
  expect(screen.getByText("概念细节偏差")).toBeTruthy();
  expect(screen.queryByText("元认知校准度")).toBeNull();
});

it("handles older sessions and zero-valued public fields without inventing diagnostics", () => {
  const data = fixture();
  const { rerender } = render(panel(data));
  expect(screen.getByText("基础入门")).toBeTruthy();
  expect(screen.queryByText(/能力估计|BKT 估计/)).toBeNull();
  data.session = { ...data.session, diagnostics: null, effective_level: "intermediate", ability_theta: 0 };
  data.kp_states[0] = { ...data.kp_states[0], bkt_p_mastery: 0 };
  rerender(panel(data));
  expect(screen.getByText("基础入门 → 有一定基础")).toBeTruthy();
  expect(document.querySelector<HTMLElement>(".spectrum i")?.style.left).toBe("50%");
  expect(document.querySelectorAll(".conditions i[data-lit=false]")).toHaveLength(2);
  expect(document.querySelector(".status-panel .meter i")).toBeTruthy();
  expect(screen.getByText("+0.00")).toBeTruthy();
  expect(screen.getByText("BKT 估计").nextElementSibling?.textContent).toBe("0%");
  expect(screen.queryByText("脚手架依赖度")).toBeNull();
});

it("clamps the ability pointer and lights evidence independently", () => {
  const data = fixture();
  data.session.ability_theta = -3;
  data.kp_states[0] = { ...data.kp_states[0], independent_application_successes: 1 };
  const { rerender, container } = render(panel(data));
  const pointer = container.querySelector<HTMLElement>(".spectrum i")!;
  expect(pointer.style.left).toBe("0%");
  expect(container.querySelectorAll(".conditions i[data-lit=true]")).toHaveLength(1);
  data.session.ability_theta = 3;
  data.kp_states[0].qualitative_verified = true;
  rerender(panel(data));
  expect(pointer.style.left).toBe("100%");
  expect(container.querySelectorAll(".conditions i[data-lit=true]")).toHaveLength(2);
});
