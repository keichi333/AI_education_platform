# Architecture V4.0 — Phase 4 动态学生建模、全学科精细评价与长期记忆演进契约

> **文档定位**：本文件是 [Architecture V1.1](architecture.md)、[V2.0](architecture-v2.md) 与 [V3.0](architecture-v3.md) 的增量扩展，冻结 Phase 4 四个独立 Track（`Track 0` 基线打磨、`Track A` 动态学生建模与 FSRS-5/ZPD、`Track B` 全学科分点量规与靶向变式、`Track C` L2 滚动记忆与长期档案/大纲修订）的迁移策略、数学规范、DTO 扩展、API 契约与验收标准。
> **核心红线**：
> - **零破坏兼容**：Phase 1/2/3 既有 475 项后端测试、63 项前端测试、公开 DTO 与既有数据库记录必须 100% 兼容；
> - **双轨共存**：保留既有 `mastery_score` 与四类知识点通关硬红线，新增 BKT 后验 `p_mastery`、连续能力 $\theta$ 与动态有效层次 `effective_level` 驱动自适应难度与画像；
> - **全学科通用、轻量零重依赖**：不引入针对单一学科的重型数学/框架依赖（如 `sympy` / LangChain），算法均以纯 Python 确定性模块实现；
> - **护栏与隐私铁律**：严禁绕过 Layer-1 教学护栏，严禁向前端或导出包泄露 `expected_answer`、`rubric`、`rubric_criteria` 或教材原文。

---

## 1. 分批推进总览（Track 0 → Track A → Track B → Track C）

| Track | 工单编号 | 核心范围 | 依赖 |
|---|---|---|---|
| **Track 0** | `P4-00` | 演示打磨与交付收口：一键启动脚本、`README.md` 同步、审计长表 `sticky` 表头、清理标题/掌握标准偶发原始 `\(...\)` 定界符 | `2ef49ee` |
| **Track A**（P0） | `M4-01A` | 后端 1/2：迁移 `004`、`domain/learner_model.py`（BKT + 1PL-IRT $\theta$ + 带滞回动态层次 + 多维画像）与 `domain/scheduler.py` 升级 FSRS-5 + 4 套复习策略预设 | `P4-00` |
| **Track A**（P0） | `M4-02A` | 后端 2/2：ZPD 连续难度/脚手架匹配、轻量 2–3 步 `micro_plan`、规划器与观测/导出接口融合动态画像 | `M4-01A` |
| **Track A**（P0） | `M4-01B` | 前端：状态栏展示动态层次演化/能力值/多维画像、复习预设切换、观测面板同步展示与 Track A 全栈验收 | `M4-02A` |
| **Track B**（P1） | `M4-03A` | 后端：迁移 `005`、全学科结构化分点量规评分（`rubric_criteria` 仅存服务端，判题后返回逐条命中结果）、错因靶向变式出题、`step_svg` 坐标防重叠静态自审 | `M4-01B` |
| **Track B**（P1） | `M4-03B` | 前端：判题后在 `QuizCard` 呈现清晰的分点量规核对清单与靶向反馈 + Track B 全栈验收 | `M4-03A` |
| **Track C**（P2） | `M4-04A` | 后端：迁移 `006`、`summary_memory_json` L2 滚动压缩记忆、`learner_profiles` 跨课程长期档案、大纲 Preview → Diff → Commit API | `M4-03B` |
| **Track C**（P2） | `M4-04B` | 前端：长期学习者档案入口与一键重置、入课大纲交互预览/重排/跳点确认 + Track C 收官验收 | `M4-04A` |

---

## 2. Track A：动态学生建模 + FSRS-5 + ZPD 自适应规划

### 2.1 数据库增量迁移：`004_phase4_dynamic_modeling.sql`（`db_version = 4`）

```sql
ALTER TABLE kp_states ADD COLUMN cognitive_json TEXT NOT NULL DEFAULT '{}';
```

