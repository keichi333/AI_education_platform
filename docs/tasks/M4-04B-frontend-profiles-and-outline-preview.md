# 工单 M4-04B：Track C 前端 — 跨课程长期档案、交互式大纲预览修订与 Track C 收官

- **所属阶段**：Phase 4（Track C 前端，严格在 `M4-04A` 后端验收后启动）
- **前置依赖**：`M4-04A`（后端 592/592 + 真实模型闭环已验收）
- **执行方**：Codex（前端会话）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v4.md`（第 4 节）、`docs/frontend-design-spec.md`（V2.0 纯色零渐变规范）

---

## 1. 任务目标

把 `M4-04A` 后端已就绪的「跨课程长期学习者档案」与「交互式大纲 Preview → Diff → Commit」以克制、通透的 **UI V2.0 纯色实面风格** 接入入课工作台，完成 Track C 与 Phase 4 全栈合龙：
1. **同步 TypeScript 共享 DTO 与 API 客户端**（`frontend/src/types/tutor.ts` & `frontend/src/lib/api.ts`）：
   - 新增 `LongTermProfilePublic`、`PreviewPathPublic`、`CommitPathRequest`；
   - 新增 `getLearnerProfile()`、`resetLearnerProfile()`、`previewCoursePath(...)`、`commitCoursePath(...)`；
2. **入课页跨课程长期档案条（`CourseIngestView.tsx`）**：
   - 进入入课页时加载 `GET /api/v1/learner-profile`；当用户有历史沉淀（`total_independent_evals > 0` 或 `effective_level !== declared_level` 或 `updated_at != null`）时，在表单顶部以一张克制的纯白实面卡片呈现「长期学习档案」（当前层次、能力估计 $\theta$、累计独立评测/结课数、主要错因），默认自动带入其 `effective_level` 与 `prior_knowledge`，并提供「重置档案」按钮（调用 `POST /api/v1/learner-profile/reset` 并即时刷新表单默认值）；
3. **交互式大纲预览与修订（Preview → Commit）**：
   - 在入课表单提供主按钮「预览学习路径」（调用 `/courses/preview-path`）与低调次按钮「直接开始学习」（保留原有 `/courses/ingest` 一键路径零破坏）；
   - 进入大纲预览态后，展示可编辑的课程标题、学习目标与模块列表：
     - 支持**模块上移/下移重排**（同步更新顺序）；
     - 支持**编辑知识点名称**、**删除单个知识点**（禁止删空全部模块/节点，删除节点时自动清理其他节点对它的 `prerequisite_ids` 避免前端造出悬空依赖）；
     - 支持**勾选「已掌握，跳过」**（写入 `pre_mastered_kp_ids`，明确显示“已勾选 N 个跳过项”）；
     - 显示简洁的**修订摘要**（例如“已调整模块顺序 / 已跳过 1 个已掌握知识点 / 已移除 1 个知识点”）；
     - 点击「确认并开始学习」调用 `POST /api/v1/courses/commit-path`，若后端返回 `422`（DAG 校验失败）或 `404`（草稿过期）清晰展示错误并允许继续调整或返回重新生成；成功后平滑进入学习工作台（自动聚焦首个未掌握节点）；
4. **严格遵守 UI V2.0 纯色零渐变红线**（`globals.css` 不含 `linear-gradient`/`radial-gradient`，`1280×800` 与 `2560×1440` 均零横向溢出）。

---

## 2. 具体交付清单（改动严格限定在 `frontend/`）

### 2.1 类型与 API (`frontend/src/types/tutor.ts` & `frontend/src/lib/api.ts`)
1. `frontend/src/types/tutor.ts`：
   - 新增 `LongTermProfilePublic`、`PreviewPathPublic`、`CommitPathRequest`（字段与后端 `domain/models.py` 100% 一致）；
2. `frontend/src/lib/api.ts`：
   - 新增 `getLearnerProfile(): Promise<LongTermProfilePublic>`；
   - 新增 `resetLearnerProfile(): Promise<LongTermProfilePublic>`；
   - 新增 `previewCoursePath(input: IngestInput): Promise<PreviewPathPublic>`（复用与 `ingestCourse` 相同的 `FormData` / JSON 构造逻辑）；
   - 新增 `commitCoursePath(body: CommitPathRequest): Promise<IngestResponse>`。

### 2.2 入课页与大纲预览修订 (`frontend/src/components/ingest/CourseIngestView.tsx`、`frontend/src/app/page.tsx`、`frontend/src/app/globals.css`)
- 保持原有样例选择、粘贴文本、上传文件与三档基础选择器完整可用；
- 长期档案卡片：仅在存在长期沉淀记录时展示（空新用户不额外占空间），支持一键重置且有禁用防双击保护；
- 大纲预览视图（`OutlinePreview`）：
  - 顶部返回按钮「返回修改教材」、可编辑课程标题；
  - 每个模块卡片含模块名、目标与 `上移 / 下移` 按钮；
  - 每个知识点行含名称编辑/展示、类型标签、先修依赖提示、「已掌握跳过」切换复选框（`aria-pressed` 或 `<input type="checkbox">`）与「移除」按钮；
  - 底部固定操作栏：修订摘要 +「确认并开始学习」主按钮（提交成功后复用现有 `onReady(ingestResponse)` 回调无缝切入工作台）；
- 兼容既有 `studio-flow.test.tsx` 等全部前端测试（不破坏既有「生成学习路径」/样例启动流程选择器，或确保向后兼容）。

### 2.3 自动化测试 (`frontend/src/components/__tests__/outline-and-profile.test.tsx`)
覆盖以下测试场景：
1. 入课页加载已有长期档案，展示能力 $\theta$ 与层次并预填表单；点击「重置档案」调用 `POST /learner-profile/reset` 后恢复默认；
2. 点击「预览学习路径」调用 `/courses/preview-path` 渲染模块与知识点，执行模块下移、移除一个知识点（验证后置节点悬空前置被自动清理）、勾选一个「已掌握跳过」，再点击「确认并开始学习」验证 `/courses/commit-path` 请求载荷（含 `draft_id`、新顺序 `modules`、`pre_mastered_kp_ids`）并进入工作台；
3. `commit-path` 返回 422/404 时清晰展示错误提示，不崩溃；
4. 全部既有 81 项测试（含 `studio-surfaces.test.ts` 零渐变检查）100% 通过。

---

## 3. 交付前必跑校验命令（全部全绿）

- `pnpm tsc --noEmit`
- `pnpm vitest run`
- `pnpm build`
