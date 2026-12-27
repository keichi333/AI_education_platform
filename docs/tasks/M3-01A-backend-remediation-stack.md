# 工单 M3-01A：后端 — DAG 自动前置回溯补学栈（`remediation_stack`）

- **所属阶段**：Phase 3（模块 1/3 后端）
- **前置依赖**：`P3-01`（`d5172b7`）
- **执行方**：Executor（Codex / Antigravity）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v3.md`（第 1、2 节）、`docs/architecture.md`（V1.1）

---

## 1. 任务目标

把 Phase 1/2 中仅做“口头前置回顾 + 手动跳转”的能力升级为真正的 **DAG 自动前置回溯补学栈（`remediation_stack`）**：
- 后置知识点连续答错触发 `REMEDIATE_PREREQ` 时自动压栈切入前置知识点补学；
- 支持从旁问暴露的 `prereq_gap_kp_id` 或手动入口通过 REST API 压栈/退栈；
- 前置补学达标（或曾已掌握的前置完成 1 次独立复核）后，通过 `ADVANCE_NEXT` 自动弹出栈顶回归原目标知识点并给学生一个干净的新起点（清零原节点连错计数与补救额度），全程严守 DAG 祖先合法性、无环、最大深度 5 与 SQLite 短事务纪律。

---

## 2. 具体交付清单（改动严格限定在 `backend/`）

### 2.1 数据库增量迁移 (`backend/app/storage/003_phase3_remediation_and_srs.sql` & `migrations.py`)
1. 新增 `backend/app/storage/003_phase3_remediation_and_srs.sql`：
   ```sql
   ALTER TABLE sessions ADD COLUMN remediation_stack_json TEXT NOT NULL DEFAULT '[]';
   ```
2. 在 `backend/app/storage/migrations.py` 将 `_MIGRATIONS` 升级为 `("001_baseline.sql", "002_phase2_branches.sql", "003_phase3_remediation_and_srs.sql")`，确保既有的 v2 数据库可无损升级至 v3。

### 2.2 领域模型与纯函数补学栈核心 (`domain/models.py`、`domain/dag.py`、`domain/remediation.py`)
1. **`domain/models.py`**：
   - 新增 `RemediationReason(StrEnum)`：`CONSECUTIVE_FAILURES = "consecutive_failures"`、`BRANCH_PREREQ_GAP = "branch_prereq_gap"`、`MANUAL_REMEDIATION = "manual_remediation"`；
   - 新增 `RemediationFrame(Model)`：`origin_kp_id`、`prereq_kp_id`、`reason`、`trigger_detail: str = ""`、`initial_stage: LearningStage`、`pushed_at: str`；
   - 在 `SessionPublic` 中新增 `remediation_stack: list[RemediationFrame] = Field(default_factory=list)`（带默认值，确保向后兼容所有既有测试与前端）。
2. **`domain/dag.py`**：
   - 新增纯函数 `find_ancestor_prerequisites(kp_id: str, modules: Modules) -> list[str]`：按拓扑序返回 `kp_id` 在 DAG 中的所有直接与间接前置祖先（用于校验压栈目标的祖先合法性，支持多跳回溯）。
3. **新增 `backend/app/domain/remediation.py`**（纯 Python、零 IO/网络依赖）：
   - `MAX_REMEDIATION_DEPTH = 5`；
   - `RemediationError(ValueError)`；
   - `push_remediation_frame(stack, origin_kp_id, prereq_kp_id, modules, kp_states, reason, trigger_detail="", pushed_at="") -> list[RemediationFrame]`：
     - 校验 `len(stack) < MAX_REMEDIATION_DEPTH`；
     - 校验 `origin_kp_id` 与 `prereq_kp_id` 均存在于 DAG 且 `prereq_kp_id != origin_kp_id`；
     - 校验 `prereq_kp_id in find_ancestor_prerequisites(origin_kp_id, modules)`；
     - 校验无环：`prereq_kp_id` 不得已出现在当前栈的任何 `frame.origin_kp_id` 或 `frame.prereq_kp_id` 中；
     - 返回不可变新栈（不原地修改入参）。
   - `pop_remediation_frame(stack) -> tuple[RemediationFrame, list[RemediationFrame]]`：栈空时抛出 `RemediationError`，否则返回 `(top_frame, remaining_stack)`。
   - `is_remediation_ready_to_return(frame, prereq_kp, prereq_state, independent_pass_since_push: bool) -> bool`：
     - 若 `frame.initial_stage != LearningStage.MASTERED`：返回 `is_kp_mastered(prereq_kp, prereq_state)`；
     - 若 `frame.initial_stage == LearningStage.MASTERED`（已掌握前置回溯巩固）：返回 `independent_pass_since_push`（自 `frame.pushed_at` 之后至少有 1 次独立正确评测）。

### 2.3 Layer-1 护栏与规划/执行协同 (`domain/policy.py`、`engine/planner.py`、`engine/orchestrator.py`、`engine/prompts.py`)
1. **`domain/policy.py`**：
   - `compute_policy_constraints(...)` 新增可选参数 `remediation_frame: RemediationFrame | None = None` 与 `remediation_ready_to_return: bool = False`（均默认 `None` / `False`，100% 兼容所有既有调用与 5,120 组合测试！）；
   - 当 `remediation_frame` 指向当前 `kp`（`remediation_frame.prereq_kp_id == kp.id`）：
     - 若 `remediation_ready_to_return` 为 `True`：返回 `allowed_actions=[ADVANCE_NEXT, POP_QUIZ, EXPLAIN_CONCEPT]`、`recommended_action=ADVANCE_NEXT`、`mandatory_guidance=["前置补学已达标，简短肯定并自然回归原知识点继续学习。"]`；
     - 若 `remediation_frame.initial_stage == LearningStage.MASTERED` 且 `remediation_ready_to_return` 为 `False`（回溯巩固已掌握前置，尚未完成本次独立复核）：**禁止立即 `ADVANCE_NEXT`**，进入正常复习/检验动作集（优先 `POP_QUIZ` / `FEYNMAN_RETELL` / `EXPLAIN_CONCEPT`，同样遵循 P4 连讲 2 轮防灌输护栏！），指导语说明当前正在为 `origin_kp_id` 回溯巩固该前置。
2. **`engine/orchestrator.py` & `storage/turn_repo.py`**：
   - 读取当前 `session.remediation_stack`：若栈顶 `prereq_kp_id == kp.id`，短读事务查询是否存在自 `frame.pushed_at` 之后、针对该 `prereq_kp_id` 且 `is_independent=1`、`verdict='correct'` 的有效 `evaluation_record`（或 `qualitative_verified` 独立费曼正确），计算 `remediation_ready_to_return` 并传入 `constraints_for()`；
   - **自动压栈**：当主线执行 `REMEDIATE_PREREQ` 时，选择拓扑序最靠前的未掌握前置 `target_prereq`（若已在栈中或达到深度上限则降级为仅口头回顾不崩），在 `turn_repo.complete()` 短写事务内：
     - 调用 `push_remediation_frame(...)` 写入 `sessions.remediation_stack_json`；
     - 更新 `sessions.active_kp_id = target_prereq`、`sessions.mode = 'remediation'`；
     - **保持 `mastery_paths.current_kp_id` 不变**；
     - 记录 `INTERVENTION_LOG(payload={"event": "remediation_pushed", ...})`；
     - 下发给执行器的 `context["remediation_target"]` 告知老师即将切入该前置补学。
   - **自动回弹**：当 `remediation_stack` 非空、当前处于栈顶 `prereq_kp_id` 且本轮动作是 `ADVANCE_NEXT` 时：
     - 在 `orchestrator._prepare()` 中把 `context["next_kp"]` 设为 `points[frame.origin_kp_id]` 并注明这是“补学完成回归原知识点”；
     - 在 `turn_repo.complete()` 短写事务内自动 `pop_remediation_frame`：更新 `sessions.remediation_stack_json`、`sessions.active_kp_id = frame.origin_kp_id`、`sessions.mode = 'remediation' if remaining else 'study'`；重置 `origin_kp_id` 的 `consecutive_failures = 0`、`rescue_explain_used = 0`（递增 `state_version`）；**不改写 `mastery_paths.current_kp_id`**；记录 `INTERVENTION_LOG(payload={"event": "remediation_popped", ...})`。
   - SSE `state_update` 中通过 `_state()` 附带最新 `remediation_stack`（即 `session.remediation_stack`），使前端实时同步栈状态。

### 2.4 仓储与 REST API (`storage/course_repo.py`、`api/sessions.py`)
1. **`storage/course_repo.py`**：
   - `load_path()` 读取 `sessions.remediation_stack_json` 并反序列化到 `SessionPublic.remediation_stack`；
   - 新增两个原子短写事务方法（或在独立 `remediation_repo.py` 中实现）：
     - `push_remediation(session_id, prereq_kp_id, reason, trigger_detail="") -> SelectKpResponse`：校验会话存在、无 `generating`/`grading` 锁、无主线 `awaiting_input` 待完成交互（否则抛 `TurnConflict` → HTTP 409），以当前 `active_kp_id` 为 `origin_kp_id` 压栈，更新 `active_kp_id = prereq_kp_id`、`mode = 'remediation'`、写 `INTERVENTION_LOG`，返回 `SelectKpResponse`；
     - `pop_remediation(session_id, action="return") -> SelectKpResponse`：校验栈非空且无锁/无待完成交互（否则 409），退栈切回 `origin_kp_id`、`mode` 同步恢复；若 `action == "return"` 重置 `origin_kp_id` 的 `consecutive_failures=0, rescue_explain_used=0` 并写 `INTERVENTION_LOG`，返回 `SelectKpResponse`。
2. **`api/sessions.py`**：
   - 新增 `POST /api/v1/sessions/{session_id}/remediation/push`（`{ prereq_kp_id, reason?, trigger_detail? }`）→ `SelectKpResponse`；
   - 新增 `POST /api/v1/sessions/{session_id}/remediation/pop`（`{ action?: "return" | "cancel" }`）→ `SelectKpResponse`；
   - 领域校验错误映射为 `422`（或 `409` 用于深度超限/成环/状态冲突），会话不存在映射为 `404`。

### 2.5 自动化测试 (`backend/tests/test_remediation_stack.py`)
覆盖以下全部场景（全部离线快速全绿）：
1. 数据库迁移从 v2 无损升级到 v3，`remediation_stack_json` 默认 `'[]'`，旧会话正常加载；
2. 纯函数 `push/pop`：多跳祖先校验、拒绝非祖先节点、拒绝自指与成环、最大深度 5 拦截；
3. 自动压栈：后置知识点连续答错 2 次触发 `REMEDIATE_PREREQ` → 自动压栈切入未掌握前置、`mode='remediation'`、`mastery_paths.current_kp_id` 不被破坏；
4. 嵌套压栈与逐层回弹：`KP_C` → 压栈补 `KP_B` → 再压栈补 `KP_A` → `KP_A` 掌握后 `ADVANCE_NEXT` 自动回弹 `KP_B`（`mode` 仍为 `remediation`）→ `KP_B` 掌握后 `ADVANCE_NEXT` 自动回弹 `KP_C`（`mode` 恢复 `study`，`KP_C` 的 `consecutive_failures` 与 `rescue_explain_used` 清零）；
5. 已掌握前置回溯巩固：通过 `/remediation/push`（`reason="branch_prereq_gap"`）切入曾已掌握的前置 → 未完成本次独立复核前禁止 `ADVANCE_NEXT` → 完成 1 次独立正确评测后允许 `ADVANCE_NEXT` 自动回弹；
6. API 并发与状态冲突防护：存在未完成测验或 `generating` 锁时调用 `/remediation/push` / `/pop` 返回 `409`；空栈调用 `/pop` 返回 `409`；非法非祖先节点调用 `/push` 返回 `422`；
7. 兼容既有 422 项测试全部零回归（含 `test_visuals_and_planner_v2.py` 中数据库迁移版本号检查按需同步为 3）。

---

## 3. 禁止事项

- 严禁修改 `frontend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。
- 严禁持有 SQLite 写事务等待任何 LLM 网络调用。
- 严禁绕过 Layer-1 护栏或破坏未掌握节点禁止推进铁律。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
