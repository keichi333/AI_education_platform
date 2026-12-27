# 工单 M3-03A：后端 — 教学决策可观测聚合与科研日志安全导出 API（Phase 3 后端收官 3/3）

- **所属阶段**：Phase 3（后端三连收官 3/3）
- **前置依赖**：`M3-02A` 验收通过
- **执行方**：Executor（Codex / Antigravity）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v3.md`（第 4 节）

---

## 1. 任务目标

基于既有数据库表（`teaching_turns`、`learning_evidence`、`kp_states`、`branches`、`quiz_interactions`、`courses`、`mastery_paths`、`sessions`），实现面向汇报展示与科研实验分析的**只读决策可观测聚合接口**与**安全 JSON/CSV 导出接口**，完成 Phase 3 后端收官。

---

## 2. 具体交付清单（改动严格限定在 `backend/`）

### 2.1 公开统计与审计 DTO (`backend/app/domain/models.py`)
新增严格隔离私密信息的公开模型（均 `extra="forbid"`）：
1. `AnalyticsSummaryPublic`：`total_turns`、`completed_turns`、`total_llm_calls`、`total_retries`、`median_first_token_ms: int | None`、`median_duration_ms: int | None`、`independent_attempts`、`independent_successes`、`independent_success_rate: float`、`assisted_attempts`、`branch_count`、`resolved_branch_count`、`remediation_push_count`、`remediation_pop_count`、`due_review_count`；
2. `AnalyticsDistributionsPublic`：`decision_sources: dict[str, int]`、`actions: dict[str, int]`、`student_intents: dict[str, int]`、`visual_modes: dict[str, int]`；
3. `TurnAuditPublic`：`seq`、`turn_id`、`thread_id`、`kp_id`、`kp_name`、`intent`、`action`、`decision_source`、`student_intent`、`visual_mode`、`target_difficulty`、`scaffolding_level`、`first_token_ms`、`total_duration_ms`、`llm_call_count`、`retry_count`、`status`、`created_at`；
4. `KPSnapshotAnalyticsPublic`：`kp_id`、`name`、`type`、`learning_stage`、`mastery_score`、`qualitative_verified`、`independent_attempts`、`assisted_attempts`、`active_misconception_count`、`retrievability: float | None`、`is_due: bool`；
5. `SessionAnalyticsPublic`：`session_id`、`path_id`、`course_title`、`learner_level`、`path_progress_pct`、`summary`、`distributions`、`turn_timeline`、`kp_snapshots`。

### 2.2 只读聚合与安全导出仓储/服务 (`backend/app/storage/analytics_repo.py`)
1. `load_session_analytics(session_id) -> SessionAnalyticsPublic`：
   - 单次只读短事务聚合会话统计（会话不存在抛 `SessionNotFound` → HTTP 404）；
   - `median_first_token_ms` / `median_duration_ms` 使用纯 Python `statistics.median` 过滤 `None` 后计算（无样本时返回 `None`）；
   - `student_intent` 从对应 `INTERVENTION_LOG` 证据载荷提取（兼容早期无该字段记录回退 `"unknown"` 或 `None`）；
   - `remediation_push_count` / `remediation_pop_count` 从 `INTERVENTION_LOG` 的 `event` 计数；
   - `due_review_count` 复用 `domain/scheduler.py` 实时计算当前到期复习数。
2. `build_session_export(session_id, fmt: Literal["json", "csv"]) -> tuple[bytes, str, str]`（返回 `(content_bytes, media_type, filename)`）：
   - **JSON 导出**：包含 `schema_version: "3.0"`、`exported_at`、`course_meta`（不含 `raw_text` 与 `chunks_json`）、`analytics`、`evidence_timeline`（每条证据仅含公开审计字段，**彻底剥离**任何 `expected_answer`、`accepted_answers`、`rubric`、`explanation`（未评分题）、`raw_text` 或环境密钥）；
   - **CSV 导出**：UTF-8 with BOM（`utf-8-sig`，Windows Excel 打开中文零乱码），导出规范化的 `turn_timeline` 表格列（含 `seq, turn_id, thread_id, kp_id, kp_name, intent, action, decision_source, student_intent, visual_mode, target_difficulty, scaffolding_level, first_token_ms, total_duration_ms, llm_call_count, retry_count, status, created_at`）；注意防范 CSV 公式注入（对以 `=`, `+`, `-`, `@` 开头的自由文本单元格做安全转义或保持纯元数据列无用户自由文本）。

### 2.3 REST 路由 (`backend/app/api/sessions.py`)
1. `GET /api/v1/sessions/{session_id}/analytics` → `SessionAnalyticsPublic`（会话不存在返回 `404`）；
2. `GET /api/v1/sessions/{session_id}/export?format=json|csv` → 文件下载响应（`Content-Disposition: attachment; filename="tutor-session-<short_id>.<ext>"`，非法 `format` 返回 `422`，会话不存在返回 `404`）。

### 2.4 自动化测试 (`backend/tests/test_analytics_and_export.py`)
覆盖全部关键场景（全部离线快速全绿）：
1. 空会话（0 轮次）`/analytics` 与 `/export` 正常返回安全零值/`None`（零除零异常）；
2. 完整多轮混合会话（含主线讲解、视觉块、旁问分支结案、补学压栈/回弹、`off_topic` 跑题、独立与受助测验、SRS 复习）下，`/analytics` 各项汇总、中位数延迟、四类分布与时间线精准吻合；
3. **信息隔离安全断言**：验证 `/analytics`、`/export?format=json`、`/export?format=csv` 响应体中绝对不出现未提交测验的 `expected_answer`、`rubric`、`raw_text` 教材全文或内部隐藏提示；
4. 验证 CSV 携带 UTF-8 BOM、表头与行数准确、可直接被 Python `csv.DictReader` 解析；
5. `404` / `422` 错误契约验证及全量后端回归测试全绿。

---

## 3. 禁止事项

- 严禁新建数据表或引入重型数据分析依赖（如 pandas、numpy）。
- 严禁在 `/analytics` 或 `/export` 中泄露未提交测验答案、评分量规、教材原文或 API 密钥。
- 严禁修改 `frontend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
