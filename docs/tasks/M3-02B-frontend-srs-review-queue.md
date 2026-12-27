# 工单 M3-02B：前端 — SRS 到期复习提醒、复习队列与记忆保持率视图（Phase 3 前端 2/3）

- **所属阶段**：Phase 3（前端三连 2/3）
- **前置依赖**：`M3-01B` 与 `M3-02A` 均验收通过
- **执行方**：Executor（Codex / Antigravity）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v3.md`（第 3 节）、`docs/frontend-design-spec.md`（V1.2）

---

## 1. 任务目标

将 `M3-02A` 的间隔复习调度能力以克制、清晰的方式融入学术工作台：
- 左侧路径栏直观呈现到期复习计数与轻量复习队列，支持一键跳入到期知识点巩固；
- 右侧学习状态栏展示当前知识点的记忆保持率（`retrievability`）与下次复习时间，并支持微调目标保持率（`desired_retention`）；
- 严守「掌握与遗忘解耦」——已掌握节点保持绿色掌握身份，仅以克制的暖琥珀小点/提示标识“待复习”。

---

## 2. 具体交付清单（改动严格限定在 `frontend/`）

1. **DTO 与 API 客户端 (`frontend/src/types/tutor.ts` & `frontend/src/lib/api.ts`)**：
   - 新增 `RetentionPublic`、`ReviewTaskPublic`、`ReviewQueueResponse`；
   - 在 `KPStatePublic` 补齐可选 `retention?: RetentionPublic | null`；
   - 在 `api.ts` 新增 `getReviewQueue(pathId)` 与 `updateReviewSettings(pathId, desiredRetention)`。
2. **路径栏到期复习入口 (`MasteryPathSidebar.tsx` & `useStudio.ts` & `globals.css`)**：
   - 加载/同步路径快照后按需拉取 `getReviewQueue(pathId)`；
   - 当存在到期复习节点（`due_count > 0`）时，在路径栏顶部进度条下方展示极简折叠项「到期复习（N）」，展开后按遗忘风险顺序列出到期知识点、保持率与简短原因，点击直接聚焦该节点开始复习；
   - 在路径列表中，对 `retention?.is_due === true` 的节点附带克制小标（如暖琥珀圆点或 `待复习` 提示），不抹除其已掌握视觉身份。
3. **学习状态栏记忆曲线与目标保持率 (`LearnerStatusPanel.tsx`)**：
   - 当当前节点存在 `state.retention` 时，在状态栏「掌握指标」下方补充克制的 3 项指标：记忆保持率（如 `86%`）、下次复习时间（友好相对/日期文案）、已复习次数；
   - 在复习队列区域或状态栏提供极简目标保持率切换（如 `85% / 90% / 95%` 三档分段或数值选择），调用 `updateReviewSettings()` 实时刷新队列与下次复习时间。
4. **前端测试 (`frontend/src/components/__tests__/srs.test.tsx`)**：
   - 覆盖到期复习队列渲染、点击到期项调用 `select-kp(focus)`、状态栏保持率展示、`desired_retention` 切换调用 `/review-settings` 并更新视图，以及无 `retention` 数据时零报错优雅隐藏。

---

## 3. 禁止事项

- 严禁修改 `backend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。
- 严禁破坏 V1.2 多屏排版、既有划选旁问、费曼双图或既有前端自动化测试。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
