import type { Studio } from "../../lib/useStudio";
import type { ErrorType } from "../../types/tutor";

export const errorLabels: Record<ErrorType, string> = {
  structural: "结构性理解偏差", deviation: "概念细节偏差",
  application: "场景应用偏差", metacognitive: "元认知偏差",
};
export const signedTheta = (value: number) => (value >= 0 ? "+" : "") + value.toFixed(2);
export const percent = (value: number) => Math.round(value * 100) + "%";

export const stages = {
  not_started: "待学习", covered: "已学覆盖", practiced_assisted: "受助练习",
  practiced_independent: "独立练习", mastered: "已掌握",
};
export const actions = {
  DIAGNOSE_PROBE: "诊断提问", EXPLAIN_CONCEPT: "概念讲解", SOCRATIC_QUESTION: "引导提问",
  FEYNMAN_RETELL: "费曼复述", POP_QUIZ: "随堂练习", REMEDIATE_PREREQ: "前置巩固", ADVANCE_NEXT: "推进路径",
};
export const difficulty = { easy: "基础巩固", medium: "常规应用", hard: "变式迁移" };

export function context(data: Studio) {
  const id = data.session.active_kp_id ?? data.mastery_path.current_kp_id;
  const modules = data.mastery_path.modules;
  const module = modules.find(m => m.knowledge_points.some(k => k.id === id));
  return {
    module, point: module?.knowledge_points.find(k => k.id === id),
    state: data.kp_states.find(s => s.kp_id === id),
  };
}

// Traversal can cross module boundaries and revisit shared ancestors in the DAG.
export function remediationTargets(data: Studio) {
  const targets = new Map<string, string>();
  const { active_kp_id: origin, remediation_stack: stack = [] } = data.session;
  if (!origin || stack.length >= 5) return targets;
  const points = new Map(data.mastery_path.modules.flatMap(m => m.knowledge_points).map(k => [k.id, k]));
  const states = new Set(data.kp_states.map(s => s.kp_id));
  const reserved = new Set(stack.flatMap(f => [f.origin_kp_id, f.prereq_kp_id]));
  const visited = new Set([origin]);
  const pending = [...(points.get(origin)?.prerequisite_ids ?? [])];
  while (pending.length) {
    const id = pending.pop()!;
    if (visited.has(id)) continue;
    visited.add(id);
    const point = points.get(id);
    if (!point) continue;
    if (!reserved.has(id) && states.has(id)) targets.set(id, point.name);
    pending.push(...point.prerequisite_ids);
  }
  return targets;
}

export function thetaPosition(theta: number) {
  return Math.min(100, Math.max(0, (theta + 2.5) * 20));
}
