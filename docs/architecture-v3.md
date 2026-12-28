# Architecture V3.0 — Phase 3 智能进阶与科研可观测增量架构契约

> **文档定位**：本文件是 `docs/architecture.md`（V1.1）与 `docs/architecture-v2.md`（V2.0）的增量扩展，冻结 Phase 3 三大模块（`M3-01` DAG 自动前置回溯补学栈、`M3-02` SRS 间隔复习调度器、`M3-03` 决策可观测面板与科研日志导出）的数据库迁移、领域算法、REST/SSE 契约与安全边界。
> **核心原则**：**零破坏兼容 Phase 1/2 既有表结构与公开 DTO**；所有新增字段均提供安全默认值；严禁绕过 Layer-1 教学护栏或泄露 `expected_answer` / `rubric` / 教材全文。

---

## 1. 数据库增量迁移（`backend/app/storage/003_phase3_remediation_and_srs.sql`）

Phase 1 `001_baseline.sql` 已提前预留 `kp_states.retention_json` 与 `sessions.mode`（含 `'remediation'`）。Phase 3 仅需一次轻量增量迁移 `003_phase3_remediation_and_srs.sql`（纳入 `migrations._MIGRATIONS`，版本号升至 `3`）：

```sql
ALTER TABLE sessions ADD COLUMN remediation_stack_json TEXT NOT NULL DEFAULT '[]';
```

- 保持 `PRAGMA foreign_keys = ON`、WAL 模式与短事务纪律；
- `remediation_stack_json` 存储 `list[RemediationFrame]` 的 JSON 序列化结果，空栈为 `'[]'`；
- `M3-02` 复用的 `kp_states.retention_json` 与 `M3-03` 复用的 `teaching_turns` / `learning_evidence` / `branches` / `quiz_interactions` 均无需新建数据表。

---

## 2. M3-01：DAG 自动前置回溯补学栈（`remediation_stack`）

### 2.1 领域模型与公开 DTO 扩展

```python
class RemediationReason(StrEnum):
    CONSECUTIVE_FAILURES = "consecutive_failures"  # 后置节点连错 ≥ 2 且存在未掌握前置
    BRANCH_PREREQ_GAP = "branch_prereq_gap"        # 旁问结案提炼出 prereq_gap_kp_id
    MANUAL_REMEDIATION = "manual_remediation"      # 学生手动触发前置回溯补学

class RemediationFrame(Model):
    origin_kp_id: Identifier                       # 触发补学的原目标知识点
    prereq_kp_id: Identifier                       # 本层正在补学的前置知识点
    reason: RemediationReason
    trigger_detail: str = ""                       # 1 句可读原因（如误解/缺口说明）
    initial_stage: LearningStage                   # 压栈时前置节点所处阶段（区分首次补学 vs 已掌握遗忘复习）
    pushed_at: str
```

- **`SessionPublic` 增量字段（向后兼容）**：
  - `remediation_stack: list[RemediationFrame] = Field(default_factory=list)`
  - `sessions.mode` 不变量：`len(remediation_stack) > 0` 时为 `'remediation'`，栈空时恢复 `'study'`。
- **栈不变量（纯函数校验，位于 `backend/app/domain/remediation.py`）**：
  1. 最大嵌套深度为 **5**（超出拒绝压栈，返回 `409`）；
  2. 禁止自指（`prereq_kp_id != origin_kp_id`）与成环（`prereq_kp_id` 不得已存在于当前栈的 `prereq_kp_id` 或 `origin_kp_id` 集合中）；
  3. 祖先合法性：`prereq_kp_id` 必须是 `origin_kp_id` 在当前课程 DAG 中的直接或间接前置祖先（通过 DAG 祖先查询校验，禁止任意无关节点滥用补学栈）；
  4. **允许对曾已掌握的前置节点发起回溯巩固**（例如学生虽曾通过前置，但旁问或后置连错暴露遗忘缺口时，通过 `initial_stage == LearningStage.MASTERED` 区分“未掌握前置需达标”与“已掌握前置做 1 次独立复核即可回弹”）。

### 2.2 触发、补学与自动回弹状态机

