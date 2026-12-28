# 前端视觉与交互设计规范 (Frontend Design Spec V2.0)

> **设计目标**：打造**清晰、通透、高辨识度的现代学术研究工作台（Editorial Academic Studio V2.0）**——融合 Claude 的对话节奏、NotebookLM 的柔和纸面层次、Readwise Reader / Linear 的侧边批注线程质感与 Brilliant 的清晰互动任务卡。
> **不可妥协的审美红线**：
> - **严禁任何 AI 渐变配色**（禁止 `linear-gradient`、`radial-gradient`、霓虹紫/蓝发光、玻璃彩虹边）；全站严格采用**实色表面（flat solid surfaces）+ 1px 发丝边框 + 极克制单色中性投影**表达空间层次；
> - **靠布局与表面对比表达层次**，拒绝花哨装饰、无意义徽章或冗长说明文字；
> - 保持 `1280×800` 与 `2560×1440` 全尺寸流体字号、零横向溢出，以及 `data-message-id` + `data-block-id` 复合锚点与 `blocks_json` 契约零破坏。

---

## 1. 纯色表面体系与色彩 Token（严禁渐变）

- **三层纯色表面对比**（拉开画布、侧栏与卡片的明确层次，告别线框感）：
  - `--bg-canvas`: `#F5F4EF`（柔和暖宣纸底，承托纯白微浮卡片，解决此前白底贴白纸分不清轮次的问题）
  - `--bg-surface`: `#FFFFFF`（纯白实色对话卡片、题卡、实验卡与悬浮输入坞）
  - `--bg-subtle`: `#EFECE5`（左栏导航底色、弱辅助卡片与分段控件轨道底色）
  - `--bg-hover`: `#E9E6DE`（列表与按钮悬停实色）
  - `--border-hairline`: `rgba(24, 24, 27, 0.08)`（1px 极细发丝分割线）
  - `--border-strong`: `rgba(24, 24, 27, 0.16)`
  - `--shadow-card`: `0 1px 2px rgba(24, 24, 27, 0.04), 0 4px 12px rgba(24, 24, 27, 0.03)`（极克制单色中性阴影，仅用于主对话卡、侧边聚焦线程卡与悬浮输入坞）
- **文字层级**：
  - `--ink-primary`: `#18181B`
  - `--ink-secondary`: `#52525B`
  - `--ink-muted`: `#71717A`
- **角色与语义纯色（实色，零渐变）**：
  - `--accent-primary`: `#1E3A5F`（沉静学院墨蓝 — 主操作、概念讲解、焦点边框）
  - `--accent-soft`: `#E8EFF7`（柔雾浅蓝 — **学生发言实色气泡底**、锚点高亮、选中胶囊）
  - `--accent-ink`: `#173252`（深墨蓝字 — 学生气泡内文字，对比清晰轻盈）
  - `--status-mastered`: `#1F7A5A` / `--status-mastered-soft`: `#E9F5F0`（松石绿 — 已掌握、费曼任务、结论回流）
  - `--status-covered`: `#B7791F` / `--status-covered-soft`: `#FBF4E6`（暖琥珀 — 苏格拉底提问/摸底、补学提示、到期提醒）
  - `--status-gap`: `#C2410C` / `--status-gap-soft`: `#FDF0EA`（陶土橙红 — 误解/补学前置）
  - `--status-deferred`: `#71717A`（中性灰 — 暂缓跳过）

---

## 2. 字体、流体字阶与响应式三栏布局（继承 V1.2）

- **字体**：正文 `"Inter", "Noto Sans SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif`；代码与数字 `"JetBrains Mono", ui-monospace, monospace` + `tabular-nums`。
- **流体根字号**：`< 768px` 为 `15px`；`>= 768px` 为 `clamp(16px, calc(12.5px + 0.27vw), 20px)`。
- **三栏断点**：
  - `>= 1440px`：左栏 `clamp(268px, 16vw, 370px)` · 中栏满宽滚动（内层居中 `--reading-max: clamp(780px, 58rem, 1180px)`）· 右栏 `clamp(328px, 20.5vw, 490px)`；
  - `960px ~ 1439px`：左栏 `clamp(248px, 21vw, 290px)` + 中栏 + 右栏滑出抽屉；
  - `< 960px`：双侧栏折叠为抽屉。
- **左栏与顶栏打磨**：
  - 左栏当前聚焦知识点采用**纯白实色高亮卡（`--bg-surface` + `--shadow-card` + 左侧 3px `--accent-primary`）**，已完成节点配松石绿实心对勾标识，一眼区分状态；
  - 右栏顶 Tab 升级为**实色分段胶囊切换器（Segmented Control）**：`--bg-subtle` 轨道内嵌 `--bg-surface` 实色微浮滑块，未结案旁问显示小圆点计数。

---

## 3. 主线对话流 V2.0（彻底解决“轮次与角色分不清”）

