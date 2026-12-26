# Phase 2 增量架构、数据与接口契约 (Architecture Spec V2.0)

> **定位与兼容性铁律**：本文档建立在已验收冻结的 [Architecture V1.1](architecture.md) 之上，属于**纯增量扩展**。
> - **零破坏兼容**：Phase 1 既有的 8 张基线表、REST/SSE 协议及全部 256 项自动化测试必须保持 100% 通过；
> - **严禁预制可视化与教学内容**：所有分步 SVG 图解、可调参交互小实验、旁问解答与费曼双图，均必须由 Agent 根据用户实际输入的教材与上下文动态生成，绝不允许按样例教材写死分支或硬编码实验组件。

---

## 1. Phase 2 四大核心能力全景

```text
后端三连（先全部收官）：
  M2-01A (迁移 002 + 规划器升级 + step_svg / interactive_widget 动态生成校验)
    → M2-02A (旁问分支 CRUD / 无限嵌套隔离上下文 / 结案提炼回流 / 实验遥测)
      → M2-03A (费曼偷看 /peek 防作弊 + 双图对照动态生成与质性闭环)

前端三连（后全栈合龙）：
  M2-01B (Tier-1 内联单 SVG 分步图解 + Tier-2 Websandbox 可调参实验 + KaTeX/遥测)
    → M2-02B (跨 HTML/KaTeX/SVG 复合划选锚定 + 右栏卡片⇄全页嵌套 + 原位高亮回归)
      → M2-03B (费曼隐去原文回忆模式 + 双图对照视图 + Phase 2 真实浏览器端到端验收)
```

---

## 2. 数据库增量迁移：`002_phase2_branches.sql`（`db_version = 2`）

利用 `backend/app/storage/migrations.py` 的顺序版本迁移机制追加 `002_phase2_branches.sql`（不动 `001_baseline.sql` 任何表）：

```sql
CREATE TABLE IF NOT EXISTS branches (
    id TEXT PRIMARY KEY,                                   -- 即 messages/teaching_turns/learning_evidence 中的 thread_id
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    parent_thread_id TEXT NOT NULL DEFAULT 'main',         -- 'main' 或父分支 id，支持无限嵌套
    kp_id TEXT NOT NULL,
    anchor_type TEXT NOT NULL,                             -- 'text' | 'widget'
    anchor_json TEXT NOT NULL,                             -- TextAnchor | WidgetAnchor JSON
    title TEXT NOT NULL DEFAULT '',                        -- 短标题（默认截选 anchor.text 或 widget 标题）
    status TEXT NOT NULL DEFAULT 'open',                   -- 'open' | 'resolved_merged' | 'closed'
    takeaway_json TEXT,                                    -- BranchTakeaway JSON（结案回流后填充）
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_branches_session_parent
    ON branches (session_id, parent_thread_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_branches_session_status
    ON branches (session_id, status, updated_at DESC);
```

---

## 3. 教学规划器 V2.0 升级（教学策略矩阵 + `visual_mode` 路由）

### 3.1 规划上下文与教学法准则升级
- `MemoryService.build_turn_context()` 调整 `planner_summary.recent_dialogue` 截断上限：**最新 1 条用户消息保留至 480 字**（避免较长解题推导被截断），更早 3 条保留 160 字；同时注入最近 3 条已结案旁问的 `BranchTakeaway.one_line_summary`（`recent_branch_takeaways`）。
- 升级 `prompts.PLANNER`，显式融入《学生语境 → 教学动作选择矩阵》：
  - 学生表露概念混淆或提出原理困惑 → 优先 `EXPLAIN_CONCEPT`（必要时配反例对比或可视化）；
  - 学生给出半对思路或局部计算疏漏 → 优先 `SOCRATIC_QUESTION` 顺势引导自查；
  - 学生口头宣称“懂了/明白了”但尚未验证 → 优先 `FEYNMAN_RETELL`（概念/设计类）或 `POP_QUIZ`（记忆/计算类）；
  - 概念已验证但缺独立应用/熟练度 → 优先 `POP_QUIZ`。

