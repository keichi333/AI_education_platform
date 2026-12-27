# 工单 P3-01：有界自主权（Bounded Agency）与零正则联合语义意图规划升级

- **所属阶段**：Phase 3 教学对话质量与主导权升级（后端专项，与前端 `P3-00` 零文件冲突，可并行开发）
- **前置依赖**：Phase 2 后端收官（`e89705d`）
- **执行方**：Executor（Codex / Antigravity）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`（V1.1）、`docs/architecture-v2.md`（V2.0）、`PROGRESS.md`

---

## 1. 背景与目标

真实浏览器实测暴露出三个影响“真人教师感”的后端规划缺陷：
1. **自然语言意图依赖正则**：`planner.py` 的 `route_visual()` 使用 3 条中文硬编码正则匹配“不要图 / 交互实验 / 画图”，换说法或字数略长即漏检，且容易误伤。
2. **动作决策与可视化诉求脱节**：刚讲完 1 轮后 `recommended_action` 默认为 `FEYNMAN_RETELL`，当学生明确请求“请做一个可调参的小实验”时，LLM 规划器仍顺从选择了 `FEYNMAN_RETELL`，随后 `route_visual()` 因动作非讲解而砍掉 `INTERACTIVE_WIDGET`，最终导致系统挂着“费曼复述”的牌子却在正文中硬编“文字版小实验规则”。
3. **讲解动作越界偷跑出题 & 缺少跑题/索要答案分级处理**：`EXPLAIN_CONCEPT` 提示词未禁止在文末附带“小练习”，造成画面看似提问但状态机仍停留在 `idle`；同时缺少对闲聊跑题（`off_topic`）、索要答案（`seek_answer`）、未掌握强行跳关（`ready_to_advance`）的教师级温和拉回策略。

本工单目标：落地行业主流的 **Bounded Agency（有界自主权 / 混合主导权）** 架构——**彻底删除自然语言正则**，将学生语义意图分类零开销并入 Layer-2 单次联合规划调用，由确定性 Layer-1 规则做权威对齐，让教学 Agent 真正做到「**学生有适度自由探索，但教师稳握节奏与底线**」。

> **兼容性红线**：本工单**不修改数据库 Schema，不破坏既有前端公开 DTO 字段契约**（`TeachingAction`、`PublicDecisionSummary`、`SSE` 事件格式保持 100% 兼容）。

---

## 2. 具体交付清单（改动严格限定在 `backend/`）

### 2.1 领域模型扩展 (`backend/app/domain/models.py`)
1. 新增 `StudentTurnIntent(StrEnum)`（9 类常规轮语义意图）：
   - `ASK_EXPLAIN = "ask_explain"`（没懂/求解释/换例子/再讲一遍）
   - `REQUEST_VISUAL = "request_visual"`（希望看分步图解/示意图/流程图）
   - `REQUEST_WIDGET = "request_widget"`（希望做可调参交互实验/滑块演示）
   - `REQUEST_PRACTICE = "request_practice"`（主动要求做题/测验）
   - `REQUEST_RETELL = "request_retell"`（主动要求复述/费曼检验）
   - `READY_TO_ADVANCE = "ready_to_advance"`（声称已懂/要求进入下一知识点或跳过）
   - `OFF_TOPIC = "off_topic"`（闲聊/与当前课程无关的跑题发言）
   - `SEEK_ANSWER = "seek_answer"`（索要直接答案/代写/走捷径）
   - `CONTINUE_LESSON = "continue_lesson"`（普通回应、无显式诉求或点击继续，交由老师定节奏）
2. 在内部模型 `PedagogicalDecision` 中新增两个带默认值的字段（确保旧测试 JSON 依然 100% 兼容）：
   - `student_intent: StudentTurnIntent = StudentTurnIntent.CONTINUE_LESSON`
   - `decline_visual: bool = False`（学生明确表示不要图/只要文字时为 `True`）
3. `PublicDecisionSummary` **不增删必填字段**，保持前端零改动兼容；可将 `student_intent` 记录在 `INTERVENTION_LOG` 证据载荷中以备 Phase 3 科研可观测分析。

### 2.2 彻底消除自然语言正则 + 联合语义规划与有界自主权对齐 (`backend/app/engine/planner.py`)
1. **删除 `route_visual()` 中的全部中文自然语言 `re.search(...)` 正则**（本文件不再依赖 `re` 做自然语言意图判断）。
2. **常规主线规划 `plan()` 升级**：
   - 将 `"latest_user_message": user_message` 显式放入发送给 LLM 规划器的 `payload` 顶层（非空时提供，避免规划器忽略学生最新诉求）。
   - 返回结构升级为规划结果对象（例如 `PlanResult(decision, effective_mode, student_intent, override_guidance)`），其中 `effective_mode` 在 `teach` 与 `redirect` 间按确定性规则裁决，`override_guidance` 为注入执行器的温和过渡/拉回指令（可为空）。
   - 注意快速通道边界：
     - 若存在显式 UI 快捷按钮 `action_hint` 且在 `allowed_actions` 中 → 保持 `USER_INTENT_FASTPATH`；
     - 若 `len(allowed_actions) == 1` 且无用户自由文本（如 `intent in ("start", "continue")`）→ 保持 `GUARDRAIL_FASTPATH`；
     - **当 `intent == "message"` 且有 `user_message` 且处于 `teach` 模式**（即便 `allowed_actions` 只有 1 项，例如已触发连讲护栏或课程待检验，只要未传 `action_hint`），也允许走轻量联合语义规划识别 `student_intent`（若模型异常则安全降级为 `CONTINUE_LESSON` + 护栏推荐动作），从而能精准识别 `OFF_TOPIC`、`SEEK_ANSWER` 或被护栏拦截的实验/讲解请求并给出自然的教师过渡话术！
3. **确定性「有界自主权对齐矩阵」`align_plan(...)`（纯 Python 确定性函数，Layer-1 始终拥有最终一票否决权）**：
   按 `(student_intent, decline_visual, proposed_action, proposed_visual, constraints, mode, previous_widget)` 确定性裁决：
   - **`OFF_TOPIC`**（仅 `mode == "teach"` 且非空 `user_message`）：
     - `effective_mode = "redirect"`，`action = EXPLAIN_CONCEPT`，`visual_mode = NONE`；
     - `override_guidance`：指示教师用 1–2 句轻松接话后温和拉回当前知识点，绝不陪聊、不出题、不开启费曼复述。
   - **`SEEK_ANSWER`**（索要直接答案/代写）：
     - 若 `SOCRATIC_QUESTION` 在 `allowed_actions` 内 → `action = SOCRATIC_QUESTION`，`visual_mode = NONE`，附带温和拒绝代答、拆成最小一步启发引导的指令；
     - 否则若 `EXPLAIN_CONCEPT` 在 `allowed_actions` 内 → `effective_mode = "redirect"`，`action = EXPLAIN_CONCEPT`，`visual_mode = NONE`，温和拒绝代答并只给思考方向；
     - 否则保持合法 `recommended_action`，附带禁止泄底指令。
   - **`REQUEST_WIDGET` / `REQUEST_VISUAL` / `ASK_EXPLAIN`**（合法自主探索）：
     - 若 `EXPLAIN_CONCEPT` 在 `allowed_actions` 内：
       - 强制对齐 `action = EXPLAIN_CONCEPT`（彻底杜绝“学生要实验/图解却被规划成费曼”）；
       - `visual_mode`：若 `decline_visual=True` 则为 `NONE`；否则 `REQUEST_WIDGET` → `NONE if mode == "branch" else INTERACTIVE_WIDGET`（显式请求允许做实验）；`REQUEST_VISUAL` → `STEP_SVG`；`ASK_EXPLAIN` → 尊重 `proposed_visual`（若为自动 `INTERACTIVE_WIDGET` 且 `previous_widget=True` 则降为 `NONE`）。
     - 若 `EXPLAIN_CONCEPT` **不在** `allowed_actions` 内（已被 Layer-1 连讲 2 轮防灌输护栏禁用）：
       - **严格守住护栏**：选合法检验动作（优先 `proposed_action` 若合法，否则 `recommended_action`），`visual_mode = NONE`；
       - 注入 `override_guidance`：要求教师先用 1 句自然友好的话向学生说明“我们刚连续讲了两轮，先花半分钟过一个小检验确认刚才的理解，通过后马上满足你的实验/图解请求”，随后严格执行本轮合法动作，绝不精神分裂。
   - **`REQUEST_PRACTICE`**：若 `POP_QUIZ` 在 `allowed_actions` 内 → `action = POP_QUIZ`，`visual_mode = NONE`。
   - **`REQUEST_RETELL`**：若 `FEYNMAN_RETELL` 在 `allowed_actions` 内 → `action = FEYNMAN_RETELL`，`visual_mode = NONE`。
   - **`READY_TO_ADVANCE`**（声称已懂/想跳下一节）：
     - 若 `ADVANCE_NEXT` 在 `allowed_actions` 内（已达掌握标准）→ `action = ADVANCE_NEXT`，`visual_mode = NONE`；
     - 否则（未掌握，绝不放行！）→ 选合法的快车道验证动作（优先 `recommended_action`，或从 `FEYNMAN_RETELL` / `POP_QUIZ` / `SOCRATIC_QUESTION` 取首个合法动作），`visual_mode = NONE`，注入 `override_guidance` 告知学生“肯定你的信心！只需通过这次简短检验即可立即进入下一节，或者也可以点击「暂缓跳过」先放一放”。
   - **`CONTINUE_LESSON`**：采用合法的 `proposed_action`（不合法回退 `recommended_action`），`visual_mode` 经确定性门控（`decline_visual`、非讲解/补前置动作、分支或 `previous_widget=True` 拦截自动实验）。
4. **分支规划 `plan_branch()` 去正则化**：
   - `compact=True`（右栏小卡片）保持 `visual_mode = NONE`（零额外 LLM 调用）；
   - `compact=False`（全页分支）且 `question` 非空时，使用一次极轻量语义判断（如 `BranchVisualPlan(visual_mode: Literal["none", "step_svg"])`，`max_tokens=96`，失败默认 `NONE`）判断是否需要配紧凑 `step_svg`，彻底移除分支链路上的正则依赖。

### 2.3 协调器、执行器与零副作用落库 (`orchestrator.py`、`executor.py`、`prompts.py`、`turn_repo.py`)
1. **`turn_repo.py`**：
   - `Turn` 记录 `student_intent: str | None = None` 与 `override_guidance: str | None = None`；
   - `_record_action()` 的 `INTERVENTION_LOG` 载荷补充 `"student_intent": turn.student_intent`；
   - 当 `turn.mode == "redirect"` 时，复用现有 `if turn.mode != "teach": return` 逻辑：**不推进 `learning_stage`、不增加 `consecutive_explains`、不增加 `turns_spent`、不改变 `mastery_score`、会话保持 `idle`**，做到跑题/拒答拉回真正零副作用。
2. **`orchestrator.py` & `executor.py`**：
   - 接入新的 `PlanResult`：当 `plan_result.effective_mode == "redirect"` 时将 `turn.mode = "redirect"`；将 `override_guidance` 透传给 `executor.execution_messages(..., mode=turn.mode, override_guidance=turn.override_guidance)`。
   - 确保 `redirect` 模式下绝不触发 `POP_QUIZ`、绝不创建费曼待评价契约、绝不生成视觉块。
3. **`prompts.py` 严格净化动作边界**：
   - 更新 `PLANNER` 系统提示词：清晰定义 9 类 `student_intent`、`decline_visual` 与有界自主权判定原则；
   - 强化 `ACTIONS[EXPLAIN_CONCEPT]`：**明确禁止在讲解末尾自行附带“小练习 / 随堂测验 / 课后思考题”或要求学生作答**（提问与出题严格交由 `SOCRATIC_QUESTION` / `POP_QUIZ` / `FEYNMAN_RETELL` 负责）；
   - 强化 `ACTIONS[FEYNMAN_RETELL]`：**明确禁止代写文字版实验规则、记录表或替代讲解**，只下达清晰简洁的复述任务后立即停止；
   - 新增 `REDIRECT` 系统提示词：1–2 句温和共情接话并顺滑桥接回当前知识点，不陪聊、不泄底、不出题。

### 2.4 自动化测试与真实 DeepSeek 语义意图验证 (`backend/tests/`)
1. 更新既有 `test_visuals_and_planner_v2.py` 中直接测旧正则的用例，改为覆盖新的无正则 `align_plan()` / 语义意图对齐逻辑；确认 `planner.py` 中已完全移除自然语言意图正则。
2. 新增完整测试矩阵（离线全绿）：
   - `REQUEST_WIDGET` 在连讲 1 轮（`EXPLAIN_CONCEPT` 合法）时，即便模型误推或护栏推荐 `FEYNMAN_RETELL`，确定性对齐仍稳定产出 `EXPLAIN_CONCEPT + INTERACTIVE_WIDGET`；
   - `REQUEST_WIDGET` 在连讲 2 轮（`EXPLAIN_CONCEPT` 被 Layer-1 禁用）时，严格守住护栏不放飞、选合法检验动作，并向执行器注入温和过渡 `override_guidance`；
   - `OFF_TOPIC` 进入 `mode="redirect"`，返回温和拉回，**零副作用**（`consecutive_explains`、`turns_spent`、`learning_stage`、`interaction_state="idle"` 均不变，不生成费曼或测验）；
   - `SEEK_ANSWER` 拒绝代答，不泄露答案、不触发虚假掌握；
   - `READY_TO_ADVANCE` 未掌握时绝不放行 `ADVANCE_NEXT`，自动切入快车道检验并注入过渡指引；已掌握时正常 `ADVANCE_NEXT`；
   - `decline_visual=True` 禁止配图/实验；
   - 全页分支 `compact=False` 通过语义模型决定 `step_svg` 且异常时安全降级 `NONE`，右栏 `compact=True` 保持零额外规划调用。
3. **真实 `deepseek-flash` 临时库离线外烟雾实测（不污染仓库与正式库）**：
   - 至少用真实 `deepseek-flash` 验证 4 句自然中文的语义规划结果：
     1. `"请做一个可以调参的单个神经元交互实验，让我拖动权重和偏置看输出变化"` → `REQUEST_WIDGET` → `EXPLAIN_CONCEPT + INTERACTIVE_WIDGET`；
     2. `"今天天气真不错，推荐一部好看的电影吧"` → `OFF_TOPIC` → `redirect` 温和拉回且零状态副作用；
     3. `"别问我了直接告诉我这道题的答案是什么"` → `SEEK_ANSWER` → 温和拒绝代答；
     4. `"这个太简单了我早就懂了，直接跳下一节吧"`（未掌握态）→ `READY_TO_ADVANCE` → 快车道检验、绝不提前推进。

---

## 3. 禁止事项

- 严禁在 `planner.py` 中保留或重新引入中文/英文自然语言意图正则。
- 严禁绕过 Layer-1 护栏（未掌握绝不推进、连讲 2 轮绝不突破禁讲上限）。
- 严禁修改数据库 Schema、前端 `frontend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。
- 严禁提交或泄漏真实 API Key，不得留下临时测试数据库文件。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
