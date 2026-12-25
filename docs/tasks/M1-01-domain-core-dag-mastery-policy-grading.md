# 工单 M1-01：领域核心（DAG 校验 / 证据与掌握度状态机 / 8 级护栏 / Tier-1 判题）（V1.1）

- **所属阶段**：Phase 1（纯 Python 领域大脑）
- **前置依赖**：`M0-01`
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`（V1.1 第 3 & 4 节）
- **参考源码指针（只读借鉴，按需精简移植，勿整文件照抄）**：
  - `references/DeepTutor/deeptutor/learning/models.py`
  - `references/DeepTutor/deeptutor/learning/objective_relations.py`
  - `references/DeepTutor/deeptutor/learning/mastery.py`
  - `references/DeepTutor/deeptutor/learning/grading.py`

---

## 1. 任务目标

实现 100% 纯 Python、零外部框架、零 IO/LLM 依赖的领域核心层 `backend/app/domain/`，严格落实 V1.1 的 DAG 校验、唯一计分证据与掌握度状态机、双层状态隔离、8 级优先级 Layer-1 教学护栏和 Tier-1 确定性判题器，并用详尽单测证明无任何状态死锁。

---

## 2. 具体交付清单

1. **`backend/app/domain/models.py`**：
   - 严格对齐 `docs/architecture.md` V1.1 第 4 节，定义全部枚举、服务端完整领域模型（含 `QuizContract`、`AttemptRecord`、`GradeResult`、`PolicyConstraints`、`KPState`）及公开 DTO（`KPStatePublic`, `QuizCardPublic`, `PublicDecisionSummary`, `ChatMessagePublic` 等），并提供干净的转换方法 `to_public(...)` 确保未提交测验绝不泄露 `expected_answer` 与 `rubric`。
2. **`backend/app/domain/dag.py`**：
   - `validate_mastery_path_dag(modules, valid_chunk_ids=None) -> None`：校验 KP ID 唯一、禁止自依赖、`prerequisite_ids` 全部存在、DFS 环路检测；当传入 `valid_chunk_ids` 时强制校验每个 KP 至少关联 1 个真实存在的 `source_chunk_id`（违例抛出结构化 `DAGValidationError`）。
   - `topological_order(modules)`、`find_unmastered_prerequisites(kp_id, modules, kp_states)`、`compute_path_annotations(modules, kp_states, active_kp_id, current_kp_id) -> dict[str, PathNodeAnnotation]`（统一使用 `mastered | in_progress | recommended_prereq | ready | blocked_by_prereq | deferred`）。
   - `compute_course_progress(modules, kp_states) -> tuple[float, bool, bool]`：返回 `(path_progress_pct, course_completed, all_remaining_deferred)`，严格落实 `mastered / total * 100`（暂缓节点留在分母内）且严格区分“全部掌握”与“剩余全暂缓”。
3. **`backend/app/domain/mastery.py`**：
   - 实现 `compute_quantitative_mastery(scoring_attempts: list[AttemptRecord]) -> tuple[float, ConfidenceLevel]`：
     - 仅计入 `is_independent=True`, `voided=False`, `verdict != 'ungraded'`, `assessment_kind in ('recall', 'application', 'transfer')` 的最近 5 次有效记录；
     - 近因权重 `[0.50, 0.70, 0.85, 0.95, 1.00]` + 置信度封顶 `1次≤0.55 / 2次≤0.85`（注释标明相对 DeepTutor `0.50/0.80` 的主动校准）。
   - 实现 `is_kp_mastered(kp, state) -> bool`：严格按 V1.1 第 3.2 节四类知识门槛（含 `concept`/`design` 对 `qualitative_verified` 与 `independent_application_successes` 的检验）。
   - 实现无副作用状态更新纯函数：
     - `apply_exposure_update(state)`（只推进到 `covered`，递增 `consecutive_explains` 与 `turns_spent`，若本次属于补救讲解则置 `rescue_explain_used=1`，绝不提升掌握度）；
     - `apply_probe_update(state)`（递增 `probe_count` 与 `turns_spent`）；
     - `apply_evaluation_update(kp, state, scoring_attempts, assessment_kind, verdict, is_independent, misconception_item=None)`：严格落实 `ungraded` 零副作用、`assisted` 仅进 `practiced_assisted`、独立应用成功递增 `independent_application_successes`、独立 `feynman` 正确点亮 `qualitative_verified`、答对清零 `consecutive_failures` 与 `rescue_explain_used`、答错递增 `consecutive_failures`。
4. **`backend/app/domain/policy.py`**：
   - 实现 `compute_policy_constraints(kp, state, modules, kp_states, interaction_state, teaching_strategy="teach_first") -> PolicyConstraints`。
   - **严格按 V1.1 第 3.4 节 8 级优先级实现**：
     - P0 等待态/锁态保护；
     - P1 `course_completed` 与 `all_remaining_deferred` 区分；
     - P2 未掌握硬禁 `ADVANCE_NEXT`、已掌握推荐 `ADVANCE_NEXT`；
     - P3 连续失败 ≥2 补救（优先未掌握前置 `REMEDIATE_PREREQ`，否则允许 1 次有限度补救 `EXPLAIN_CONCEPT` 覆盖普通连讲限制，杜绝冲突空集）；
     - P4 防连讲 2 轮灌输锁；
     - P5 仅 `not_started && probe_count == 0` 触发冷启动摸底；
     - P6 缺失证据定向推荐（例如 `concept` 已有 `qualitative_verified` 缺应用证据时推荐 `POP_QUIZ` 而非重复 `FEYNMAN_RETELL`）；
     - P7 `turns_spent >= 8` 长循环熔断提示。
   - 实现 `select_next_kp(modules, kp_states, exclude_kp_id=None) -> str | None`。
5. **`backend/app/domain/grading.py`**：
   - 实现 Tier-1 确定性判题 `deterministic_grade(contract: QuizContract, user_answer: str) -> GradeResult | None`：
     - 单选题支持 `"A"` / `"a."` / `"选A"` / 完整选项文本精准匹配；
     - 数值题支持小数、分数、百分数、科学计数法、空白/单位规范化及容差等价（借鉴 `DeepTutor/grading.py`）；
     - 开放题、费曼复述或歧义表述返回 `None` 交由 Tier-2 语义评审。
6. **高覆盖单元测试（`backend/tests/test_domain_*.py`）**：
   - 必须覆盖：DAG 环路/自依赖/非法前置/无效 `source_chunk_ids`；
   - 必须覆盖：覆盖≠掌握、受助答对≠独立掌握、`ungraded` 零副作用、`diagnostic`/`socratic` 不污染量化分、`concept` 缺独立应用成功不通关、0.55/0.85 封顶；
   - **组合冲突与终态矩阵测试**：同时满足 `consecutive_explains >= 2` 且 `consecutive_failures >= 2`（验证补救讲解生效不死锁）、冷启动摸底后不重复摸底、费曼通过后转向 `POP_QUIZ`、所有剩余节点均暂缓绝不判 `course_completed`、最后一个节点达标后终态正确、以及数学不变量断言（所有 `idle` 组合下 `allowed_actions` 非空且 `recommended_action in allowed_actions`）。

---

## 3. 禁止事项

- `backend/app/domain/` 内严禁导入 `fastapi`、`aiosqlite`、`openai` 等 IO/框架依赖。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