### 3.2 分层可视化模态决策（`VisualMode`）
- `PedagogicalDecision.visual_mode` 从 Phase 1 固定 `"none"` 升级为受控路由：`"none" | "step_svg" | "interactive_widget"`。
- **服务端硬规则（不可绕过）**：
  - `POP_QUIZ`、`DIAGNOSE_PROBE`、`ADVANCE_NEXT`、以及 `clarify` / `deferred` / `completed` 模式：**强制 `visual_mode = "none"`**；
  - `EXPLAIN_CONCEPT` / `REMEDIATE_PREREQ`（以及结课复习问答）：允许由规划器自主决定 `none` / `step_svg` / `interactive_widget`（或由学生快捷意图显式请求图示/交互实验时尊重合理请求）：
    - `step_svg`（Tier 1）：适用于概念结构拆解、流程、因果链、对比关系（3–6 步，生成快、内联 SVG 文字可直接划选旁问）；
    - `interactive_widget`（Tier 2）：适用于含可调参数、函数曲线、公式联动、动态演示机制（如神经元权重/偏置滑块与公式同步变化、天平方程平衡调节、梯度下降步长探索）。
  - 同一知识点若上一轮已生成 `interactive_widget`，连续下一轮默认优先 `none` 或 `step_svg`，避免每轮都刷重型实验拖慢体验。

---

## 4. 内容块信封与共享 DTO 扩展（前后端严格一致）

`ContentBlockEnvelope` 已在 V1.1 冻结为 `{ block_id, type, schema_version: 1, payload }`，V2.0 冻结其余 3 类 `payload` 结构及新增分支/遥测 DTO：

### 4.1 `step_svg` Payload（Tier 1 内联单 SVG 分步图解，借鉴 `vibe-learning`）
```ts
export interface StepSvgItem {
  step: number;          // 从 1 开始连续递增（2..7 步）
  say: string;           // 供历史检索、无障碍与步数标题使用的简短说明
}

export interface StepSvgPayload {
  title: string;
  alt: string;
  steps: StepSvgItem[];  // 2..7 步
  svg: string;           // 单张完整 <svg viewBox="0 0 680 H">...</svg>，使用 data-step / data-say 控制分步显隐
}
```
- **单 SVG 分步规则**：
  - 未标 `data-step` 的元素第 1 步即显示；`data-step="2"` 从第 2 步起持续显示；`data-step="3-3"` 仅在第 3 步高亮显示（如临时高亮框）；
  - `data-say="k"` 为图内就近标注文字（遵循 Mayer 空间邻近原则），在第 `k` 步全不透明，超过第 `k` 步降为柔和淡化态（`.st-said`，`opacity: 0.45`）；
  - 颜色必须使用工作台 CSS 变量（`var(--accent-primary)`、`var(--status-covered)`、`var(--status-mastered)`、`var(--status-gap)`、`var(--ink-primary)`、`var(--bg-surface)`）。

### 4.2 `interactive_widget` Payload（Tier 2 安全沙盒可调参实验，借鉴 `OpenIntelligentUI`）
```ts
export interface InteractiveWidgetPayload {
  title: string;
  summary: string;       // 一句话交互提示（例如“拖动权重与偏置滑块，观察输出与公式同步变化”）
  initial_height: number; // 180..760 px
  css: string;
  html: string;          // body 内 HTML/SVG 结构（可含公式占位容器）
  js_functions: string;  // 经典脚本函数声明（禁止顶层 await / 静态 import）
  js_init: string;       // 同步初始化语句（绑定控件事件、调用初始渲染）
}
```

