# 工单 P3-00：前端多分辨率流体字号与宽屏/笔记本全尺寸自适应排版升级（Frontend Design Spec V1.2）

- **所属阶段**：Phase 3 前置体验优化（多屏幕显示适配）
- **前置依赖**：Phase 2 收官（`e89705d`）
- **执行方**：Executor（Codex / Antigravity）
- **必读文档**：根目录 `AGENTS.md`、`docs/frontend-design-spec.md`（**V1.2 最新规范**）

---

## 1. 问题背景与目标

在 2K/4K 桌面宽屏显示器（如 `2560×1440` 100% 缩放）下，现有前端因大量写死小号 `px` 字号与窄列宽度，暴露以下明显体验问题：
1. **文字普遍偏小**：侧栏、按钮、表单、元信息与正文大量使用 `12px–15px` 固定像素，在 2K 显示器上显得极小费眼；
2. **布局过窄且两侧大面积空洞**：
   - 导入页 `.ingest` 写死 `max-width: 668px`，在 2560px 宽屏上缩成中间细条；
   - 工作台左右栏写死 `280px` / `320px`，中栏被 `StudioShell.tsx` 写死 `max-w-[740px]`，在 2560px 宽屏上中栏两侧各出现 600px+ 空白，且 `.reading` 滚动条悬空在屏幕中间而非贴靠中栏右边界；
   - 费曼双图对照、分步 SVG、交互实验与右栏旁问卡片也因此被过度挤压。

本工单目标：严格落地 **`docs/frontend-design-spec.md` V1.2**，使前端在**普通笔记本（1280×800 / 1366×768 / 1440×900）**、**1080p 桌面（1920×1080）**与 **2K/4K 宽屏显示器（2560×1440+）** 上均呈现舒展、清晰、比例协调的现代学术工作台质感。

---

## 2. 具体交付清单（改动严格限定在 `frontend/`）

1. **流体根字号与 `rem` 字阶重构 (`frontend/src/app/globals.css`)**：
   - 建立流体根字号：
     - 默认（`< 768px`）：`html { font-size: 15px; }`
     - `>= 768px`：`html { font-size: clamp(16px, calc(12.5px + 0.27vw), 20px); }`（`1280px` ≈ `16px`、`1440px` ≈ `16.4px`、`1920px` ≈ `17.7px`、`2560px` ≈ `19.4px`、上限 `20px`）。
   - 定义清晰的设计 Token（`:root`）：
     - `--reading-max: clamp(780px, 58rem, 1180px);`
     - `--ingest-max: clamp(680px, 52vw, 960px);`
     - `--topbar-h: 4rem;`
   - 将 `globals.css` 中分散的 `12px / 13px / 14px / 15px / 18px / 19px` 等固定像素字号与关键间距统一迁移为 `rem`：
     - 教学正文、输入表单、题干选项：`1rem`（行高 `1.75`）；
     - 侧栏导航、状态面板、按钮、卡片正文、旁问正文：`0.9375rem`；
     - 次要说明、状态标签、元信息、`small`：`0.84rem`（避免可读文案出现 `< 13px`）；
     - 顶栏标题、知识点标题、课程名按层级清晰拉开（`1.125rem` / `1.25rem` / `1.3rem`）。
   - 同步微调图标尺寸或容器内边距（如 `StudioShell` 顶栏高度 `var(--topbar-h)`、`CourseIngestView` 的 `.intro` / `.dropzone` / `.launch`），保持各分辨率下视觉重心协调、无文字截断或按钮折行错位。

