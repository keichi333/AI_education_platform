# 工单 P4-UI-V3：前端 UI V3.0 纯净冷白重设计、宽屏建课路线图与克制动效落地

- **所属阶段**：Phase 4 视觉与交互体验打磨（纯前端工单，零后端改动）
- **负责方**：前端 Codex（执行官）
- **前置依赖**：Phase 4 全部前后端主线已验收提交（`391e03c`），设计规范已升级至 [docs/frontend-design-spec.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/frontend-design-spec.md) V3.0
- **核心参考蓝本**：
  1. **前两页（课程首页与教材导入、定制学习路线）**：完整参考已审定原型 `C:\Users\12154\.codex\visualizations\2026\12\27\01a2b841-b191-7f32-904e-191e0e045c19\zhixu-desktop.html`（以下称「知序蓝本」）并落实本文第 3 节的 5 项工程适配要求；
  2. **三栏学习工作台（左路径、中对话/题卡、右微可视化状态栏与旁问线程）**：严格遵循 [docs/frontend-design-spec.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/frontend-design-spec.md) V3.0 第 1、2、5 节（对齐已审定的 Figma V3.0 纯净冷白方案）。

---

## 1. 严守红线（交付否决项）

1. **零暖黄底色、零 AI 渐变**：彻底清除旧版 `#F5F4EF` / `#EFECE5` 暖宣纸底色与 `CourseIngestView` 的暖黄太阳山水 SVG；`frontend/src/app/globals.css` 及所有组件内联样式**严禁出现 `linear-gradient` 或 `radial-gradient`**（`studio-surfaces.test.ts` 必须保持全绿）。
2. **严禁硬编码教学内容或假课程**：知序蓝本中的假课程列表、写死 9 节点坐标、写死 `Oliver` 用户头像**严禁带入生产代码**；所有课程、示例教材、学习档案、DAG 节点与先修边必须 100% 源自后端真实 API 数据。
3. **零后端契约破坏、零既有功能删减**：不修改 `backend/` 下任何文件，不改动 `frontend/src/types/tutor.ts` 与 `frontend/src/lib/api.ts` 的既有接口协议；完整保留 `data-message-id` / `data-block-id` 复合锚点、旁问划选、费曼原位折叠、补学栈、FSRS-5 复习队列、分点量规清单、教学观测弹窗与导出功能。
4. **中文与等宽字体分离**：`font-mono` / `JetBrains Mono` 仅包裹纯数字、符号或英文标识（如 `θ +0.42`、`33.3%`、`FSRS-5`），避免中文字符落入等宽字体导致字形回退异常。
5. **四档屏幕全尺寸响应式适配（普通笔记本 + 2K 宽屏显示器硬指标）**：
   - **严禁照搬 `zhixu-desktop.html` 里的固定 `font: 14px` 与 `max-width: 1216px`**：必须完整保留 `P3-00` 既有的全局流体根字号 `clamp(16px, calc(12.5px + 0.27vw), 20px)`，全部新旧页面字号与间距使用 `rem`/`em`/`clamp()` 同比例伸缩；
   - **普通笔记本（`1280×800` / `1366×768`）**：顶栏 `3.5rem`（~`56px`）、页面纵向留白 `clamp(1rem, 2.4vh, 2.75rem)`、上传区高度 `clamp(10.5rem, 22vh, 15.5rem)`、路线图画布高度 `clamp(21rem, 48vh, 38rem)`，确保普通笔记本首屏无需大幅滚动即可看到核心操作与主按钮，且三栏工作台自动启用右栏抽屉，零横向溢出；
   - **2K 宽屏显示器（`2560×1440`）与 `1920×1080` / `1440×900`**：首页容器放宽至 `min(90vw, clamp(70rem, 84vw, 95rem))`（2K 下约 `1520–1600px`），路线定制页容器放宽至 `min(92vw, clamp(74rem, 88vw, 102rem))`（2K 下约 `1640–1720px`），三栏工作台沿用 `P3-00` 流体三栏宽，在 2K 显示器下舒展饱满、绝不缩在中间一小块；
   - **窄屏（`< 960px`）**：首页与路线页优雅折为单栏，工作台双侧栏折叠为抽屉。
