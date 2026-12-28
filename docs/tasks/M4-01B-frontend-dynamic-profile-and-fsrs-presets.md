# 工单 M4-01B：Track A 前端 — 动态层次演化、多维画像、FSRS-5 复习预设与观测同步

- **所属阶段**：Phase 4（Track A 前端，Track A 全栈合龙）
- **前置依赖**：`P4-00`、`M4-01A`（与 `M4-02A` 并行，契约已在 `docs/architecture-v4.md` 冻结）
- **执行方**：Codex（前端会话）
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture-v4.md`（第 2 节）、`docs/frontend-design-spec.md`（V1.2）

---

## 1. 任务目标

把 Track A 的动态学生建模与 FSRS-5 策略预设以克制、通透的 **Editorial Academic Studio** 风格接入前端工作台（靠布局表达层次，绝不堆砌花哨徽章或冗长文案）：
1. **同步 V4.0 TypeScript 共享 DTO**（`frontend/src/types/tutor.ts`），全部新增字段向后兼容；
2. **右栏「学习状态」面板升级（`LearnerStatusPanel.tsx`）**：
   - 当 `effective_level` 相对 `declared_level` 发生变化时，清晰展示动态层次演化（例如 `基础入门 → 有一定基础`）与当前能力值 $\theta$（`tabular-nums`）；
   - 以简洁的 `<dl>` 布局呈现当前知识点 BKT 掌握概率（`bkt_p_mastery`）及会话级多维诊断（脚手架依赖度、高频错因、元认知校准度）；
   - 在复习设置区新增 **4 套 FSRS-5 复习策略预设切换**（日常长期 / 考前冲刺 / 理科推理 / 记忆强化），保留 `85% / 90% / 95%` 目标保持率微调；
3. **「教学观测」面板同步（`ObservabilityModal.tsx`）**：
   - 当 `analytics.learner_diagnostics` 存在时，增设克制的「动态学生画像」区块（初始→当前层次、能力 $\theta$、脚手架依赖度、错因分布、层次调整记录）；
   - 知识点掌握度对比区域补充 BKT 概率数值展示（如存在）。

---

## 2. 具体交付清单（改动严格限定在 `frontend/`）

### 2.1 类型与 API 客户端 (`frontend/src/types/tutor.ts` & `frontend/src/lib/api.ts`)
1. `frontend/src/types/tutor.ts`：
   - 新增 `ReviewStrategyId = "daily_long_term" | "exam_sprint" | "science_reasoning" | "memory_intensive"`；
   - 新增 `ReviewStrategyPreset`、`LevelTransition`、`LearnerDiagnosticsPublic`（字段与 `docs/architecture-v4.md` 第 2.2–2.3 节 100% 一致）；
   - 扩展 `SessionPublic`（可选 `effective_level?: LearnerLevel`、`ability_theta?: number`、`diagnostics?: LearnerDiagnosticsPublic | null`）；
   - 扩展 `KPStatePublic`（可选 `bkt_p_mastery?: number | null`）；
   - 扩展 `ReviewQueueResponse`（可选 `strategy_id?: ReviewStrategyId`、`available_strategies?: ReviewStrategyPreset[]`）；
   - 扩展 `SessionAnalyticsPublic`（可选 `learner_diagnostics?: LearnerDiagnosticsPublic | null`）与 `KPSnapshotAnalyticsPublic`（可选 `bkt_p_mastery?: number | null`）。
2. `frontend/src/lib/api.ts`：
   - 扩展 `updateReviewSettings(pathId, settings: { desired_retention?: number; strategy_id?: ReviewStrategyId })`（同时保持原有调用兼容或同步更新 `useStudio.ts` 调用点）。

### 2.2 状态管理 (`frontend/src/lib/useStudio.ts`)
- 支持切换复习策略预设 `setReviewStrategy(strategyId: ReviewStrategyId)`，复用 `queueRevision` 防竞态逻辑，切换后即时同步最新 `reviewQueue`（含新的 `strategy_id` 与 `desired_retention`）及各 KP 调度时间。

### 2.3 右栏状态面板 (`frontend/src/components/status/LearnerStatusPanel.tsx` & `globals.css`)
- **动态层次与能力展示**：
  - 展示学生层次：若 `effective_level` 与 `learner_level` 不同，以沉静箭头展示如 `基础入门 → 有一定基础`；否则展示单一层次；
  - 若有 `diagnostics`：简洁列出能力估计 $\theta$（保留两位小数，带正负号如 `+0.42`）、脚手架依赖度（百分比）、主要错因（中文映射：结构性理解偏差 / 概念细节偏差 / 场景应用偏差 / 元认知偏差）与元认知校准度（仅非 `null` 时展示）；
  - 当前知识点指标中若 `bkt_p_mastery != null`，在掌握度旁或下一行简洁展示 `BKT 估计`。
- **FSRS-5 复习策略预设切换**：
  - 在复习设置区提供 4 套策略分段按钮（来自 `reviewQueue.available_strategies`，缺省回退默认 4 项中文名称），当前激活策略带 `aria-pressed="true"`，点击调用 `setReviewStrategy`；
  - 保留下方目标保持率快捷档位（`85% / 90% / 95%`）。
- 严格遵循 [frontend-design-spec.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/frontend-design-spec.md) V1.2：使用 `rem` 字阶、发丝边框、零横向溢出（`1280×800` 抽屉与 `2560×1440` 宽屏三栏均舒展）。

### 2.4 观测面板同步 (`frontend/src/components/analytics/ObservabilityModal.tsx`)
- 当 `data.learner_diagnostics` 非空时，增加紧凑的「动态学生画像」摘要块：展示 `declared_level → effective_level`、`ability_theta`、脚手架依赖度、错因分布条（原生 CSS）与最近层次演化记录（若有）；
- 兼容 `learner_diagnostics` 为 `null` / `undefined` 的历史/空数据状态，零报错。

### 2.5 自动化测试 (`frontend/src/components/__tests__/dynamic-profile.test.tsx` 等)
覆盖以下测试场景：
1. 状态栏渲染动态层次升降（`beginner → intermediate`）、能力值 $\theta$、BKT 掌握概率、脚手架依赖度与高频错因中文映射；
2. 点击 FSRS-5 复习策略预设（如 `考前冲刺`）正确调用 `POST /paths/{id}/review-settings`（传 `{ strategy_id: "exam_sprint" }`）并更新界面激活态与截止日，不产生竞态覆盖；
3. 观测面板在含 `learner_diagnostics` 与 `learner_diagnostics: null` 两种状态下均正常渲染，无报错；
4. 全部既有前端测试（65 项）保持 100% 通过。

---

## 3. 交付前必跑校验命令（全部全绿）

- `pnpm tsc --noEmit`
- `pnpm vitest run`
- `pnpm build`
