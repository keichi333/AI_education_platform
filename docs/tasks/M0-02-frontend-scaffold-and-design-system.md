# 工单 M0-02：前端脚手架、V1.1 共享 DTO、设计系统与三栏壳层（V1.1）

- **所属阶段**：Phase 0
- **前置依赖**：无（可与 `M0-01` 并行）
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`（V1.1 第 4/5 节）、`docs/frontend-design-spec.md`（V1.1）

---

## 1. 任务目标

在 `frontend/` 下初始化 Next.js (App Router) + React 19 + TypeScript (strict) + Tailwind CSS v4 工程，完整落地 V1.1 冻结的共享 TypeScript DTO、支持 `AbortSignal` 与分片解析的 POST SSE 客户端、防闪烁流式 KaTeX 渲染器、以及响应式的现代学术研究工作台三栏壳层。

---

## 2. 具体交付清单

1. **工程脚手架与依赖**：
   - Next.js App Router + React 19 + TypeScript strict + Tailwind CSS v4 + `pnpm`。
   - 安装依赖：`lucide-react`, `katex`, `react-markdown`, `remark-math`, `rehype-katex`, `dompurify`, `@types/dompurify`；测试依赖：`vitest`, `@testing-library/react`, `jsdom`。
   - `frontend/.env.example`：`NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000`。
2. **高级感视觉设计系统 (`globals.css` & `layout.tsx`)**：
   - 完整定义 `docs/frontend-design-spec.md` V1.1 色彩 CSS 变量（暖宣纸白 `#FAF9F6`、纯白卡片、发丝细边框、学院墨蓝 `#1E3A5F`、松石绿/暖琥珀/陶土橙/中性灰状态色）、中英混排字体栈、KaTeX 呼吸间距与克制平滑微动效。
3. **V1.1 冻结共享 DTO (`frontend/src/types/tutor.ts`)**：
   - **100% 逐字段对齐 `docs/architecture.md` V1.1 第 4 节与第 5 节**，完整定义所有枚举（`KnowledgeType`, `LearningStage`, `ConfidenceLevel`, `SessionInteractionState`, `TeachingAction`, `ScaffoldingLevel`, `VisualMode`, `DecisionSource`, `AssessmentKind`, `QuestionType`, `Verdict`, `ErrorType`, `UserIntent`, `PathNodeAnnotation`）和响应结构（`Course`, `MasteryPath`, `LearningModule`, `KnowledgePoint`, `MisconceptionItem`, `KPStatePublic`, `ContentBlockEnvelope`, `QuizCardPublic`, `PublicDecisionSummary`, `ChatMessagePublic`, `SessionMessagesSnapshot`, `TurnRequest`, `SSEEvent` 等）。
4. **REST & POST SSE 客户端 (`frontend/src/lib/api.ts` & `frontend/src/lib/sse.ts`)**：
   - REST 方法：`getHealth`, `getSamples`, `listCourses`, `ingestCourse`（支持 FormData 文件上传与 JSON 文本/示例导入）, `getPath`, `selectKp`, `getSessionMessages`, `requestQuizHint`, `submitQuiz`。
   - `streamTutorTurn(sessionId, payload, { onEvent, signal })`：使用 `fetch` POST + `ReadableStream` 逐块解码，完整处理 UTF-8 跨分片边界、`\r\n`/`\n\n` SSE 事件分隔、`event:` + 多行 `data:` 拼接、`AbortSignal` 中断清理与非 2xx HTTP 错误解析。
5. **高质感基础组件与响应式三栏壳层**：
   - `frontend/src/components/common/MarkdownMath.tsx`：
     - 支持 `isStreaming` 模式：在流式输出时检测未闭合的 `$...$` / `$$...$$`，对未闭合公式尾部安全暂缓 KaTeX 渲染避免红字闪烁；已完成消息使用 `React.memo` 保持 DOM 稳定；
     - 容器挂稳定属性 `data-message-id` 与 `data-block-id`，为 Phase 2 复合文本划选锚定留好底层结构。
   - `frontend/src/components/layout/StudioShell.tsx`：
     - 严格落实 V1.1 响应式断点：`>=1440px` 完整三栏（左 280px | 中自适应居中 `max-w-[740px]` | 右 320px）；`960px–1439px` 右栏收起为滑出抽屉；`<960px` 左右双侧栏折叠为抽屉。
   - `frontend/src/app/page.tsx`：渲染工作台初始骨架并展示后端 `/api/v1/health` 连通状态。
6. **单元测试**：
   - `frontend/src/lib/__tests__/sse.test.ts`：覆盖跨分片 UTF-8/JSON 拼接、全部 7 种 V1.1 SSE 事件（`turn_started`, `planning`, `token`, `quiz_card`, `state_update`, `done`, `error`）解析与 `AbortSignal` 取消行为；
   - `frontend/src/components/__tests__/markdown-math.test.tsx`：覆盖流式未闭合公式不崩溃/不抛错渲染及 `data-message-id`/`data-block-id` 属性存在性。

---

## 3. 禁止事项

- 禁止使用紫蓝渐变、厚重投影卡片或冗余装饰徽章。
- 禁止引入 CopilotKit、Ant Design、MUI 等重型 UI 框架。
- 禁止修改 `docs/architecture.md` 冻结 DTO 的字段名。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd frontend
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```
