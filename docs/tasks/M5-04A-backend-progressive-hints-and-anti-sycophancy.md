# 工单 M5-04A：模块 04 教学规划（后端）— 三阶渐进提示阶梯 + 反迎合护栏

- **所属阶段**：Phase 5（第 4 个模块 · 04 教学规划，纯后端先行，零前端改动；本工单验收后再签发 `M5-04B` 前端）
- **负责方**：后端 Codex（执行官）
- **前置依赖**：`M5-03A` 已验收提交（`50e4351`）；详细设计见 [docs/architecture-v5.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/architecture-v5.md) 第 5 节
- **核心目标**：
  1. 将测验服务端提示 `/api/v1/quizzes/{quiz_id}/hint` 升级为 **3 阶渐进提示阶梯**（Level 1 轻点拨 → Level 2 核心线索 → Level 3 分步拆解），支持顺序进阶与同阶连点幂等，三阶全程绝不泄底、绝不重复前阶；
  2. 在规划器、执行器与评审器落地 **反迎合护栏（Anti-Sycophancy Guardrails）**，杜绝对错误/含糊作答或未经验证的自述理解进行盲目赞美与附和。

---

## 1. 严守红线（交付否决项）

1. **三阶绝不泄底**：无论 Level 1 / 2 / 3，提示文本均须通过 `_safe_hint`（拦截答案、正确选项文本、量规、解析、`distractor_misconceptions` 标签/诊断及 `_PRIVATE` 敏感词）且严禁重复已有提示；LLM 提示请求上下文中**绝不传入 `expected_answer`、`accepted_answers`、`rubric`、`rubric_criteria`、`explanation` 或 `distractor_misconceptions`**。
2. **受助边界与防跳阶幂等**：
   - 使用任意一阶提示均置 `assistance_used = True`（答对仍只推进 `practiced_assisted`，绝不计入独立掌握或 SRS）；
   - 未启用提示前（`assistance_used == False`），`to_public()` 必须投影 `hint_text=None`、`hints_given=[]`；
   - 并发/重复请求同一 `level`（或无 `body` 重复调用）必须幂等返回已有提示且**零额外 LLM 调用**；跨阶跳级请求（如当前 0 阶直接求 `level=2` 或 `level=3`）返回 HTTP `409`。
3. **短事务铁律**：提示 LLM 生成必须在 `self._hint_locks[quiz_id]` 锁内、**SQLite 事务外**执行，严禁持有数据库写锁等待模型返回。
4. **纯后端范围**：不修改 `frontend/` 下任何文件；公开 DTO 仅做向后兼容增量扩展。

---

## 2. 具体实现范围与文件清单

### 2.1 数据模型与迁移（`models.py`、`009_phase5_progressive_hints.sql`、`migrations.py`、`quiz_repo.py`）
- **`backend/app/domain/models.py`**：
  - 在 `_QuizFields`（被 `QuizCardPublic` 与 `QuizContract` 共同继承）保留 `hint_text: str | None = None`，新增：
    - `hints_given: list[str] = Field(default_factory=list)`
    - `max_hints: int = Field(default=3, ge=1, le=3)`
  - 在 `QuizContract.to_public()` 中：当 `not self.assistance_used` 时同时将 `data["hint_text"] = None` 且 `data["hints_given"] = []`。
- **`backend/app/storage/009_phase5_progressive_hints.sql`**（新文件）与 **`backend/app/storage/migrations.py`**：
  - 迁移语句：`ALTER TABLE quiz_interactions ADD COLUMN hints_given_json TEXT NOT NULL DEFAULT '[]';`
  - 注册至 `_MIGRATIONS` 末尾（版本升至 `9`），并同步更新既有迁移版本号断言（`8 -> 9`）。
- **`backend/app/storage/quiz_repo.py`**：
  - `insert_quiz` 持久化 `hints_given_json`；
  - `read_quiz` 解析 `hints_given_json`：若 `hints_given` 为空但 `row["assistance_used"]` 为真且 `row["hint_text"]` 非空（兼容历史 V8 旧库记录），自动补全 `hints_given = [row["hint_text"]]`；
  - 新增/升级 `append_hint(quiz_id: str, hint_text: str, *, expected_level: int) -> list[str]`（并保留 `mark_hint_used(quiz_id, hint_text)` 兼容既有调用）：
    - 在短写事务内重新读取 `item = await read_quiz(conn, quiz_id)`；
    - 若 `len(current_hints) >= expected_level`：直接幂等返回 `current_hints`；
    - 若 `item.quiz.status != "awaiting_input"`：抛 `QuizConflict("该题已提交，无法再使用提示")`；
    - 若 `expected_level != len(current_hints) + 1` 或 `expected_level > item.quiz.max_hints`：抛 `QuizConflict("请按顺序逐级获取提示")`；
    - 写入更新后的 `hints_given_json`、`hint_text = hint_text`、`assistance_used = 1`；
    - 行为证据：`expected_level == 1` 且此前 `not item.quiz.assistance_used` 时写 `{"event": "hint_used", "hint_level": 1}`；`expected_level >= 2` 时写 `{"event": "hint_escalated", "hint_level": expected_level}`。

