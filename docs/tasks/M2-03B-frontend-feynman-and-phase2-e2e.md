# 工单 M2-03B：费曼双图前端与 Phase 2 全栈真实浏览器验收（V2.0）

- **所属阶段**：Phase 2 前端收官与端到端验收
- **前置依赖**：`M2-02B` 与 `M2-03A` 均验收通过
- **执行方**：Executor（Antigravity / Codex）
- **必读文档**：根目录 `AGENTS.md`、`PROGRESS.md`、`docs/architecture-v2.md`（V2.0 第 4/5/6/7 节）、`docs/frontend-design-spec.md`
- **参考源码指针（只读借鉴，绝不修改 `references/`）**：
  - `references/vibe-learning/template.html`（`openRetell` 隐去原文强制回忆与双图对比阅读体验）

---

## 1. 任务目标

完成 Phase 2 前端最后一块拼图——**费曼隐去原文回忆模式与双图对照视图**，并在真实浏览器结合 `deepseek-flash` 完成整个 Phase 2 全部 10 项端到端验收标准的联调验证。

---

## 2. 具体交付清单

1. **API 客户端补齐 (`frontend/src/lib/api.ts`)**：
   - 新增 `peekQuiz(quizId: string) -> Promise<{ quiz_id: string; assistance_used: true }>` 对接 `POST /api/v1/quizzes/{quiz_id}/peek`。
2. **隐去原文回忆模式 (`frontend/src/components/feynman/FeynmanRecallCard.tsx`)**：
   - 当 `session.interaction_state === "awaiting_retell"` 时，在主教学流中启用克制专注的「费曼复述回忆态」：默认**柔和遮罩/折叠当前知识点此前的教师讲解内容**，提示学生脱离原文用自己的话讲清核心因果；
   - 提供克制的「需要参考？查看原讲解」入口，点击后调用 `peekQuiz(active_quiz.quiz_id)` 解除遮罩，并温和提示“已查看原讲解，本次复述将记为受助练习”。
3. **双图对照纠偏视图 (`frontend/src/components/feynman/FeynmanDiffView.tsx`)**：
   - 渲染 `ContentBlockEnvelope(type="feynman_diff", schema_version=1)`：
     - 顶部展示柔和的诊断摘要、`covered_points` / `missing_points` / `misconceptions` 精简清单；
     - 宽屏并排（窄屏上下）展示「图 1 · 你讲的模型」与「图 2 · 修正后的标准模型」（全对无图 2 时单图居中优雅呈现）；
     - 两张图均经 `sanitizeAndScopeSvg(svg, `${blockId}:learner` / `${blockId}:standard`)` 严格安全净化与唯一 ID 隔离，且保留内联 SVG DOM 与 `data-message-id` / `data-block-id`，支持直接划选图内文字发起旁问！
   - 在 `TeachingStream.tsx` 与 `useStudio.ts` 中接入 `FeynmanRecallCard`、`FeynmanDiffView` 及 `peek` 状态更新。
4. **前端自动化测试 (`frontend/src/components/__tests__/feynman.test.tsx`)**：
   - 覆盖 `awaiting_retell` 隐去原讲解与点击「查看原讲解」调用 `/peek` 后解除遮罩；
   - 覆盖 `FeynmanDiffView` 双图并排与单图（全对）渲染、SVG 净化与不同 ID 前缀隔离。
5. **Phase 2 真实浏览器全栈验收（覆盖 `docs/architecture-v2.md` 第 7 节全部 10 项）**：
   - 启动本地前后端（真实 `deepseek-flash` + 独立内存库），在真实浏览器完整走通：
     1. 动态教材拆解 → 流式文字 + `step_svg` 分步播放；
     2. `interactive_widget` 在零同源 Websandbox 滑块调参 + 公式实时联动 + 遥测落库 + 独立 HTML 导出；
     3. 划选正文/公式/SVG 与实验带参发起右栏旁问卡片 → 升格全页嵌套 → 点击「懂了，回主线」提炼回流并原位高亮回归；
     4. 费曼隐去原文复述 → 双图对照纠偏并验证质性通关状态更新；
   - 验收结束后关闭临时服务进程与浏览器，不留脏数据库文件。

---

## 3. 禁止事项

- 严禁修改 `backend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
