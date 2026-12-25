# 工单 M1-04：MVP 高级感学习工作台前端联调（六大模块闭环完整体验）

- **所属阶段**：Phase 1（MVP 全栈合龙与可视化体验）
- **前置依赖**：`M0-02`, `M1-03`
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`、`docs/frontend-design-spec.md`

---

## 1. 任务目标

把 `frontend/` 完整对接 Phase 1 后端 API 与 SSE 流，打造克制、高级、沉浸的**现代学术研究工作台（Editorial Academic Studio）**，实现从「导入教材 → 动态拆解主路径 → 自适应流式教学 → 嵌入式随堂测验卡 → 实时掌握度与路径点亮」的端到端流畅体验。

---

## 2. 具体交付清单

1. **零摩擦课程导入与切换体验 (`frontend/src/components/ingest/CourseIngestView.tsx`)**：
   - 居中大留白优雅画布：支持拖拽/选择上传 `.md` / `.txt` / `.pdf` 文件，或直接粘贴教材片段；
   - 提供「一键试用示例教材（实时动态拆解）」按钮（从 `GET /api/v1/samples` 拉取，点击后填入并走真实 `POST /api/v1/courses/ingest` 管线）；
   - 输入一句话学习目标，提交后展示克制优雅的多步进度反馈（解析教材文本 → 拆解知识点与前置依赖 DAG → 构建学习路径）；
   - 若已有历史课程，顶部或左侧支持快速切换已有课程继续续学。
2. **左侧 Mastery Path 主路径面板 (`frontend/src/components/mastery-path/MasteryPathSidebar.tsx`)**：
   - 显示课程名、柔和精准的总体掌握进度条（`tabular-nums`）；
   - 按 `Module` 手风琴展示各 `KnowledgePoint`，通过极简状态点直观区分：`● 松石绿（真实掌握）`、`◐ 暖琥珀（已学覆盖/待独立验证）`、`○ 浅灰（未开始）`、`↺ 陶土橙（建议先补前置）`、`— 灰（暂缓）`；
   - 点击任意知识点可调用 `select-kp` 切换聚焦或回看，底部保留「导入新教材」入口。
3. **中间主线教学流 (`frontend/src/components/chat/TeachingStream.tsx` & `QuizCard.tsx`)**：
   - 顶部极简上下文条：当前模块 / 当前知识点名称 / 当前阶段标签 + 轻巧的「暂缓跳过」操作；
   - **文档流风格消息列表**：
     - AI 老师回答采用宽幅纯净排版（`MarkdownMath` 完美渲染中文与 KaTeX 公式），顶部附带低调可折叠单行「本轮教学决策」（点击展开查看 `allowed_actions` 与 `rationale`，默认折叠保持极简）；
     - 流式输出期间显示柔和脉冲光标，自动平滑跟随但不抢夺用户向上回看时的滚动位置；
     - 学生输入消息采用克制浅暖灰窄卡片。
   - **嵌入式随堂练习卡 (`QuizCard.tsx`)**：
     - 白色精装卡片 + `3px` 学院墨蓝左侧色条；支持单选点击、数值/简答输入与「提交作答」/「需要提示」；
     - 提交后调用 `POST /api/v1/quizzes/{quiz_id}/submit`，卡内原位平滑呈现判题反馈（松石绿 / 陶土红）与解析，并同步刷新左侧路径与右侧掌握度仪表；提供一键「继续下一步教学」触发下一轮闭环。
   - **底部极简悬浮输入框**：支持 `Enter` 发送、`Shift+Enter` 换行，附带 2–3 个克制的快捷意图按钮（如“用例子再讲一遍”、“我来复述试试”、“出题检验一下”）。
4. **右侧学习状态与可观测面板 (`frontend/src/components/status/LearnerStatusPanel.tsx`)**：
   - 清晰直观呈现当前知识点的**「覆盖阶段 vs 量化掌握度 vs 质性检验状态」**（视觉上强化“覆盖≠掌握”理念）；
   - 展示当前知识点的前置依赖清单及其掌握状态；
   - 展示当前活跃误解列表（有则显示，无则保持留白，不堆“暂无数据”废话）；
   - 展示最近决策轨迹（极简时间线，直观展现 Agent 如何自主切换讲解/提问/费曼/出题/推进）；
   - 保留清晰布局结构，以便 Phase 2 在同一右栏无缝接入「划选旁问卡片」。
5. **主页面编排与测试**：
   - `frontend/src/app/page.tsx`：整合课程导入态与三栏学习工作台态，处理加载、断流重试、后端未配置 API Key 时的友好提示。
   - `frontend/src/components/__tests__/quiz-and-stream.test.tsx`：组件测试覆盖 `QuizCard` 提交与反馈渲染、`MasteryPathSidebar` 状态点区分（covered vs mastered）、以及决策详情折叠展开行为。

---

## 3. 禁止事项

- 严禁堆砌营销风装饰、廉价渐变色块或冗余引导废话（遵循“靠布局表达层次”原则）。
- 严禁在前端绕过后端直接修改掌握度状态。
- 严禁破坏 `data-message-id` 纯文本容器结构（为 Phase 2 划选旁问留好底层兼容）。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
并在汇报中说明联调情况与测试结果。
