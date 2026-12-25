# 工单 M1-01：领域核心（DAG 校验 / 掌握度状态机 / Layer-1 确定性护栏 / Tier-1 判题器）

- **所属阶段**：Phase 1（六大模块闭环 — 纯 Python 领域大脑）
- **前置依赖**：`M0-01`
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`
- **参考源码指针（只读借鉴，按需精简移植，勿整文件照抄）**：
  - `references/DeepTutor/deeptutor/learning/models.py`
  - `references/DeepTutor/deeptutor/learning/objective_relations.py`
  - `references/DeepTutor/deeptutor/learning/mastery.py`
  - `references/DeepTutor/deeptutor/learning/grading.py`

---

## 1. 任务目标

实现 100% 纯 Python、零外部框架、零 LLM 依赖的领域核心层 `backend/app/domain/`，把「前置依赖 DAG 校验」「已学覆盖 vs 真实掌握状态机」「Layer-1 确定性教学护栏」「Tier-1 确定性判题」做成坚如磐石且测试全覆盖的核心模块。

---

## 2. 具体交付清单

1. **`backend/app/domain/models.py`**：
   - 严格按 `docs/architecture.md` 定义 Pydantic v2 领域模型与枚举：`KnowledgeType`, `LearningStage`, `ConfidenceLevel`, `TeachingAction`, `VisualMode`, `ErrorType`, `Verdict`, `EvidenceType`, `KnowledgePoint`, `LearningModule`, `MasteryPath`, `MisconceptionItem`, `KPState`, `PedagogicalDecision`, `PolicyConstraints`, `QuizOption`, `QuizCardPublic`（不含答案）, `QuizContract`（服务端含答案）, `PathNodeAnnotation`。
2. **`backend/app/domain/dag.py`**：
   - `validate_mastery_path_dag(modules: list[LearningModule]) -> None`：校验 KP ID 唯一性、所有 `prerequisite_ids` 均存在、禁止自依赖、**DFS 环路检测**（发现环路抛出可读 `DAGValidationError`）。
   - `topological_order(modules)` 与 `compute_path_annotations(modules, kp_states, current_kp_id) -> dict[str, PathNodeAnnotation]`：结合掌握状态与前置依赖，自动为每个节点标注 `mastered` / `in_progress` / `recommended_prereq` / `ready` / `deferred` / `blocked_by_prereq`。
   - `find_unmastered_prerequisites(kp_id, modules, kp_states) -> list[str]`：为 Layer-1 护栏和未来前置回溯提供直接查询。
3. **`backend/app/domain/mastery.py`**：
   - 实现 `compute_quantitative_mastery(attempts: list[AttemptRecord]) -> tuple[float, ConfidenceLevel]`：严格执行近 5 次**独立且非 ungraded**作答加权 `[0.50, 0.70, 0.85, 0.95, 1.00]` 与低置信度封顶（1次≤0.55、2次≤0.85）。
   - 实现 `is_kp_mastered(kp: KnowledgePoint, state: KPState) -> bool`：严格按 `KnowledgeType` 通关门槛判定。
   - 实现状态更新纯函数：`apply_exposure_update(state)`（只推进到 `covered`，绝不提升掌握度）、`apply_evaluation_update(kp, state, recent_attempts, verdict, is_independent, is_qualitative, misconception)`（正确区分 `practiced_assisted` / `practiced_independent` / `mastered`，维护 `consecutive_failures`、`consecutive_explains`、活跃误解增删）。
4. **`backend/app/domain/policy.py`**：
   - 实现 `compute_policy_constraints(kp, state, prereq_states, has_pending_quiz, teaching_preference="teach_first") -> PolicyConstraints`。
   - 完整落实 `docs/architecture.md` 第 3.4 节的全部 6 条 Layer-1 护栏规则（未达标禁推、达标必推、连讲2轮禁讲、连错2次兜底+未掌握前置触发 `REMEDIATE_PREREQ`、冷启动首轮策略、8轮防死循环熔断）。
   - 实现 `select_next_kp(modules, kp_states, current_kp_id) -> str | None`：推进下一节点时优先尊重前置依赖已就绪的未掌握节点（跳过已 `mastered` 与 `deferred`）。
5. **`backend/app/domain/grading.py`**：
   - 实现 Tier-1 确定性判题 `deterministic_grade(contract: QuizContract, user_answer: str) -> GradeResult | None`：
     - 支持单选题（大小写/括号/选项前缀容错，如 `"A"`、`"a."`、`"选A"` 或完整选项文本匹配）；
     - 支持数值题（参考 `DeepTutor/grading.py` 的 `numeric_equivalent` 思想：支持分数、小数、百分数、科学计数法、相对/绝对容差）；
     - 开放题/费曼复述或歧义输入返回 `None`（交由 Tier-2 LLM 语义评审，宁可不误判也不瞎判）。
6. **高覆盖率单元测试（`backend/tests/test_domain_*.py`）**：
   - 覆盖 DAG 环路/自依赖/缺失引用/路径标注；
   - 覆盖“讲完≠掌握”、“受助做对≠独立掌握”、“1次做对封顶0.55”、“2次独立正确才达标”、“concept 类无质性验证不得通关”；
   - 覆盖 Layer-1 全部 6 条护栏边界条件；
   - 覆盖单选题与数值等价判题边界用例。

---

## 3. 禁止事项

- `backend/app/domain/` 内**严禁**导入 FastAPI、aiosqlite 或 OpenAI SDK，必须保持 100% 纯 Python 无副作用逻辑。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