1. **自动压栈（Layer-1 驱动）**：
   - 当主线 `REMEDIATE_PREREQ` 执行完成落库时（`consecutive_failures >= 2` 且存在未掌握前置），后端自动挑选拓扑序最靠前的未掌握前置 `target_prereq`，在 `turn_repo.complete()` 短事务中压入 `RemediationFrame(origin_kp_id=kp.id, prereq_kp_id=target_prereq, reason="consecutive_failures", ...)`，将 `sessions.active_kp_id` 切换为 `target_prereq`、`sessions.mode = 'remediation'`，并写入 `INTERVENTION_LOG(event="remediation_pushed")`；
   - **严禁覆盖 `mastery_paths.current_kp_id`**（主线推进指针保持安全，补学结束后精准回到 `origin_kp_id`）；
   - 支持嵌套补学：若在 `prereq_1` 上再次触发未掌握的 `prereq_0`，继续压栈 `[origin → prereq_1, prereq_1 → prereq_0]`。
2. **显式压栈与退栈 REST API**：
   - `POST /api/v1/sessions/{session_id}/remediation/push`
     - 请求体：`{ "prereq_kp_id": str, "reason": "branch_prereq_gap" | "manual_remediation", "trigger_detail": str = "" }`
     - 校验：会话不得处于 `generating`/`grading` 或存在主线待评价测验（否则 `409`）；`origin_kp_id` 取当前 `sessions.active_kp_id`；校验栈深度/无环/祖先合法性后压栈切换 `active_kp_id` 并返回最新 `SelectKpResponse`（含最新 `session.remediation_stack`）。
   - `POST /api/v1/sessions/{session_id}/remediation/pop`
     - 请求体：`{ "action": "return" | "cancel" }`（默认 `"return"`）
     - 校验：栈非空且无阻塞锁/待完成测验（否则 `409`）；弹出栈顶 `frame`，恢复 `active_kp_id = frame.origin_kp_id`，若栈空恢复 `mode = 'study'`；若为 `"return"`（正常补学回归）或前置已达标，重置 `origin_kp_id` 的 `consecutive_failures = 0`、`rescue_explain_used = 0`（递增 `state_version`），写入 `INTERVENTION_LOG(event="remediation_popped")`，返回最新 `SelectKpResponse`。
3. **补学达标自动回弹（Layer-1 护栏协同）**：
   - 当 `remediation_stack` 非空且当前处于栈顶 `prereq_kp_id`：
     - **未掌握前置（`initial_stage != mastered`）**：只要该前置节点达到 `is_kp_mastered(kp, state) == True`，`compute_policy_constraints()` 识别 `remediation_return_ready = True`，推荐 `ADVANCE_NEXT` 并附带 `mandatory_guidance=["前置补学已达标，简短肯定并自然回归原知识点。"]`；
     - **已掌握前置复核（`initial_stage == mastered`）**：在本次补学期间（`pushed_at` 之后）完成至少 1 次有效独立正确评测后，`remediation_return_ready = True`，推荐 `ADVANCE_NEXT`；
     - 当 `ADVANCE_NEXT` 在补学栈非空时执行完成，`turn_repo.complete()` **自动弹出栈顶帧而非推进 `mastery_paths.current_kp_id`**，将 `sessions.active_kp_id` 切回 `frame.origin_kp_id`，清零 `origin_kp_id` 的 `consecutive_failures` 与 `rescue_explain_used`，并实时通过 SSE `state_update` 下发更新后的 `remediation_stack` 与 `active_kp_id`。
4. **手动点选节点协同**：
   - 补学期间学生仍可通过 `POST /paths/{id}/select-kp` 回看历史节点；但若学生主动点击 `origin_kp_id`（回到原节点）或点击其他无关节点，不静默破坏栈数据，保留栈顶显式「返回原知识点 / 结束补学」控制权（或仅在 `pop` 时清晰退栈）。

---

## 3. M3-02：SRS 间隔复习调度器（基于 `DeepTutor/scheduler.py` 适配）