### 2.2 三阶提示接口与生成逻辑（`backend/app/api/quizzes.py`、`backend/app/engine/evaluator.py`）
- **`backend/app/api/quizzes.py`**：
  - 新增可选请求体 `QuizHintRequest(Model)`: `level: int | None = Field(default=None, ge=1, le=3)`；
  - `POST /{quiz_id}/hint` 签名更新为 `request_quiz_hint(quiz_id: str, request: Request, body: QuizHintRequest | None = None) -> QuizHint`，传 `level=body.level if body else None` 给 `evaluator.provide_quiz_hint(quiz_id, level=...)`。
- **`backend/app/engine/evaluator.py`**：
  - `QuizHint` 扩展为：
    ```python
    class QuizHint(Model):
        quiz_id: str
        hint_text: str
        assistance_used: Literal[True] = True
        hint_level: int = Field(ge=1, le=3)
        max_hints: int = Field(default=3, ge=1, le=3)
        hints_given: list[str] = Field(default_factory=list)
        has_more_hints: bool = False
    ```
  - `_safe_hint(quiz: QuizContract, text: str, *, prior_hints: Sequence[str] = ()) -> None`：
    - 保留全部防泄露校验（空白、`_PRIVATE`、`_contains_private_text(..., hint=True)`、干扰项标签与诊断）；
    - 新增去重校验：将 `text` 与 `prior_hints` 规范化空白/大小写比对，若完全重复已有提示则抛出 `ValueError("新提示不能与已给提示重复，请进一步推进思考深度")`。
  - `provide_quiz_hint(self, quiz_id: str, *, level: int | None = None) -> QuizHint` / `_hint(...)`：
    - 读取当前 `quiz = await self.repo.get_quiz(quiz_id)` 与已有列表 `given = list(quiz.hints_given)`（若 `quiz.assistance_used and quiz.hint_text and not given`，兜底 `given = [quiz.hint_text]`）；
    - **幂等分支**：
      - 当 `level is None` 且 `len(given) >= 1`（或 `level is not None and level <= len(given)`）：对 `given[-1]` 过 `_safe_hint(quiz, given[-1])` 后直接返回现有 `QuizHint`（零 LLM 调用）；
    - **状态与顺序检查**：
      - `quiz.status != "awaiting_input"` → 抛 `QuizConflict("该题已提交")`；
      - `target_level = 1 if level is None else level`；
      - `if target_level > quiz.max_hints` 或 `target_level != len(given) + 1` → 抛 `QuizConflict("请按顺序逐级获取提示")`；
    - **生成新阶梯提示（事务外）**：
      - 若 `target_level == 1` 且 DB 中已有预存 `quiz.hint_text`（且 `not quiz.assistance_used`）：校验 `_safe_hint(quiz, quiz.hint_text)` 后直接采用为第 1 阶（保持旧测试预存提示行为）；
      - 否则调用 `self.client.complete_json(...)`，按 `target_level` 选用差异化阶梯系统指令（1 轻点拨 / 2 核心线索 / 3 分步拆解），用户负载包含 `_question(quiz)`、`hint_level=target_level`、`previous_hints=given`（严禁包含任何答案/量规/解析/干扰项字段！），`domain_validator=lambda obj: _safe_hint(quiz, obj.hint_text, prior_hints=given)`；
    - 调用 `persisted = await self.repo.append_hint(quiz_id, text, expected_level=target_level)` 并返回 `QuizHint(quiz_id=quiz_id, hint_text=persisted[-1], hint_level=len(persisted), max_hints=quiz.max_hints, hints_given=persisted, has_more_hints=len(persisted) < quiz.max_hints)`。
  - 注意：`test_closed_loop_api.py` 等既有断言若对 `/hint` 响应做了整字典相等判断，请同步补充新字段（`hint_level`, `max_hints`, `hints_given`, `has_more_hints`）。

### 2.3 反迎合护栏（`prompts.py`、`planner.py`、`executor.py`、`evaluator.py`）
- **`backend/app/engine/prompts.py`**：
  - `BASE` 追加反迎合铁律：严禁对错误、含糊或未经独立检验的作答使用空洞赞美（如「非常棒」「说得很有道理」「你已经掌握了」）；当学生质疑教材结论或坚持错误前提时，仅平静认可其追问态度，随即依据教材与反例温和而明确地指出分歧，绝不迁就修改正确结论。
  - `BRANCH` 追加：若学生提问隐含错误前提，温和而明确地澄清前提，绝不附和。
