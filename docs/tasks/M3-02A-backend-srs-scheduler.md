# 工单 M3-02A：后端 — SRS 间隔复习调度器与复习队列 API（Phase 3 后端 2/3）

- **所属阶段**：Phase 3（后端三连 2/3）
- **前置依赖**：`M3-01A` 验收通过
- **执行方**：Executor（Codex / Antigravity）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v3.md`（第 3 节）
- **参考源码指针（只读借鉴，严禁修改 `references/`）**：
  - `references/DeepTutor/deeptutor/learning/scheduler.py`（指数遗忘、分类型冷启动先验、同会话防刷稳定性守卫、遗忘风险与复习队列排序）

---

## 1. 任务目标

借鉴 `DeepTutor/scheduler.py` 落地纯 Python 间隔复习调度引擎，复用 Phase 1 预留的 `kp_states.retention_json`（零新表）：
- **掌握与遗忘严格解耦**：时间衰减仅更新 `retrievability` / `forgetting_risk` / `is_due`，绝不反向抹除 `learning_stage='mastered'` 或 `mastery_score`；
- 仅在有效、独立评测完成时更新 `retention_json`（受助练习、`ungraded` 与普通讲解不伪造稳定性）；
- 提供按遗忘风险排序的复习队列查询与 `desired_retention` 调节接口，并允许对到期已掌握节点开展复习检验并刷新下次复习时间。

---

## 2. 具体交付清单（改动严格限定在 `backend/`）

### 2.1 纯 Python 间隔复习调度引擎 (`backend/app/domain/scheduler.py` & `domain/models.py`)
1. **`domain/models.py`**：
   - 新增内部持久化模型 `RetentionState(Model)`：`stability_days: float`、`difficulty: float`、`retrievability: float`、`desired_retention: float = 0.9`、`interval_index: int = 0`、`review_count: int = 0`、`lapse_count: int = 0`、`consecutive_correct: int = 0`、`consecutive_wrong: int = 0`、`last_review_at: str | None = None`、`last_scheduled_at: str | None = None`、`next_review_at: str | None = None`、`scheduled_after_failure: bool = False`；
   - 新增公开 DTO `RetentionPublic(Model)`：`stability_days`、`difficulty`、`retrievability`、`forgetting_risk`、`desired_retention`、`next_review_at`、`last_review_at`、`review_count`、`lapse_count`、`is_due`；
   - 新增 `ReviewTaskPublic(Model)`：`kp_id`、`kp_name`、`kp_type`、`module_name`、`learning_stage`、`mastery_score`、`due_at`、`is_due`、`forgetting_risk`、`retrievability`、`priority`、`reason`；
   - 新增 `ReviewQueueResponse(Model)`：`path_id`、`desired_retention`、`due_count`、`items: list[ReviewTaskPublic]`；
   - 在 `KPStatePublic` 增量添加 `retention: RetentionPublic | None = None`（带默认值，零破坏兼容既有前端与测试）。
2. **`domain/scheduler.py`**（纯 Python、零 IO/网络依赖，支持显式注入 `now: datetime` 便于确定性测试）：
   - 分类型初始间隔序列：`MEMORY [0,1,3,7,14,30,60]`、`CONCEPT [3,7,14,30]`、`PROCEDURE [3,7,14]`、`DESIGN [14,28]`（天）；
   - `DEFAULT_DESIRED_RETENTION = 0.90`，合法校验区间 `[0.70, 0.99]`；
   - `initial_retention(kp_type, now, desired_retention=0.90) -> RetentionState`；
   - `schedule_review(state: RetentionState | None, kp_type, verdict, *, now, desired_retention=0.90) -> RetentionState`：
     - `verdict == "ungraded"` 原样返回不做任何修改；
     - 实现指数遗忘 `retrievability(state, now) = exp(-elapsed_days / stability_days)`；
     - 实现 `SAME_SESSION_DAYS = 0.25` 同会话防刷守卫：距 `last_review_at` 不足 0.25 天的连续正确练习仅刷新 `retrievability = 1.0` 并递增 `review_count`，**绝不重复倍增 `stability_days` 或推迟 `next_review_at`**；
     - 间隔后答对按提取难度与间隔增益提升 `stability_days`、微降 `difficulty`；答错/部分掌握记 `lapse_count`、缩减 `stability_days`、缩短 `next_review_at`；
   - `forgetting_risk(state, kp_state, now) -> float`（综合 `1 - retrievability`、超期天数、活跃误解与 `lapse_count`，裁剪至 `[0.0, 1.0]`）；
   - `project_retention_public(retention_dict, kp_state, now) -> RetentionPublic | None`（未初始化 `{}` 返回 `None`，避免未学节点出现虚假遗忘率）；
   - `rescale_desired_retention(state, kp_type, desired_retention, now) -> RetentionState`（仅重算 `next_review_at`，绝不伪造评测）；
   - `build_review_queue(modules, kp_states, now) -> list[ReviewTaskPublic]`（仅纳入已存在 `retention` 记录的已学/已掌握节点，按 `(-forgetting_risk, -overdue_seconds, type_priority, kp_id)` 确定性排序，生成清晰中文 `reason`）。

### 2.2 评测联动、路径投影与 REST API (`engine/evaluator.py`、`storage/course_repo.py`、`api/paths.py`)
1. **`engine/evaluator.py`（独立评测原子联动）**：
   - 在独立评测（`is_independent=True` 且 `verdict != "ungraded"`，含 `recall` / `application` / `transfer` / `feynman`）原子落库更新 `kp_states` 时，同步调用 `schedule_review()` 更新 `kp_states.retention_json`（与 `mastery_score`、`state_version` 处于同一短写事务）；
   - 受助练习（`assistance_used=True`）、`ungraded` 与普通讲解均**不得**刷高 `stability_days` 或推进 `next_review_at`。
2. **`storage/course_repo.py`**：
   - `KPState.to_public(...)` 与 `_Path.selection()` 实时按当前 UTC 时间投影 `KPStatePublic.retention`（`retention_json` 为 `{}` 时为 `None`）；
   - 新增 `get_review_queue(path_id, now=None) -> ReviewQueueResponse`；
   - 新增 `update_review_settings(path_id, desired_retention, now=None) -> ReviewQueueResponse`（短写事务批量重算已有 `retention_json` 节点的 `desired_retention` 与 `next_review_at`，绝不写入假 `learning_evidence`）。
3. **`api/paths.py`**：
   - 新增 `GET /api/v1/paths/{path_id}/review-queue` → `ReviewQueueResponse`；
   - 新增 `POST /api/v1/paths/{path_id}/review-settings`（`{ desired_retention: float }`，越界返回 `422`）→ `ReviewQueueResponse`。
4. **到期复习交互确认**：
   - 当学生聚焦一个已掌握且 `is_due=True` 的知识点并发起主线对话或测验时，确保允许在不破坏 `mastered` 状态的前提下出题/复述强化，并在独立答对后刷新 `retention.next_review_at` 与 `is_due=False`（复用既有 `mastered` 合法动作集 `[ADVANCE_NEXT, POP_QUIZ, EXPLAIN_CONCEPT]`，若到期复习可在 `mandatory_guidance` 温和优先推荐 `POP_QUIZ` 进行间隔巩固）。

### 2.3 自动化测试 (`backend/tests/test_srs_scheduler.py`)
覆盖全部核心场景（全部离线、注入 `now` 确定性运行）：
1. 四类知识点冷启动间隔差异与指数遗忘曲线单调衰减；
2. **同会话防刷守卫**：间隔 `< 0.25` 天内连对 5 次，`stability_days` 与 `next_review_at` 不被虚假倍增；间隔 `> 0.25` 天后独立答对，`stability_days` 增长且 `next_review_at` 合理延后；
3. 答错触发 `lapse_count + 1`、`stability_days` 回缩、`next_review_at` 缩短，但 **`learning_stage='mastered'` 绝不被时间流逝静默抹除**；
4. 受助答对（`/hint` 或 `/peek` 后）与 `ungraded` 绝不更新/伪造 SRS 稳定性；
5. `/review-queue` 按遗忘风险与超期正确排序，中文 `reason` 清晰；
6. `/review-settings` 合法范围 `[0.70, 0.99]` 重算到期时间且零新增 `learning_evidence`，越界返回 `422`；
7. 既有全部后端测试零回归。

---

## 3. 禁止事项

- 严禁新增数据表或破坏既有表结构（复用 `kp_states.retention_json`）。
- 严禁修改 `frontend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
