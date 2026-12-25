# 工单 M1-04：MVP 高级感学习工作台联调与真实浏览器验收（V1.1）

- **所属阶段**：Phase 1（MVP 全栈合龙与视觉交互验收）
- **前置依赖**：`M0-02`, `M1-03C`
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`（V1.1）、`docs/frontend-design-spec.md`（V1.1）

---

## 1. 任务目标

把 `frontend/` 完整对接 Phase 1 后端全部 REST 与 SSE 接口，打造克制、通透、高级感的**现代学术研究工作台（Editorial Academic Studio）**，完整覆盖课程导入、首次自动导学、流式教学与公式防闪烁、服务端提示与测验卡幂等提交、刷新/断流恢复、课程终态与全部暂缓区分，并完成真实浏览器端到端联调验收。

---

## 2. 具体交付清单

1. **零摩擦课程导入与切换 (`frontend/src/components/ingest/CourseIngestView.tsx`)**：
   - 居中大留白优雅画布：支持拖拽/选择 `.md` / `.txt` / `.pdf` 文件或粘贴教材原文；
   - 从 `GET /api/v1/samples` 动态展示 2 份内置演示教材一键试用入口（清楚标明“实时动态拆解”）；
   - 输入学习目标，提供极简的三档学习者基础分段选择器（`基础入门 beginner` / `有一定基础 intermediate` / `基础扎实 advanced`）与可选的一行前置背景说明，提交后展示克制的平滑不确定进度反馈（不造假百分比）；导入失败时清晰展示后端 `error_message` 并保留用户输入；
   - 导入成功后无缝进入三栏工作台并自动以 `intent = "start"` 触发首轮导学（不渲染假用户气泡）；
   - 支持切换历史已有课程续学。
2. **左侧 Mastery Path 主路径面板 (`frontend/src/components/mastery-path/MasteryPathSidebar.tsx`)**：
   - 展示课程标题、精准总体掌握进度条（`tabular-nums`，基于 `path_progress_pct`）；
   - 按 `Module` 手风琴展示各 `KnowledgePoint`，严格通过极简状态点映射 `PathNodeAnnotation`：`● 松石绿（已掌握）`、`◐ 暖琥珀（已学覆盖/学习中）`、`↺ 陶土橙（建议先补前置）`、`○ 浅灰（待学习）`、`— 灰（暂缓）`；
   - 点击节点调用 `select-kp(action="focus")` 切换聚焦或回看；支持对当前/暂缓节点执行 `defer` / `undefer`。
3. **中间主线教学流 (`frontend/src/components/chat/TeachingStream.tsx` & `QuizCard.tsx`)**：
   - 顶部极简上下文条：当前模块 / 当前知识点名称 / 当前 `learning_stage` 胶囊 + 「暂缓跳过」按钮；
   - **文档流消息列表**：
     - AI 消息采用书籍级全宽排版（`MarkdownMath` 流式合帧 + 未闭合公式延迟防闪烁），每条消息顶部附低调可折叠单行「本轮教学决策」（展开可见 `action`, `decision_source`, `scaffolding_level`, `target_difficulty`, `allowed_actions`, `rationale`）；
     - 严格按 `turn_id` 隔离迟到 SSE 事件，杜绝切换课程或断流重连时的内容串台；
     - 自动平滑跟随底部，用户主动向上回看时不强抢滚动条。
   - **嵌入式随堂练习卡 (`QuizCard.tsx`)**：
     - 白色精装卡片 + `3px` 学院墨蓝左侧色条；
     - 内置「需要提示」按钮（调用 `POST /api/v1/quizzes/{quiz_id}/hint`，展开提示并温和标注“本次记为受助练习”）与幂等防双击「提交作答」按钮（携带 `request_id` 调用 `/submit`）；
     - 判题后原位展开松石绿/陶土红柔和反馈与解析，实时同步刷新左侧路径与右侧掌握度，并提供「继续下一步教学」按钮（触发 `intent = "continue"`，不造假用户气泡）；
     - 刷新页面后通过 `GET /api/v1/sessions/{session_id}/messages` 自动恢复未完成测验卡与已判题卡片状态。
   - **终态与异常恢复横幅**：
     - `course_completed === true`：沉静优雅的结课总结卡片，支持点击任意历史节点复习；
     - `all_remaining_deferred === true`：明确区别于结课，温和提示点击左侧暂缓节点恢复学习；
     - SSE 中断/报错：展示可点击「重新同步」或「重试」的克制提示条，同步调用 `/messages` 拉齐权威状态。
   - **底部极简悬浮输入框**：`Enter` 发送、`Shift+Enter` 换行；附带 2–3 个克制快捷意图按钮（发送对应 `action_hint`，如“换个例子讲”、“我来复述试试”、“出题检验一下”）。
4. **右侧学习状态面板 (`frontend/src/components/status/LearnerStatusPanel.tsx`)**：
   - 直观呈现当前知识点的**覆盖阶段 vs 量化掌握度 vs 质性检验状态 vs 独立应用次数**（一眼凸显“覆盖≠掌握”）；
   - 展示前置依赖清单及各自状态（点击未掌握前置可直接跳转巩固）；
   - 展示活跃误解列表（无则留白不堆废话）与最近教学决策时间线；
   - 响应式符合 V1.1 断点（`<1440px` 收起为平滑抽屉），且预留 Phase 2 旁问卡片槽位。
5. **自动化组件测试 + 真实联调验证**：
   - `frontend/src/components/__tests__/studio-flow.test.tsx`：覆盖 `QuizCard` 提示与幂等提交、`MasteryPathSidebar` 区分 `covered` 与 `mastered`、刷新恢复未完成测验卡、`all_remaining_deferred` 不显示结课庆祝、迟到 SSE 事件按 `turn_id` 丢弃。
   - 单机启动前后端并完成真实浏览器冒烟验证（汇报启动命令与验证结果）。

---

## 3. 禁止事项

- 严禁堆砌营销风装饰、廉价紫蓝渐变或冗余说明文案。
- 严禁前端硬编码模拟判题或跳过后端修改掌握度。
- 严禁破坏 `data-message-id` / `data-block-id` 稳定结构。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