- `kp_states.cognitive_json` 存单知识点的 BKT 认知状态（`CognitiveState` JSON），旧行默认 `'{}'` 无损兼容；
- `sessions.learner_profile_json` 复用既有列，向后兼容扩展 `LearnerProfile` 新增字段（全部带安全默认值）；
- `kp_states.retention_json` 复用既有列，兼容读取 V3 既有字段并无缝升级为 FSRS-5。

### 2.2 在线认知追踪（`backend/app/domain/learner_model.py`，纯函数）

#### (1) 单知识点 BKT 后验（`CognitiveState`）
- 按 `KnowledgeType` 设定参数先验：
  - `MEMORY`: `p_transit = 0.22`, `p_slip = 0.10`, `p_guess = 0.22`
  - `CONCEPT`: `p_transit = 0.20`, `p_slip = 0.10`, `p_guess = 0.18`
  - `PROCEDURE`: `p_transit = 0.18`, `p_slip = 0.12`, `p_guess = 0.15`
  - `DESIGN`: `p_transit = 0.15`, `p_slip = 0.12`, `p_guess = 0.12`
- 初始先验 `p_init` 由 `declared_level` 决定：`beginner = 0.15`、`intermediate = 0.30`、`advanced = 0.45`。
- **更新规则**（仅对有效独立评测 `is_independent=True`、`verdict != 'ungraded'`、`not retention_only` 执行完整贝叶斯更新）：
  - 记当前掌握先验为 $L = p_{\text{mastery}}$，失误率 $s = p_{\text{slip}}$，猜测率 $g = p_{\text{guess}}$：
    - `correct`：$L_{\text{post}} = \frac{L(1-s)}{L(1-s) + (1-L)g}$
    - `incorrect`：$L_{\text{post}} = \frac{Ls}{Ls + (1-L)(1-g)}$
    - `partial`：$L_{\text{post}} = 0.5 \cdot L_{\text{post}}(\text{correct}) + 0.5 \cdot L_{\text{post}}(\text{incorrect})$
  - 学习转移：$L_{\text{next}} = \text{clip}(L_{\text{post}} + (1 - L_{\text{post}}) \cdot p_{\text{transit}}, 0.01, 0.99)$。
- **受助评测铁律（`is_independent=False`）**：绝不执行 `correct` 后验跃升；仅在 `verdict == 'correct'` 时给予极小暴露微调（`min(0.45, L + 0.03)`），严守“受助 ≠ 独立掌握”。

#### (2) 会话级连续能力估计 $\theta$ 与带滞回动态层次（`effective_level`）
- **连续能力值 `ability_theta`**（范围 `[-2.0, +2.0]`）：
  - 初始先验：`beginner = -0.6`、`intermediate = 0.0`、`advanced = +0.6`；
  - 难度标定 $b$：`easy = -0.6`、`medium = 0.0`、`hard = +0.6`（缺省为 `0.0`）；
  - 预期通过概率：$p = \frac{1}{1 + e^{-(\theta - b)}}$；
  - 独立评测更新（$y \in \{1.0, 0.5, 0.0\}$，$K = 0.35$）：$\theta_{\text{next}} = \text{clip}(\theta + K \cdot (y - p), -2.0, 2.0)$；
  - 受助评测更新：`correct` 不上调 $\theta$；`incorrect` 小幅下调 $\theta_{\text{next}} = \text{clip}(\theta - 0.15, -2.0, 2.0)$。
- **带滞回防抖动的 `effective_level` 升降规则**：
  - 独立评测总次数 `< 2` 时，保持 `effective_level == declared_level`；
  - 升级阈值：`beginner → intermediate` 需 $\theta \ge 0.25$；`intermediate → advanced` 需 $\theta \ge 0.85$；
  - 降级阈值：`advanced → intermediate` 需 $\theta \le 0.35$；`intermediate → beginner` 需 $\theta \le -0.25$；
  - 每次层次变化追加一条 `LevelTransition(from_level, to_level, theta, reason, changed_at)`（最多保留 10 条）并记录 `INTERVENTION_LOG(event="level_adjusted")`。