- **`backend/app/engine/planner.py`**（`align_plan`）：
  - `CLAIM_UNDERSTOOD`（`mode == "teach"`）：设置明确 `override_guidance = "学生自称理解但尚未经过独立检验，严禁夸赞其「已经掌握」，请温和自然地发起本轮简短检验确认理解。"`；
  - `READY_TO_ADVANCE`（未达标）：将引导语中的“先肯定学生的信心”收紧为反迎合表述（如 `"学生希望推进但尚未达到掌握标准，严禁迎合或夸赞其「已经掌握」，平静说明通过简短检验即可进入下一节，也可点击「暂缓跳过」，随后执行本轮检验。"`）。
- **`backend/app/engine/executor.py`**（`execution_messages`）：
  - 当 `mode == "teach"` 且 `(context.get("last_feedback") or {}).get("verdict") in ("incorrect", "partial")` 时，在 `instruction` 追加确定性反迎合指令：`"\n学生上一轮作答存在错误或遗漏，严禁空洞夸赞或附和错误前提，须温和而明确地直指具体偏差后再引导。"`。
- **`backend/app/engine/evaluator.py`**（`_REVIEW`）：
  - 追加反迎合评审规则：`对 incorrect 或 partial 作答禁止使用「很好」「非常棒」「思路完全正确」等迎合式赞美，温和直指具体偏差与改进方向。`

### 2.4 单元测试新增（`backend/tests/test_progressive_hints_and_anti_sycophancy.py`）
请新增独立测试文件覆盖：
1. **迁移 009 无损升级与旧题兼容**：从 V8 升级至 V9，`hints_given_json` 默认 `'[]'`；历史 `assistance_used=1` + `hint_text="旧提示"` 记录通过 `read_quiz` 自动还原 `hints_given == ["旧提示"]`；
2. **三阶渐进提示完整流程（1 → 2 → 3）**：
   - 依次调用 `level=1`、`level=2`、`level=3`，返回 `hint_level` 依次为 `1, 2, 3`，`has_more_hints` 为 `True, True, False`，`hints_given` 长度递增，`hint_text == hints_given[-1]`；
   - 第 2/3 阶模型请求体包含 `previous_hints` 且绝不含 `expected_answer`/`rubric`/`rubric_criteria`/`distractor_misconceptions`；
   - 行为证据仅在第 1 阶写 1 条 `hint_used`，第 2/3 阶写 `hint_escalated`；
3. **幂等、并发防连点、顺序护栏与终态冲突**：
   - 同阶并发双击 `gather(provide_quiz_hint(q, level=2), provide_quiz_hint(q, level=2))` 仅调用 1 次 LLM 且不跳到第 3 阶；
   - 无 body 重复调用 `/hint` 保持与旧行为一致的幂等性；
   - 跳过第 1 阶直接请求 `level=2` 或跳过第 2 阶请求 `level=3` 返回 `409`；`level=4` 返回 `422`；
   - 已提交题请求下一阶返回 `409`，未启用提示前 `to_public()` / `/messages` 隐藏预存 `hint_text` 且 `hints_given == []`；
4. **防泄底与防重复**：第 2/3 阶生成文本若重复前阶或泄露答案/干扰项诊断，被 `_safe_hint` 拦截并触发单次纠错重试；
5. **受助边界不破**：连续用满 3 阶提示后答对，依然只推进 `practiced_assisted`，`mastery_score == 0`、`independent_attempts == 0`、不触发 SRS；
6. **反迎合护栏单元测试**：
   - `align_plan` 处理 `CLAIM_UNDERSTOOD` 与未达标 `READY_TO_ADVANCE` 时输出明确反迎合 `override_guidance`；
   - `execution_messages` 在 `last_feedback.verdict` 为 `incorrect` / `partial` 时自动注入反迎合指令，在 `correct` 或无 `last_feedback` 时不误注入；
   - `prompts.BASE`、`prompts.BRANCH` 与 `evaluator._REVIEW` 包含明确反迎合条款。

---

## 3. 交付前必跑校验清单

请在 `backend/` 目录下运行并确保全绿：
1. `uv run ruff check .`
2. `uv run pytest`（全量离线通过，零外网调用）

交付完成后**不要提交 Git**，汇报改动文件、新增测试与校验结果即可，随后由指挥官开展独立 Code Review 及真实 `deepseek-flash` 三阶渐进提示与反迎合对抗实测；验收通过后再签发对应前端工单 `M5-04B`。