1. **AI 导师轮次卡片（纯白微浮卡片，一眼分清起止）**：
   - 每条 AI 导师回复包裹在纯白卡片内（`background: var(--bg-surface); border: 1px solid var(--border-hairline); border-radius: 14px; box-shadow: var(--shadow-card); padding: 1.25rem 1.5rem;`），卡片间距 `1.125rem`；
   - **卡片顶栏（Role + Action Header）**：
     - 左侧：简洁圆形导师图标徽标（24px 实色浅底 + 图标）+ 语义化动作胶囊（如 `概念讲解` / `引导提问` / `费曼复述` / `随堂检验` / `前置补学`）；
     - 右侧：低调可折叠按钮 `决策依据`（默认折叠，展开以紧凑网格显示决策来源、引导强度、目标难度、可选动作与理由，不再占满顶部视觉重心）。
   - **按教学动作做克制的左侧 3px 语义竖条区分**：
     - `EXPLAIN_CONCEPT` / `ADVANCE_NEXT`：无色条或极淡墨蓝标识，保持纯白沉浸阅读；
     - `SOCRATIC_QUESTION` / `DIAGNOSE_PROBE`：左侧 `3px solid var(--status-covered)` 暖琥珀竖条，一眼识别“需要我思考回答”；
     - `FEYNMAN_RETELL`：左侧 `3px solid var(--status-mastered)` 松石绿竖条；
     - `REMEDIATE_PREREQ`：左侧 `3px solid var(--status-gap)` 陶土橙红竖条；
     - 插播澄清/追问解答（`decision_source` 为澄清或在 `awaiting_*` 期间的解答）：采用柔和浅纸底 `--bg-subtle` + 虚线细边，视觉权重略轻于主讲解，明确区分“主线教学”与“插播答疑”。
2. **学生发言气泡（柔雾浅蓝实色，清晰右对齐）**：
   - 右对齐实色气泡（`background: var(--accent-soft); color: var(--accent-ink); border: 1px solid rgba(30, 58, 95, 0.12); border-radius: 16px 16px 4px 16px; max-width: 78%;`），彻底告别此前融进背景的灰条。
3. **费曼回忆模式原位折叠条（解决“第一步讲解消失”困惑）**：
   - 进入 `awaiting_retell` 且尚未偷看（`!assistance_used`）时，**绝不静默 `hidden` 掉先前讲解**，而是在该讲解卡片原位渲染一条柔和折叠提示栏（`--status-mastered-soft` 浅底 + 细边）：
     - 左侧图标 + 文案：`费曼回忆模式 · 已暂时收起本知识点先前讲解，请先尝试用自己的话复述`
     - 右侧按钮：`查看原讲解（本次将记为受助）`（点击直接调用既有 `/peek` 接口，服务端确认后原位展开先前讲解并聚焦）。
4. **悬浮圆角输入坞（Floating Composer Dock）**：
   - 底部输入区升级为纯白微浮圆角容器（`border-radius: 16px; box-shadow: var(--shadow-card); border: 1px solid var(--border-strong);`），聚焦时呈现清晰的 `--accent-primary` 边框；上方快捷意图按钮改为轻量实色胶囊，贴合输入坞。

---

## 4. 旁问分支 V2.0（Readwise Reader + Linear 级侧边批注线程）

1. **划选悬浮条（Selection Popover）**：
   - 划选正文 / KaTeX 公式 / SVG 文字后，弹出深墨黑实色悬浮气泡（`background: #18181B; color: #FFFFFF; border-radius: 999px; box-shadow: 0 6px 20px rgba(24,24,27,0.18);`），内含图标与「发起旁问」，干脆利落。
2. **主线锚点高亮与双向联动**：
   - 已建旁问的原文（`.branch-mark`）采用柔和浅蓝底色 + 2px 实色下划线（`background: rgba(30, 58, 95, 0.08); border-bottom: 2px solid rgba(30, 58, 95, 0.45);`）；
   - 当右侧卡片打开或悬停某条旁问时，主线对应锚点同步切换为激活高亮态（`.branch-mark-active`，更清晰的琥珀/墨蓝底色），形成强烈空间对应感。
3. **右栏聚焦线程卡（`BranchConversation` 紧凑态与全页态）**：
   - **独立白卡容器**：清晰的圆角卡片框架，顶栏左侧展示状态色点（探索中=墨蓝 / 已回流=松石绿）+ 分支短标题，右侧提供图标按钮「展开全页」与实色主胶囊按钮「✓ 懂了，回主线」（主次分明，不再是一排纯文字链接）；
   - **引用锚点卡（Anchor Quote Card）**：`--bg-canvas` 浅纸底 + 左侧 3px `--accent-primary` 竖条 + 紧凑字号；交互实验旁问的参数快照用等宽小标签胶囊（`font-mono`）逐项排布；
   - **线程内气泡对话**：复用与主线一致但更紧凑的左右视觉（学生柔雾蓝右气泡、导师纯白微框左卡），清晰区分多轮追问；
   - **结案回流卡片（Takeaway Card）**：结案后以 `--status-mastered-soft` 浅绿实色卡片展示 `one_line_summary`，若存在 `prereq_gap_kp_id` 则内嵌一枚醒目的暖琥珀实色按钮「去补前置：<知识点名>」；
   - **历史旁问列表**：每条记录为独立可点击卡片（状态色点 + 标题 + 消息数 + 单行结论摘要），悬停微亮。

---

## 5. 分步 SVG 防重叠与安全双保险

- **后端静态自审**：`validate_step_svg()` 对同一可见步内的 `<text>` 元素做中英文字符宽度估算包围盒碰撞与 `viewBox` 越界校验，冲突时触发统一单次纠错重排；
- **前端渲染兜底**：`StepSvgViewer.tsx` 在 `useLayoutEffect` 中基于真实 DOM `getBBox()` 检查当前可见 `<text>` 是否仍发生明显重叠，若发生则自动隐藏被当前步压住的历史 `.st-said` 标注（底部步骤说明条始终保留完整文本），确保用户视角零文字重叠。
