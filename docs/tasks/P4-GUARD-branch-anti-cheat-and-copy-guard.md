# 工单 P4-GUARD：防作弊加固 — 评测期间旁问受限、受助联动与费曼反照抄检测

- **所属阶段**：Phase 4 后续待办（暂缓，按需派发）
- **前置依赖**：`P4-UI`、`P4-SVG`
- **执行方**：Codex（后端为主，前端补 1 条提示文案）
- **必读文档**：根目录 `AGENTS.md`（产品红线第 2、4 条）、`docs/architecture.md`（第 3.1 节）、`docs/architecture-v2.md`（第 5.2、5.3 节）

---

## 1. 背景与任务目标

堵住实测发现的防作弊绕过漏洞：**学生在费曼复述（`awaiting_retell`）或随堂测验（`awaiting_quiz`）期间，在同知识点发起旁问把原题贴进去套取答案，再复制粘贴回主线提交被误判为独立通过**。

通过三道轻量防线彻底闭环，且不破坏非评测期间的自由旁问体验：
1. **防线 1（后端）｜旁问感知主线评测态 + 禁泄底**：主线同 KP 存在未完成测验/费曼复述时，旁问自动切入「评测受限模式」，禁止直接回答主线待考题，并复用 `_safe_hint()` 校验拦截答案/量规泄露；
2. **防线 2（后端 + 前端）｜评测期间同 KP 旁问记受助**：主线同 KP 处于 `awaiting_retell` / `awaiting_quiz` 时，若用户在旁问中发出提问并获得回答，后端原子将该待评测记录标为 `assistance_used = 1`（并记 `behavior_signal(event="branch_assist_during_assessment")`），严守“受助 ≠ 独立掌握 / 质性通关”；前端在评测期间的旁问输入框上方给出克制提示；
3. **防线 3（后端）｜费曼复述反照抄检测**：提交费曼复述时，纯 Python 计算学生回答与本会话同 KP 最近 AI 讲解及旁问回复的字符 n-gram 重合度；若高度雷同（例如长度 ≥ 20 字且 4-gram 覆盖率 ≥ 0.70），直接判 `ungraded` 温和退回，提示“请用自己的话重新组织”，不扣分也不通过。

---

## 2. 具体交付清单

### 2.1 后端 (`backend/`)
1. **`engine/orchestrator.py` & `engine/prompts.py`**：
   - 处理 `turn.thread_id != "main"` 前，短读查询主线是否存在针对同一 `kp_id` 且 `status == "awaiting_input"` 的 `quiz_interactions`；
   - 若存在：
     - 在 `prompts.BRANCH` 追加评测受限指令（仅可澄清单个术语/符号，严禁回答主线待考题或输出可直接照搬的完整结论）；
     - 流式输出前缓冲并经 `_safe_hint(pending, text)` 校验防泄底（超限则降级为保守澄清提示）；
     - 旁问轮次落库短事务内同步将主线同 KP 的 `pending` 置 `assistance_used = 1`（复用 `mark_retell_peeked` / `mark_assisted` 幂等逻辑），并写入 `learning_evidence(behavior_signal, event="branch_assist_during_assessment")`；
     - 在 SSE `state_update` 或响应元数据中同步更新后的状态，确保前端知晓已记受助。
2. **`domain/grading.py` & `engine/evaluator.py`**：
   - 新增纯函数 `detect_verbatim_copy(answer: str, sources: list[str], *, n: int = 4, min_chars: int = 20, threshold: float = 0.70) -> bool`（规范化空白与标点后计算学生回答的字符 n-gram 被 `sources` 覆盖比例）；
   - `Evaluator.evaluate_conversational_response()` 处理 `AssessmentKind.FEYNMAN` 且意图为作答前，先核对是否与本会话同 KP 最近 AI 讲解/旁问回复高度雷同；若命中，直接返回 `verdict = Verdict.UNGRADED`、温和提示用自己的话重讲，**不调用 LLM 评审、不推进 `qualitative_verified`、不增加失败次数**。
3. **测试 (`backend/tests/test_branch_anti_cheat.py`)**：
   - 同 KP `awaiting_retell` / `awaiting_quiz` 期间发旁问：触发评测受限模式、拦截泄底回复、自动标记 `assistance_used = 1` 且后续答对仅计 `practiced_assisted` 不点亮 `qualitative_verified`；
   - 不同 KP 或非评测期间发旁问：完全不受影响，不触发受助；
   - 费曼复述直接复制原讲解或旁问回复 → 命中 `detect_verbatim_copy` 返回 `ungraded` 退回重答；用自己话改写 → 正常进入评审。

### 2.2 前端 (`frontend/`)
- 在 `BranchConversation`（`BranchRailCard.tsx`）中：当主线 `active_quiz` 处于 `awaiting_input` 且 `active_quiz.kp_id === branch.kp_id` 时，在旁问输入框上方展示一行低调提示（`当前正在进行本知识点检验，旁问仅澄清概念且本次检验将记为受助练习`），并在旁问发送完成后同步刷新主线 `active_quiz` 状态。

---

## 3. 交付前必跑校验命令

- 后端（`backend/`）：`uv run ruff check .`、`uv run pytest`
- 前端（`frontend/`）：`pnpm tsc --noEmit`、`pnpm vitest run`、`pnpm build`