### 3.1 核心设计红线（掌握与遗忘严格解耦）
- **绝不因时间流逝反向抹除已真实掌握的 `learning_stage='mastered'` 或 `mastery_score`**；
- 遗忘衰减独立维护在 `kp_states.retention_json` 中，计算实时的 `retrievability`（可提取率 `0~1`）、`forgetting_risk`（遗忘风险 `0~1`）与 `is_due`（是否到期）；
- 参考 `references/DeepTutor/deeptutor/learning/scheduler.py` 落地纯 Python `backend/app/domain/scheduler.py`：
  - 按 `KnowledgeType` 分层初始间隔序列：`MEMORY [0,1,3,7,14,30,60]`、`CONCEPT [3,7,14,30]`、`PROCEDURE [3,7,14]`、`DESIGN [14,28]`（天）；
  - 指数遗忘模型：`retrievability = exp(-elapsed_days / stability)`，默认 `desired_retention = 0.90`（可配置范围 `[0.70, 0.99]`）；
  - **同会话防刷稳定性守卫**：距上次有效复习不足 `0.25` 天（`same_session_days`）的重复练习仅将 `retrievability` 刷新为 `1.0`，**不重复倍增 `stability` 或推迟原定复习截止日**；
  - 仅在有效、独立评测完成（`evaluator.py`）时更新 `retention_json`（受助练习、`ungraded` 与普通讲解不伪造间隔稳定性）；支持注入 `now` 时间戳便于确定性离线单测。

### 3.2 公开 DTO 与 REST API
- `RetentionPublic(Model)`（挂载为 `KPStatePublic.retention: RetentionPublic | None = None`，默认 `None` 兼容旧数据）：
  - `stability_days: float`、`difficulty: float`、`retrievability: float`、`forgetting_risk: float`、`desired_retention: float`、`next_review_at: str | None`、`last_review_at: str | None`、`review_count: int`、`lapse_count: int`、`is_due: bool`
- `GET /api/v1/paths/{path_id}/review-queue`：返回按 `(forgetting_risk DESC, overdue DESC, kp_type_priority ASC)` 排序的 `ReviewQueueResponse(desired_retention, due_count, items: list[ReviewTaskPublic])`（含中文 `reason` 说明如“已到期 2 天，当前记忆保持率 74%”）。
- `POST /api/v1/paths/{path_id}/review-settings`：请求 `{ "desired_retention": float }`（校验 `[0.70, 0.99]`），仅按新目标重算未到期/已调度节点的 `next_review_at`，**不伪造新评测记录**，返回更新后的 `ReviewQueueResponse`。
- 复习入口：点击到期复习项可聚焦该节点并以复习测验/复述强化记忆（复用既有 `select-kp` + `/turn`，独立答对后自动刷新 `retention` 与 `next_review_at`）。

---

## 4. M3-03：教学决策可观测面板与科研日志导出

### 4.1 后端只读聚合与导出 API（零新表、零私密泄露）
1. `GET /api/v1/sessions/{session_id}/analytics` → `SessionAnalyticsPublic`：
   - `summary`: `total_turns`, `completed_turns`, `total_llm_calls`, `total_retries`, `median_first_token_ms`, `median_duration_ms`, `independent_attempts`, `independent_success_rate`, `assisted_attempts`, `branch_count`, `resolved_branch_count`, `remediation_push_count`, `remediation_pop_count`, `due_review_count`；
   - `distributions`: `decision_sources`, `actions`, `student_intents`, `visual_modes`（均为 `dict[str, int]`）；
   - `turn_timeline`: 按时间正序的 `list[TurnAuditPublic]`（`seq`, `turn_id`, `thread_id`, `kp_id`, `kp_name`, `intent`, `action`, `decision_source`, `student_intent`, `visual_mode`, `target_difficulty`, `scaffolding_level`, `first_token_ms`, `total_duration_ms`, `llm_call_count`, `retry_count`, `status`, `created_at`）；
   - `kp_snapshots`: 每个知识点的 `kp_id`, `name`, `type`, `learning_stage`, `mastery_score`, `qualitative_verified`, `independent_attempts`, `assisted_attempts`, `active_misconception_count`, `retrievability`, `is_due`。