6. **无障碍动效降级**：所有新增过渡与关键帧必须在 `@media (prefers-reduced-motion: reduce)` 下完整静默。

---

## 2. 改造范围与精确文件清单

仅修改前端相关文件（预计涉及以下文件，必要时可拆分纯函数布局工具文件如 `frontend/src/components/ingest/dagLayout.ts`）：

1. **`frontend/src/app/globals.css`**
   - 全站 Token 切换至 V3.0 纯净冷白色系（`--bg-canvas: #F7F9FC`、`--bg-surface: #FFFFFF`、`--bg-sidebar: #F3F5F9`、`--bg-subtle: #EAEEF4`、`--border-hairline: #E3E7EE`、`--ink-primary: #141B29`、`--action-cta: #161B25`、`--accent-primary: #255FDF`、`--accent-deep: #1847AC`、`--accent-soft: #EDF4FF`、松石绿/琥珀/绯红纯色语义）。
   - 定义统一动效变量 `--motion-fast` / `--motion-base` / `--motion-slow` 与 6 类克制微交互样式（卡片轻上浮入场、进度条平滑伸缩、当前节点柔呼吸、划选弹出、分点量规 45ms 错峰揭示、大纲模块 FLIP / 折叠过渡），附全局 `prefers-reduced-motion` 降级。
   - 实现知序蓝本宽屏双栏导入页样式、路线图/大纲双视图样式（含 `.ticks` 标尺、`.rail` 分段进度轨、`.map-board` 点阵画布与节点状态）及三栏工作台微可视化右栏样式。

2. **`frontend/src/components/ingest/CourseIngestView.tsx`**
   - **顶栏**：纯白底 + 1px 底线，左侧几何书形 Brand SVG + `学习工作台`（保留语义 `<h1>`），右侧展示真实 `connection` 状态（移除旧版下拉式 `历史课程` 抽屉，改由右栏「继续学习」直接呈现；移除暖黄 `Landscape` SVG）。
   - **左栏（新建课程）**：
     - 标题 `新建课程` + 分段切换 `上传教材 | 粘贴文本`；
     - 拖拽上传区采用纯净冷白等距线稿 SVG（纯蓝灰矢量，无暖黄）与悬停微浮动画，兼容既有点击选文件、拖拽与 `.pdf/.md/.txt` 校验；
     - 行内紧凑 `示例教材` 快捷行（来自 `getSamples()`），点击样例仍按真实逻辑动态拆解；
     - `学习目标` 输入框 + `学习起点` 三列阶梯图标按钮（保留 `beginner` / `intermediate` / `advanced` 对应 `基础入门` / `有一定基础` / `基础扎实` 与 `aria-pressed`）+ 轻量单行 `前置背景`（选填，不抢视觉焦点）；
     - 底部右对齐动作区：`直接开始学习`（链接按钮）+ 深炭黑主按钮 `预览学习路径 →` + 加载态 `role="progressbar"`。
   - **右栏（继续学习 + 长期学习档案）**：
     - `继续学习`：渲染真实 `courses`（`status === "ready" && path_id`），每项配确定性几何书脊 SVG（按索引轮换学院蓝/松石青/深石板 3 套纯色线稿，零渐变）、标题、进度条与百分比，点击调用 `onOpen(c.path_id!)`；无历史课程时不渲染假数据；
     - `长期学习档案`（`hasHistory` 时显示）：纯白卡片 + **41 格精密能力标尺 `.ticks`**（按 `ability_theta` 映射 `[-2.5, +2.5]` 区间定位当前刻度）+ 层次与 `signedTheta(profile.ability_theta)` + 底部三列紧凑属性（`独立评测` / `已结课` / 如有 `主要错因`）；点击 `重置档案` 支持行内二次确认（`取消` / `确认重置`），保留失败提示 `profileError`；
     - 保留离线重试按钮 `offline`。

