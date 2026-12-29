# 工单 M5-01A：模块 03 学生建模升级 — FSRS-6 间隔调度与 DAG 先修先验传递

- **所属阶段**：Phase 5（第 1 个模块 · 03 学生建模，纯后端工单，零前端改动）
- **负责方**：后端 Codex（执行官）
- **前置依赖**：Phase 4 + `P4-UI-V3` 全部已验收提交；增量规范见 [docs/architecture-v5.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/architecture-v5.md) 第 2 节
- **核心目标**：在不新增数据库表、不破坏既有公开 DTO 与旧会话数据的前提下，将间隔复习引擎升级至 **FSRS-6**，并为 BKT 认知模型引入 **DAG 先修先验传递（Prior Propagation）**。

---

## 1. 严守红线（交付否决项）

1. **绝不制造虚假掌握**：DAG 先修先验传递**只允许**调整尚未观测节点（`observation_count == 0` 且未 `mastered`）的 `cognitive.p_mastery`，严格钳位在 `[0.08, 0.70]`；**严禁**修改 `mastery_score`、`learning_stage`、`independent_attempts`、`qualitative_verified` 或触发自动通关。
2. **向后兼容旧会话**：数据库中已存在的 `retention_json`（可能为 `algorithm: "fsrs5"` 或旧版缺 `fsrs_decay` 字段）必须无损反序列化与计算；不要求数据库迁移。
3. **保持同会话防刷与零假证据**：`elapsed < SAME_SESSION_DAYS` 且 `verdict == Verdict.CORRECT` 时继续保持稳定性与下次复习截止日不变；`rescale_desired_retention` 绝不写入假评测证据。
4. **纯后端范围**：不修改 `frontend/` 下任何文件，保持全部公开 API/DTO 字段完全向后兼容。

---

## 2. 具体实现范围与文件清单

### 2.1 `backend/app/domain/models.py`
- 检查 `RetentionState`：
  - 将默认 `algorithm` 升级为 `"fsrs6"`（继续兼容历史 `"fsrs5"` / `"v3_srs"` 值）；
  - 可选新增 `fsrs_decay: float | None = Field(default=None, gt=0.0, le=1.0)`（用于显式记录曲线衰减正参数 $w_{20}$；历史记录缺省为 `None`，反序列化零破坏）。

### 2.2 `backend/app/domain/scheduler.py`
- 引入 FSRS-6 标准 21 参数默认权重 `_W6`（来自 `open-spaced-repetition/fsrs-rs` 官方默认集，确保 $w_{20} = 0.1542$、$w_{19}$ 为同日短间隔阻尼系数）：
  ```python
  _W6 = (
      0.212, 1.2931, 2.3065, 8.2956, 6.4133, 0.8334, 3.0194, 0.001,
      1.8722, 0.1666, 0.796, 1.4835, 0.0614, 0.2629, 1.6483, 0.6014,
      1.8729, 0.5425, 0.0912, 0.0658, 0.1542,
  )
  ```
- 实现辅助函数 `_curve_params(state: RetentionState | None) -> tuple[float, float]`：
  - 当 `state` 为 `None` 或 `state.algorithm == "fsrs6"` 时：`w20 = state.fsrs_decay if (state and state.fsrs_decay is not None) else _W6[20]`，`decay = -w20`，`factor = 0.9 ** (1.0 / decay) - 1.0`；
  - 当历史记录 `state.algorithm != "fsrs6"`（如旧 `"fsrs5"`）且未重新调度前：沿用 `decay = -0.5`、`factor = 19 / 81`，保证旧会话在未触发新复习前保持率连续不跳变。
- 更新 `retrievability(state, now)` 与 `_interval(stability, target, strategy, kind, decay=..., factor=...)`：
  - `retrievability = (1.0 + factor * elapsed / state.stability_days) ** decay`（严格满足 `elapsed == stability_days` 时 `retrievability == 0.90`）；
  - `_interval = stability / factor * (target ** (1.0 / decay) - 1.0) * _multiplier(strategy, kind)`（保证当 `target == 0.90` 且 `multiplier == 1.0` 时 `interval == stability`）。
- 更新 `_next_parameters(previous, rating, recall, elapsed)`：
  - 使用 `_W6`；
  - 首轮无 `last_review_at` 时：`_initial_difficulty(rating)` 与 `_W6[rating - 1]`；
  - 同日短间隔（`elapsed < SAME_SESSION_DAYS`）且非 `CORRECT`（即 `Again=1` / `Hard=2`）时：
    `stability = s * math.exp(w[17] * (rating - 3 + w[18])) * (s ** (-w[19]))`；
  - 跨日失误（`rating == 1`）与正常复习（`rating in (2, 3)`）采用 FSRS-6 参数更新，继续钳位 `difficulty ∈ [1.0, 10.0]`、`stability ∈ [0.01, 36500.0]`。
- 更新 `initial_retention`、`schedule_review` 与 `rescale_desired_retention`：
  - 新生成或重新调度后的记录写入 `algorithm = "fsrs6"` 与 `fsrs_decay = _W6[20]`；
  - 完整保留 `SAME_SESSION_DAYS` 同会话答对不延长稳定性/截止日守卫与同日失败不延后旧截止日守卫。

