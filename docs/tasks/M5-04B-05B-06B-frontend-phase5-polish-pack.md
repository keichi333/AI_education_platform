# 工单 M5-04B / M5-05B / M5-06B（前端收官三连打包）：Phase 5 三项极轻高光交互 + FSRS-6 标签同步

- **所属阶段**：Phase 5 前端收官打包（纯前端工单，零后端改动；全部 6 个 Phase 5 后端模块均已验收提交）
- **负责方**：前端 Codex（执行官）
- **前置依赖**：`M5-01A`–`M5-06A` 后端全部验收提交（743/743 全绿）；详细契约见 [docs/architecture-v5.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/architecture-v5.md) 第 5、6、7、8 节与 [docs/frontend-design-spec.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/frontend-design-spec.md) V3.0
- **核心目标**：以**「高惊艳度 × 零界面臃肿 × V3.0 纯净冷白零渐变」**为底线，一次补齐 Phase 5 后端新能力的全部前端呈现：
  1. **`M5-04B` 三阶渐进提示阶梯**：复用 `QuizCard` 原有「需要提示」按钮，依次呈现 `1/3 轻点拨 → 2/3 核心线索 → 3/3 分步拆解` 累积提示；
  2. **`M5-05B` NotebookLM 式 `[原文]` 溯源浮窗**：在符合防作弊边界的讲解消息与当前知识点头栏渲染极轻 `[原文]` 角标，点击按需请求 `/courses/{course_id}/chunks?ids=...` 展示教材原文片段；
  3. **`M5-06B` 费曼「小迷糊同伴」挑战卡片**：在 `TeachingStream` 中新增轻盈纯色 `FeynmanPersonaCard` 渲染 `feynman_persona` 内容块，与既有隐去原文回忆卡、`/peek` 与 `FeynmanDiffView` 无缝衔接；
  4. **顺手标签同步**：将右栏 [LearnerStatusPanel.tsx](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/frontend/src/components/status/LearnerStatusPanel.tsx#L89) 中的静态小字 `FSRS-5` 更新为 `FSRS-6`。

---

## 1. 严守红线（交付否决项）

1. **视觉 V3.0 绝对红线**：严禁任何 `linear-gradient` / `radial-gradient` / 暖黄底色（`#f5f4ef`/`#efece5`/`#faf9f6`），全量通过既有 `studio-surfaces.test.ts`；新增元素靠留白与 `1px` 细线表达层次，绝不堆砌厚重徽章或冗余辅助说明文字。
2. **纯前端范围与四屏适配**：不修改 `backend/` 下任何文件；确保 `1280×800`、`1440×900`、`1920×1080`、`2560×1440` 四种视口零横向溢出、溯源浮窗不裁切、尊重 `prefers-reduced-motion`。
3. **防作弊边界**：
   - 未启用提示前绝不显示预存提示；提示按钮必须按 `1 → 2 → 3` 显式传 `{ level }` 防止双击跳阶，用满 `3/3` 后禁用；
   - `[原文]` 溯源按钮**严禁**出现在测验卡、费曼复述提示消息、或未点击 `/peek` 的费曼隐去原文回忆状态及待作答测验状态下的知识点头栏。
4. **保持锚点与划选兼容**：`FeynmanPersonaCard` 等新增内容块必须保留 `data-message-id` 与 `data-block-id` 复合锚点，不破坏既有正文/公式/SVG 划选与旁问回流。

---

## 2. 具体实现范围与文件清单

### 2.1 共享契约、API 与流式钩子同步
- **`frontend/src/types/tutor.ts`**：
  - `QuizCardPublic` 新增可选字段：`hints_given?: string[]`、`max_hints?: number`；
  - `QuizHint` 扩展：`hint_level: number`、`max_hints: number`、`hints_given: string[]`、`has_more_hints: boolean`；
  - 新增 `CourseChunkPublic`（`chunk_id`, `page_or_section`, `heading`, `text`）与 `CourseChunksResponse`（`course_id`, `chunks`, `missing_ids`）；
  - 新增 `FeynmanPersonaPayload`（`persona_name`, `stance`, `confused_statement`, `guiding_prompt`）；
  - `ContentBlockEnvelope.type` 扩展加入 `"feynman_persona"`；
  - `ChatMessagePublic` 新增可选字段：`source_chunk_ids?: string[]`；
  - `SSEEvent`：`block_start.data.block_type` 加入 `"feynman_persona"`；`done.data` 新增可选 `source_chunk_ids?: string[]`。
- **`frontend/src/lib/api.ts`**：
  - `requestQuizHint(quizId: string, level?: number)`：当 `level !== undefined` 时 POST JSON `{ level }`，否则保持无 body POST 兼容；
  - 新增 `getCourseChunks(courseId: string, ids: string[])`：GET `/courses/${encodeURIComponent(courseId)}/chunks?ids=${encodeURIComponent(ids.join(","))}`。
- **`frontend/src/lib/streamThread.ts`**：
  - 处理 `case "done":` 时将 `source_chunk_ids: event.data.source_chunk_ids ?? m.source_chunk_ids` 写入助手消息状态，确保流式结束瞬间即可渲染 `[原文]` 角标。
- **`frontend/src/lib/useStudio.ts`**：
  - 升级 `hint(quiz: QuizCardPublic)`：根据当前已展示阶数（`quiz.assistance_used ? (quiz.hints_given?.length || (quiz.hint_text ? 1 : 0)) : 0`）与 `maxHints = quiz.max_hints ?? 3` 计算下一阶 `nextLevel = Math.min(maxHints, currentLevel + 1)`，调用 `requestQuizHint(quiz.quiz_id, nextLevel)`，将返回的 `hint_text`、`hints_given`、`max_hints`、`assistance_used: true` 合并更新到 `active_quiz` 与对应消息 `quiz_card` 块中。

### 2.2 `M5-04B`：三阶渐进提示阶梯（`frontend/src/components/chat/QuizCard.tsx` + `globals.css`）
- 复用 `QuizCard` 原有提示按钮，**不新增多余按钮**：
  - 计算 `maxHints = quiz.max_hints ?? 3`，`hints = quiz.assistance_used ? (quiz.hints_given?.length ? quiz.hints_given : quiz.hint_text ? [quiz.hint_text] : []) : []`；
  - 按钮文案与禁用态：
    - 请求中：`获取提示中…`（`disabled`）；
    - `hints.length === 0`：`需要提示 (1/${maxHints})`；
    - `0 < hints.length < maxHints`：`更进一步提示 (${hints.length + 1}/${maxHints})`；
    - `hints.length >= maxHints`：`已展示全部提示 (${maxHints}/${maxHints})`（`disabled`）。
  - 提示区 `.hint`：
    - 展示 `<small>已使用提示，本次记为受助练习</small>`；
    - 以有序列表渲染所有已解锁阶梯提示，每条配极简等宽阶梯前缀（`01 轻点拨` / `02 核心线索` / `03 分步拆解`）并用 `<MarkdownMath>` 渲染内容（含行内公式）。

### 2.3 `M5-05B`：NotebookLM 式 `[原文]` 溯源浮窗（新建 `frontend/src/components/common/SourceCitationPopover.tsx` + `TeachingStream.tsx` + `globals.css`）
- 新建轻量组件 `SourceCitationPopover.tsx`（含会话/内存级 `Map` 缓存，同 `courseId + ids` 重复点击 0 网络延迟）：
  - 触发按钮采用克制小巧胶囊/微角标（如 `<FileText size={13}/> 原文` 或多切片时 `原文 · N`），遵循纯冷白 `#FFFFFF` + `1px` 细边框风格；
  - 弹出纯净冷白浮窗/轻抽屉面板（最大宽 `min(520px, calc(100vw - 32px))`，最大高 `60vh` 内部滚动，自动防越界不超出视口）：
    - 展示加载态、错误态（提供「重试」按钮）、以及按序排列的原文切片（`page_or_section` + `heading` + `<MarkdownMath>` 渲染正文）；
    - 支持关闭按钮、`Escape` 键与点击外部关闭，具备 `role="dialog"` 与合理 `aria-label`。
- **接入点（仅 2 处，拒绝满屏角标）**：
  1. `TeachingStream.tsx` 助手消息 `.turn-header`（`Decision` 旁）：仅当 `teacher && m.status === "completed" && !masked(index) && (m.source_chunk_ids?.length ?? 0) > 0` 时渲染 `<SourceCitationPopover courseId={data.course.id} chunkIds={m.source_chunk_ids!} />`；
  2. `TeachingStream.tsx` 顶部当前知识点上下文栏（`.context`）：仅当 `point.source_chunk_ids.length > 0` 且**不处于**未偷看费曼回忆态（`!(recall && !recall.assistance_used)`）且**不处于**待提交测验态（`data.session.interaction_state !== "awaiting_quiz"`）时渲染 `<SourceCitationPopover courseId={data.course.id} chunkIds={point.source_chunk_ids} label="教材原文" />`。

### 2.4 `M5-06B`：费曼「小迷糊同伴」挑战卡片（新建 `frontend/src/components/feynman/FeynmanPersonaCard.tsx` + `TeachingStream.tsx` + `globals.css`）
- 新建 `FeynmanPersonaCard.tsx`：
  - 接收 `payload: FeynmanPersonaPayload`、`messageId: string`、`blockId: string`；
  - 采用 V3.0 纯色学术卡片美学（纯浅冷灰蓝底 `#F8FAFC` / 纯白底 `#FFFFFF`、`1px solid var(--border-subtle)` + 左侧 `2.5px` 学术蓝细竖线 `#255FDF`，**严禁渐变与暖黄**）；
  - 头部展示轻巧图标（如 `MessageCircleQuestion`）、`payload.persona_name` 与 muted 次级文本 `payload.stance`；
  - 主体以清晰引用区用 `<MarkdownMath>` 展示 `payload.confused_statement`；
  - 底部以简洁单行展示 `payload.guiding_prompt`，自然引导学生在下方输入框“教懂同伴”；
  - 根节点保留 `data-message-id={messageId}` 与 `data-block-id={blockId}`。
- 在 `TeachingStream.tsx`：
  - `loadingLabels` 补充 `feynman_persona: "正在邀请初学同伴提问…"`；
  - 块渲染分支新增 `if (b.type === "feynman_persona") return <FeynmanPersonaCard ... />`。

### 2.5 `FSRS-6` 标签同步（`frontend/src/components/status/LearnerStatusPanel.tsx`）
- 将 [LearnerStatusPanel.tsx](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/frontend/src/components/status/LearnerStatusPanel.tsx#L89) 中的静态文本 `FSRS-5` 更新为 `FSRS-6`（如其他测试断言提及 `FSRS-5` 一并同步检查）。

### 2.6 自动化测试新增（`frontend/src/components/__tests__/phase5-polish.test.tsx`）
新增独立 Vitest 测试覆盖：
1. **`M5-04B` 三阶提示阶梯**：初始显示 `需要提示 (1/3)` → 依次点击传 `{ level: 1 }`、`{ level: 2 }`、`{ level: 3 }`，累积渲染 3 阶提示与阶梯标签（`01 轻点拨` / `02 核心线索` / `03 分步拆解`），满 `3/3` 后按钮禁用；
2. **`M5-05B` `[原文]` 溯源与防作弊**：
   - `EXPLAIN_CONCEPT` 带 `source_chunk_ids` 显示 `[原文]` 按钮，点击调用 `/courses/{id}/chunks` 渲染切片标题与正文，二次点击命中缓存零重复请求，`Escape` 关闭；
   - `POP_QUIZ` / `FEYNMAN_RETELL`（`source_chunk_ids: []`）不渲染消息 `[原文]`，且未 `/peek` 费曼回忆态与 `awaiting_quiz` 态下头栏自动隐藏 `教材原文` 按钮；
3. **`M5-06B` 费曼同伴卡片**：含 `feynman_persona` 块的消息正确渲染同伴姓名、人设、困惑正文（含公式）与请教提示，并与 `FeynmanRecallCard` / `FeynmanDiffView` 共存无冲突；
4. **`FSRS-6` 标签与视觉红线**：`LearnerStatusPanel` 显示 `FSRS-6`，`studio-surfaces.test.ts` 全绿（零渐变、零暖黄）。

---

## 3. 交付前必跑校验清单

请在 `frontend/` 目录下运行并确保全绿：
1. `pnpm tsc --noEmit`
2. `pnpm vitest run`
3. `pnpm build`

交付完成后**不要提交 Git**（且如本地开发生成了 `frontend/AGENTS.md` 请勿保留），汇报改动文件、新增测试与校验结果即可，随后由指挥官开展独立 Code Review、多屏浏览器视觉验收与真实 `deepseek-flash` Phase 5 全栈收官联调。
