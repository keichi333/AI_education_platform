# 工单 M5-03A：模块 06 学习评价 — 错因驱动选择题干扰项（0 延迟确定性误解诊断）

- **所属阶段**：Phase 5（第 3 个模块 · 06 学习评价，纯后端工单，零前端改动）
- **负责方**：后端 Codex（执行官）
- **前置依赖**：`M5-02A` 已验收提交（`9b49166`）；详细设计见 [docs/architecture-v5.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/architecture-v5.md) 第 4 节
- **核心目标**：为单选题（`single_choice`）引入服务端私有 `distractor_misconceptions` 错因映射契约；出题阶段强约束每个干扰项对应真实学习误区，判题阶段保持 Tier-1 **0ms 纯确定性判题（零额外 LLM 调用）**，选错即刻命中具体 `error_type`、`misconception_tag` 与靶向 `feedback_md`，自动写入 `kp_states.active_misconceptions`、`learning_evidence` 与 `M5-02A` 情景记忆（`memory_entries`），驱动下一轮讲解纠偏与 `quiz_targeting` 靶向变式出题。

---

## 1. 严守红线（交付否决项）

1. **私有错因零泄露**：`distractor_misconceptions` 仅存在于服务端 `QuizContract`、`QuizDraft` 与 SQLite `quiz_interactions.distractor_misconceptions_json`，**绝不出现在 `_QuizFields`、`QuizCardPublic`、SSE `content_block`、`/messages` 快照、`/hint` 上下文或 `/export` 导出中**；未提交测验判前绝不暴露任何 `error_type`/`feedback_md`/误解标签，判后仅通过标准 `feedback_md` 与 `error_type` 展示被选中的那一项诊断，未选干扰项永不下发。
2. **零额外判题延迟（Tier-1 确定性）**：单选题命中有效错误选项时，**严禁调用 LLM `_review`**，由 `deterministic_grade` 直接完成 0ms 错因诊断；同时历史旧题（`distractor_misconceptions == {}`）必须 100% 无损兼容。
3. **不破坏掌握度与短事务铁律**：选错（含受助后选错）严禁虚假推进掌握度或污染 SRS；若 `evaluator.py` 为命中误解计算情景记忆向量，仍必须在进入 `self.repo.db.write()` 之前完成。
4. **纯后端范围**：不修改 `frontend/` 下任何文件，不改变既有公开 DTO 字段结构。

---

## 2. 具体实现范围与文件清单

### 2.1 私有模型与敏感词保护（`backend/app/domain/models.py`、`backend/app/engine/memory_compressor.py`）
- 在 `backend/app/domain/models.py` 新增：
  ```python
  class DistractorDiagnosis(Model):
      misconception_tag: Identifier = Field(max_length=80)
      error_type: ErrorType = ErrorType.STRUCTURAL
      diagnosis: Identifier = Field(max_length=240)
  ```
- 在 `QuizContract` 新增私有字段（**绝不加到 `_QuizFields` 或 `QuizCardPublic`**）：
  - `distractor_misconceptions: dict[str, DistractorDiagnosis] = Field(default_factory=dict)`
- 验证 `QuizContract.to_public()` 自动排除 `distractor_misconceptions`（因 `include=set(fields)` 仅含 `QuizCardPublic` 或 `_QuizFields` 字段）。
- 在 `backend/app/engine/memory_compressor.py` 的 `_PRIVATE` 正则补充 `distractor_misconceptions`。

### 2.2 迁移 `008_phase5_distractor_misconceptions.sql` 与 `quiz_repo.py`
- 新增 `backend/app/storage/008_phase5_distractor_misconceptions.sql`：
  ```sql
  ALTER TABLE quiz_interactions ADD COLUMN distractor_misconceptions_json TEXT NOT NULL DEFAULT '{}';
  ```