3. **`frontend/src/components/ingest/OutlinePreview.tsx`（及新增纯函数 `dagLayout.ts`）**
   - **顶栏与布局**：纯白返回顶栏（`← 返回修改教材`）+ 宽屏双栏（左主编排区 + 右粘性 `起点预览` 白卡，`<960px` 折为单栏）。
   - **左上头区**：行内直编大号课程标题（`.docTitle`）+ 可编辑学习目标（`.subgoal`，绑定 `goal`/`onGoal`）+ 分段切换 **`路线图` | `大纲`**（默认 `路线图`）。
   - **动态拓扑 DAG 布局（`dagLayout.ts` — 严禁写死节点坐标）**：
     - 输入真实 `modules`（含各 `knowledge_points` 与 `prerequisite_ids`），按最长先修路径深度计算每个节点的 `layer`（行），同层按模块与组内顺序排列；
     - 若某层节点超过 3 个，自动拆分为多子行或自适应画布高度，确保在 `1280×800`、`1440×900`、`2560×1440` 下均不重叠、不裁剪；
     - 使用 `ResizeObserver`（或在测试无 ResizeObserver 时安全降级）动态计算每个节点盒子中心连出的平滑 SVG 贝塞尔先修箭头，颜色随状态联动（绿=先修已跳过、蓝=关联当前选中节点、灰=默认）；
     - 节点视觉状态：`首学焦点`（按拓扑序首个未跳过节点，浅冰蓝+钴蓝点）、`已掌握`（浅绿+对勾）、`待学习`（纯白+灰点）；
     - 画布底部一体化选中节点编辑条：支持行内修改当前选中知识点名称（同步更新先修引用文本）、查看 `先修 · ...`（支持 `<InlineMath>`）、勾选 `已掌握，跳过`、点击移除（保留至少 1 个知识点限制）。
   - **大纲视图**：
     - 可折叠模块卡片，显示编号 `01/02`、`<InlineMath>{m.name}</InlineMath>`、模块目标 `<InlineMath>{m.objective}</InlineMath>`、`↑` `↓` 模块调序（带 FLIP 平滑位移动画，支持 `prefers-reduced-motion` 跳过）；
     - 知识点扁平行显示类型胶囊（记忆/概念/步骤/设计）、行内改名、先修列表、`已掌握，跳过` 勾选与移除。
   - **右侧粘性 `起点预览` 卡片**：
     - 顶部 `起点预览` + 初始已掌握百分比 + 分段细轨 `.rail`（每段对应一个知识点，实时反映已掌握/首学焦点/待学）+ 已掌握计数；
     - `首学焦点` 模块实时展示当前首个待学知识点；
     - 模块快捷列表（点击定位或展开对应模块，高亮当前含首学焦点的模块）；
     - **支持撤销移除（Undo）**：移除知识点后在摘要区显示 `已移除 <名称>` + `撤销` 按钮，点击可无损恢复知识点及其先修边；
     - 完整保留 `summary` 修订摘要、`goalChanged || expired` 重新生成提示、`404/422` 错误提示与深炭黑全宽 CTA（`确认并开始学习` / `重新生成学习路径`）。

