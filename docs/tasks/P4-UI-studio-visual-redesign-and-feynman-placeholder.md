# 工单 P4-UI：专项体验（前端）— UI V2.0 纯色零渐变全面重设计 + 费曼原位收起提示 + SVG 防重叠兜底

- **所属阶段**：Phase 4 专项体验优化（前端）
- **前置依赖**：`M4-01B`
- **执行方**：Codex（前端会话）
- **必读文档**：根目录 `AGENTS.md`、`docs/frontend-design-spec.md`（**V2.0 全文**）

---

## 1. 任务目标

彻底解决实测中暴露的 3 个核心 UI/交互痛点，严格遵守 **“纯色实面、零 AI 渐变（严禁任何 `linear-gradient` / `radial-gradient`）”** 审美红线：
1. **主线对话清晰分层**：让用户一眼分清「AI 导师轮次」「学生发言」「不同教学动作（讲解 / 提问 / 费曼 / 补学 / 插播澄清）」与「互动任务卡」的边界；
2. **旁问分支全面重构（Readwise + Linear 风格）**：告别干巴巴的文字链接与线框感，打造深色悬浮划选条、主线锚点双向高亮联动、独立聚焦线程卡片、等宽参数胶囊、紧凑对话气泡与松石绿结论回流卡；
3. **两个实测缺陷根治**：
   - 费曼回忆模式下，在被收起的先前讲解**原位**展示克制的折叠提示条（支持原位点击 `/peek` 查看原讲解），绝不静默消失；
   - `StepSvgViewer.tsx` 增加基于真实 `getBBox()` 的渲染后防重叠兜底，避免历史 `.st-said` 标注压住当前步文字。

---

## 2. 具体交付清单（改动严格限定在 `frontend/`）

### 2.1 纯色表面 Token 与基础质感 (`frontend/src/app/globals.css`)
- 严禁出现任何 `linear-gradient` / `radial-gradient` / 霓虹发光；
- 按 `docs/frontend-design-spec.md` V2.0 更新核心纯色 Token：
  - `--bg-canvas: #F5F4EF`、`--bg-surface: #FFFFFF`、`--bg-subtle: #EFECE5`、`--bg-hover: #E9E6DE`
  - `--accent-soft: #E8EFF7`、`--accent-ink: #173252`
  - `--status-mastered-soft: #E9F5F0`、`--status-covered-soft: #FBF4E6`、`--status-gap-soft: #FDF0EA`
  - `--shadow-card: 0 1px 2px rgba(24, 24, 27, 0.04), 0 4px 12px rgba(24, 24, 27, 0.03)`
- 升级三处核心控件质感：
  - **左栏学习路径当前节点**：改为纯白实色微浮卡（`--bg-surface` + `--shadow-card` + 左侧 `3px` `--accent-primary`）；
  - **右栏顶部 Tab（`学习状态` / `旁问分支`）**：改为实色分段胶囊切换器（`--bg-subtle` 轨道内嵌 `--bg-surface` 实色微浮滑块，未结案旁问显示小圆点数字）；
  - **底部输入区（`Composer`）**：升级为悬浮圆角输入坞（`border-radius: 16px; background: var(--bg-surface); box-shadow: var(--shadow-card);`），聚焦时呈现清晰 `--accent-primary` 边框，上方快捷按钮改为精致实色胶囊。

### 2.2 主线对话卡片与费曼原位收起提示 (`frontend/src/components/chat/TeachingStream.tsx` & `globals.css`)
1. **AI 导师轮次卡片**：
   - `.teacher` 升级为纯白微浮卡片（`background: var(--bg-surface); border: 1px solid var(--border-hairline); border-radius: 14px; box-shadow: var(--shadow-card); padding: 1.25rem 1.5rem;`），卡片间距清晰；
   - 顶栏（Header）结构重构：
     - 左侧：圆形小图标徽标（使用 `lucide-react` 现有图标如 `GraduationCap` / `Sparkles` 替代，纯色浅底无渐变）+ 语义化动作标签胶囊（如 `概念讲解` / `引导提问` / `费曼复述` / `随堂检验` / `前置补学`）；
     - 右侧：低调 `<details className="decision">` 折叠开关（文案精简为 `决策依据`），展开后显示紧凑参数与理由；
   - 按 `m.decision?.action` 赋予克制的语义类名（`data-action` 或 className）：
     - `SOCRATIC_QUESTION` / `DIAGNOSE_PROBE` → 左侧 `3px solid var(--status-covered)` 暖琥珀竖条；
     - `FEYNMAN_RETELL` → 左侧 `3px solid var(--status-mastered)` 松石绿竖条；
     - `REMEDIATE_PREREQ` → 左侧 `3px solid var(--status-gap)` 陶土橙红竖条；
     - 当 `m.decision?.rationale` 属于澄清或在等待态内的插播解答（例如等待费曼/测验期间的助手消息，即 `index > promptIndex` 且 `recall` 激活时）→ 呈现柔和浅底 + 虚线边框的辅卡样式，一眼区分“插播澄清”与“主线教学”。