- 在 `backend/app/storage/migrations.py` 的 `_MIGRATIONS` 末尾追加 `"008_phase5_distractor_misconceptions.sql"`（版本升至 `8`），并同步更新既有迁移版本号断言测试（`7 -> 8`）。
- 更新 `backend/app/storage/quiz_repo.py`：
  - `insert_quiz` 写入 `distractor_misconceptions_json`（`json.dumps({k: v.model_dump() for k, v in contract.distractor_misconceptions.items()}, ensure_ascii=False)`）；
  - `read_quiz` 从 `row["distractor_misconceptions_json"]` 解析并传入 `QuizContract(..., distractor_misconceptions=json.loads(row["distractor_misconceptions_json"] or "{}"))`。

### 2.3 出题 Prompt 与领域强校验（`backend/app/engine/prompts.py`、`backend/app/engine/executor.py`）
- **`backend/app/engine/prompts.py`**（`ACTIONS[A.POP_QUIZ]`）：
  - 明确要求 `question_type == "single_choice"` 时，每个错误选项须对应一个真实学习误区而非随意凑数，并在 JSON 中提供 `distractor_misconceptions`，键为每个错误选项键，值为 `{"misconception_tag":"简洁误解标签","error_type":"structural|deviation|application|metacognitive","diagnosis":"1-2句直指该选项误区的诊断反馈，不泄露答案与量规"}`；非单选题设为 `{}`。
- **`backend/app/engine/executor.py`**：
  - `QuizDraft` 新增 `distractor_misconceptions: dict[str, DistractorDiagnosis] = Field(default_factory=dict)`；
  - 在 `validate_quiz(quiz: QuizContract)` 中增加校验：
    - 当 `quiz.question_type == QuestionType.SINGLE_CHOICE`：
      1. 计算错误选项集合 `wrong_keys = {o.key for o in quiz.options if o.key != quiz.expected_answer}`；校验 `set(quiz.distractor_misconceptions) == wrong_keys`（缺漏、多余、或误把 `expected_answer` 放进映射均抛出明确 `ValueError` 供 `complete_json` 单次纠错）；
      2. 对每条 `DistractorDiagnosis`，调用 `_contains_private_text(quiz, diag.diagnosis)` 与 `_contains_private_text(quiz, diag.misconception_tag)`（从 `evaluator.py` 复用），命中私密泄露（答案/量规/解析）抛出 `ValueError`；
      3. 校验题面防泄底：每个 `option.text` 不得出现 `（错误）`/`(错误)`/`（误区）`/`(误区)`/`干扰项` 等标注，也不得直接照抄长度 `>= 4` 的 `misconception_tag` 原文；
    - 当 `quiz.question_type != QuestionType.SINGLE_CHOICE`：
      - 若 `quiz.distractor_misconceptions` 非空，抛出 `ValueError("非单选题不能包含干扰项错因映射")`。
  - 注意：既有离线测试中凡是向 `generate_quiz` / `validate_quiz` 注入 mock `single_choice` `QuizDraft` JSON 的用例，请按新契约同步补齐 `distractor_misconceptions`；而测试旧数据向后兼容的用例应继续保留 `{}` 验证。

### 2.4 Tier-1 确定性错因诊断与纵深防御（`backend/app/domain/grading.py`、`backend/app/engine/evaluator.py`）
- **`backend/app/domain/grading.py`**（`deterministic_grade`）：
  - 当 `contract.question_type == QuestionType.SINGLE_CHOICE` 且 `not correct`：
    - 按大小写无关查找 `diag = next((v for k, v in contract.distractor_misconceptions.items() if k.upper() == given.upper()), None)`；
    - 若命中 `diag`，返回的 `GradeResult` 直接填充：
      - `verdict=Verdict.INCORRECT`
      - `error_type=diag.error_type`
      - `misconception_tag=diag.misconception_tag`
      - `feedback_md=diag.diagnosis`
      - `criteria_results=[...]`（保持现有 `missed` 列表）；
    - 若未命中（如迁移前旧题 `{}`），保持现有默认（`error_type=None, misconception_tag=None, feedback_md=""`）。
  - 答对时（`correct=True`）绝不填充 `error_type` / `misconception_tag` / `feedback_md`。
