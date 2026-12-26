# 工单 M2-02B：旁问分支前端 — 跨 HTML/KaTeX/SVG 划选锚定、右栏卡片⇄全页嵌套与原位回归（V2.0）

- **所属阶段**：Phase 2（旁问分支前端交互与主线回流体验）
- **前置依赖**：`M2-01B` 与 `M2-02A` 均验收通过
- **执行方**：Executor（Antigravity / Codex）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v2.md`（V2.0 第 4/5 节）、`docs/frontend-design-spec.md`
- **参考源码指针（只读借鉴，绝不修改 `references/`）**：
  - `references/vibe-learning/template.html`（`selectionInfo()`、`textOffset()`、`locate()`、`wrapRange()` `<tspan>`/`<span>` 跨 HTML/SVG 包裹、右栏卡片→全页升格、方向返回与 `.flash` 黄色光晕高亮）

---

## 1. 任务目标

把 `vibe-learning` 最惊艳的划选旁问交互优雅移植到我们的 React 学术工作台中，并打通 V2.0 独有的「交互实验带参旁问」与「一键懂了，回主线（关键收获回流 + 原位高亮闪烁）」闭环体验。

---

## 2. 具体交付清单

1. **API 客户端补齐 (`frontend/src/lib/api.ts` & `types/tutor.ts`)**：
   - 在 `api.ts` 新增 `createBranch`, `listBranches`, `resolveBranch`（以及确认 `streamTutorTurn` 支持传入 `thread_id: string` 和可选 `compact?: boolean`）。
2. **跨 HTML / KaTeX / SVG 复合划选锚定引擎 (`frontend/src/lib/textAnchor.ts`)**：
   - 实现 `captureSelectionAnchor(containerEl) -> TextAnchor | null`：捕获 `[data-message-id][data-block-id]` 内的非空划选，计算基于容器 `textContent` 的 `start`/`end` 偏移及前后 24 字 `prefix`/`suffix` 上下文（精准规避 KaTeX 重复文本误锚）；
   - 实现 `locateAnchor(fullText, anchor)`：优先精确比对偏移，偏移变化时结合 `prefix + text + suffix` 弹性重定位；
   - 实现 `applyBranchHighlights(rootEl, branches, onSelectBranch)`：遍历 `SHOW_TEXT` 节点，遇到 SVG 命名空间用 `<tspan class="branch-mark">`、HTML 用 `<span class="branch-mark">` 包裹（注意隔离在受控 effect 中并在清理函数恢复 DOM，避免与 React reconciliation 冲突），点击已标记下划线直接激活对应旁问卡片。
3. **浮动划选工具条与实验带参旁问入口 (`frontend/src/components/branching/SelectionPopover.tsx`)**：
   - 在主线或分支的教师讲解正文、KaTeX 公式、内联 `StepSvgViewer` SVG 文字上划选时，于选区上方克制弹出极简浮条「发起旁问」；
   - 接入 `SandboxWidgetViewer` 顶栏的「带参数旁问」按钮：读取当前沙盒最新 `params_snapshot` 作为 `WidgetAnchor` 创建分支。
4. **右侧旁问卡片栏 ⇄ 全页嵌套分支视图 (`frontend/src/components/branching/BranchRailCard.tsx` & `BranchPageView.tsx`)**：
   - **右侧栏双模式无缝切换**：右栏顶部提供极简切换（`学习状态` ⇄ `旁问分支 (N)`）；划选发起新旁问或点击正文下划线时自动切至右栏「旁问卡片」视图：
     - 卡片头部显示引用锚点摘录（或实验参数标签）、状态（探索中 / 已回流）、`展开全页` 按钮与 `懂了，回主线` 按钮；
     - 卡片内直接走 `compact: true` 流式快答（不打断主线阅读位置，支持继续追问与查看紧凑 `step_svg`）。
   - **全页嵌套分支视图 (`BranchPageView.tsx`)**：
     - 点击卡片「展开全页」后，主栏平滑切换为全页分支视图，顶部展示清晰祖先面包屑链路（`主线 › 锚点 A › 嵌套锚点 B`）与「回到原文」按钮；
     - 在全页分支内可继续多轮深挖、画补充分步图解，并**支持再次划选发起下一层嵌套分支**。
5. **一键「懂了，回主线」与原位高亮回归 (`useStudio.ts` & `TeachingStream.tsx` & `globals.css`)**：
   - 点击「懂了，回主线」调用 `POST /sessions/{id}/branches/{branchId}/resolve`：
     - 同步更新分支状态为 `resolved_merged` 与 `takeaway`，若返回了更新后的 `kp_state` 实时刷新状态栏与活跃误解；
     - 自动切回父线程（主线或上一级分支），精准滚动对应 `data-message-id` / `branch-mark` 锚点至视口中央并播放柔和的暖琥珀 `.branch-flash` 高亮提示；
     - 已结案分支在右栏卡片/锚点处展示一行极简折叠态 `takeaway.one_line_summary`，主线聊天流保持绝对纯净不被旁问刷屏。
6. **单元测试 (`frontend/src/components/__tests__/branching.test.tsx`)**：
   - 覆盖 `locateAnchor` 精确与前后文重定位、SVG `<tspan>` 与 HTML `<span>` 安全包裹与卸载清理；
   - 覆盖划选创建分支、右栏卡片升格全页嵌套、点击「懂了，回主线」调用 `/resolve` 并切回主线展示回流摘要；
   - 覆盖交互实验 `onOpenBranchFromWidget` 带参创建分支。

---

## 3. 禁止事项

- 严禁把旁问对话消息混入主线聊天流列表。
- 严禁直接用 `innerHTML` 暴力覆盖 React 管理的组件树（必须通过安全的 TextNode Range 包裹 + cleanup 还原）。
- 严禁修改 `backend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
