# 工单 M2-02A：旁问分支后端 — 无限嵌套隔离上下文、结案提炼回流与实验遥测（V2.0）

- **所属阶段**：Phase 2（旁问分支后端，可与 `M2-01B` 并行）
- **前置依赖**：`M2-01A` 验收通过
- **执行方**：Executor（Antigravity / Codex）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v2.md`（V2.0 第 2/3/4/5 节）
- **参考源码指针（只读借鉴，绝不修改 `references/`）**：
  - `references/vibe-learning/template.html`（`chainTo()` 祖先链路上下文构造与隔离思路）
  - `references/vibe-learning/answer-spec.md`（备注卡片紧凑解答与 300px 小图风格）

---

## 1. 任务目标

实现 Phase 2 的旁问分支后端全套能力与交互实验遥测接口：支持划选文本/实验参数创建无限嵌套分支、在严格上下文隔离且绝不干扰主线状态机的前提下执行分支流式教学（含紧凑分步图解）、结案时由 `BranchSummarizer` 提炼 `BranchTakeaway` 回流写入学习记忆与学生模型，并开放交互实验遥测落库接口。

---

## 2. 具体交付清单

1. **分支仓储 (`backend/app/storage/branch_repo.py`)**：
   - 基于 `002_phase2_branches.sql` 的 `branches` 表实现短事务 CRUD：
     - `create_branch(session_id, parent_thread_id, kp_id, anchor_type, anchor, title)`：校验会话存在、KP 归属该路径、若 `parent_thread_id != 'main'` 则校验父分支归属本会话且嵌套深度 `<= 10`；
     - `list_branches(session_id) -> list[BranchPublic]`（附带每个分支的 `message_count`）；
     - `get_branch(session_id, branch_id) -> BranchPublic` & `get_branch_lineage(session_id, branch_id)`（向上追溯直至 `'main'`，构造祖先锚点与父消息 500 字摘要链路）；
     - `resolve_branch(...)`：在单个短事务中原子更新 `branches(status, takeaway_json, resolved_at)`、写入 `learning_evidence(dialogue_signal, thread_id=branch_id)`，并将新发现的 `exposed_misconceptions` 合并写入 `kp_states.active_misconceptions_json`（递增 `state_version`），返回 `(BranchPublic, KPStatePublic | None)`；
     - `list_recent_takeaways(session_id, kp_id=None, limit=3)`：供主线 `MemoryService.build_turn_context()` 自动注入最近已结案旁问摘要。
2. **分支隔离上下文与结案提炼器 (`memory/service.py` & `engine/branch_summarizer.py`)**：
   - 在 `MemoryService` 中新增 `build_branch_context(session_id, path_id, branch_id)`：
     - 仅组装「当前分支近 6 轮消息 + 祖先锚点链路（划选文字或实验参数快照 + 父回答 500 字摘要）+ 绑定 KP 定义与教材切片」；
     - **严禁**加载兄弟分支消息、无关主线历史、测验答案或量规。
   - 新增 `backend/app/engine/branch_summarizer.py`：
     - 对分支对话调用 `LLMClient.complete_json(..., BranchTakeaway, LLMCallOptions(thinking=False, max_tokens=384, json_mode=True))`；
     - 校验 `prereq_gap_kp_id` 若非空必须为当前路径内真实存在的 KP ID（否则置 `None`）；
     - 若模型调用失败或无对话，安全降级生成兜底 `BranchTakeaway`，绝不阻塞用户回到主线。
3. **协调器分支模式支持 (`engine/orchestrator.py` & `storage/turn_repo.py` & `api/sessions.py`)**：
   - 放宽 `TurnRequest.thread_id` 与 `orchestrator.run_teaching_turn()`：支持 `"main"` 或已存在的合法 `branch_id`（非法返回 `404`）；
   - **分支轮次隔离铁律**：
     - 当 `thread_id != "main"` 时：
       - **严禁**锁定或修改主线 `sessions.interaction_state`（主线处于 `awaiting_quiz` / `awaiting_retell` / `idle` 时均允许自由发起旁问！），改为按 `(session_id, thread_id)` 检查 `teaching_turns(status='running')` 防止同一分支并发冲突；
       - **严禁**增加主线 `kp_states.consecutive_explains` / `turns_spent` / 覆盖或掌握度；
       - 允许在 `TurnRequest` 接受可选 `compact: bool = False`（右栏小卡片模式输出 2–4 句精炼直答，全页分支支持深度追问与可选 `step_svg` 补充图解）；
       - 仅写入 `messages(thread_id=branch_id, parent_thread_id=...)` 与 `teaching_turns(thread_id=branch_id)`，流式事件仍沿用统一 SSE 协议（`turn_started` → `planning` → `token` → 可选 `block_start`/`content_block` → `done`）。
   - `load_session_messages(db, session_id, thread_id)` 支持按任意有效 `branch_id` 读取该分支消息列表（不存在的 `branch_id` 返回 `404`）。
4. **分支与实验遥测 REST API (`backend/app/api/branches.py` & `main.py`)**：
   - `POST /api/v1/sessions/{session_id}/branches`
   - `GET /api/v1/sessions/{session_id}/branches`
   - `POST /api/v1/sessions/{session_id}/branches/{branch_id}/resolve`
   - `POST /api/v1/sessions/{session_id}/widget-telemetry`（校验 payload 大小与字段，写入 `learning_evidence(behavior_signal, is_independent=0, is_scoring_evidence=0)`，返回 `{ recorded: true }`）；
   - 在 `app/main.py` 注册仓储与新路由，映射 `BranchNotFound -> 404`、`BranchConflict -> 409`。
5. **集成测试 (`backend/tests/test_branches_and_telemetry.py`)**：
   - 覆盖：创建文本锚点与实验参数锚点分支、多层嵌套（主线 → 分支1 → 嵌套分支2）及深度超限拦截；
   - 覆盖：主线存在 `awaiting_quiz` 时旁问分支仍可正常流式问答，且完全不改变主线 `interaction_state`、不涨主线 `turns_spent` / 掌握度；
   - 覆盖：分支上下文严格隔离（不含兄弟分支消息与测验答案）；
   - 覆盖：`/resolve` 提炼 `BranchTakeaway` 后，写入 `dialogue_signal` 证据、合并新误解进 `kp_states`、且主线下一轮 `build_turn_context()` 自动带入 `recent_branch_takeaways`；
   - 覆盖：`/widget-telemetry` 落库 `behavior_signal` 且 `is_independent=0`、`is_scoring_evidence=0` 不污染掌握度。

---

## 3. 禁止事项

- 严禁让分支对话污染主线 `sessions.interaction_state` 或主线消息流（`thread_id='main'`）。
- 严禁修改 `frontend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