### 4.3 `feynman_diff` Payload（费曼双图对照纠偏，借鉴 `vibe-learning`）
```ts
export interface FeynmanDiffPayload {
  title: string;
  verdict: Verdict;      // 'correct' | 'partial' | 'incorrect'
  summary: string;       // 1-2 句精准诊断（答对点 + 偏差点 + 原因）
  covered_points: string[];
  missing_points: string[];
  misconceptions: string[];
  learner_model_svg: string;           // 图1：忠实还原学生讲的模型（错误红标、遗漏虚线空框）
  standard_model_svg: string | null;   // 图2：同布局修正模型（改动/补全处高亮）；全对时为 null
}
```

### 4.4 旁问分支与回流 DTO（`M2-02A` / `M2-02B`）
```ts
export interface TextAnchor {
  message_id: string;
  block_id: string;      // 如 "body" 或 step_svg 的 block_id
  start: number;
  end: number;
  text: string;
  prefix: string;        // 最多 24 字前文，用于防 KaTeX 重复文本重锚
  suffix: string;        // 最多 24 字后文
}

export interface WidgetAnchor {
  message_id: string;
  block_id: string;      // interactive_widget 的 block_id
  widget_title: string;
  params_snapshot: Record<string, string | number | boolean>;
  summary?: string;
}

export interface BranchTakeaway {
  resolved: boolean;
  one_line_summary: string;
  clarified_points: string[];
  exposed_misconceptions: string[];
  prereq_gap_kp_id: string | null;
}

export interface BranchPublic {
  id: string;
  session_id: string;
  parent_thread_id: string;
  kp_id: string;
  anchor_type: "text" | "widget";
  anchor: TextAnchor | WidgetAnchor;
  title: string;
  status: "open" | "resolved_merged" | "closed";
  takeaway: BranchTakeaway | null;
  message_count: number;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
}
```

---

## 5. REST & SSE 增量协议（V2.0）

### 5.1 SSE 增量事件（向后兼容 V1.1 全部 7 类事件）
在 `POST /api/v1/sessions/{session_id}/turn` 的 SSE 流中新增 2 个可选事件：
1. `event: block_start` → `data: { turn_id, message_id, block_id, block_type: "step_svg" | "interactive_widget" | "feynman_diff" }`（正文流式完成后、后台生成/校验视觉块期间发送，前端展示克制的“正在绘制图解 / 构建交互实验…”微骨架）；
2. `event: content_block` → `data: { turn_id, message_id, block: ContentBlockEnvelope }`（视觉块校验并落盘后发出；若生成校验最终降级失败，不发残缺块，正文依然完整保留并正常 `done`）。

**文本与视觉两步流式解耦策略（DeepSeek Flash 高稳方案）**：
- `EXPLAIN_CONCEPT` / `REMEDIATE_PREREQ` 先照常流式输出文字讲解（保持首字 <1s），随后若 `visual_mode != "none"`，发 `block_start` → 用统一 `complete_json(..., domain_validator=...)` 生成并校验 `step_svg` 或 `interactive_widget`（至多 1 次纠错）→ 校验通过写入 `messages.blocks_json` 并发 `content_block`；若 `interactive_widget` 纠错后仍失败，可安全降级为空（不破坏本轮正文）。

### 5.2 `POST /api/v1/sessions/{session_id}/turn` 分支兼容扩展
- `thread_id` 从固定 `"main"` 放宽为 `"main"` 或该会话下已存在的合法 `branches.id`（非线性越权或不存在返回 `404`）。
- **分支轮次隔离纪律**：
  - 分支对话仅读取「当前分支近 6 轮 + 祖先锚点链路（含选中原文/参数快照与父消息 500 字摘要）+ 当前 KP 原文切片」，绝不混入兄弟分支或无关主线历史；
  - 分支对话**绝不修改主线 `sessions.interaction_state`、不覆盖主线待完成测验卡/复述、不增加主线 `consecutive_explains` 或 `turns_spent`**；
  - 分支内支持普通文字解答与紧凑 `step_svg` 补充图解（`compact=True`，适合右栏卡片或全页分支）。

