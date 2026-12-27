# 工单 M3-03B：前端 — 教学决策可观测面板、一键科研导出与 Phase 3 全栈验收（Phase 3 收官 3/3）

- **所属阶段**：Phase 3（前端三连收官 3/3）
- **前置依赖**：`M3-02B` 与 `M3-03A` 均验收通过
- **执行方**：Executor（Codex / Antigravity）
- **必读文档**：根目录 `AGENTS.md`、`PROGRESS.md`、`docs/architecture-v3.md`（第 4、6 节）、`docs/frontend-design-spec.md`（V1.2）

---

## 1. 任务目标

打造面向横向汇报与学术研究的高级感「教学观测」面板，支持一键导出 JSON/CSV 科研日志，并完成整个 Phase 3 全部 8 项验收标准的真实浏览器端到端验收。

---

## 2. 具体交付清单（改动严格限定在 `frontend/`）

1. **DTO 与 API 客户端 (`frontend/src/types/tutor.ts` & `frontend/src/lib/api.ts`)**：
   - 新增 `AnalyticsSummaryPublic`、`AnalyticsDistributionsPublic`、`TurnAuditPublic`、`KPSnapshotAnalyticsPublic`、`SessionAnalyticsPublic`；
   - 新增 `getSessionAnalytics(sessionId)` 与 `exportSessionUrl(sessionId, format: "json" | "csv")` / 触发安全下载工具方法（通过 `fetch` + `Blob` 下载，兼容错误处理与文件名提取）。
2. **教学观测面板 (`frontend/src/components/analytics/ObservabilityModal.tsx` & `StudioShell.tsx` & `globals.css`)**：
   - 在工作台顶栏右侧（`切换课程` 旁）增加克制入口按钮「教学观测」，点击打开全尺寸居中工作表/对话框（`<dialog>`，遵循暖纸白 + 学院墨蓝 Editorial Academic Studio 风格，支持 `Esc` 与右上角关闭，适配 `1280×800` 笔记本与 `2560×1440` 2K 宽屏）：
     - **顶部指标条**：总教学轮次、首字延迟中位数、独立验证通过率、旁问分支数（含已回流数）、前置补学次数、到期复习数；
     - **纯原生 SVG/CSS 克制图表**（严禁引入 ECharts/Recharts 等重型库）：
       1. 各知识点掌握度与记忆保持率对照水平条图；
       2. 规划决策来源分布（`llm_planner` / `guardrail_fastpath` / `user_intent_fastpath` / `fallback`）与教学动作分布；
       3. 学生语义意图（`student_intent`）分布图（直观展示自主探索 vs 老师拉回）；
     - **逐轮决策审计表**：展示序号、知识点、线程、教学动作、规划来源、语义意图、视觉模式、目标难度、首字延迟、总耗时、模型调用/重试次数；
     - **一键科研导出**：顶栏提供「导出 JSON」与「导出 CSV」两个清晰按钮，下载完整研究日志并在失败时温和提示。
3. **前端测试 (`frontend/src/components/__tests__/analytics.test.tsx`)**：
   - 覆盖打开/关闭「教学观测」面板、空会话零值渲染、完整会话 KPI/图表/审计表渲染，以及点击导出 JSON / CSV 触发正确端点与文件下载。
4. **Phase 3 真实浏览器全栈验收（真实 `deepseek-flash` + 独立内存库）**：
   - 完整走通 `docs/architecture-v3.md` 第 6 节全部 8 项验收标准（前置补学压栈/回弹、SRS 到期与设置更新、教学观测面板渲染与 JSON/CSV 导出），检查 `1280×800` 与 `2560×1440` 视口无溢出与零控制台报错；
   - 验收结束后务必关闭临时前后端进程与浏览器，不留脏数据库文件。

---

## 3. 禁止事项

- 严禁引入重型图表库（必须使用轻量原生 SVG / CSS 实现克制学术风图表）。
- 严禁修改 `backend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
