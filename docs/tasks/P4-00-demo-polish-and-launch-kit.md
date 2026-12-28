# 工单 P4-00：Track 0 — 演示级打磨、一键启动交付包与体验微调

- **所属阶段**：Phase 4（Track 0：基线收口）
- **前置依赖**：Phase 3 收官（`2ef49ee`）
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v4.md`（第 1 节）、`docs/frontend-design-spec.md`（V1.2）

---

## 1. 任务目标

完成 Phase 3 收官遗留的 4 项轻量打磨与交付包收口，不改动核心领域算法或数据库 Schema：
1. 提供跨平台**一键启动脚本**（Windows PowerShell `scripts/dev.ps1` + macOS/Linux `scripts/dev.sh`），同时启动后端（`127.0.0.1:8000`）与前端（`127.0.0.1:3000`），优雅退出并校验 `.env` 存在；
2. 同步根目录 `README.md`，完整呈现 Phase 1–3 核心能力（含 P3-00 多屏流体排版、P3-01 有界自主权、DAG 补学栈、SRS 复习队列、教学观测与安全导出）、环境变量说明、一键启动与测试命令；
3. 前端「教学观测」审计长表增加 `sticky` 表头，滚动到底部时列标题仍清晰可见；
4. 消除交互实验标题、费曼摘要与掌握标准中偶发原始 `\(...\)` / `\[...\]` LaTeX 定界符直出的问题（统一走轻量行内公式规范化/渲染，不引入新依赖）。

---

## 2. 具体交付清单

### 2.1 一键启动脚本 (`scripts/dev.ps1` & `scripts/dev.sh`)
1. `scripts/dev.ps1`（Windows PowerShell 5.1 兼容）：
   - 检查 `backend/.env` 是否存在（若缺失则提示复制 `backend/.env.example` 并填入 `LLM_API_KEY`，不中断或给出明确指引）；
   - 启动后端 `uv run uvicorn app.main:app --host 127.0.0.1 --port 8000`（工作目录 `backend/`）与前端 `pnpm dev`（工作目录 `frontend/`）；
   - 仅监听回环地址 `127.0.0.1`，严禁暴露 `0.0.0.0`；
   - 按 `Ctrl+C` 时通过 `try / finally` 清理两个子进程，避免残留 8000/3000 监听。
2. `scripts/dev.sh`（POSIX shell / bash）：
   - 同样仅监听 `127.0.0.1`，使用 `trap` 在 `INT`/`TERM` 时清理前后端子进程。

### 2.2 同步根目录 `README.md`
- 简明清晰地更新项目定位、六大模块架构、Phase 1–3 已落地特性、环境配置（`LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`）、一键启动命令、手动前后端启动命令以及全部校验命令；
- 严禁写入任何真实 API Key。

### 2.3 审计长表 `sticky` 表头 (`frontend/src/components/analytics/ObservabilityModal.tsx` & `globals.css`)
- 为逐轮审计表格表头 `<th>` 增加 `position: sticky; top: 0; z-index: 1;` 与实色表面背景（`var(--bg-surface)` + 底部细线 `var(--border-hairline)`），确保在纵向滚动容器内不透底、不错位，在 `1280×800` 与 `2560×1440` 下均无横向溢出。

### 2.4 消除标题与掌握标准偶发原始 `\(...\)` 定界符
- 检查 `frontend/src/components/common/MarkdownMath.tsx`（及 `LearnerStatusPanel.tsx`、`SandboxWidgetViewer.tsx`、`StepSvgViewer.tsx`、`FeynmanDiffView.tsx`）：
  - 在 `MarkdownMath.tsx` 提供轻量行内公式规范化/渲染辅助（将行内 `\(...\)` 规范为 `$...$`、`\[...\]` 规范为 `$$...$$`，注意保护代码块/行内代码中的字面量）；
  - 为知识点「掌握标准 (`mastery_criteria`)」、费曼诊断摘要 (`summary`)、分步图解/交互实验标题 (`title` / `summary`) 启用轻量行内公式渲染（保持原有字号、行高与克制排版，不产生多余 `<p>` 边距）。
- 补充前端 Vitest 单元测试覆盖：
  - `\(...\)` 行内公式在掌握标准与实验标题中正确渲染为 KaTeX 且不显示原始定界符；
  - 审计长表表头具备 sticky 样式类名/结构。

---

## 3. 交付前必跑校验命令（全部全绿）

- 后端（`backend/` 下）：
  - `uv run ruff check .`
  - `uv run pytest`
- 前端（`frontend/` 下）：
  - `pnpm tsc --noEmit`
  - `pnpm vitest run`
  - `pnpm build`
