# 工单 M1-03A：学习记忆账本、统一混合评价引擎、服务端提示与幂等评分（V1.1）

- **所属阶段**：Phase 1（模块 02 + 模块 06 后端核心）
- **前置依赖**：`M1-02`
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`（V1.1 第 2/3/4/5/6 节）
- **参考源码指针（只读借鉴）**：
  - `references/DeepTutor/deeptutor/learning/semantic_assessment.py`
  - `references/DeepTutor/deeptutor/learning/assessment.py`

---

## 1. 任务目标

搭建高可信度的 **02 学习记忆（L1 账本与上下文组装）** 与 **06 统一混合评价引擎**，落实“服务端持久化提示”、“防双击/重试重复计分”、“费曼/摸底待评价交互中的普通追问免误判（`ungraded`）”三大核心防线。

---

## 2. 具体交付清单

1. **02 学习记忆服务 (`backend/app/memory/service.py` & `backend/app/storage/memory_repo.py`)**：
   - `append_evidence(...)`：向 `learning_evidence` 追加 7 类学习证据（强制显式传入 `is_independent` 与 `is_scoring_evidence`，默认均为 `False`）。
   - `list_scoring_attempts(path_id, kp_id) -> list[AttemptRecord]`：精准查询符合计分条件的有效独立 `evaluation_record` 列表（按时间正序供 `domain/mastery.py` 计算）。
   - `build_turn_context(session_id, path_id, kp_id, thread_id="main")`：返回精简分层上下文：
     - `planner_summary`（紧凑状态摘要 + 活跃误解 + 最近对话摘要，**不含完整教材大段切片**，降低规划器延迟）；
     - `executor_context`（含该 KP 绑定的 `source_chunk_ids` 原文切片 + 最近 10 轮主线消息 + 最近一次评测反馈）。
2. **测验与待评价交互仓储 (`backend/app/storage/quiz_repo.py`)**：
   - 支持创建活动待评价交互（遵守 `uq_active_quiz_per_thread` 约束，若需开启新交互前需显式归档旧未完成项或报错拦截）；
   - `claim_for_grading(quiz_id, submit_request_id)`：执行原子条件更新 `WHERE id = ? AND status = 'awaiting_input' SET status = 'grading', submit_request_id = ?`，防止并发双击同时进入判题；
   - `mark_hint_used(quiz_id, hint_text)`：在返回提示前先持久化 `assistance_used = 1` 与 `hint_text`。
3. **06 统一混合评价引擎 (`backend/app/engine/evaluator.py`)**：
   - **入口 A — 服务端提示 (`provide_quiz_hint(quiz_id)`)**：
     - 若已缓存 `hint_text` 直接幂等返回；
     - 否则调用 DeepSeek（关闭思考模式，短 token 预算）生成针对性但不泄底的脚手架提示（或使用题目自带提示），**先落盘 `assistance_used = 1` 与 `hint_text` 并追加 `behavior_signal` 证据**，再返回给调用方。
   - **入口 B — 测验卡幂等提交 (`evaluate_quiz_submission(quiz_id, request_id, user_answer)`)**：
     - 若 `status == 'graded'`：直接返回已持久化结果（绝对幂等，不触发二次计分！）；
     - 原子抢占 `awaiting_input -> grading`（失败则返回已判结果或 `409 Conflict`）；
     - 释放 DB 锁后：先跑 `domain/grading.py` 的 Tier-1 确定性判题；返回 `None` 时调用 DeepSeek Tier-2 语义评审（关闭思考模式，512–768 tokens，返回 `user_intent`, `verdict`, `error_type`, `misconception_tag`, `feedback_md`；解析最终失败安全降级为 `verdict="ungraded"`）；
     - 短事务原子提交：更新 `quiz_interactions(graded)` + 写入 `learning_evidence`（仅当非 `ungraded` 时写入唯一 `evaluation_record`，`is_independent = not assistance_used`）+ 调 `domain/mastery.py` 更新 `kp_states`（递增 `state_version`）+ 释放 `sessions.interaction_state = 'idle'`。
   - **入口 C — 对话内待评价交互评估 (`evaluate_conversational_response(quiz_contract, user_message)`)**：
     - 用于 `awaiting_retell`（费曼复述）与 `awaiting_probe`（摸底探测）；
     - 在**单次** DeepSeek 语义评审调用中同时判断 `user_intent`（`answer | ask_clarification | request_hint | skip | unrelated`）与 `verdict`：
       - 若为 `ask_clarification` / `request_hint` / `unrelated` → 记为 `ungraded`（零失败惩罚、不关闭待评价状态或按提示标记受助），交由协调器正常解答学生疑问；
       - 若为 `answer` → 原子落盘评测结果与唯一证据，更新 `qualitative_verified` / 误解 / `kp_states` 并关闭当前待评价记录回到 `idle`。
4. **单元测试与集成测试 (`backend/tests/test_memory_and_evaluator.py`)**：
   - 覆盖：同一 `quiz_id` 双击/并发提交仅产生 1 条计分证据、掌握度不翻倍；
   - 覆盖：先调 `provide_quiz_hint` 再答对，`is_independent` 强制为 `False`，仅推进 `practiced_assisted`；
   - 覆盖：费曼复述等待态下发送“我没听懂，能再讲一遍吗”被判为 `ask_clarification` + `ungraded`，不增加 `consecutive_failures`；
   - 覆盖：Tier-2 语义评审遇到坏 JSON 降级为 `ungraded` 不崩不扣分。

---

## 3. 禁止事项

- 严禁持有 SQLite 写事务等待 DeepSeek 语义评审返回。
- 严禁信任客户端传入的 `requested_hint` 来决定是否独立，独立性仅由服务端 `quiz_interactions.assistance_used` 决定。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
