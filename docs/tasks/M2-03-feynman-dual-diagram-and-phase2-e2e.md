# 工单 M2-03：费曼双图对照复述全栈闭环与 Phase 2 真实浏览器验收（V2.0）

- **所属阶段**：Phase 2 收官（费曼双图对照 + Phase 2 端到端验收）
- **前置依赖**：`M2-01B` 与 `M2-02B` 均验收通过
- **执行方**：Executor（Antigravity / Codex）
- **必读文档**：根目录 `AGENTS.md`、`PROGRESS.md`、`docs/architecture-v2.md`（V2.0 第 4/5/6/7 节）、`docs/frontend-design-spec.md`
- **参考源码指针（只读借鉴，绝不修改 `references/`）**：
  - `references/vibe-learning/answer-spec.md`（`复述` 双图对照规范：图1忠实还原学生模型+红标错误+虚线遗漏框，图2同布局修正模型+黄标改动）
  - `references/vibe-learning/template.html`（`openRetell` 隐去原文强制回忆交互思路）

---

## 1. 任务目标

完成 Phase 2 的最后一块高光拼图——**费曼隐去原文双图对照复述**（全栈接入 `qualitative_verified` 质性通关闭环），并在真实浏览器结合 `deepseek-flash` 完成整个 Phase 2 全部 10 项验收标准的端到端验证。

---

## 2. 具体交付清单

1. **后端：偷看防作弊接口 + 费曼双图生成器 (`backend/`)**：
   - 新增 `POST /api/v1/quizzes/{quiz_id}/peek`（在 `api/quizzes.py` + `evaluator.py`）：
     - 仅允许对 `status == 'awaiting_input'` 且 `assessment_kind == 'feynman'` 的交互调用；
     - 服务端先持久化 `assistance_used = 1` 并写入 `learning_evidence(behavior_signal, {"event": "retell_peeked"})`，幂等返回 `{ quiz_id, assistance_used: true }`；偷看后提交复述只能记为受助练习，绝不点亮 `qualitative_verified`。
   - 新增 `backend/app/engine/feynman_diagram.py`：
     - 当 `orchestrator` 在 `awaiting_retell` 状态下收到学生回复且 `evaluator.evaluate_conversational_response()` 判定 `user_intent == "answer"` 且 `verdict in ("correct", "partial", "incorrect")` 时：
       - 在写事务外调用 `complete_json(..., FeynmanDiffPayload, domain_validator=...)` 动态生成双图对照（参考 `vibe-learning/answer-spec.md` 规范：图 1「你讲的模型」红标偏差 + 虚线空框标遗漏；图 2「修正后的标准模型」同布局对照高亮改动；若 `verdict == "correct"` 且无遗漏偏差则 `standard_model_svg = null`）；
       - 双图均须通过 `domain/visuals.py` 的 `validate_svg_markup` 安全校验（至多 1 次统一纠错，最终失败则安全降级为纯文字诊断反馈，绝不影响已落盘的 `qualitative_verified` 评价结果）；
       - 校验通过后作为 `ContentBlockEnvelope(type="feynman_diff", schema_version=1, payload=...)` 写入本轮 `assistant` 消息并随 SSE `block_start` → `content_block` 下发前端。
2. **前端：隐去原文回忆模式与双图对照视图 (`frontend/`)**：
   - 新增 `frontend/src/components/feynman/FeynmanRecallCard.tsx`：
     - 当 `session.interaction_state === "awaiting_retell"` 时，在主栏呈现专注的「费曼复述回忆模式」：默认**视觉遮罩/折叠当前知识点之前的教师讲解内容**，鼓励学生脱离原文用自己的话讲清因果；
     - 提供克制的「需要参考？查看原讲解」链接，二次确认或点击时调用 `POST /api/v1/quizzes/{quiz_id}/peek` 解除遮罩并温和提示“已查看原讲解，本次复述将记为受助练习”。
   - 新增 `frontend/src/components/feynman/FeynmanDiffView.tsx`：
     - 渲染 `ContentBlockEnvelope(type="feynman_diff")`：顶部呈现诊断结论、已覆盖要点与遗漏/误解标签；
     - 宽屏并排（窄屏上下）展示「图 1 · 你讲的模型」与「图 2 · 修正后的标准模型」（全对时单图居中呈现），两图均走 `sanitizeAndScopeSvg` 安全净化与 ID 隔离，且保留内联 SVG 可划选旁问能力！
   - 在 `TeachingStream.tsx` 与 `api.ts` 中接入 `peekQuiz()`、`FeynmanRecallCard` 与 `FeynmanDiffView`。
3. **自动化测试**：
   - 后端 `backend/tests/test_feynman_dual_diagram.py`：覆盖 `/peek` 持久化阻止独立质性通关、`awaiting_retell` 正常作答产出安全 `feynman_diff` 块并点亮 `qualitative_verified`、普通追问 `ungraded` 不生成双图不扣分、双图生成失败无损降级；
   - 前端 `frontend/src/components/__tests__/feynman.test.tsx`：覆盖 `awaiting_retell` 隐去原文与点击偷看调 `/peek`、`FeynmanDiffView` 双图与单图（全对）渲染及 SVG 安全净化。
4. **Phase 2 真实浏览器端到端联调验收**：
   - 使用本地 `deepseek-flash` 与临时/内存库启动前后端，真实走通并验证：动态教材拆解 → 分步 SVG 播放 → Websandbox 可调参交互实验（公式联动 + 遥测）→ 划选正文/SVG 与实验带参发起旁问 → 全页嵌套与一键「懂了，回主线」原位高亮回归 → 费曼隐去原文双图对照复述；
   - 测试结束后关闭临时服务进程与浏览器，不留脏数据库文件。

---

## 3. 禁止事项

- 严禁针对任何教材硬编码预设费曼双图 SVG。
- 严禁修改 `docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
# 后端
cd backend
uv run ruff check .
uv run pytest

# 前端
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
