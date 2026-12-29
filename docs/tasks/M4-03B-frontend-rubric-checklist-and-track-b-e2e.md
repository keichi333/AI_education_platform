# 工单 M4-03B：Track B 前端 — `QuizCard` 分点量规核对清单与 Track B 全栈验收

- **所属阶段**：Phase 4（Track B 前端，严格在 `M4-03A` 后端验收后启动）
- **前置依赖**：`M4-03A`（后端 577/577 + 真实模型闭环已验收）
- **执行方**：Codex（前端会话）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v4.md`（第 3 节）、`docs/frontend-design-spec.md`（V2.0 纯色零渐变规范）

---

## 1. 任务目标

把 `M4-03A` 后端已经就绪的全学科结构化分点量规评分结果（`QuizCardPublic.criteria_results`）以克制、清晰的 **UI V2.0 纯色实面风格** 呈现在随堂练习卡 `QuizCard` 中：
1. **同步 TypeScript 共享 DTO**（`frontend/src/types/tutor.ts`）：新增 `CriterionResult` 并在 `QuizCardPublic` 扩展可选 `criteria_results?: CriterionResult[]`（向后兼容历史消息）；
2. **`QuizCard` 判后分点量规核对清单（`frontend/src/components/chat/QuizCard.tsx` & `globals.css`）**：
   - **未判题态（`status !== "graded"`）**：绝不渲染量规区域；
   - **已判题态（`status === "graded"` 且 `criteria_results?.length > 0`）**：在总反馈与解析之间渲染紧凑的「得分要点核对」清单（如 `得分要点 · 2/4 达标`），每条清晰展示：
     - 状态图标与色标（全实色零渐变）：`met`（松石绿 `--status-mastered` `CheckCircle2` + `已达标`）、`partial`（暖琥珀 `--status-covered` `CircleDot` + `部分达标`）、`missed`（陶土橙红 `--status-gap` `CircleX` + `待补全`）；
     - 要点描述 `description`（通过 `<InlineMath>` 支持跨学科行内公式渲染）；
     - 简短评注 `note`（若非空，低调次要字色显示在下一行）；
   - 保持 `1280×800` 与 `2560×1440` 零横向溢出，且严格遵守 `globals.css` 零渐变红线（`studio-surfaces.test.ts` 必须通过）。
3. **自动化测试**：补充前端 Vitest 测试覆盖未判题隐藏、判后 `met / partial / missed` 逐条渲染、行内公式渲染、无 `criteria_results` 旧数据兼容与零渐变回归。

---

## 2. 具体交付清单（改动严格限定在 `frontend/`）

### 2.1 类型同步 (`frontend/src/types/tutor.ts`)
1. 新增：
   ```ts
   export type CriterionStatus = "met" | "partial" | "missed";

   export interface CriterionResult {
     id: string;
     description: string;
     status: CriterionStatus;
     note: string;
   }
   ```
2. 在 `QuizCardPublic` 中新增可选字段 `criteria_results?: CriterionResult[];`。

### 2.2 `QuizCard` 分点核对视图 (`frontend/src/components/chat/QuizCard.tsx` & `frontend/src/app/globals.css`)
- 仅在 `quiz.status === "graded" && (quiz.criteria_results?.length ?? 0) > 0` 时渲染 `<section className="rubric-checklist" aria-label="得分要点核对">`；
- 顶部单行标题：`得分要点` + 右侧简洁统计（例如 `已达标 1 / 4`）；
- 每条列表项 `<li data-status={item.status}>`：
  - 使用 `lucide-react` 图标配合纯色语义状态标签（`已达标` / `部分达标` / `待补全`）；
  - `description` 使用 `<InlineMath>{item.description}</InlineMath>`；
  - `note.trim()` 非空时渲染 `<p className="rubric-note"><InlineMath>{item.note}</InlineMath></p>`；
- 样式严格落在 `globals.css` 纯色实面体系内（`--bg-canvas` / `--bg-surface` / `--status-mastered-soft` / `--status-covered-soft` / `--status-gap-soft`，**严禁任何 gradient**）。

### 2.3 自动化测试 (`frontend/src/components/__tests__/rubric-checklist.test.tsx` 或扩展 `studio-flow.test.tsx`)
覆盖以下测试场景：
1. 未判题（`status: "awaiting_input"`）的 `QuizCard` 即使数据异常带入也不展示得分要点清单；
2. 判题完成（`status: "graded"`）后，正确展示 `met / partial / missed` 三态标签、统计计数、`<InlineMath>` 行内公式与评注；
3. 历史旧题卡（`criteria_results` 为 `[]` 或 `undefined`）不渲染空清单容器，零报错；
4. 既有 75 项测试（含 `studio-surfaces.test.ts` 零渐变检查）全部通过。

---

## 3. 交付前必跑校验命令（全部全绿）

- `pnpm tsc --noEmit`
- `pnpm vitest run`
- `pnpm build`
