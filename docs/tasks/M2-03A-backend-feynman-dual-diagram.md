# 工单 M2-03A：费曼双图对照后端 — 偷看防作弊接口、双图生成校验与质性闭环（V2.0）

- **所属阶段**：Phase 2 后端收官（费曼双图对照后端）
- **前置依赖**：`M2-02A` 验收通过
- **执行方**：Executor（Antigravity / Codex）
- **必读文档**：根目录 `AGENTS.md`、`PROGRESS.md`、`docs/architecture-v2.md`（V2.0 第 4/5/6/7 节）
- **参考源码指针（只读借鉴，绝不修改 `references/`）**：
  - `references/vibe-learning/answer-spec.md`（`复述` 双图对照规范：图1忠实还原学生模型+红标错误+虚线遗漏框，图2同布局修正模型+黄标改动）

---

## 1. 任务目标

完成 Phase 2 后端的最后一块能力：落地费曼复述隐去原文时的「偷看原讲解」服务端防作弊接口 `POST /api/v1/quizzes/{quiz_id}/peek`，以及在 `awaiting_retell` 收到学生真实复述后动态生成并校验「你讲的模型」vs「修正后的标准模型」双图对照块（`feynman_diff`），完整收官 Phase 2 后端。

---

## 2. 具体交付清单

1. **服务端偷看防作弊接口 (`api/quizzes.py`, `engine/evaluator.py`, `storage/quiz_repo.py`)**：
   - 新增 `POST /api/v1/quizzes/{quiz_id}/peek`：
     - 仅允许对 `status == 'awaiting_input'` 且 `assessment_kind == 'feynman'` 的交互调用（其他题型或已提交返回 `409 Conflict`，不存在返回 `404`）；
     - 服务端短事务先持久化 `assistance_used = 1` 并写入 `learning_evidence(evidence_type='behavior_signal', payload={"event": "retell_peeked"})`；
     - 重复调用幂等返回 `{ quiz_id, assistance_used: true }`；
     - 偷看后学生再提交复述回答，经既有 `Evaluator` 判定 `is_independent = False`，仅记为受助练习，**绝不点亮 `qualitative_verified`**。
2. **费曼双图生成器与严格校验 (`backend/app/engine/feynman_diagram.py`, `engine/prompts.py`)**：
   - 在 `prompts.py` 中新增 `FEYNMAN_DIFF_SYSTEM` 中文生成规范（借鉴 `vibe-learning/answer-spec.md`）：
     - 图 1「你讲的模型」：忠实按学生原话绘制，错误处标陶土红（`var(--status-gap)`）并旁注纠偏，遗漏关键环节画虚线空框（`这里没讲到：……`）；
     - 图 2「修正后的标准模型」：严格沿用图 1 的整体布局便于视觉对照，修改/补全处用暖琥珀/松石绿高亮；若 `verdict == "correct"` 且无遗漏与误解，则 `standard_model_svg = null`（仅画图 1）。
   - 在 `feynman_diagram.py` 中通过 `LLMClient.complete_json(..., FeynmanDiffPayload, domain_validator=...)` 动态生成：
     - `domain_validator` 对 `learner_model_svg` 以及非空的 `standard_model_svg` 均执行 `domain/visuals.py` 的 `validate_svg_markup()` 严校验；
     - 校验 `verdict` 与评审结论一致，至多 1 次统一纠错。
3. **接入教学协调器 (`engine/orchestrator.py`, `storage/turn_repo.py`)**：
   - 当 `awaiting_retell` 状态下收到学生消息，且 `evaluator.evaluate_conversational_response()` 返回 `user_intent == "answer"` 与 `verdict in ("correct", "partial", "incorrect")` 时：
     - 评价结果与 `qualitative_verified` / `active_misconceptions` 按既有原子流程先行落库；
     - 正文流式回复完成后，发出 `block_start(block_type="feynman_diff")` → 在写事务外调用 `feynman_diagram.generate_feynman_diff(...)` → 校验通过后作为 `ContentBlockEnvelope(type="feynman_diff", schema_version=1, payload=...)` 随 `turn_repo.complete()` 写入 `messages.blocks_json` 并发出 `content_block`；
     - 若双图生成/校验经 1 次纠错仍失败，记录 warning 并安全降级为纯文字诊断反馈，**绝不影响已落盘的 `qualitative_verified` 评价结果与本轮 `done`**；
     - 若 `user_intent != "answer"`（如普通追问 `ask_clarification` 判 `ungraded`），**不触发**双图生成。
4. **单元测试与集成测试 (`backend/tests/test_feynman_dual_diagram.py`)**：
   - 覆盖 `POST /api/v1/quizzes/{quiz_id}/peek` 正常持久化、重复调用幂等、非费曼题/已提交题返回 `409`、偷看后再正确复述绝不点亮 `qualitative_verified`；
   - 覆盖独立费曼复述（`partial`/`incorrect` 生成双图、`correct` 仅单图或按模型规范）、恶意 `<script>` SVG 拦截与纠错重试、双图生成最终失败时无损降级且不影响质性通关；
   - 覆盖 `ask_clarification` 判 `ungraded` 时不生成双图、不扣分；
   - 覆盖 `GET /api/v1/sessions/{session_id}/messages` 正确恢复 `feynman_diff` 块。

---

## 3. 禁止事项

- 严禁针对任何教材硬编码预设费曼双图 SVG。
- 严禁在 SQLite 写事务内调用双图生成 LLM。
- 严禁修改 `frontend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