### 5.3 旁问分支与实验遥测新增 REST API
- `POST /api/v1/sessions/{session_id}/branches`
  - 请求体：`{ parent_thread_id?: "main" | string, kp_id: string, anchor_type: "text" | "widget", anchor: TextAnchor | WidgetAnchor, title?: string }`
  - 返回：`BranchPublic`（校验嵌套深度 ≤ 10、父分支归属本会话）。
- `GET /api/v1/sessions/{session_id}/branches`
  - 返回：`BranchPublic[]`（按创建时间升序，供前端渲染划选下划线、右栏卡片与分支面包屑）。
- `GET /api/v1/sessions/{session_id}/messages?thread_id=<main|branch_id>`
  - 复用 V1.1 既有接口，传入 `thread_id=<branch_id>` 即可拉取任意分支的完整历史消息与块。
- `POST /api/v1/sessions/{session_id}/branches/{branch_id}/resolve`
  - 请求体：`{ action?: "merge" | "close" }`（默认 `"merge"`）
  - 行为：若分支已有对话且 `action == "merge"`，调用轻量 `BranchSummarizer`（关闭思考模式，384 tokens，`complete_json`）提取 `BranchTakeaway`（失败安全降级为基于末轮的简短摘要）；短事务原子提交：更新 `branches(status='resolved_merged', takeaway_json, resolved_at)` + 写入 `learning_evidence(evidence_type='dialogue_signal', thread_id=branch_id)` + 若检测到 `exposed_misconceptions` 合并写入 `kp_states.active_misconceptions_json`（递增 `state_version`）。
  - 返回：`{ branch: BranchPublic, kp_state: KPStatePublic | null }`。
- `POST /api/v1/sessions/{session_id}/widget-telemetry`
  - 请求体：`{ kp_id: string, block_id: string, thread_id?: string, action: string, params_snapshot: Record<string, string | number | boolean>, summary?: string }`
  - 行为：做字段长度/大小校验后，写入 `learning_evidence(evidence_type='behavior_signal', is_independent=0, is_scoring_evidence=0)`，返回 `{ recorded: true }`（不阻塞交互，不直接涨掌握度）。
- `POST /api/v1/quizzes/{quiz_id}/peek`（费曼复述隐去原文时的「偷看原讲解」防作弊接口，`M2-03`）
  - 行为：当会话处于 `awaiting_retell` 且学生主动点击“查看原讲解”时调用，服务端先持久化 `assistance_used = 1` 并记入 `behavior_signal`，确保偷看后再复述记为受助练习而非独立质性通关；返回 `{ quiz_id, assistance_used: true }`。

---

## 6. 安全边界与渲染校验硬规范

### 6.1 `step_svg` 与 `feynman_diff` SVG 安全双保险
1. **后端静态校验 (`validate_svg_markup`)**：
   - 必须为合法 XML 且根节点为 `<svg>`，必须含 `viewBox`，字节数 `<= 28KB`；
   - 严禁 `<script>`、`<foreignObject>`、`<iframe>`、`<object>`、`<embed>`、`<image>`、`<style>`、`<a>` 标签；
   - 严禁任何 `on*=` 事件属性、`javascript:`、`data:text/html`、外部 `http(s)://` 的 `href`/`xlink:href`/`url(...)`（仅允许内部 `#id` 引用）。
2. **前端二次净化与 ID 隔离 (`StepSvgViewer.tsx`)**：
   - 使用 `DOMPurify.sanitize(svg, { USE_PROFILES: { svg: true, svgFilters: true }, FORBID_TAGS: ['script','style','foreignObject','image','a'], ... })` + 属性钩子拦截外部 `href`/`url(...)`；
   - 为所有 `id` 加块级唯一前缀（`svg-${blockId}-...`）并重写对应 `#id` / `url(#id)`，彻底防止多张 SVG 箭头 marker 冲突；
   - 保持内联 SVG DOM 以便 `textAnchor.ts` 跨 HTML/KaTeX/SVG `<text>` 用 `<tspan>` 划选锚定。

