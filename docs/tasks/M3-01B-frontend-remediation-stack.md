# 工单 M3-01B：前端 — 前置补学栈面包屑、旁问一键补前置与回归体验

- **所属阶段**：Phase 3（模块 1/3 前端）
- **前置依赖**：`M3-01A` 验收通过
- **执行方**：Executor（Codex / Antigravity）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v3.md`（第 2 节）、`docs/frontend-design-spec.md`（V1.2）

---

## 1. 任务目标

将 `M3-01A` 的 DAG 自动前置回溯补学栈以克制、清晰的现代学术工作台视觉呈现给学生：
- 进入前置补学时，在主教学流顶部展示清晰的回溯面包屑条与「返回原知识点」操作；
- 旁问分支结案提炼出 `prereq_gap_kp_id` 时，提供一键「去补前置：<前置名>」入口；
- 路径栏直观区分“原卡壳节点”与“正在补学的前置节点”，补学达标回弹后状态与视图平滑同步。

---

## 2. 具体交付清单（改动严格限定在 `frontend/`）

1. **DTO 与 API 客户端同步 (`frontend/src/types/tutor.ts` & `frontend/src/lib/api.ts`)**：
   - 新增 `RemediationReason`、`RemediationFrame`；
   - 在 `SessionPublic` 补齐 `remediation_stack: RemediationFrame[]`；
   - 在 `SSEEvent` 的 `state_update` 中兼容接收可选 `remediation_stack?: RemediationFrame[]`；
   - 在 `api.ts` 新增 `pushRemediation(sessionId, payload)` 与 `popRemediation(sessionId, action)`。
2. **状态同步 (`frontend/src/lib/useStudio.ts`)**：
   - 接入 `pushRemediation` / `popRemediation` 操作（带防重入锁与统一错误提示）；
   - 处理 `state_update` 时同步更新 `session.remediation_stack`、`session.mode` 与 `session.active_kp_id`，确保自动压栈与自动回弹无需手动刷新即可即时更新界面。
3. **补学栈面包屑条 (`frontend/src/components/chat/TeachingStream.tsx` & `globals.css`)**：
   - 当 `session.remediation_stack.length > 0` 时，在 `.context` 下方展示克制、细线分隔的补学面包屑条（暖琥珀细边，绝不做刺眼大横幅）：
     - 展示链路（支持多层嵌套）：如 `补学回溯：主线「原知识点」 › 正在补「前置知识点」`；
     - 提供「返回原知识点」按钮（调用 `popRemediation("cancel")`；存在未完成测验或忙碌时禁用）。
4. **旁问一键「去补前置」与路径栏视觉反馈 (`BranchRailCard.tsx`、`MasteryPathSidebar.tsx`)**：
   - 当已结案旁问分支的 `takeaway.prereq_gap_kp_id` 指向课程中真实存在且为当前知识点合法前置的节点（且不在当前补学栈中）时，在分支卡片摘要下方显示极简操作按钮 `去补前置：<知识点名>`，点击调用 `pushRemediation({ prereq_kp_id, reason: "branch_prereq_gap", trigger_detail: takeaway.one_line_summary })` 并平滑切回主线；
   - 在 `MasteryPathSidebar` 中为当前补学栈中的目标前置与原挂起节点增加克制的状态标注（如小号 `补学中` / `待回弹`，不破坏 V1.2 排版与层级）。
5. **前端测试与真实浏览器验收 (`frontend/src/components/__tests__/remediation.test.tsx`)**：
   - 单元测试覆盖：补学面包屑单层/多层渲染、`popRemediation` 退栈同步、旁问 `prereq_gap_kp_id` 一键压栈按钮显隐与调用、以及 SSE `state_update` 实时更新 `remediation_stack`；
   - 真实浏览器结合 `deepseek-flash` 走通至少一次前置补学压栈 → 补学面包屑展示 → 回归原知识点（含 1440px 与 2560px 视口视觉检查），验收后关闭临时服务进程。

---

## 3. 禁止事项

- 严禁修改 `backend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。
- 严禁破坏 V1.2 多分辨率流体排版、跨 KaTeX/SVG 划选锚定或既有 43 项前端测试。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