#### (3) 多维动态学习者诊断画像（`LearnerDiagnosticsPublic`）
纯函数从 `kp_states` 与 `learning_evidence` 实时聚合，不引入冗余状态表：
```ts
export interface LearnerDiagnosticsPublic {
  declared_level: LearnerLevel;
  effective_level: LearnerLevel;
  ability_theta: number;                    // -2.0 .. 2.0
  scaffold_dependency: number;              // 0.0 .. 1.0 = assisted / max(1, independent + assisted)
  dominant_error_type: ErrorType | null;
  error_distribution: Record<string, number>;
  visual_engagement_count: number;          // behavior_signal（实验遥测）与图解交互计数
  metacognitive_calibration: number | null; // 声称懂了后紧接评测的通过率，无样本为 null
  level_transitions: Array<{
    from_level: LearnerLevel;
    to_level: LearnerLevel;
    theta: number;
    reason: string;
    changed_at: string;
  }>;
}
```

### 2.3 FSRS-5 调度器与 4 套复习策略预设（`backend/app/domain/scheduler.py`）

- **标准 FSRS-5 幂律遗忘曲线**（纯 Python 数学实现，零外部依赖）：
  - 常量 `FSRS_FACTOR = 19 / 81`、`FSRS_DECAY = -0.5`；
  - 可提取率：$R(t, S) = \left(1 + \frac{19}{81} \cdot \frac{t}{S}\right)^{-0.5}$；
  - 给定目标保持率 $R_d \in [0.70, 0.99]$，下次间隔天数：$I(S, R_d) = \frac{S}{19/81} \cdot \left(R_d^{-2} - 1\right)$；
  - 难度 $D \in [1.0, 10.0]$（公开 DTO 仍归一化输出 `0.0..1.0` 兼容 V3 前端，内部精确维护 `fsrs_difficulty`）与稳定性 $S$ 按标准 FSRS-5 权重向量更新；
  - 评分映射：`incorrect → 1 (Again)`、`partial → 2 (Hard)`、`correct → 3 (Good)`；
  - 严格保留 `< 0.25` 天同会话防刷守卫、保留与 `mastered` 严格解耦红线、兼容 V3 旧 `retention_json` 记录。
- **4 套场景化复习策略预设**（`ReviewStrategyId`）：
  1. `daily_long_term`（默认）：`desired_retention = 0.90`，间隔倍率 `1.0`；
  2. `exam_sprint`（考前冲刺）：`desired_retention = 0.95`，间隔倍率 `0.65`；
  3. `science_reasoning`（理科推理）：`desired_retention = 0.88`，概念/应用类倍率 `1.15`；
  4. `memory_intensive`（记忆强化）：`desired_retention = 0.92`，记忆类倍率 `0.80`。
- **API 兼容扩展**：
  - `POST /api/v1/paths/{path_id}/review-settings` 请求体扩展为 `{ "desired_retention"?: float, "strategy_id"?: ReviewStrategyId }`（保持向后兼容：仅传 `desired_retention` 照常工作；传 `strategy_id` 时应用策略预设并按需重算截止日，不伪造评测证据）；
  - `ReviewQueueResponse` 新增 `strategy_id: ReviewStrategyId = "daily_long_term"` 与 `available_strategies: list[ReviewStrategyPreset]`。

### 2.4 ZPD 连续难度/脚手架匹配与轻量微计划（`M4-02A`）

- `planner.difficulty()` 升级为连续 ZPD 匹配：
  - 基于 `ability_theta` 计算各难度档位（`easy=-0.6`, `medium=0.0`, `hard=+0.6`）的预期通过率 $p = \sigma(\theta - b)$，选择最接近舒适挑战区 `[0.68, 0.82]` 的档位；
  - 结合 `consecutive_failures >= 2`（强制 `easy + high`）、`scaffold_dependency >= 0.45`（适度提升脚手架同时逐步撤除提示）与 `p_mastery >= 0.80`（适度上探 `hard`）；
- **轻量教学微计划（`MicroPlan`）**：
  - 存放在 `sessions.learner_profile_json.micro_plan`，结构为 `{ kp_id, steps: list[TeachingAction], rationale, updated_at }`（2–3 步）；
  - 仅作为软上下文注入 Layer-2 规划器，**每轮仍必须严格经 Layer-1 硬护栏校验，绝不越权执行非法动作**。