2. **宽屏舒展三栏 + 中栏贴边滚动条重构 (`StudioShell.tsx`、`TeachingStream.tsx`、`BranchPageView.tsx`、`globals.css`)**：
   - **三栏网格按 V1.2 升级**：
     - `960px ~ 1439px`（普通笔记本）：`grid-template-columns: clamp(248px, 21vw, 290px) minmax(0, 1fr);`，右抽屉 `width: min(440px, 90vw);`；
     - `>= 1440px`（高分屏/1080p/2K/4K）：`grid-template-columns: clamp(268px, 16vw, 370px) minmax(0, 1fr) clamp(328px, 20.5vw, 490px);`；
     - 侧栏内边距随屏宽适度舒展（如 `padding: clamp(20px, 1.8vw, 36px) clamp(18px, 1.5vw, 28px)`）。
   - **彻底解决滚动条悬空与主栏过窄**：
     - 移除 `StudioShell.tsx` 中锁死宽度的 `max-w-[740px]` 外层包裹，让 `<main>` 内部的 `.lesson` 与 `.branch-page` 占满中栏 100% 宽度；
     - `.reading` 与 `.branch-reading` 占满中栏宽度（滚动条自然贴靠中栏右侧细线边界，不再悬空在屏幕中间）；
     - 中栏内部内容区（`.context` 内部、`.reading > div`、`.composer` 内部、`.branch-header` 内部、`.branch-full` 内消息流与输入框、提示条 `.notice`）统一采用 `width: 100%; max-width: var(--reading-max); margin-inline: auto;` 居中排版，并保留适度水平内边距（如 `padding-inline: clamp(20px, 3vw, 48px)`）。
     - 注意：确保 `TeachingStream` 的滚底自动跟随、`branch-return` 停滚、`selection` 节点定位、以及 `SelectionPopover` 浮条坐标计算全部不受结构调整影响！

3. **导入页宽屏比例升级 (`CourseIngestView.tsx` & `globals.css`)**：
   - `.ingest` 升级为 `max-width: var(--ingest-max)`，主标题 `clamp(2rem, 2.6vw, 2.75rem)`，山景插画与标题区高度随 `rem` 自适应（`min-height: 6.5rem`），上传区 `.dropzone` 增至 `min-height: 9.5rem`，分段按钮与提交按钮手感扎实不显小气；
   - 确认在 `1280×800` 普通笔记本上一屏内即可看到主要表单与提交入口（不至于过度撑高），在 `2560×1440` 2K 宽屏上饱满舒展不孤立。

4. **可视化卡片与右栏旁问卡片大屏适配 (`globals.css`)**：
   - 确保 `StepSvgViewer`、`SandboxWidgetViewer`、`FeynmanDiffView` 在更宽的中栏（`780px–1180px`）中自然舒展：
     - `FeynmanDiffView` 双图并排在宽屏下每张图可达 `~500px+`，直接清晰可读；放大态 `.model-grid[data-expanded=true]` 保持流畅；
     - `BranchRailCard` 在宽右栏（`390px–490px`）中正文与紧凑分步图舒适可读，不再受限于写死的 `14px` / `12px`。

5. **多分辨率真实浏览器视觉验证（交付前必做）**：
   - 启动本地前后端（或至少覆盖导入页 + 真实教学工作台），在以下 4 档视口实测排版、字号、滚动条位置与无横向溢出（`document.documentElement.scrollWidth <= window.innerWidth`）：
     1. **`1280×800`**（普通笔记本 / 1080p@150%）：左栏 + 中栏 + 右抽屉入口清晰，无挤压、无横向滚动条；
     2. **`1440×900`**（主流笔记本）：三栏协调展开，阅读与输入舒适；
     3. **`1920×1080`**（标准 1080p 显示器）：字号增大约 10%，三栏与视觉卡片比例舒展；
     4. **`2560×1440`**（2K 桌面宽屏）：字号舒适可读（约 `19.4px` 正文），导入页与三栏工作台饱满平衡，中栏滚动条贴靠中栏右边界，彻底消除大片空洞感。
   - 验收结束后务必关闭临时服务与浏览器进程，不留脏数据库文件。

---

## 3. 禁止事项

- 严禁修改 `backend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。
- 严禁破坏既有的 `data-message-id` / `data-block-id` 锚点结构、跨 KaTeX/SVG 划选定位、Websandbox 隔离或 43 项前端既有测试。
- 严禁引入新的第三方 UI 框架或花哨视觉特效（保持 Editorial Academic Studio 暖纸白 + 学院墨蓝克制美学）。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