- **`backend/app/engine/evaluator.py`**：
  - 在 `_evaluate` 拿到 Tier-1 `deterministic_grade` 结果后（`grade is not None`），复用纵深防泄露检查：若 `grade.feedback_md` 或 `grade.misconception_tag` 意外命中 `_contains_private_text(item.quiz, ...)`，安全清空对应字段（与 `_review` 对齐）；
  - 确认 Tier-1 选错命中 `misconception_tag` 后，既存 `_commit` / `_apply_grade` 路径会：
    1. 零 LLM 调用；
    2. 在写事务外调用 `safe_embed` 并将误解写入 `memory_entries`（与 `M5-02A` 联动）；
    3. 写入 `kp_states.active_misconceptions` 与 `learning_evidence`（含 `error_type`），同步更新 `LearnerDiagnosticsPublic` 与长期档案错因分布；
    4. 下一轮 `build_turn_context` 的 `quiz_targeting` 自动带出该 `active_misconceptions` 与 `recent_error_type`。

### 2.5 单元测试新增（`backend/tests/test_distractor_misconceptions.py`）
请新增独立测试文件覆盖：
1. **迁移 008 无损升级**：从 V7 升级至 V8，已有 `quiz_interactions` 保留原值且 `distractor_misconceptions_json == '{}'`，旧题 `read_quiz` 与 `deterministic_grade` 零报错兼容；
2. **`validate_quiz` 强校验正反例**：
   - 合法单选完整映射通过；
   - 缺少某个错误选项、包含 `expected_answer`、包含不存在的键、非单选带非空映射、`diagnosis` 泄露正确答案（如 `"答案是 A"`）或 `rubric`、`option.text` 含 `misconception_tag` 或 `（误区）` 全部被拒；
3. **Tier-1 0ms 诊断 + 零 LLM 调用**：
   - 提交错误选项 `B`（含大小写 `"b"` 与选项全文匹配），验证 `llm_client` 零调用，返回 `verdict=incorrect`、`error_type`、`feedback_md == diag.diagnosis`；
   - 提交正确选项 `A`，验证 `error_type is None`、`feedback_md == ""` 且不写入误解；
4. **隐私防泄露边界**：
   - 判前 `to_public()`、`/messages` 快照、`/hint` 请求体均不含 `distractor_misconceptions`、`error_type`、`feedback_md` 或误解标签；
   - 判后 `QuizResult.quiz` 仅暴露命中选项的 `feedback_md` 与 `error_type`，绝不暴露 `distractor_misconceptions` 及其他未选选项的误解标签；
   - `_PRIVATE` 拦截 `distractor_misconceptions` 字符串；
5. **端到端闭环联动（含 M5-02A 记忆与下轮 `quiz_targeting` + 受助边界）**：
   - 选错干扰项 `B` 后：`kp_states.active_misconceptions` 写入对应 `MisconceptionItem`、`memory_entries` 写入并向量化该误解（在写事务外）、`diagnostics.error_distribution` 计数 `+1`、下一轮 `build_turn_context` 的 `quiz_targeting` 精准包含 `active_misconceptions` 与 `recent_error_type`；
   - 选错复发（另一道题再次命中同一 `misconception_tag`）时 `memory_entries.reoccurred_count` 正确递增；
   - 使用 `/hint` 后选错：仍记录误解诊断与 `feedback_md`，但 `independent_attempts` 不增、不污染 SRS。

---

## 3. 交付前必跑校验清单

请在 `backend/` 目录下运行并确保全绿：
1. `uv run ruff check .`
2. `uv run pytest`（全量离线通过，零外网调用）

交付完成后**不要提交 Git**，汇报改动文件、新增测试与校验结果即可，随后由指挥官开展独立 Code Review 及真实 `deepseek-flash` 错因干扰项出题与 0ms 判题闭环实测。
