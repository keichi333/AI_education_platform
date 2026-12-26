# 工单 M2-01A：Phase 2 后端基础 — 迁移 002、规划器升级与分层可视化动态生成（V2.0）

- **所属阶段**：Phase 2（边讲边画后端底座 + 规划器升级）
- **前置依赖**：Phase 1 完成（`ca74e17`）
- **执行方**：Executor（Antigravity / Codex）
- **必读文档**：根目录 `AGENTS.md`、`PROGRESS.md`、`docs/architecture.md`（V1.1）、`docs/architecture-v2.md`（V2.0）
- **参考源码指针（只读借鉴，绝不修改 `references/`）**：
  - `references/vibe-learning/answer-spec.md`（单 SVG `data-step` / `data-say` 分步显隐规范）
  - `references/OpenIntelligentUI/apps/agent/skills/svg-diagrams/SKILL.md`（SVG 几何防重叠与配色规范）
  - `references/OpenIntelligentUI/apps/agent/src/prompt.py`（沙盒交互实验生成与数值安全约束）

---

## 1. 任务目标

完成 Phase 2 的后端基础能力：落地数据库迁移 `002_phase2_branches.sql`、升级规划器（融入教学策略矩阵、放宽最新用户消息摘录、支持 `visual_mode` 路由）、实现 `step_svg` 与 `interactive_widget` 的动态生成与严格安全校验，并在 SSE 流中新增 `block_start` / `content_block` 事件，保持 Phase 1 全部 236 项测试 100% 兼容通过。

---

## 2. 具体交付清单

1. **数据库增量迁移 (`002_phase2_branches.sql` & `migrations.py`)**：
   - 新增 `backend/app/storage/002_phase2_branches.sql`，严格按 `docs/architecture-v2.md` 第 2 节创建 `branches` 表及 2 个索引；
   - 在 `migrations.py` 注册 `_MIGRATIONS = ("001_baseline.sql", "002_phase2_branches.sql")`，更新相关迁移测试（`db_version == 2`）。
2. **领域模型与内容块强校验 (`backend/app/domain/models.py` & `backend/app/domain/visuals.py`)**：
   - 在 `domain/models.py` 补充 `StepSvgItem`, `StepSvgPayload`, `InteractiveWidgetPayload`, `FeynmanDiffPayload`, `TextAnchor`, `WidgetAnchor`, `BranchTakeaway`, `BranchPublic` 公开模型；
   - 新增纯 Python `backend/app/domain/visuals.py`：
     - `validate_svg_markup(svg: str, *, max_bytes: int = 28_672) -> None`：严格校验合法 XML `<svg>` 根、含 `viewBox`、大小限制、禁止 `<script>`/`<foreignObject>`/`<iframe>`/`<style>`/`<a>`/`<image>`、禁止 `on*=`/`javascript:`/外部 `http(s)://` 资源引用（违例抛出 `ValueError`）；
     - `validate_step_svg(payload: StepSvgPayload) -> None`：校验 `steps` 2–7 步编号连续、SVG 合法且 `data-step`/`data-say` 引用的步骤号不越界；
     - `validate_widget_payload(payload: InteractiveWidgetPayload) -> None`：校验 `html` 非空、`initial_height` 范围 `[180, 760]`、总大小 `<= 36KB`、禁止 `fetch`/`XMLHttpRequest`/`WebSocket`/`localStorage`/`document.cookie`/`window.top`/`window.parent`/非白名单外部脚本、禁止经典脚本顶层 `await` 与静态 `import ... from`。
   - 更新 `ContentBlockEnvelope` 对 `step_svg`、`interactive_widget`、`feynman_diff` 做对应模型校验。
3. **规划器升级 (`memory/service.py`, `engine/prompts.py`, `engine/planner.py`)**：
   - `memory/service.py`：`recent_dialogue` 中最新 1 条用户消息放宽至 480 字（其余 160 字），并增加 `recent_branch_takeaways`（查询该会话最近 3 条已 `resolved_merged` 的分支摘要，当前无分支时为空列表）；
   - `engine/prompts.py`：升级 `PLANNER`（`PROMPT_VERSION = "v2.0"`），融入《学生语境 → 教学动作选择矩阵》及 `visual_mode` 选择指南；新增 `STEP_SVG_SYSTEM` 与 `WIDGET_SYSTEM` 中文生成规范（融合 `vibe-learning` 单 SVG 分步规范 + `OpenIntelligentUI` SVG 几何防重叠与交互实验数值安全规范，并明确可在交互实验内调用 `window.renderFormula(el, tex)` 与 `window.tutorBridge.reportInteraction(...)`）；
   - `engine/planner.py`：允许 `EXPLAIN_CONCEPT` / `REMEDIATE_PREREQ`（及复习问答）在规划结果中输出 `visual_mode`（`none | step_svg | interactive_widget`）；硬规则强制 `POP_QUIZ` / `DIAGNOSE_PROBE` / `ADVANCE_NEXT` / `clarify` / `deferred` / `completed` 固定 `visual_mode = "none"`；若同一 KP 上一轮刚生成过 `interactive_widget`，默认抑制连续重型实验（除非用户显式要求）。
4. **视觉块动态生成与 SSE 流集成 (`engine/visual_generator.py`, `engine/orchestrator.py`, `storage/turn_repo.py`)**：
   - 新增 `backend/app/engine/visual_generator.py`：通过 `LLMClient.complete_json(..., domain_validator=...)` 动态生成 `StepSvgPayload`（`max_tokens=3072`）或 `InteractiveWidgetPayload`（`max_tokens=4096`），至多 1 次统一纠错；
   - 在 `orchestrator.py` 中：正文流式输出完成后，若 `decision.visual_mode != "none"` 且本轮未触发测验卡：
     1. 发出 `OrchestratorEvent("block_start", { turn_id, message_id, block_id, block_type })`；
     2. 在 SQLite 写事务之外调用 `visual_generator`（复用 `_Meter` 计入调用数与重试数）；
     3. 校验通过则随 `turn_repo.complete()` 一起持久化写入 `messages.blocks_json`，并紧随发出 `OrchestratorEvent("content_block", { turn_id, message_id, block })`；
     4. 若生成或校验经 1 次纠错仍失败：记录 warning 并安全降级为纯文本（绝不阻断本轮 `done`，绝不下发残缺块）。
5. **单元测试与集成测试 (`backend/tests/test_visuals_and_planner_v2.py`)**：
   - 覆盖 `002_phase2_branches.sql` 迁移（`db_version == 2` 且幂等）；
   - 覆盖 `validate_svg_markup` / `validate_step_svg` / `validate_widget_payload` 全部正反安全用例（拦截 `<script>`、`foreignObject`、`onload=`、外链 `href`、`fetch`、`localStorage`、顶层 `await` 等）；
   - 覆盖规划器 `visual_mode` 硬规则过滤（`POP_QUIZ` 等绝不允许带视觉模态）；
   - 覆盖 SSE 流正确产出 `block_start` → `content_block`、`messages.blocks_json` 持久化与 `/messages` 恢复，以及视觉块失败时的无损纯文本降级；
   - 确保 Phase 1 原有 236 项测试全部保持通过（若有仅断言 `db_version == 1` 的旧测试，同步合理更新为当前迁移版本）。

---

## 3. 禁止事项

- **绝对红线**：严禁针对任何样例教材硬编码任何 SVG 或交互实验 HTML/JS！
- 严禁在 SQLite 写事务内调用视觉生成 LLM。
- 严禁修改 `frontend/`、`docs/`、`PROGRESS.md`、`AGENTS.md` 或 `references/`。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
