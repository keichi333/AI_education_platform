# 工单 M4-01A：Track A 后端 1/2 — 动态学生建模（BKT + 能力 θ + 动态层次 + 多维画像）与 FSRS-5

- **所属阶段**：Phase 4（Track A 后端 1/2）
- **前置依赖**：`P4-00`（或基线 `2ef49ee`）
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v4.md`（第 2.1–2.3 节）、`docs/architecture.md`（V1.1）、`docs/architecture-v3.md`（第 3 节）

---

## 1. 任务目标

把当前静态的入课 `learner_level` 与简化指数 SRS 升级为科学、可观测、全学科通用的**动态学生建模与 FSRS-5 记忆调度底座**：
1. **迁移 `004`**：为 `kp_states` 无损新增 `cognitive_json` 列；
2. **纯函数在线认知追踪 (`backend/app/domain/learner_model.py`)**：
   - 单知识点 BKT 后验掌握概率 `p_mastery`（双轨共存：不破坏现有 `mastery_score` 与四类知识点通关硬红线）；
   - 会话级连续能力估计 `ability_theta`（`[-2.0, +2.0]`）与带滞回防抖动的动态有效层次 `effective_level`（保留用户初始 `declared_level`，变化写 `level_transitions` 与 `INTERVENTION_LOG`）；
   - 多维动态诊断画像 `LearnerDiagnosticsPublic`（脚手架依赖度、高频错因分布、视觉交互计数、元认知校准度）；
3. **升级 `backend/app/domain/scheduler.py` 至纯 Python FSRS-5 + 4 套复习策略预设**：
   - 保持 `< 0.25` 天同会话防刷守卫、与 `mastered` 严格解耦、兼容 V3 旧 `retention_json`；
   - 支持 `daily_long_term` / `exam_sprint` / `science_reasoning` / `memory_intensive` 四套策略预设并通过 `/paths/{path_id}/review-settings` 兼容切换；
4. **接入评价与仓储链路**：在 `evaluator.py` 独立/受助评测落库时短事务同步更新 `cognitive_json`、`ability_theta`、`effective_level` 与 FSRS-5 `retention_json`。

---

## 2. 具体交付清单（改动严格限定在 `backend/`）

### 2.1 数据库增量迁移 (`backend/app/storage/004_phase4_dynamic_modeling.sql` & `migrations.py`)
1. 新增 `backend/app/storage/004_phase4_dynamic_modeling.sql`：
   ```sql
   ALTER TABLE kp_states ADD COLUMN cognitive_json TEXT NOT NULL DEFAULT '{}';
   ```
2. 在 `backend/app/storage/migrations.py` 将 `_MIGRATIONS` 升级为 4 步，确保 V3 旧库无损升级至 `db_version = 4`。

### 2.2 领域模型扩展 (`backend/app/domain/models.py`)
所有新增字段均提供向后兼容默认值，确保既有 475 项测试零破坏：
1. 新增 `ReviewStrategyId(StrEnum)`：`"daily_long_term" | "exam_sprint" | "science_reasoning" | "memory_intensive"`；
2. 新增 `ReviewStrategyPreset(Model)`：`id: ReviewStrategyId`, `name: str`, `description: str`, `desired_retention: float`；
3. 新增 `CognitiveState(Model)`：`p_mastery: float`, `p_transit: float`, `p_slip: float`, `p_guess: float`, `observation_count: int = 0`, `updated_at: str | None = None`；
4. 新增 `LevelTransition(Model)`：`from_level: LearnerLevel`, `to_level: LearnerLevel`, `theta: float`, `reason: str`, `changed_at: str`；
5. 新增 `LearnerDiagnosticsPublic(Model)`：字段严格对齐 `docs/architecture-v4.md` 第 2.2 节；
6. 扩展 `LearnerProfile`（兼容旧 JSON 缺失新字段）：
   - `effective_level: LearnerLevel`（默认等于 `learner_level`）；
   - `ability_theta: float`（默认按 `learner_level` 初始化：`beginner=-0.6, intermediate=0.0, advanced=0.6`）；
   - `independent_eval_count: int = 0`；
   - `level_transitions: list[LevelTransition] = Field(default_factory=list)`；
   - `review_strategy_id: ReviewStrategyId = ReviewStrategyId.DAILY_LONG_TERM`；
7. 扩展公开 DTO：
   - `SessionPublic` 新增：`effective_level: LearnerLevel = LearnerLevel.BEGINNER`、`ability_theta: float = 0.0`、`diagnostics: LearnerDiagnosticsPublic | None = None`（`Session.to_public()` 自动填充 `effective_level` 与 `ability_theta`）；
   - `KPState` 新增 `cognitive: dict = Field(default_factory=dict)`，`KPStatePublic` 新增 `bkt_p_mastery: float | None = None`；
   - `RetentionState` 新增可选字段 `algorithm: str = "fsrs5"`、`fsrs_difficulty: float | None = None`、`strategy_id: ReviewStrategyId = ReviewStrategyId.DAILY_LONG_TERM`（兼容加载 V3 旧 `retention_json`）；
   - `ReviewQueueResponse` 新增 `strategy_id: ReviewStrategyId = ReviewStrategyId.DAILY_LONG_TERM` 与 `available_strategies: list[ReviewStrategyPreset] = Field(default_factory=list)`。

### 2.3 新增纯函数模块 `backend/app/domain/learner_model.py`
纯 Python、零 IO/网络依赖，严格实现 `docs/architecture-v4.md` 第 2.2 节公式：
1. `initial_cognitive_state(kp_type: KnowledgeType, declared_level: LearnerLevel, now: datetime) -> CognitiveState`；
2. `update_bkt(state: CognitiveState | None, kp_type: KnowledgeType, declared_level: LearnerLevel, verdict: Verdict, *, is_independent: bool, now: datetime) -> CognitiveState`：
   - `verdict == UNGRADED` 原样返回；
   - `is_independent == False` 严禁执行正确后验跃升（仅在 `CORRECT` 时 `min(0.45, L + 0.03)`）；
   - `is_independent == True` 按标准贝叶斯后验 + 学习转移更新，裁剪至 `[0.01, 0.99]`；
3. `initial_theta(level: LearnerLevel) -> float`；
4. `update_ability_and_level(profile: LearnerProfile, verdict: Verdict, *, is_independent: bool, difficulty: DifficultyLevel = DifficultyLevel.MEDIUM, now: datetime) -> tuple[LearnerProfile, LevelTransition | None]`：
   - 按 1PL-IRT / Elo 在线更新 `ability_theta`（`K = 0.35`，范围 `[-2.0, 2.0]`）；
   - 受助正确不涨 $\theta$，受助答错下调 `0.15`；
   - 独立评测累计 `>= 2` 次后按滞回阈值判断 `effective_level` 升降，单次至多升降 1 档，变更时追加 `LevelTransition`（上限保留 10 条）并返回；
5. `build_learner_diagnostics(profile: LearnerProfile, kp_states: dict[str, KPState], evidence_rows: list[dict]) -> LearnerDiagnosticsPublic`：
   - 聚合 `scaffold_dependency`、`error_distribution`、`dominant_error_type`、`visual_engagement_count`、`metacognitive_calibration`（若暂无 `claim_understood` 后续评测对则返回 `None`）。

### 2.4 升级 `backend/app/domain/scheduler.py` 至标准 FSRS-5 + 4 套策略预设
1. 实现纯 Python FSRS-5 遗忘曲线 $R(t, S) = (1 + \frac{19}{81} \cdot \frac{t}{S})^{-0.5}$ 与下次间隔公式 $I(S, R_d) = \frac{S}{19/81}(R_d^{-2} - 1)$；
2. 实现 `REVIEW_STRATEGY_PRESETS`（4 套预设）与 `get_review_strategy(strategy_id)`；
3. `schedule_review(...)` 与 `rescale_desired_retention(...)` 支持可选参数 `strategy_id: ReviewStrategyId = ReviewStrategyId.DAILY_LONG_TERM`（保持旧调用签名 100% 兼容）：
   - 严格保持 `< 0.25` 天同会话防刷守卫；
   - 兼容读取缺少 `fsrs_difficulty` / `algorithm` 的 V3 旧 `retention_json`（平滑映射 `difficulty * 9 + 1`）；
   - `project_retention_public()` 对外仍输出 `[0, 1]` 归一化 `difficulty`、`retrievability`、`forgetting_risk` 与 `is_due`。

### 2.5 接入评价、仓储与路由 (`evaluator.py`、`course_repo.py`、`paths.py`)
1. **`storage/course_repo.py`**：
   - 读写 `kp_states.cognitive_json` 并在 `KPState.to_public()` 中投影 `bkt_p_mastery`；
   - `load_path()` 与 `get_path()` 返回的 `session.diagnostics` 按当前会话证据实时聚合填充；
   - `update_review_settings(path_id, desired_retention=None, strategy_id=None)`：支持单独调 `desired_retention`、单独切 `strategy_id`（同步持久化到 `sessions.learner_profile_json` 并按策略预设的 `desired_retention` 与倍率重算截止日，绝不伪造新评测证据）或两者同传；
   - `get_review_queue()` 返回 `strategy_id` 与 `available_strategies`。
2. **`api/paths.py`**：
   - `ReviewSettingsRequest` 扩展为 `desired_retention: DesiredRetention | None = None` 与 `strategy_id: ReviewStrategyId | None = None`（两者均为空返回 `422`）。
3. **`engine/evaluator.py`**：
   - 在 `submit_quiz()` 与对话内评价（费曼/摸底）的短写事务中，同步调用 `update_bkt()` 写回 `kp_states.cognitive_json`；
   - 对非 `retention_only` 的评分调用 `update_ability_and_level()` 更新 `sessions.learner_profile_json`，若发生 `LevelTransition` 则在同一短事务写入 `INTERVENTION_LOG(event="level_adjusted")`；
   - 调用 `schedule_review()` 时透传 `profile.review_strategy_id`。

### 2.6 自动化测试 (`backend/tests/test_dynamic_learner_model.py`)
覆盖以下全部离线测试场景（零网络请求、全绿）：
1. 迁移 `004`：模拟 V3 旧库无损升级至 V4，`cognitive_json` 默认 `'{}'`；
2. BKT 纯函数：独立连对单调上升、独立答错下降、部分正确居中、受助答对不跃升（严守 ≤ 0.45 上限）、`ungraded` 无副作用；
3. 能力值 $\theta$ 与滞回层次：`< 2` 次独立评测不改档、连续高表现从 `beginner → intermediate → advanced`、连错从 `advanced → intermediate → beginner`、滞回区间内不抖动、受助答对不涨 $\theta$；
4. 多维画像聚合：`scaffold_dependency`、`dominant_error_type`、`visual_engagement_count`、`metacognitive_calibration` 精确计算；
5. FSRS-5 与策略预设：幂律衰减曲线、`< 0.25` 天同会话防刷、V3 旧 `retention_json` 兼容读取、4 套策略预设切换重算截止日且不新增证据；
6. 端到端仓储/API 集成：提交测验触发 BKT + $\theta$ + `effective_level` 持久化与 `INTERVENTION_LOG` 记录、`/review-settings` 切换策略与参数校验。

---

## 3. 交付前必跑校验命令（全部全绿）

- `uv run ruff check .`
- `uv run pytest`
