import type { Studio } from "../../lib/useStudio";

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