2. **学生发言气泡**：
   - `.student` 升级为柔雾浅蓝实色右对齐气泡（`background: var(--accent-soft); color: var(--accent-ink); border: 1px solid rgba(30, 58, 95, 0.12); border-radius: 16px 16px 4px 16px; max-width: 78%;`），视觉对比清晰但不刺眼。
3. **费曼回忆模式原位折叠条（不破坏既有防作弊 `/peek` 与滚动聚焦逻辑）**：
   - 当 `masked`（即 `!!recall && !recall.assistance_used && m.role === "assistant" && m.kp_id === recall.kp_id && (promptIndex < 0 || index < promptIndex)`）为 `true` 时：
     - 仍保持原 `<article>` 的 `hidden`（以兼容所有依赖 `hidden` 的既有单测与滚动定位逻辑），**紧邻原位**（仅在第一条被遮罩的先前讲解前，或每组连续被遮罩讲解合并渲染 1 条）渲染一条克制的实色折叠提示栏 `<div className="recall-placeholder" role="status">`：
       - 显示：`费曼回忆模式 · 已暂时收起本知识点先前讲解，请先尝试用自己的话复述` + 按钮 `查看原讲解（计为受助）`（点击直接调用 `controller.peek(recall)`，禁用态跟随 `controller.busy`）；
     - 一旦学生点击并经服务端 `/peek` 确认（`recall.assistance_used === true`），折叠提示条消失、原讲解立刻在原位展开。

### 2.3 旁问分支 V2.0 重构 (`BranchRailCard.tsx`、`BranchPageView.tsx`、`SelectionPopover.tsx`、`textAnchor.ts`、`globals.css`)
1. **划选悬浮条 (`SelectionPopover.tsx`)**：
   - 升级为深墨黑实色胶囊气泡（`#18181B` 白字 + 图标「发起旁问」+ 柔和中性阴影）。
2. **主线锚点双向联动**：
   - `.branch-mark` 采用柔和浅蓝底 + 2px 实色下划线；
   - 当右侧卡片打开某条旁问（`model.card?.id`）或鼠标悬停在右栏某条历史旁问项上时，为对应 `data-branch-id` 的主线 `.branch-mark` 动态加上激活态样式（`.branch-mark-active`，暖琥珀浅底与实色底边），移开/关闭后清除。
3. **聚焦线程卡 (`BranchConversation`) 与历史列表 (`BranchRailCard`)**：
   - 独立圆角白卡容器（`border-radius: 14px; border: 1px solid var(--border-hairline); box-shadow: var(--shadow-card);`）；
   - 顶栏重构：左侧状态色点（探索中=墨蓝 / 已回流=松石绿）+ 分支短标题；右侧图标按钮 `展开全页` + 主操作实色胶囊按钮 `懂了，回主线`（带 `Check` 图标）；
   - 引用锚点卡：`--bg-canvas` 底 + 左侧 3px `--accent-primary` 竖条；若是实验参数旁问（`WidgetAnchor`），将 `params_snapshot` 渲染为等宽小胶囊 pills；
   - 线程内消息列表采用紧凑左右气泡（学生柔雾蓝右气泡、导师浅边白卡）；
   - 结案结论 `takeaway` 用 `--status-mastered-soft` 浅绿实色「结论回流卡」呈现，`GapLink` 升级为醒目的暖琥珀实色按钮；
   - 历史旁问列表每条为独立圆角小卡片（状态色点 + 标题 + 消息数 + 单行结论），悬停背景变为 `--bg-hover`。
   - **重要兼容性提醒**：保留 `data-message-id`、`data-block-id`、现有按钮的无障碍文案/角色与测试选择器兼容，不破坏 `branching.test.tsx` 等既有测试。

### 2.4 分步 SVG 前端渲染防重叠兜底 (`frontend/src/components/visuals/StepSvgViewer.tsx`)
- 在 `useLayoutEffect` 中，完成 `st-off` / `st-said` 切换后，若浏览器支持 `getBBox()`：
  - 收集所有当前可见（非 `.st-off`）的 `<text>` 元素，先清除上次兜底加的 `.st-overlap-hidden`；
  - 检测任意两条可见 `<text>` 的真实包围盒是否发生明显重叠（交集面积占较小矩形面积 `> 22%` 且竖直重叠 `> 4px`）；
  - 若发生重叠且其中一条属于历史步 `.st-said`（`data-say < current`），为该历史 `.st-said` 节点加上 `.st-overlap-hidden`（`opacity: 0; pointer-events: none;`），保留当前步文字清晰可读（底部步骤条仍完整展示说明文字）。

### 2.5 自动化测试
- 更新/补充前端 Vitest 测试覆盖：
  1. 费曼回忆模式下，原讲解被遮罩时原位渲染 `.recall-placeholder` 提示条，点击按钮调用 `/peek` 后提示条消失、原讲解恢复显示；
  2. 主线 AI 导师卡片展示动作语义属性与学生气泡结构；
  3. 旁问卡片激活/悬停时主线对应 `.branch-mark` 加上 `.branch-mark-active`；
  4. 确认 `globals.css` 中不包含 `linear-gradient` / `radial-gradient`；
  5. 全部既有前端测试（70 项）100% 保持通过。

---

## 3. 交付前必跑校验命令（全部全绿）

- `pnpm tsc --noEmit`
- `pnpm vitest run`
- `pnpm build`
