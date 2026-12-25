# 工单 M0-02：前端工程脚手架、高级感设计系统与三栏布局壳层

- **所属阶段**：Phase 0
- **前置依赖**：无（可与 `M0-01` 并行）
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`、`docs/frontend-design-spec.md`

---

## 1. 任务目标

在 `frontend/` 下初始化 Next.js (App Router) + React 19 + TypeScript + Tailwind CSS v4 项目，落实 `docs/frontend-design-spec.md` 的**现代学术研究工作台（Editorial Academic Studio）**视觉设计系统、类型契约、API/SSE 客户端封装与基础三栏壳层。

---

## 2. 具体交付清单

1. **工程脚手架与依赖**：
   - `frontend/` 使用 Next.js App Router + TypeScript strict + Tailwind CSS v4 + `pnpm`。
   - 安装必要依赖：`lucide-react`, `katex`, `react-markdown`, `remark-math`, `rehype-katex`, `dompurify`, `@types/dompurify`；测试依赖：`vitest`, `@testing-library/react`, `jsdom`。
   - `frontend/.env.example`：`NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000`。
2. **高级感设计系统与全局样式**：
   - `frontend/src/app/globals.css`：完整定义 `docs/frontend-design-spec.md` 中的色彩 CSS 变量（`--bg-canvas: #FAF9F6`、`--bg-surface`、`--bg-subtle`、`--accent-primary: #1E3A5F`、`--status-mastered`、`--status-covered`、`--status-gap` 等）、排版规则、KaTeX 呼吸间距样式与平滑微动效。
   - `frontend/src/app/layout.tsx`：配置优雅的中英混排字体栈与页面元数据，避免廉价渐变和视觉噪音。
3. **前后端共享类型与网络客户端**：
   - `frontend/src/types/tutor.ts`：严格对齐 `docs/architecture.md` 的 TypeScript 接口定义（`Course`, `MasteryPath`, `LearningModule`, `KnowledgePoint`, `KPState`, `PedagogicalDecision`, `ChatMessage`, `QuizCard`, `QuizSubmitResponse`, `SSEEvent`）。
   - `frontend/src/lib/api.ts`：封装 REST 请求函数（`getHealth`, `getSamples`, `listCourses`, `ingestCourse`, `getPath`, `selectKp`, `getMessages`, `submitQuiz`）与异步 SSE 流解析器 `streamTutorTurn(...)`（正确处理分片 chunk、`event:` 与 `data:` 边界解析与异常中止）。
4. **基础展示组件与高颜值壳层**：
   - `frontend/src/components/common/MarkdownMath.tsx`：基于 `react-markdown` + `remark-math` + `rehype-katex` 封装的书籍级排版渲染组件，包裹独立 `data-message-id` 容器以兼容 Phase 2 划选锚定。
   - `frontend/src/components/layout/StudioShell.tsx`：响应式三栏学术工作台骨架（左 280px 可折叠路径栏 / 中 max-w-740px 主线教学流 / 右 320px 状态与未来旁问栏），含柔和极简顶栏与占位空态。
   - `frontend/src/app/page.tsx`：渲染工作台首页占位视图（支持展示后端健康连通状态）。
5. **单元测试**：
   - `frontend/src/lib/__tests__/sse-parser.test.ts`：覆盖 `streamTutorTurn` 的分包拼接、多事件类型（`planning` / `token` / `quiz_card` / `state_update` / `done` / `error`）解析测试。

---

## 3. 禁止事项

- 禁止使用紫蓝营销风渐变、厚重投影卡片或无关装饰徽章。
- 禁止引入 CopilotKit、Ant Design、MUI 等重型 UI 框架。
- 禁止在前端硬编码假课程数据冒充真实接口（Mock 仅允许出现在单元测试中）。

---

## 4. 验收命令（交付前必跑且全绿）

在 `frontend/` 目录下运行：
```powershell
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
并在汇报中列出新增文件清单与命令输出摘要。
