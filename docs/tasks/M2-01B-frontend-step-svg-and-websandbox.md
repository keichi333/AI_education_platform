# 工单 M2-01B：前端边讲边画 — Tier-1 内联单 SVG 分步图解 & Tier-2 Websandbox 交互实验（V2.0）

- **所属阶段**：Phase 2（边讲边画前端渲染引擎，可与 `M2-02A` 并行）
- **前置依赖**：`M2-01A` 验收通过
- **执行方**：Executor（Antigravity / Codex）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v2.md`（V2.0 第 4/5/6 节）、`docs/frontend-design-spec.md`
- **参考源码指针（只读借鉴，绝不修改 `references/`）**：
  - `references/vibe-learning/template.html`（`RENDER.draw` DOMPurify 净化钩子、`fixDrawings()` ID 隔离前缀、`setStep()` / `applySteps()` 分步显隐与步骤记忆）
  - `references/OpenIntelligentUI/apps/app/src/components/generative-ui/open-generative-ui/renderer.tsx`、`frame-content.ts`、`websandbox-loader.ts`、`export-utils.ts`
  - `references/OpenIntelligentUI/packages/design-system/src/index.ts`（表单滑块与 SVG 样式参考，需适配本项目的暖纸白+墨蓝配色）

---

## 1. 任务目标

在 `frontend/` 中实现 V2.0 的两层「边讲边画」可视化渲染引擎：
1. **Tier 1 (`StepSvgViewer`)**：内联单 SVG 分步图解播放器（安全净化 + 块级 ID 隔离 + 流畅分步显隐控制 + 保留可划选 SVG `<text>` DOM）；
2. **Tier 2 (`SandboxWidgetViewer`)**：剥离自 `OpenIntelligentUI` 的零同源 `@jetbrains/websandbox` 交互式小实验沙盒（集成 KaTeX 公式联动、暖纸白学术设计系统、高度自适应、异常捕获降级、独立 HTML 导出与受控遥测/带参旁问桥）。

---

## 2. 具体交付清单

1. **依赖与类型契约同步**：
   - 安装 `@jetbrains/websandbox`（版本对齐 `^1.2.1`，**严禁引入任何 `@copilotkit/*` 包**）；
   - 更新 `frontend/src/types/tutor.ts`：补齐 `StepSvgItem`, `StepSvgPayload`, `InteractiveWidgetPayload`, `FeynmanDiffPayload`, `TextAnchor`, `WidgetAnchor`, `BranchTakeaway`, `BranchPublic` 与 SSE 新增事件 `block_start` / `content_block`；
   - 更新 `frontend/src/lib/sse.ts`：`EVENT_NAMES` 加入 `"block_start"` 与 `"content_block"`；
   - 更新 `frontend/src/lib/api.ts`：预留新增 `sendWidgetTelemetry(...)` 方法（对接 `M2-02A` 的 `/widget-telemetry`，网络不可用或 404 时静默忽略不打断交互）。
2. **Tier 1 内联单 SVG 分步图解 (`frontend/src/components/visuals/StepSvgViewer.tsx` & `svgSanitize.ts`)**：
   - `sanitizeAndScopeSvg(rawSvg: string, blockId: string) -> string`：使用 `DOMPurify` SVG profile 严格过滤 `<script>`/`<style>`/`<foreignObject>`/`<image>`/`<a>` 及外部 `href`/`url(...)`，并为全部 `id` 与 `#id`/`url(#id)` 引用加唯一前缀 `svg-${blockId}-` 防止多图冲突；
   - `StepSvgViewer.tsx`：
     - 精装白卡容器 + 极简顶栏（图解标题 + 步数进度 `2 / 5` + 上一步 / 下一步 / 全部展开控制）；
     - 准确实现 `data-step="n"`、`data-step="a-b"` 与 `data-say="n"` 显隐与 `.st-said` 淡化过渡；
     - 步骤状态在组件重渲染时不重置；
     - **保持内联 `<svg>` DOM** 且包裹 `data-message-id` + `data-block-id`，以便 `M2-02B` 直接划选 SVG 内文字发起旁问。
3. **Tier 2 安全沙盒交互实验 (`frontend/src/components/visuals/SandboxWidgetViewer.tsx` & `sandbox/frameContent.ts`)**：
   - 移植并净化 `OpenIntelligentUI` 的 `frame-content.ts` 思路到 `sandbox/frameContent.ts`：
     - 使用 `@jetbrains/websandbox`（`allowAdditionalAttributes: ""`，**绝不加 `allow-same-origin`**）；
     - 严格落实 V2.0 第 6.2 节 CSP 与 `IMPORTMAP`（含 `katex`）；
     - 注入匹配本项目暖宣纸白 `#FAF9F6` / 纯白 `#FFFFFF` / 学院墨蓝 `#1E3A5F` 的表单与滑块样式；
     - 注入 `window.renderFormula(el, tex)`（优先 KaTeX 渲染，离线优雅退化）、`ResizeObserver` 高度自适应（范围 `[140, 820]` px，校验 `e.source`）、以及 `window.onerror` / `unhandledrejection` 异常回传桥；
     - 注入轻量 `window.tutorBridge` 封装 `Websandbox.connection.remote`：`reportInteraction(params)`（前端 2s 节流后调用 `sendWidgetTelemetry`）与 `setSnapshot(params)`（保存最新参数快照，供实验顶栏「带参数旁问」按钮读取，供 `M2-02B` 接入回调 `onOpenBranchFromWidget`）；
     - 提供精简顶栏：实验标题 + 交互提示 + 一键导出独立 `.html` 文件按钮 + 预留「带参数旁问」回调插槽；
     - 若沙盒初始化或脚本运行时抛出错误，展示克制的错误降级条而不破坏页面滚动或聊天流。
4. **接入 `useStudio.ts` 与 `TeachingStream.tsx`**：
   - `useStudio.ts` 处理 `block_start`（在对应消息下展示克制的“正在绘制分步图解 / 构建交互实验…”加载卡）与 `content_block`（追加到 `message.blocks`）；
   - `TeachingStream.tsx` 统一按 `ContentBlockEnvelope.type` 分发渲染 `quiz_card`、`step_svg` 与 `interactive_widget`（未知类型安全跳过）。
5. **单元测试 (`frontend/src/components/__tests__/visuals.test.tsx`)**：
   - 覆盖 `sanitizeAndScopeSvg` 剥离 `<script>` / `onload` / 外链 `href` 及多图 `id` 前缀隔离；
   - 覆盖 `StepSvgViewer` 步骤切换时 `data-step` / `data-say` 的 class 状态切换；
   - 覆盖 `frameContent.ts` 生成的 CSP 与设计系统注入、以及 `TeachingStream` 对 `block_start` / `content_block` 事件与 `step_svg` 块的渲染。

---

## 3. 禁止事项

- 严禁引入 `@copilotkit/*` 或任何重型 UI 框架。
- 严禁在 Websandbox 配置中启用 `allow-same-origin`。
- 严禁修改 `backend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
