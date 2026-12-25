# 工单 M1-03B：教学轮次协调器（Orchestrator）、受约束规划与 7 类动作执行（V1.1）

- **所属阶段**：Phase 1（模块 04 + 模块 05 后端核心）
- **前置依赖**：`M1-03A`
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`（V1.1 第 3/4/5/6 节）
- **参考源码指针（只读借鉴）**：
  - `references/DeepTutor/deeptutor/capabilities/mastery/prompts/zh/mastery_loop.yaml`

---

## 1. 任务目标

实现核心业务编排层 `backend/app/engine/orchestrator.py`、`planner.py`、`executor.py` 与 `prompts.py`，打通「待评价回复前置处理 → Layer-1 护栏 → Layer-2 规划（含确定性快速通道）→ 7 类动作专属流式执行 / 题卡质量校验」的完整编排，让 FastAPI 路由层保持极薄。

---

## 2. 具体交付清单

1. **Layer-2 受约束规划器 (`backend/app/engine/planner.py`)**：
   - 从 `sessions.learner_profile_json` 读取 `learner_level`、`prior_knowledge` 与 `teaching_strategy` 并传入 `domain/policy.py` 的 `compute_policy_constraints(...)` 拿到 `PolicyConstraints`；
   - 结合 `learner_level` + 当前掌握状态/连错次数计算合理的 `target_difficulty`（`easy | medium | hard`：如 `beginner` 或连错 ≥2 倾向 `easy` + `high` 脚手架，`advanced` 或掌握度较高倾向 `hard` + `low` 脚手架）；
   - **确定性快速通道（D6）**：
     - 若 `len(constraints.allowed_actions) == 1` → 直接返回 `guardrail_fastpath` 决策（0 LLM 耗时）；
     - 若传入 `action_hint` 且在 `constraints.allowed_actions` 中 → 直接返回 `user_intent_fastpath` 决策（0 LLM 耗时）；
   - 其余多候选场景调用 DeepSeek（关闭思考模式，256–512 tokens，仅传 `planner_summary` 与 `learner_level`），通过 `complete_json` 输出 `PedagogicalDecision`（含 `scaffolding_level` 与 `target_difficulty`）；
   - **硬兜底**：若模型返回越界动作或 JSON 纠错后仍失败，强制回退至 `constraints.recommended_action`（`decision_source = "fallback"`），确保 Layer-1 100% 不可绕过。
2. **动作级教学 Prompt 库 (`backend/app/engine/prompts.py`)**：
   - 所有动作 Prompt 必须接收并适配 `learner_level`、`scaffolding_level` 与 `target_difficulty`（例如：`beginner` 多用生活类比、分步拆解、基础单步题；`advanced` 直击核心原理、反例辨析与综合变式迁移题，少废话）。
   - 为全部 7 类 `TeachingAction` 编写精炼、克制、教学法严谨的中文 Prompt（`PROMPT_VERSION = "v1.1"`）：
     - `DIAGNOSE_PROBE`：1 个精短摸底题，并同时产出后台 `diagnostic_probe` 评估契约；
     - `EXPLAIN_CONCEPT`：紧扣教材原文切片，清晰结构 + 直觉类比 + LaTeX 公式（若是 P3 连错补救则显式换视角分步拆解）；
     - `SOCRATIC_QUESTION`：强反剧透约束，严禁直接吐出答案或最终公式，只抛 1 个启发问题；
     - `FEYNMAN_RETELL`：请学生用自己的话讲清核心机制/因果，并同步在服务端创建 `feynman_retell` 待评价交互记录；
     - `POP_QUIZ`：**单次结构化 JSON 生成题卡**（关闭思考模式，1024–1536 tokens，不额外调正文模型），支持根据知识点缺失证据动态选择 `assessment_kind`（如 `concept` 缺应用证据时指定 `application`）；
     - `REMEDIATE_PREREQ`：明确点出哪个未掌握前置知识点拖了后腿，做有针对性的前置回顾并提示可点击左侧该前置节点巩固；
     - `ADVANCE_NEXT`：简短总结当前知识点达成成果，平滑导学下一节点（若已是全课最后节点则输出沉静结课总结）。
3. **动作执行器与题卡质量校验 (`backend/app/engine/executor.py`)**：
   - 流式动作（`EXPLAIN_CONCEPT`, `SOCRATIC_QUESTION`, `FEYNMAN_RETELL`, `DIAGNOSE_PROBE`, `REMEDIATE_PREREQ`, `ADVANCE_NEXT`）逐段产出文本 delta，同时累计耗时与首 token 延迟 `first_token_ms`；
   - `POP_QUIZ` 动作使用 `complete_json` + 题卡质量校验器（单选题必须有 ≥2 有效选项且 `expected_answer` 在选项 key 内、`prompt_md` 非空、不得泄露答案到题干）；若 1 次纠错后仍不合格，**不展示残缺题卡**，安全降级为 `SOCRATIC_QUESTION` 或 `EXPLAIN_CONCEPT` 并记录日志。
4. **教学轮次协调器 (`backend/app/engine/orchestrator.py`)**：
   - 提供统一异步生成器 `run_teaching_turn(session_id, request_id, intent, content, thread_id="main", action_hint=None) -> AsyncIterator[OrchestratorEvent]`；
   - 完整编排：
     1. 幂等校验（检查 `teaching_turns(session_id, request_id)`）与并发互斥锁（`sessions.interaction_state` 置为 `generating`）；
     2. 处理 `intent = "start" | "continue" | "message"`（`start`/`continue` 绝不写入假用户消息）；
     3. 若会话处于 `awaiting_retell` / `awaiting_probe` 且收到用户消息 → 先调用 `evaluator.evaluate_conversational_response()` 处理意图与评价；若为 `awaiting_quiz` 且收到用户消息 → 作为 `ungraded` 澄清答疑且保持 `awaiting_quiz`；
     4. 调用 `planner` 产出决策 → 发送 `planning` 事件；
     5. 调用 `executor` 流式产出 `token` 或生成 `quiz_card`（预先分配 `message_id` 并保存 `streaming` 状态，正文阶段性刷新落盘）；
     6. 短事务原子提交：最终 `messages(completed)` + `teaching_turns(completed + 耗时/调用数/决策来源)` + `kp_states` + `learning_evidence(intervention_log / learning_exposure)` + 更新 `sessions.interaction_state`（若出题置 `awaiting_quiz`、费曼置 `awaiting_retell`、摸底置 `awaiting_probe`、全课达标置 `completed`、其余回 `idle`）；
     7. 异常/取消捕获：若流式中断或 LLM 报错，安全落盘 `messages(aborted/failed)` 与 `teaching_turns(aborted/failed)`，恢复 `sessions.interaction_state`（绝不卡死在 `generating`！），且不推进覆盖/掌握度。
5. **单元测试 (`backend/tests/test_orchestrator.py`)**：
   - 使用 `FakeLLMClient` 覆盖：快速通道跳过规划 LLM、`action_hint` 非法时仍被 Layer-1 拦截、`POP_QUIZ` 题卡残缺时安全降级、`intent="start"` / `"continue"` 不写假用户消息、流式中断后 `interaction_state` 正确恢复而非锁死在 `generating`、以及 `teaching_turns` 准确记录 `llm_call_count` / `decision_source` / `first_token_ms`。

---

## 3. 禁止事项

- 严禁在 `orchestrator.py` 中直接耦合 FastAPI `Request`/`Response` 对象（保持与传输层解耦）。
- 严禁绕过 `domain/policy.py` 执行任何动作。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
