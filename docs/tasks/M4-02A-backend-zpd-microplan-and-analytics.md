# 工单 M4-02A：Track A 后端 2/2 — ZPD 连续难度匹配、轻量微计划与规划/观测融合

- **所属阶段**：Phase 4（Track A 后端 2/2，Track A 后端收官）
- **前置依赖**：`M4-01A`
- **执行方**：Codex（后端会话）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v4.md`（第 2.4 节）、`docs/architecture-v3.md`（第 4 节）

---

## 1. 任务目标

把 `M4-01A` 建好的动态学生模型（BKT 后验 `p_mastery`、连续能力 $\theta$、动态有效层次 `effective_level`、多维诊断画像）真正接入 **模块 04（教学规划）** 与 **科研可观测**，完成 Track A 后端闭环：
1. **ZPD 连续难度与脚手架匹配**：将 `planner.difficulty()` 从 4 条静态规则升级为基于 `ability_theta`、BKT `p_mastery`、`effective_level`、`scaffold_dependency` 与 `consecutive_failures` 的最近发展区（ZPD）连续匹配；
2. **轻量 2–3 步教学微计划（`MicroPlan`）**：为当前 KP 维护轻量短期教学步骤建议，作为软上下文注入 Layer-2 规划器与执行器，**严禁绕过 Layer-1 硬护栏**；
3. **规划器上下文升级**：将 `effective_level`、`ability_theta`、`bkt_p_mastery`、`scaffold_dependency`、`dominant_error_type`、`metacognitive_calibration` 注入 `planner_summary` 与 `prompts.PLANNER`；当检测到 `claim_understood` 语义意图时，记录 `DIALOGUE_SIGNAL(event="claim_understood")` 以闭环元认知校准指标；
4. **观测与科研导出融合**：在 `SessionAnalyticsPublic` 中透出 `learner_diagnostics`，在 `KPSnapshotAnalyticsPublic` 中补充 `bkt_p_mastery`，并将 `level_adjusted` 纳入 `analytics_repo.py` 的白名单证据投影（JSON 导出可见，零敏感泄露）。

---

## 2. 具体交付清单（改动严格限定在 `backend/`）

### 2.1 模型扩展 (`backend/app/domain/models.py`)
1. 新增 `MicroPlan(Model)`：
   - `kp_id: Identifier`
   - `steps: list[TeachingAction]`（长度 1..3）
   - `rationale: str = ""`
   - `updated_at: str`
2. `LearnerProfile` 新增可选字段：`micro_plan: MicroPlan | None = None`（默认 `None`，向后兼容旧 JSON）；
3. `SessionAnalyticsPublic` 新增可选字段：`learner_diagnostics: LearnerDiagnosticsPublic | None = None`；
4. `KPSnapshotAnalyticsPublic` 新增可选字段：`bkt_p_mastery: float | None = None`。

### 2.2 ZPD 连续难度/脚手架匹配与轻量微计划 (`backend/app/domain/learner_model.py` & `backend/app/engine/planner.py`)
1. 在 `domain/learner_model.py` 新增纯函数：
   - `select_zpd_difficulty(profile: LearnerProfile, state: KPState, *, scaffold_dependency: float = 0.0) -> tuple[DifficultyLevel, ScaffoldingLevel]`：
     - 若 `state.consecutive_failures >= 2` → 强制 `(EASY, HIGH)`；
     - 否则计算三个难度档位（`EASY=-0.6, MEDIUM=0.0, HARD=0.6`）的预期通过概率 $p = \sigma(\theta - b)$，选择最接近目标舒适区中心 `0.75`（`[0.68, 0.82]`）的难度；
     - 若该 KP 的 BKT `p_mastery >= 0.82` 或 `state.mastery_score >= 0.80` 且非连错，允许上探 `HARD`；
     - 脚手架力度：结合 `effective_level`、`scaffold_dependency`（`>= 0.45` 时不盲目给 `HIGH` 以鼓励逐步撤除依赖，连错除外）与难度匹配，保证与既有测试语义平滑兼容；
   - `build_micro_plan(kp: KnowledgePoint, state: KPState, profile: LearnerProfile, now: datetime) -> MicroPlan`：
     - 根据知识点类型（`concept/design` vs `memory/procedure`）、当前阶段、缺失证据与 `effective_level` 生成 2–3 步有序教学微计划（例如未开始概念点：`[EXPLAIN_CONCEPT, FEYNMAN_RETELL, POP_QUIZ]`；已过质性验证缺应用：`[POP_QUIZ, ADVANCE_NEXT]`）；
2. 在 `engine/planner.py`：
   - `difficulty()` 委托给 `select_zpd_difficulty(...)`（保持兼容签名，新增可选 `scaffold_dependency: float = 0.0`）；
   - `plan()` 接收并向 `prompts.PLANNER` 传递 `effective_level`、`ability_theta`、`bkt_p_mastery`、`scaffold_dependency`、`dominant_error_type`、`metacognitive_calibration` 与 `micro_plan`（仅作为软建议，最终动作仍严格经 `align_plan()` 裁决回 Layer-1 `allowed_actions`）。

### 2.3 记忆与协调器闭环 (`backend/app/memory/service.py`、`backend/app/engine/orchestrator.py`、`backend/app/engine/prompts.py`)
1. `MemoryService.build_turn_context()` 在 `planner_summary` 中补充紧凑的 `learner_model` 摘要（`declared_level`、`effective_level`、`ability_theta`、`bkt_p_mastery`、`scaffold_dependency`、`dominant_error_type`、`metacognitive_calibration`、`micro_plan`）；
2. `orchestrator.py`：
   - 当本轮规划识别 `student_intent == StudentTurnIntent.CLAIM_UNDERSTOOD` 时，在 `turn_repo.complete()` 短写事务中写入 `DIALOGUE_SIGNAL(payload={"event": "claim_understood"})`（让 `build_learner_diagnostics()` 的元认知校准指标在真实对话中形成闭环）；
   - 当切换知识点或 `micro_plan` 过期/不匹配当前 KP 时，刷新 `profile.micro_plan` 并随本轮短写事务落库（不增加额外 LLM 调用）。
3. `prompts.py`：在 `PLANNER` 提示词中增加 2–3 行简明说明，引导模型参考 `effective_level`、`dominant_error_type` 与 `micro_plan`，但绝不违背 `allowed_actions` 与 `mandatory_guidance`。

### 2.4 观测与导出融合 (`backend/app/storage/analytics_repo.py`)
1. `_EVENTS` 白名单新增 `"level_adjusted"` 与 `"claim_understood"`；
2. `get_session_analytics()` 填充 `SessionAnalyticsPublic.learner_diagnostics`（复用 `load_path()` 已聚合的 `session.diagnostics`）以及每个 `KPSnapshotAnalyticsPublic.bkt_p_mastery`；
3. JSON 导出自动包含 `analytics.learner_diagnostics` 与 `level_adjusted` / `claim_understood` 证据记录，仍严格排除 `expected_answer`、`rubric`、`raw_text` 与凭证。

### 2.5 自动化测试 (`backend/tests/test_zpd_and_microplan.py`)
覆盖全部离线场景：
1. `select_zpd_difficulty()`：低/中/高 $\theta$ 精准落入对应 ZPD 难度、连错 ≥2 强制 `EASY + HIGH`、高 `p_mastery` 上探 `HARD`、高脚手架依赖度策略校验；
2. `build_micro_plan()`：不同知识点类型与阶段生成合法 2–3 步微计划，且在 `planner.plan()` 中永不绕过 Layer-1 `allowed_actions`；
3. `claim_understood` 闭环：对话流识别 `claim_understood` 写入 `DIALOGUE_SIGNAL`，后续提交测验后 `metacognitive_calibration` 精确非空；
4. `/analytics` 与 `/export?format=json`：返回 `learner_diagnostics`、`bkt_p_mastery` 及 `level_adjusted` 事件，零敏感字段泄露；
5. 全量既有测试（含 `test_bounded_agency.py`、`test_orchestrator.py`、`test_analytics_and_export.py`）100% 兼容通过。

---

## 3. 交付前必跑校验命令（全部全绿）

- `uv run ruff check .`
- `uv run pytest`