- **公开 DTO 兼容扩展**：
  - `SessionPublic` 新增：`effective_level: LearnerLevel`（默认等于 `learner_level`）、`ability_theta: float = 0.0`、`diagnostics: LearnerDiagnosticsPublic | None = None`；
  - `KPStatePublic` 新增：`bkt_p_mastery: float | None = None`；
  - `SessionAnalyticsPublic` 新增：`learner_diagnostics: LearnerDiagnosticsPublic | None = None`。

---

## 3. Track B：全学科分点量规评分 + 错因靶向变式 + 视觉自审

### 3.1 数据库增量迁移：`005_phase4_rubric_criteria.sql`（`db_version = 5`）
```sql
ALTER TABLE quiz_interactions ADD COLUMN rubric_criteria_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE quiz_interactions ADD COLUMN criteria_results_json TEXT NOT NULL DEFAULT '[]';
```
- `rubric_criteria_json`（服务端私有，未判题前绝不下发）：2–4 条 `{ id, description, weight }`；
- `criteria_results_json`（判题完成后随 `QuizCardPublic.criteria_results` 下发）：`[{ id, description, status: "met" | "partial" | "missed", note }]`；
- 错因靶向出题：`POP_QUIZ` 提示词显式注入当前 KP 的未解决 `active_misconceptions`、最近 `error_type` 与上次缺失量规要点，要求生成同构变式题针对性验证；
- 可视化静态自审：`backend/app/domain/visuals.py` 增加 `step_svg` 文本框坐标碰撞与 `viewBox` 越界静态检查（超阈值触发统一单次纠错）。

---

## 4. Track C：L2 滚动记忆 + 跨课程长期档案 + 交互式大纲修订

### 4.1 数据库增量迁移：`006_phase4_memory_and_profiles.sql`（`db_version = 6`）
- 新增 `learner_profiles` 表（默认 `profile_id = 'default'`）：沉淀跨课程的 `declared_level`、`effective_level`、`ability_theta`、高频错因摘要与偏好，新建课程自动带入并支持 `POST /api/v1/learner-profile/reset` 一键重置；
- 启用 `sessions.summary_memory_json`：当主线历史超过 8 轮时，以轻量 `MemoryCompressor` 增量滚动压缩早期对话（保留有效类比、突破点、已化解误解），注入 `MemoryService.build_turn_context()`；
- 交互式大纲修订：新增 `POST /api/v1/courses/preview-path`（拆解返回草稿路径不落课）与 `POST /api/v1/courses/commit-path`（接受模块重排、删除/编辑 KP、标记 `pre_mastered` 节点后通过完整 DAG 校验落库建课），原有 `/courses/ingest` 保持 100% 向后兼容。

---

## 5. Phase 4 总验收标准

- [ ] 1. `P4-00`：一键启动脚本、`README.md` 同步、审计表 `sticky` 表头、标题/掌握标准无原始 `\(...\)` 定界符。
- [ ] 2. **Track A**：迁移 `004` 无损升级；BKT 后验与 `mastery_score` 双轨共存且受助不刷分；连续独立高表现/连错正确触发带滞回的 `effective_level` 升降；多维诊断画像实时聚合准确；FSRS-5 遗忘曲线与 4 套策略预设切换无假证据；ZPD 动态难度与微计划不绕过 Layer-1；前端状态栏与观测面板清晰展示。
- [ ] 3. **Track B**：迁移 `005` 无损升级；未提交前 `rubric_criteria` 严禁泄露，判题后准确展示分点核对结果；错因驱动变式出题生效；`step_svg` 静态防重叠检查有效。
- [ ] 4. **Track C**：迁移 `006` 无损升级；长会话触发 L2 滚动摘要且不拖慢首字；跨课程长期档案可延续与重置；交互式大纲 Preview → Diff → Commit 经 DAG 校验无环落库。
- [ ] 5. 全阶段自动化测试（后端 `ruff` + `pytest`、前端 `tsc` + `vitest` + `build`）全绿，且真实 `deepseek-flash` + Chrome 双视口端到端验证通过。