2. `GET /api/v1/sessions/{session_id}/export?format=json|csv`：
   - `format=json`：下载结构化科研数据包（`schema_version: "3.0"`, `exported_at`, `course_meta`, `analytics`, `evidence_timeline`），**严格剔除** `expected_answer`、`accepted_answers`、`rubric`、`raw_text` 与任何密钥；
   - `format=csv`：下载带 UTF-8 BOM 的逐轮教学决策与耗时审计表（含防 CSV 公式注入转义，Excel 直接打开无中文乱码；完整 `evidence_timeline` 明细由 `format=json` 导出），响应头包含 `Content-Disposition: attachment; filename="tutor-session-<short_id>.csv"`。

### 4.2 前端可观测工作台（Editorial Academic Studio 风格）
- 顶栏增加低调入口「教学观测」，打开清爽的观测面板/全屏抽屉：
  - 顶部核心指标条（总轮次 / 首字延迟 / 独立通过率 / 护栏与语义规划占比 / 旁问与补学次数）；
  - 纯原生 SVG/CSS 克制可视化图表（无需引入 ECharts/Recharts 重型库）：知识点掌握度与记忆保持率条图、`student_intent` 与 `action` 分布图、规划来源分布；
  - 逐轮决策审计表 + 一键「导出 JSON」/「导出 CSV」按钮。

---

## 5. Phase 3 工单拆分与依赖顺序

沿用 Phase 2 节奏，按「**后端三连（`M3-01A → M3-02A → M3-03A`）→ 前端三连（`M3-01B → M3-02B → M3-03B`）**」推进，共 6 张原子工单：
- **后端三连**：
  - **`M3-01A`**（后端 1/3）：迁移 003、`domain/remediation.py`、自动压栈/达标回弹、`/remediation/push|pop` 与测试；
  - **`M3-02A`**（后端 2/3）：`domain/scheduler.py`、独立评测联动更新 `retention_json`、`/review-queue` 与 `/review-settings`；
  - **`M3-03A`**（后端 3/3）：`/analytics` 聚合统计与 `/export?format=json|csv` 安全导出（Phase 3 后端收官）；
- **前端三连**：
  - **`M3-01B`**（前端 1/3）：补学栈面包屑条、旁问「去补前置」一键入口、路径栏补学标识；
  - **`M3-02B`**（前端 2/3）：路径栏到期复习提醒与队列入口、状态栏保持率/下次复习时间与目标保持率设置；
  - **`M3-03B`**（前端 3/3）：「教学观测」可视化面板、审计表、一键导出与 Phase 3 全栈验收（Phase 3 收官）。

---

## 6. Phase 3 最终验收标准

- [ ] 1. 迁移 `003_phase3_remediation_and_srs.sql` 兼容既有库无损升级，`sessions.remediation_stack_json` 默认 `'[]'`。
- [ ] 2. 后置节点连续答错 ≥ 2 且存在未掌握前置时，`REMEDIATE_PREREQ` 自动压栈切入前置补学，且不破坏 `mastery_paths.current_kp_id`。
- [ ] 3. 补学前置达标（或已掌握前置复核通过）后 `ADVANCE_NEXT` 自动弹出栈顶回归 `origin_kp_id`，清零原节点连续失败状态，支持多层嵌套补学与手动退栈，防环防越界。
- [ ] 4. 旁问结案提炼 `prereq_gap_kp_id` 后，前端可一键「去补前置」压栈并在主区展示补学面包屑与回归按钮。
- [ ] 5. SRS 调度器随时间计算 `retrievability` / `forgetting_risk` / `is_due`，与 `mastered` 严格解耦，同会话重复练习不刷高稳定性；`desired_retention` 调整不伪造评测证据。
- [ ] 6. 到期复习队列正确排序并在前端路径栏与状态栏清晰可见，完成到期复习后更新 `next_review_at`。
- [ ] 7. `/analytics` 与 `/export?format=json|csv` 数据准确、CSV 含 UTF-8 BOM、严格零泄露 `expected_answer`/`rubric`/`raw_text`，前端观测面板渲染清晰且一键导出正常。
- [ ] 8. Phase 1/2/3 全部前后端自动化测试全绿，真实浏览器结合 `deepseek-flash` 端到端通过。
