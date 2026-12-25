# 工单 M1-03：六模块闭环教学引擎（学习记忆 + 受约束规划 + 动作执行 + 混合评价 + SSE 流）

- **所属阶段**：Phase 1（模块 02 / 03 / 04 / 05 / 06 全链路闭环）
- **前置依赖**：`M1-02`
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`
- **参考源码指针（只读借鉴）**：
  - `references/DeepTutor/deeptutor/capabilities/mastery/prompts/zh/mastery_loop.yaml`（教学引导、练习卡结束本轮、禁止自说自话规划泄露等风格）
  - `references/DeepTutor/deeptutor/learning/semantic_assessment.py`（语义评审结构化输出思路）

---

## 1. 任务目标

打通每轮对话的完整六模块闭环：
**学习记忆组装 → 学生状态快照 → Layer-1 确定性护栏 → Layer-2 DeepSeek 受约束决策 → Layer-3 动作级流式执行（含随堂测验卡服务端落库）→ 混合双层评价 → 写回学习证据账本与实时刷新学生掌握度**。

---

## 2. 具体交付清单

1. **02 学习记忆模块 (`backend/app/memory/service.py`)**：
   - `append_evidence(...)`：写入 `learning_evidence` L1 不可变账本（覆盖 `learning_exposure`, `quiz_attempt`, `dialogue_signal`, `intervention_log`, `evaluation_record` 等）。
   - `build_turn_context(session_id, path_id, kp_id, thread_id="main")`：组装当前知识点的教材原文切片（按 `source_chunk_ids` 精准召回）、该节点实时 `KPState`、活跃误解、最近 N 轮（如 10 轮）主线消息、以及最近一次测验评价结论。
2. **04 受约束规划器 (`backend/app/engine/planner.py`)**：
   - 先调用 `domain/policy.py` 的 `compute_policy_constraints(...)` 拿到 `PolicyConstraints`（`allowed_actions` + `recommended_action` + `mandatory_guidance`）。
   - 调用 `LLMClient.complete_json(...)` 在 `allowed_actions` 范围内产出 `PedagogicalDecision(action, visual_mode="none", scaffolding_level, rationale)`。
   - **硬校验兜底**：若 LLM 仍返回了不在 `allowed_actions` 中的非法动作，强制回退到 `constraints.recommended_action` 并记录原因，确保护栏 100% 不可绕过。
3. **05 动作级专属执行引擎 (`backend/app/engine/executor.py` & `backend/app/engine/prompts.py`)**：
   - 为 7 种 `TeachingAction` 分别编写精炼、高质量的中文教学执行 Prompt（严格遵守 LearnLM 教学原则）：
     - `DIAGNOSE_PROBE`：1 个精短摸底问题，不长篇说教；
     - `EXPLAIN_CONCEPT`：结合教材原文、清晰结构与直觉类比 + LaTeX 公式讲解，结束时留轻交互钩子；
     - `SOCRATIC_QUESTION`：**强反剧透约束**——严禁直接给出最终答案或公式结论，只抛 1 个精准启发问题；
     - `FEYNMAN_RETELL`：请学生用自己的话把核心因果讲一遍，并明确本轮进入复述检验；
     - `POP_QUIZ`：调用 `complete_json` 生成结构化随堂测验（含 `question_type`, `prompt_md`, `options`, `expected_answer`, `rubric`, `explanation`），**持久化写入 `quiz_interactions` 后立即发出 `quiz_card` SSE 事件（不含答案）并结束本轮**；
     - `REMEDIATE_PREREQ`：指出卡壳源于哪个前置知识点，开展针对性前置回顾；
     - `ADVANCE_NEXT`：简短总结当前知识点已达成的能力，自动将 `current_kp_id` 推进到下一个知识点并自然开启新节点导学。
   - 每轮执行结束后：更新 `consecutive_explains` / `turns_spent` / `learning_stage`（例如 `EXPLAIN_CONCEPT` 仅推进到 `covered`，绝不标 `mastered`），将 `assistant` 消息与 `decision_json` 落库，写入 `intervention_log` 与 `learning_exposure` 证据。
4. **06 混合评价引擎 (`backend/app/engine/evaluator.py`)**：
   - 负责两类评价入口：
     1. **测验卡提交 (`evaluate_quiz_submission`)**：先跑 `domain/grading.py` 的 Tier-1 确定性判题；若返回 `None` 则调用 DeepSeek `complete_json` 进行 Tier-2 语义评审（返回 `verdict`, `error_type`, `misconception_tag`, `feedback_md`）。
     2. **对话内开放回答/费曼复述即时评估**：当上一轮 AI 动作是 `FEYNMAN_RETELL` / `DIAGNOSE_PROBE` / `SOCRATIC_QUESTION` 且学生在下一轮回复时，在规划前执行轻量语义评估，把回答质量（含是否通过 `qualitative_verified` 与暴露出的误解）写入 `learning_evidence` 并实时更新 `kp_states`，使规划器立刻基于最新学生状态决策！
5. **会话与评价 API (`backend/app/api/sessions.py` & `backend/app/api/quizzes.py`)**：
   - `GET /api/v1/sessions/{session_id}/messages`
   - `POST /api/v1/sessions/{session_id}/turn`（严格按 `docs/architecture.md` 第 4.2 节输出 SSE 事件流：`planning` → `token` / `quiz_card` → `state_update` → `done`）
   - `POST /api/v1/quizzes/{quiz_id}/submit`（严格按第 4.3 节返回判题结果与刷新后的 `kp_state`、`path_progress_pct`）
6. **端到端闭环集成测试 (`backend/tests/test_closed_loop_api.py`)**：
   - 使用 `FakeLLMClient` 完整模拟：导入课程 → 连讲 2 轮后验证第 3 轮护栏禁止继续纯讲 → 生成 `POP_QUIZ` 卡并验证下发前端数据不含 `expected_answer` → 提交正确答案后验证 `learning_evidence` 落库与 `mastery_score` 上升（且 1 次做对受 0.55 封顶限制）→ 满足门槛后验证 `ADVANCE_NEXT` 合法推进到下一知识点。

---

## 3. 禁止事项

- 严禁在 SSE `quiz_card` 事件或任何 GET 接口中向未提交状态的前端泄露 `expected_answer`。
- 严禁允许 LLM 绕过 Layer-1 `allowed_actions` 强制推进未掌握节点。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
