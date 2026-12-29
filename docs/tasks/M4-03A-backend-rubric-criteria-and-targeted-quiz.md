# 工单 M4-03A：Track B 后端 — 全学科结构化分点量规评分与错因靶向变式出题

- **所属阶段**：Phase 4（Track B 后端，严格遵循先后端验收、后前端联调）
- **前置依赖**：`P4-SVG`（`eb81e2d`）
- **执行方**：Codex（后端会话）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v4.md`（第 3 节）、`docs/architecture.md`（第 3.1、4.2、5.3 节）

---

## 1. 任务目标

面向**全学科通用教材**（人文、社科、生物、计算机、经济、理工，**严禁引入 `sympy` 等单学科重型依赖**），将模块 06（学习评价）与模块 05（随堂出题）升级为「结构化分点量规评分 + 错因靶向变式出题」闭环：
1. **迁移 `005`**：在 `quiz_interactions` 表无损新增 `rubric_criteria_json` 与 `criteria_results_json`；
2. **服务端私有分点量规（零泄露红线）**：出题时在服务端生成 2–4 条隐式得分要点（`rubric_criteria`），**未判题前严禁通过任何公开 DTO、消息回放或导出接口泄露给前端**；
3. **分点逐条评审**：Tier-2 语义评审按 `rubric_criteria` 逐条判定 `"met" | "partial" | "missed"` 并附简短 `note`（Tier-1 确定性判题若含要点则同步确定性映射），判题完成后随 `QuizCardPublic.criteria_results` 下发；
4. **错因驱动靶向变式出题**：将当前 KP 的未解决 `active_misconceptions`、最近一次 `error_type` 与上次已判题目的 `missed` 要点作为靶向约束注入下一轮 `POP_QUIZ` 生成，实现“诊断 → 靶向巩固”。

---

## 2. 具体交付清单（改动严格限定在 `backend/`）

### 2.1 数据库增量迁移 (`backend/app/storage/005_phase4_rubric_criteria.sql` & `migrations.py`)
1. 新增 `backend/app/storage/005_phase4_rubric_criteria.sql`：
   ```sql
   ALTER TABLE quiz_interactions ADD COLUMN rubric_criteria_json TEXT NOT NULL DEFAULT '[]';
   ALTER TABLE quiz_interactions ADD COLUMN criteria_results_json TEXT NOT NULL DEFAULT '[]';
   ```
2. 在 `backend/app/storage/migrations.py` 将 `_MIGRATIONS` 升级为 5 步，确保 V4 旧库无损升级至 `db_version = 5`。

### 2.2 领域模型与隐私投影 (`backend/app/domain/models.py`)
1. 新增 `RubricCriterion(Model)`：
   - `id: Identifier`（如 `"c1"`, `"c2"`）
   - `description: str`（一句话全学科通用得分要点，非空）
   - `weight: float = Field(default=1.0, gt=0)`
2. 新增 `CriterionResult(Model)`：
   - `id: Identifier`
   - `description: str`
   - `status: Literal["met", "partial", "missed"]`
   - `note: str = ""`
3. 扩展 `QuizCardPublic`：
   - 新增 `criteria_results: list[CriterionResult] = Field(default_factory=list)`（**严禁添加 `rubric_criteria` 字段！**）；
4. 扩展 `QuizContract`：
   - 新增 `rubric_criteria: list[RubricCriterion] = Field(default_factory=list)`（仅服务端私有）；
   - 新增 `criteria_results: list[CriterionResult] = Field(default_factory=list)`；
   - `QuizContract.to_public()`：仅当 `self.status == "graded"` 时返回 `criteria_results`，其余状态（`awaiting_input` / `grading` / `abandoned`）强制返回 `[]`，且绝不透出 `rubric_criteria`；
5. 扩展 `GradeResult`：
   - 新增 `criteria_results: list[CriterionResult] = Field(default_factory=list)`。

### 2.3 出题量规校验与错因靶向约束 (`engine/executor.py`、`engine/prompts.py`、`memory/service.py`)
1. **`engine/executor.py`**：
   - `QuizDraft` 新增 `rubric_criteria: list[RubricCriterion] = Field(default_factory=list)`；
   - 在 `validate_quiz()` 中校验：若 `rubric_criteria` 非空，条目数 `<= 6`、各 `id` 唯一、`description.strip()` 非空、`weight > 0`；对 `short_answer` 题型要求至少提供 2 条有效 `rubric_criteria`（容错：若其他题型提供 0–4 条均合法）；
   - `build_action_messages()` 在 `decision.action == POP_QUIZ` 时，将上下文中的 `quiz_targeting` 一并传入 `payload`。
2. **`memory/service.py`**：
   - 新增只读短查询辅助，在构建主线执行上下文时，聚合当前 KP 的 `quiz_targeting`：
     - `active_misconceptions`: 未解决误解的 `tag` 与 `description`（最多 3 条）；
     - `recent_error_type`: 最近一次非 `correct` 有效评测的 `error_type`（若无为 `None`）；
     - `recent_missed_criteria`: 最近一次**已判题（`status == 'graded'`）**且针对该 KP 的 `criteria_results` 中 `status != 'met'` 的要点 `description` 列表（最多 4 条）。
   - **安全纪律**：只读取 `status == 'graded'` 历史记录，绝不读取任何未判题目的 `expected_answer`、`rubric` 或 `rubric_criteria`。
3. **`engine/prompts.py`**：
   - 在 `ACTIONS[POP_QUIZ]` 中补充：
     - 返回 JSON 新增 `rubric_criteria`（数组，2–4 条 `{ "id": "c1", "description": "...", "weight": 1.0 }`，`short_answer` 必填，覆盖本题关键得分点，适用于任意学科）；
     - 若输入中包含 `quiz_targeting`（未解决误解、最近错因或上次缺失要点），优先围绕这些薄弱点设计**同构变式题**进行靶向检验，避免重复原题。

### 2.4 分点量规评审与仓储持久化 (`engine/evaluator.py`、`storage/quiz_repo.py`、`storage/analytics_repo.py`)
1. **`storage/quiz_repo.py`**：
   - `read_quiz()` 与 `insert_quiz()` 完整读写 `rubric_criteria_json` 与 `criteria_results_json`（兼容旧行默认 `'[]'`）；
   - 判题完成落库短事务将 `grade.criteria_results` 序列化写入 `criteria_results_json`。
2. **`engine/evaluator.py`**：
   - `_safe_hint()` 保持防泄底：提示内容不得泄露 `expected_answer`、`rubric` 或完整 `rubric_criteria` 原文；
   - `_review()`：
     - 仅在本地评审请求 `payload` 中传入 `"rubric_criteria": [c.model_dump() for c in quiz.rubric_criteria]`；
     - 更新 `_REVIEW` 提示词与 `_Assessment` 模型支持输出 `criteria_results`；
     - 新增纯函数 `_normalize_criteria_results(criteria, raw_results, verdict) -> list[CriterionResult]`：按 `quiz.rubric_criteria` 对齐每个 `id` 与 `description`（过滤模型幻觉 ID，对漏评要点按总 `verdict` 保守补齐，并对 `note` 过 `_contains_private_text` 脱敏）；
   - Tier-1 确定性判题路径（`deterministic_grade`）：若 `quiz.rubric_criteria` 非空，按最终 `verdict` 确定性生成对应 `criteria_results`（`correct → met`、`incorrect → missed`），保证所有带量规题卡判题后结构一致；
   - 写入 `learning_evidence(evaluation_record)` 的 payload 中可记录 `criteria_met_count` / `criteria_total_count`（统计计数，绝不写入未判题量规原文）。
3. **`storage/analytics_repo.py`**：
   - 核验 JSON/CSV 导出绝不包含 `rubric_criteria`（仅包含白名单字段）。

### 2.5 自动化测试 (`backend/tests/test_rubric_criteria_and_targeting.py`)
覆盖以下全部离线测试场景（零网络请求、全绿）：
1. 迁移 `005`：V4 旧库无损升级至 V5，旧 `quiz_interactions` 行 `rubric_criteria_json` / `criteria_results_json` 默认 `'[]'` 且正常读取；
2. 零泄露红线：新建含 `rubric_criteria` 的题卡在 `awaiting_input` / `grading` 状态下，经 `QuizContract.to_public()`、`/paths/{id}` 与 `/sessions/{id}/messages` 均**不含** `rubric_criteria` 且 `criteria_results == []`；
3. Tier-2 分点评审：提交简答题后返回逐条 `met / partial / missed` 结果并落库持久化，刷新/重放 `/messages` 与重复提交幂等返回完整 `criteria_results`；模型漏评/多评幻觉 ID 时 `_normalize_criteria_results` 正确对齐；
4. Tier-1 确定性映射：带 `rubric_criteria` 的单选题提交正确/错误后自动映射 `criteria_results`；
5. 错因靶向出题上下文：`MemoryService.build_turn_context()` 准确汇总未解决误解、最近 `error_type` 与上次已判题目的缺失要点，且绝不泄露未提交题目的私有量规；
6. 导出安全：`/export?format=json|csv` 不泄露 `rubric_criteria` 原文。

---

## 3. 交付前必跑校验命令（全部全绿）

- `uv run ruff check .`
- `uv run pytest`