### 2.3 `backend/app/domain/learner_model.py`
- 新增纯函数 `compute_dag_prior(kp: KnowledgePoint, kp_states: dict[str, KPState], declared_level: LearnerLevel) -> float`：
  - 基准值 `base = _PRIOR[declared_level]`；
  - 遍历 `kp.prerequisite_ids`，收集已存在且有有效信号的先修节点值：
    - 若 `prereq_state.cognitive.get("observation_count", 0) > 0` 且 `p_mastery` 存在：取 `float(prereq_state.cognitive["p_mastery"])`；
    - 否则若 `prereq_state.pre_mastered` 为真：取保守先验 `0.75`；
    - 否则若 `prereq_state.learning_stage == LearningStage.MASTERED` 且 `prereq_state.mastery_score > 0`：取 `prereq_state.mastery_score`；
    - 若 `prereq_state.learning_stage == LearningStage.NOT_STARTED` 且无观测：忽略（不拉低也不拉高）；
  - 若收集到的有效信号非空，设均值 `avg = sum(vals) / len(vals)`，计算：
    `prior = base + 0.30 * (avg - base)`，并严格钳位到 `[0.08, 0.70]`；
  - 否则直接返回 `base`。
- 扩展 `initial_cognitive_state(kp_type, declared_level, now, *, prior_override: float | None = None)` 与 `update_bkt(..., prior_override: float | None = None)`：
  - 当传入 `prior_override` 时（钳位 `[0.08, 0.70]`），作为首次初始化 `p_mastery` 的起点。
- 新增纯函数 `propagate_dag_priors(modules: Modules, kp_states: dict[str, KPState], declared_level: LearnerLevel, now: datetime) -> dict[str, KPState]`：
  - 按模块/拓扑顺序遍历所有知识点，仅对满足以下全部条件的节点刷新 `cognitive`：
    - `kp.prerequisite_ids` 非空；
    - `state.learning_stage != LearningStage.MASTERED` 且 `not state.pre_mastered`；
    - `state.cognitive.get("observation_count", 0) == 0`；
  - 计算 `new_prior = compute_dag_prior(kp, updated_states, declared_level)`；若与当前 `state.cognitive.get("p_mastery")` 差异 `>= 0.005`（或此前 `state.cognitive` 为空且 `new_prior != _PRIOR[declared_level]`），则用 `initial_cognitive_state(kp.type, declared_level, now, prior_override=new_prior)` 更新其 `cognitive`（注意保持 `observation_count == 0`，**不递增** `state_version` 以外的任何掌握指标，或仅同步更新 `cognitive` 与 `updated_at`）。
  - 返回发生变动的 `{kp_id: updated_kp_state}` 字典，便于调用方仅落库受影响行。

### 2.4 调用点接入（短事务原则）
1. **`backend/app/engine/evaluator.py`**：
   - 在 `update_bkt(...)` 调用前，如有 `kp` 与当前 `kp_states` 可用，计算 `prior_override = compute_dag_prior(kp, kp_states, declared_level)` 传入 `update_bkt`；
   - 在本次评测完成并更新当前 `kp_state` 后（仍在同一短写事务内、无 LLM 网络调用），调用 `propagate_dag_priors(modules, kp_states, declared_level, now)` 并将发生变动的后置节点 `cognitive_json` 持久化。
2. **`backend/app/ingestion/service.py`（建课 / `commit-path` 预掌握跳过后）**：
   - 在 `commit_course_path` 写入带 `pre_mastered_kp_ids` 的初始 `kp_states` 后，调用 `propagate_dag_priors(...)` 刷新下游直接后继节点的初始 `cognitive_json`，使大纲勾选“已掌握，跳过”的前置节点一进工作台就能温和抬升下游 BKT 先验。

### 2.5 单元测试（`backend/tests/`）
- 新增或扩充 `backend/tests/test_fsrs6_and_dag_prior.py`（并确保全部既有 `test_srs_scheduler.py` / `test_dynamic_learner_model.py` 等全绿）：
  1. **FSRS-6 数学不变量**：`elapsed == stability_days` 时 `retrievability == 0.90`（误差 `< 1e-6`）；`target == 0.90` 且 `multiplier == 1.0` 时 `interval == stability_days`；高稳定性同日失误引入 $w_{19}$ 阻尼单调性；同会话答对防刷守卫；
  2. **旧会话 FSRS-5 兼容**：构造 `algorithm="fsrs5"` 且无 `fsrs_decay` 的历史 `retention_json`，验证 `project_retention_public` 正常按旧曲线计算且零报错，下一次 `schedule_review` / `rescale_desired_retention` 平滑升级为 `fsrs6`；
  3. **DAG 先验传递边界与防作弊**：
     - 无先修或先修未开始时保持基准先验；
     - 先修已实测高掌握（如 `p_mastery=0.95`）或大纲 `pre_mastered` 时，下游未观测节点先验平滑抬升且严格 `<= 0.70`，`mastery_score` 仍为 `0.0`、`learning_stage` 仍为 `not_started`、`observation_count` 仍为 `0`；
     - 先修表现极差（如 `p_mastery=0.05`）时，下游先验适度下调且 `>= 0.08`；
     - 下游一旦已有独立观测（`observation_count > 0`），先修变化绝不覆盖其真实 BKT 后验；
  4. **集成闭环验证**：`commit-path` 跳过前置后下游 BKT 先验同步更新；前置答对评测后下游未学节点先验更新落库。

---

## 3. 交付前必跑校验清单

请在 `backend/` 目录下运行并确保全绿：
1. `uv run ruff check .`
2. `uv run pytest`（现有 592 项 + 新增 FSRS-6 & DAG 先验测试全部通过）

交付完成后**不要提交 Git**，汇报改动文件、新增测试与校验结果即可。