4. **`frontend/src/components/status/LearnerStatusPanel.tsx`**
   - **彻底移除大号 KPI 数字卡片风格，升级为无框微可视化属性流**（对齐 Figma V3.0 画板 01）：
     - **动态能力光谱轨**：顶行展示声明层次（及动态演化 `→ 实际层次`）+ `θ` 等宽值，下方渲染三段连续能力光谱轨（`基础` / `进阶` / `精通`）与定位圆点（按 `theta` 映射到 `[0%, 100%]`），辅以紧凑属性行展示 `脚手架依赖度`、`主要错因`、`元认知校准度`；
     - **当前知识点微可视化**：`学习阶段` 标签 + `量化掌握度`（4px 细进度条 + 等宽数值，如有 `BKT 估计` 并列轻展示）+ **通关条件点阵（Dot Stepper）** 直观表达 `独立应用成功` 与 `质性检验` + `<InlineMath>{point.mastery_criteria}</InlineMath>` 轻底块；
     - **FSRS-5 记忆保持率迷你曲线（Micro Sparkline）**：行内嵌入轻量纯 SVG 平滑衰减曲线（按 `retention.retrievability` 动态定位当前绿点位置，零外部图表库）+ 百分比 + 语义 `<time>` 下次复习日期 + 已复习次数；
     - **复习策略预设**：2×2 纯色胶囊（激活态深炭黑 `#161B25` 白字）+ `85% / 90% / 95%` 目标保持率分段切换；
     - 完整保留前置知识可点击列表、待留意误解与最近教学决策。

5. **`frontend/src/components/mastery-path/MasteryPathSidebar.tsx`、`frontend/src/components/chat/TeachingStream.tsx`、`frontend/src/components/chat/QuizCard.tsx`、`frontend/src/components/branching/BranchRailCard.tsx`、`frontend/src/components/layout/StudioShell.tsx`**
   - `MasteryPathSidebar`：适配纯净冷白侧栏 `#F3F5F9`、顶部纯白课程总览卡（标题 + 进度条 + 折叠「到期复习」）、当前聚焦知识点纯白微浮卡 + 左侧 3px 钴蓝条 + 柔呼吸圆点。
   - `TeachingStream` / `QuizCard` / `BranchRailCard` / `StudioShell`：统一纯净冷白 V3.0 Token 与克制微动效类名（AI 卡片轻入场、分点量规列表 45ms 错峰入场动画、深墨黑划选悬浮条轻弹、右栏旁问聚焦白卡与松石绿「✓ 懂了，回主线」主按钮），确保无任何残留暖黄色值。

6. **测试同步与补充（`frontend/src/components/__tests__/`）**
   - 保持全部既有测试套件（含 `studio-surfaces.test.ts`、`outline-and-profile.test.tsx`、`dynamic-profile.test.tsx`、`srs.test.tsx`、`remediation.test.tsx`、`branching.test.tsx`、`feynman.test.tsx`、`studio-shell.test.tsx`）全绿。
   - 补充覆盖：
     - `dagLayout` 纯函数对不同规模动态 DAG（3 节点线性、6 节点菱形、10 节点多分支、孤立节点）的分层与无重叠输出；
     - `OutlinePreview` 路线图 ↔ 大纲双视图切换、画布选中节点编辑/跳过联动 `首学焦点`、移除知识点与 `撤销` 恢复；
     - `CourseIngestView` 长期档案二次确认重置、继续学习书脊列表展示；
     - `LearnerStatusPanel` 能力光谱轨、FSRS-5 保持率微曲线 SVG 与通关点阵渲染；
     - `studio-surfaces.test.ts` 扩展断言：同时禁止 `linear-gradient` / `radial-gradient` 与旧版暖黄底色 `#f5f4ef` / `#efece5` 回流。

---

## 3. 交付前必跑校验清单

请在 `frontend/` 目录下依次执行并确保全绿：
1. `pnpm tsc --noEmit`（0 错误）
2. `pnpm vitest run`（全部测试通过，含新增 V3.0 UI/DAG/微可视化测试）
3. `pnpm build`（生产构建成功）
4. 如本机条件允许，可在 **`1280×800`（普通笔记本）、`1440×900`（标准本）、`1920×1080`（1080p）与 `2560×1440`（2K 显示器）** 四档视口下核查首页、路线图、大纲与三栏工作台：确认普通笔记本首屏高度舒适、2K 屏流体字号与容器宽度自然舒展、四档视口均零横向溢出与零控制台报错（无需改动后端，最终真实模型全栈联调由指挥官负责）。

交付完成后**不要提交 Git**，向指挥官汇报修改文件清单、新增测试与校验结果即可。