### 6.2 `interactive_widget` Websandbox 安全与 KaTeX 增强
1. **零同源隔离**：使用 `@jetbrains/websandbox`（`allowAdditionalAttributes: ""` — **严禁 `allow-same-origin`**），沙盒无法访问宿主 Cookie / localStorage / DOM / 同源 API。
2. **严格 CSP 与公式支持**：
   - `default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net https://esm.sh https://cdnjs.cloudflare.com; style-src 'unsafe-inline' https://cdn.jsdelivr.net; font-src data: https://cdn.jsdelivr.net; img-src data: blob:; connect-src https://cdn.jsdelivr.net https://esm.sh https://cdnjs.cloudflare.com;`
   - 注入与本工作台一致的暖宣纸白 (`#FAF9F6`) + 学院墨蓝 (`#1E3A5F`) 设计系统样式与预置滑块/表单样式；
   - 注入轻量 `window.renderFormula(el, tex)` 辅助函数（优先使用 KaTeX 渲染，离线或报错时优雅退化为干净公式文本，绝不白屏）；
   - 注入 `ResizeObserver` 高度自适应（限制 `[140, 820]` px）与 `window.onerror` / `unhandledrejection` 异常回传桥；
   - 暴露受控 `localApi`：`reportInteraction(payload)`（节流 2s）与 `openBranchFromWidget(payload)`（由组件内显式按钮或顶部工具条触发，禁止自动触发）。
3. **后端静态校验 (`validate_widget_payload`)**：
   - 校验 `html` 非空且总载荷 `<= 36KB`；禁止 `fetch(`、`XMLHttpRequest`、`WebSocket`、`localStorage`、`document.cookie`、`window.top`、`window.parent`、外部 `<script src>` 非白名单域名；禁止经典脚本内顶层 `await` 或静态 `import ... from`。

---

## 7. Phase 2 最终端到端验收清单（10 项）

- [ ] 1. 规划器能根据学生语境在 `none` / `step_svg` / `interactive_widget` 之间合理切换，且绝不绕过 Layer-1 护栏。
- [ ] 2. `step_svg` 分步图解支持逐步播放/切换（`data-step` / `data-say`），多张 SVG ID 隔离不串箭头，恶意 `<script>` / 外链均被拦截。
- [ ] 3. `interactive_widget` 在零同源 Websandbox 内流畅运行，滑块调参实时联动公式（如单个神经元 / 方程天平），无任何预制硬编码组件，支持一键导出独立 HTML。
- [ ] 4. 操作交互实验滑块时，遥测节流写入 `learning_evidence(behavior_signal)`，不虚假提升掌握度。
- [ ] 5. 划选正文、KaTeX 公式或内联 SVG 文字可弹出旁问工具条，在右栏开启紧凑分支卡片，并可升格为全页继续多轮追问与多层嵌套。
- [ ] 6. 交互实验顶部按钮支持「带当前参数快照发起旁问」，将实时参数带入独立分支上下文。
- [ ] 7. 旁问分支上下文与主线/兄弟分支严格隔离，且不影响主线待完成测验或讲解计数。
- [ ] 8. 点击「懂了，回主线」成功提炼 `BranchTakeaway`，写入证据账本与活跃误解（若有）、通知主线规划器，并精准滚回原分叉锚点高亮闪烁。
- [ ] 9. 费曼复述模式默认隐去原讲解内容（偷看原讲解服务端记录受助），提交后生成「你讲的模型」vs「修正后的标准模型」双图对照并接入 `qualitative_verified` 质性通关闭环。
- [ ] 10. 全部既有 Phase 1 测试（后端 236 项 + 前端 20 项）与 Phase 2 新增测试全绿，并在真实浏览器结合 `deepseek-flash` 走通全套 Phase 2 高光闭环。
