# 工单 P4-SVG：专项体验（后端）— 分步 SVG 文本防重叠与越界静态自审

- **所属阶段**：Phase 4 专项体验优化（后端）
- **前置依赖**：`M4-02A`
- **执行方**：Codex（后端会话）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v2.md`（第 4.1、6.1 节）、`docs/frontend-design-spec.md`（V2.0 第 5 节）

---

## 1. 任务目标

从源头根治 `step_svg` 分步图解中偶发的**文字重叠与出界**问题（纯 Python 确定性静态自审，零额外依赖、零额外正常路径延迟，仅在检测到真实重叠时触发既有统一单次纠错重试）：
1. 在 `backend/app/domain/visuals.py` 的 `validate_step_svg()` 中新增基于中英文字符宽度的 `<text>` 包围盒碰撞与 `viewBox` 越界校验；
2. 优化 `backend/app/engine/prompts.py` 中 `STEP_SVG` 提示词的坐标分区与最小行距约束，使模型首次生成即布局舒展不叠字；
3. 补充完整离线单元测试，确保正常图解零误杀、真实重叠/越界图解 100% 精准拦截并给出可读坐标纠错反馈。

---

## 2. 具体交付清单（改动严格限定在 `backend/`）

### 2.1 `<text>` 包围盒碰撞与越界静态校验 (`backend/app/domain/visuals.py`)
1. 在 `validate_step_svg(payload: StepSvgPayload)` 中新增文本布局校验（纯函数，零外部库）：
   - 解析 `svg` 的 `viewBox` `(vx, vy, vw, vh)`；
   - 遍历所有 `<text>` 元素，提取：
     - 完整可见文本（拼接自身 `text` 与子 `<tspan>` 文本，忽略纯空白）；
     - 基础坐标 `(x, y)`（累加祖先 `<g transform="translate(tx, ty)">` 偏移；若含复杂 `rotate`/`matrix` 无法可靠估算则跳过该节点防误杀）；
     - 字体大小 `font_size`（读取自身或最近祖先 `font-size`，默认 `14.0`）；
     - 文本对齐 `text-anchor`（`start` / `middle` / `end`，默认 `start`）；
     - 文本可见步数集合 `visible_steps: set[int]`（综合自身与祖先的 `data-step`、`data-say`：未标 `data-step` 视为 `1..count`，`data-step="a"` 视为 `a..count`，`data-step="a-b"` 视为 `a..b`，`data-say="k"` 视为 `k..count`；多行 `<tspan>` 按 `dy` 拆分估算每行高度，或合并为多行包围盒）；
   - **字符宽度估算（精准适配中文）**：
     - 全角 / CJK 字符（`ord(ch) > 127` 且非标点窄符）按 `0.95 * font_size` 估宽；
     - ASCII 字符按 `0.56 * font_size` 估宽；
     - 根据 `text-anchor` 计算 `[x0, x1]`，高度 `[y - 0.85 * font_size, y + 0.25 * font_size]`；
   - **两项拦截规则（触发 `ValueError` 驱动单次统一纠错）**：
     1. **越界拦截**：文本左/右显著超出 `viewBox`（允许 `12px` 容差，即 `x0 < vx - 12` 或 `x1 > vx + vw + 12` 或 `y0 < vy - 12` 或 `y1 > vy + vh + 12`）→ 抛出包含具体超界文字与坐标的 `ValueError`；
     2. **同屏碰撞拦截**：任意两个 `<text>` 节点若 `visible_steps` 有交集（会同时出现在同一步），且其估算包围盒水平重叠 `> 8px`、竖直重叠 `> 4px` 且交集面积占较小包围盒面积 `>= 0.25` → 抛出明确 `ValueError`（点名冲突的两段文字、步号及建议拉开的 `(x, y)` 间距，方便纠错重试一次性修好）。
   - **防误杀要求**：
     - 检查全部既有单测（`test_visuals_and_planner_v2.py`、`test_feynman_dual_diagram.py` 等）中的合法 SVG 样例均零误杀；
     - 仅在 `validate_step_svg()` 中启用（`feynman_diff` 已有独立同 `viewBox` 校验，可按需复用越界检查但不得误杀既有双图单测）。

### 2.2 提示词分区排版约束 (`backend/app/engine/prompts.py`)
- 在 `STEP_SVG` 提示词中增补 3 条简明排版硬约束：
  1. 明确 `viewBox="0 0 680 H"`（`H` 取 `320..560`），图形元素与文字标注分区排布；
  2. 所有 `data-say` 文字标注必须放在**互不重叠的独立坐标槽位**（垂直相邻文字基线间距 `>= 28px`，水平相邻文字留足中文宽度余量，单行不超过 16 个汉字，超出用 `<tspan x="..." dy="20">` 换行）；
  3. 禁止把多个步骤的 `data-say` 叠放在同一个 `(x, y)` 区域。

### 2.3 自动化测试 (`backend/tests/test_step_svg_layout.py`)
覆盖以下离线场景：
1. 正常中英文多步图解（含 `translate`、`text-anchor="middle"`、多行 `<tspan>`、`data-step="2-2"` 互斥步号）顺利通过；
2. 两个互斥步号（如 `data-step="1-1"` 与 `data-step="2-2"`）在同一坐标不误报重叠；
3. 同一可见步下两段中文文字坐标重叠（含祖先 `translate` 导致重叠）被精准拦截并返回可读纠错信息；
4. 不同步的 `data-say="1"` 与 `data-say="2"` 放在相同 `(x, y)`（因第 2 步时两者同屏）被精准拦截；
5. 超长中文文本右侧冲出 `viewBox` 边界被精准拦截；
6. 集成验证：`visual_generator.py` 首次返回重叠 SVG 时自动触发 1 次纠错重试并成功产出无重叠图解。

---

## 3. 交付前必跑校验命令（全部全绿）

- `uv run ruff check .`
- `uv run pytest`
