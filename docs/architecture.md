# 系统架构、数据模型与接口契约 (Architecture Spec V1.1)

> **版本变更（V1.0 → V1.1）**：全面吸纳 Codex 首席工程执行官 RFC 评审意见并完成 8 项核心裁决（D1–D8）：
> - 新增第 8 张核心表 `teaching_turns` 与轻量版本迁移机制，补齐幂等键、并发版本号与关键索引；
> - 强化学习证据唯一计分模型（`assessment_kind` + `independent_application_successes` + 服务端持久化提示接口）；
> - 严格分离 `KPState.learning_stage` 与 `Session.interaction_state`，冻结 8 级优先级的 Layer-1 确定性教学护栏，彻底消除状态死锁；
> - 补齐完整的前后端共享 DTO 字典、SSE 断流恢复协议、`intent` 结构化入口及 `deepseek-flash` 思考模式与统一单次纠错流水线。

---

## 1. 六大模块映射总览

| 教学闭环模块 | 后端代码归属 | 核心职责 | Phase 1 落地范围 | Phase 2/3 预留扩展 |
|---|---|---|---|---|
| **01 学习目标设定** | `backend/app/ingestion/` + `domain/dag.py` | 教材解析、动态拆解 DAG 主路径、节点标注 | 上传 Markdown/TXT/PDF → 动态生成章节与带 `prerequisite_ids` 的 DAG 主路径（强制来源与环路校验） | 自动嵌套前置补学分支、大纲 preview/commit 编辑 |
| **02 学习记忆** | `backend/app/memory/` | L1 不可变证据账本、L2 上下文组装、L3 误解/偏好 | L1 完整落库（7 类证据 + `assessment_id` 唯一溯源）+ 按知识点精准上下文组装 | L2 超长会话归档压缩、旁问 `BranchTakeaway` 回流 |
| **03 学生建模** | `backend/app/domain/mastery.py` | 覆盖度 vs 掌握度隔离、置信度封顶、误解追踪 | 5 态 `learning_stage` + 量化 `mastery_score` + `independent_application_successes` + `qualitative_verified` + 活跃误解 | 遗忘率 SRS (`retention_state`)、情绪/迁移维度 |
| **04 教学规划** | `backend/app/domain/policy.py` + `engine/planner.py` + `engine/orchestrator.py` | 三层受约束自主决策 + 轮次统一协调 | 8 级优先级 Layer-1 硬护栏 + Layer-2 受约束规划（含 Layer-1 约束下的确定性快速通道） | `visual_mode` 路由到 `step_svg` / `interactive_widget` |
| **05 教学执行** | `backend/app/engine/executor.py` + `prompts.py` | 动作级专属执行模板、流式教学输出、练习卡触发 | 7 类教学动作专属模板 + Markdown/KaTeX 流式输出 + 服务端练习卡 + 轮次可恢复持久化 | 分步 SVG、Websandbox 交互实验、划选旁问、费曼双图 |
| **06 学习评价** | `backend/app/domain/grading.py` + `engine/evaluator.py` | 服务端题目契约、双层混合评分、意图识别与防重复计分 | Tier-1 确定性瞬时判题 + Tier-2 语义评审（单次调用含意图识别）+ 服务端提示持久化 + 幂等评分 | 交互实验遥测证据评分、延迟保持测试 |

---

## 2. 数据库 Schema 与持久化规范（SQLite / `aiosqlite`）

### 2.1 运行纪律与版本迁移
- 默认数据库路径：`backend/data/runtime/tutor.db`（由 `DATABASE_PATH` 环境变量控制，单测使用 `:memory:` 或临时文件）。
- 连接初始化必须执行：`PRAGMA foreign_keys = ON;`、`PRAGMA busy_timeout = 5000;`；若非 `:memory:`，额外执行 `PRAGMA journal_mode = WAL;`、`PRAGMA synchronous = NORMAL;`。
- **短事务铁律**：严禁持有 SQLite 写事务等待任何 LLM 网络调用。所有 LLM 调用必须在事务之外执行，仅在写入前/后使用短原子事务。
- **轻量版本迁移 (`schema_migrations`)**：使用编号迁移脚本/列表按版本顺序幂等升级（当前基线 `version = 1`），禁止仅依赖裸 `CREATE TABLE IF NOT EXISTS` 掩盖列变更。

### 2.2 八张核心业务表（+ `schema_migrations`）

#### (0) `schema_migrations`
```sql
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);
```

#### (1) `courses`（课程与导入教材）
```sql
CREATE TABLE IF NOT EXISTS courses (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    learning_goal TEXT NOT NULL,
    source_filename TEXT NOT NULL,
    source_format TEXT NOT NULL,          -- 'markdown' | 'pdf' | 'text'
    raw_text TEXT NOT NULL,
    chunks_json TEXT NOT NULL,            -- JSON: list[TextChunk]
    status TEXT NOT NULL DEFAULT 'ready', -- 'parsing' | 'ready' | 'failed'
    error_message TEXT,                   -- 导入/拆解失败时的明确错误信息
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

#### (2) `mastery_paths`（动态拆解的知识点 DAG 主路径）
```sql
CREATE TABLE IF NOT EXISTS mastery_paths (
    id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    modules_json TEXT NOT NULL,           -- JSON: list[LearningModule]
    current_kp_id TEXT,                   -- 主线当前推荐推进到的知识点 ID（可能为 NULL 表示已无未掌握未暂缓节点）
    revision INTEGER NOT NULL DEFAULT 1,  -- 路径结构版本号，每次大纲修订递增
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (course_id, revision)
);
```

#### (3) `kp_states`（03 学生建模：各知识点实时掌握状态）
```sql
CREATE TABLE IF NOT EXISTS kp_states (
    path_id TEXT NOT NULL REFERENCES mastery_paths(id) ON DELETE CASCADE,
    kp_id TEXT NOT NULL,
    learning_stage TEXT NOT NULL DEFAULT 'not_started',
        -- 'not_started' | 'covered' | 'practiced_assisted' | 'practiced_independent' | 'mastered'
    mastery_score REAL NOT NULL DEFAULT 0.0,
    qualitative_verified INTEGER NOT NULL DEFAULT 0,       -- 0/1
    confidence TEXT NOT NULL DEFAULT 'low',                -- 'low' | 'medium' | 'high'
    independent_attempts INTEGER NOT NULL DEFAULT 0,
    independent_successes INTEGER NOT NULL DEFAULT 0,
    independent_application_successes INTEGER NOT NULL DEFAULT 0,
    assisted_attempts INTEGER NOT NULL DEFAULT 0,
    probe_count INTEGER NOT NULL DEFAULT 0,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    consecutive_explains INTEGER NOT NULL DEFAULT 0,
    rescue_explain_used INTEGER NOT NULL DEFAULT 0,        -- 连续失败后是否已用掉有限度的补救讲解额度
    turns_spent INTEGER NOT NULL DEFAULT 0,
    deferred INTEGER NOT NULL DEFAULT 0,                   -- 0/1 学生主动暂缓（不等于掌握，仍计入总分母）
    active_misconceptions_json TEXT NOT NULL DEFAULT '[]', -- JSON: list[MisconceptionItem]
    retention_json TEXT NOT NULL DEFAULT '{}',             -- Phase 3 SRS 预留
    state_version INTEGER NOT NULL DEFAULT 1,              -- 乐观并发版本号，每次状态更新递增
    updated_at TEXT NOT NULL,
    PRIMARY KEY (path_id, kp_id)
);
```

#### (4) `sessions`（学习会话与运行时交互状态）
```sql
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    path_id TEXT NOT NULL REFERENCES mastery_paths(id) ON DELETE CASCADE,
    mode TEXT NOT NULL DEFAULT 'study',                    -- 'study' | 'feynman' | 'remediation'
    interaction_state TEXT NOT NULL DEFAULT 'idle',
        -- 'idle' | 'generating' | 'awaiting_quiz' | 'awaiting_retell' | 'awaiting_probe' | 'grading' | 'completed'
    active_kp_id TEXT,                                     -- 学生当前正在查看/学习的 KP（允许回看历史节点，区别于 mastery_paths.current_kp_id）
    learner_profile_json TEXT NOT NULL DEFAULT '{}',       -- JSON: LearnerProfile
    summary_memory_json TEXT NOT NULL DEFAULT '{}',        -- Phase 2 L2 归档压缩摘要预留
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

#### (5) `teaching_turns`（新增第 8 张表：轮次幂等、恢复、审计与科研耗时统计）
```sql
CREATE TABLE IF NOT EXISTS teaching_turns (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    thread_id TEXT NOT NULL DEFAULT 'main',
    request_id TEXT NOT NULL,                              -- 客户端/服务端幂等请求 ID
    intent TEXT NOT NULL DEFAULT 'message',                -- 'start' | 'continue' | 'message'
    kp_id TEXT,
    status TEXT NOT NULL DEFAULT 'running',                -- 'running' | 'completed' | 'failed' | 'aborted'
    user_message_id TEXT,
    assistant_message_id TEXT,
    decision_source TEXT,                                  -- 'llm_planner' | 'guardrail_fastpath' | 'user_intent_fastpath' | 'fallback'
    decision_json TEXT,                                    -- 完整 PedagogicalDecision + allowed_actions 审计记录
    model_name TEXT,
    prompt_version TEXT DEFAULT 'v1.1',
    llm_call_count INTEGER NOT NULL DEFAULT 0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    first_token_ms INTEGER,
    total_duration_ms INTEGER,
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE (session_id, request_id)
);
```

#### (6) `messages`（对话消息流，原生预留 Phase 2 分支与多模态块）
```sql
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    turn_id TEXT REFERENCES teaching_turns(id) ON DELETE SET NULL,
    thread_id TEXT NOT NULL DEFAULT 'main',                -- 'main' 或 Phase 2 独立 branch_id
    parent_thread_id TEXT,                                 -- Phase 2 分支父线程 ID
    parent_anchor_json TEXT,                               -- Phase 2 复合锚点预留: {message_id, block_id, start, end, text, prefix, suffix}
    branch_status TEXT,                                    -- Phase 2 预留: 'open' | 'resolved_merged' | 'closed'
    seq_no INTEGER NOT NULL,                               -- 同一 (session_id, thread_id) 内严格递增序号
    role TEXT NOT NULL,                                    -- 'user' | 'assistant' | 'system'
    kp_id TEXT,
    status TEXT NOT NULL DEFAULT 'completed',              -- 'streaming' | 'completed' | 'aborted' | 'failed'
    content_md TEXT NOT NULL DEFAULT '',
    blocks_json TEXT NOT NULL DEFAULT '[]',                -- JSON: list[ContentBlockEnvelope]
    decision_json TEXT,                                    -- 公开级决策摘要 PublicDecisionSummary（不泄露内部提示词/答案）
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (session_id, thread_id, seq_no)
);
```

#### (7) `quiz_interactions`（06 服务端统一待评价交互契约：测验卡 / 费曼复述 / 诊断探测）
```sql
CREATE TABLE IF NOT EXISTS quiz_interactions (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    thread_id TEXT NOT NULL DEFAULT 'main',
    path_id TEXT NOT NULL REFERENCES mastery_paths(id) ON DELETE CASCADE,
    kp_id TEXT NOT NULL,
    turn_id TEXT REFERENCES teaching_turns(id) ON DELETE SET NULL,
    message_id TEXT,
    assessment_kind TEXT NOT NULL,
        -- 'diagnostic' | 'socratic' | 'recall' | 'application' | 'feynman' | 'transfer'
    question_type TEXT NOT NULL,
        -- 'single_choice' | 'numeric' | 'short_answer' | 'feynman_retell' | 'diagnostic_probe'
    prompt_md TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',               -- JSON: list[QuizOption]
    expected_answer TEXT NOT NULL DEFAULT '',              -- 仅服务端可见，未完成前绝不下发
    accepted_answers_json TEXT NOT NULL DEFAULT '[]',
    rubric TEXT NOT NULL DEFAULT '',                       -- 仅服务端可见
    explanation TEXT NOT NULL DEFAULT '',                  -- 提交评分后下发
    hint_text TEXT,                                        -- 服务端生成并缓存的提示内容
    assistance_used INTEGER NOT NULL DEFAULT 0,            -- 0/1，仅由服务端 /hint 接口或受助流程写 1
    status TEXT NOT NULL DEFAULT 'awaiting_input',         -- 'awaiting_input' | 'grading' | 'graded' | 'abandoned'
    submit_request_id TEXT,                                -- 幂等提交键
    user_answer TEXT,
    user_intent TEXT,                                      -- 'answer' | 'ask_clarification' | 'request_hint' | 'skip' | 'unrelated'
    verdict TEXT,                                          -- 'correct' | 'partial' | 'incorrect' | 'ungraded'
    error_type TEXT,                                       -- 'structural' | 'deviation' | 'application' | 'metacognitive' | null
    feedback_md TEXT,
    created_at TEXT NOT NULL,
    graded_at TEXT
);
```

#### (8) `learning_evidence`（02 不可变学习证据账本 L1）
```sql
CREATE TABLE IF NOT EXISTS learning_evidence (
    id TEXT PRIMARY KEY,
    path_id TEXT NOT NULL REFERENCES mastery_paths(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL,
    thread_id TEXT NOT NULL DEFAULT 'main',
    turn_id TEXT,
    kp_id TEXT NOT NULL,
    assessment_id TEXT,                                    -- 关联 quiz_interactions.id（若来自评测）
    assessment_kind TEXT,                                  -- 同 quiz_interactions.assessment_kind
    evidence_type TEXT NOT NULL,
        -- 'learning_exposure' | 'quiz_attempt' | 'solution_trace' | 'behavior_signal'
        -- | 'dialogue_signal' | 'intervention_log' | 'evaluation_record'
    is_independent INTEGER NOT NULL DEFAULT 0,             -- 严禁默认 1！必须由服务端明确核实后赋 1
    is_scoring_evidence INTEGER NOT NULL DEFAULT 0,        -- 是否作为唯一有效计分证据参与掌握度计算
    voided INTEGER NOT NULL DEFAULT 0,                     -- 0/1 预留修题作废能力（借鉴 DeepTutor）
    score REAL,                                            -- 0.0~1.0
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
```

### 2.3 关键索引与唯一约束（防脏写、防重复计分）
```sql
CREATE INDEX IF NOT EXISTS idx_messages_session_thread_seq
    ON messages (session_id, thread_id, seq_no);

CREATE INDEX IF NOT EXISTS idx_turns_session_created
    ON teaching_turns (session_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_evidence_path_kp_created
    ON learning_evidence (path_id, kp_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_quiz_session_thread_status
    ON quiz_interactions (session_id, thread_id, status);

-- 同一会话同一分支最多允许 1 个处于活动/判题中的待评价交互
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_quiz_per_thread
    ON quiz_interactions (session_id, thread_id)
    WHERE status IN ('awaiting_input', 'grading');

-- 同一 assessment_id 至多产生 1 条有效计分 evaluation_record（数据库级防重复计分！）
CREATE UNIQUE INDEX IF NOT EXISTS uq_scoring_evidence_per_assessment
    ON learning_evidence (assessment_id)
    WHERE evidence_type = 'evaluation_record'
      AND is_scoring_evidence = 1
      AND voided = 0
      AND assessment_id IS NOT NULL;
```

---

## 3. 核心领域规则、掌握度证据模型与状态机

### 3.1 评价类型（`AssessmentKind`）与计分规则

| `assessment_kind` | 适用交互场景 | 默认参与量化掌握度 | 允许点亮 `qualitative_verified` | 计入 `independent_application_successes` |
|---|---|---|---|---|
| `diagnostic` | `DIAGNOSE_PROBE` 摸底探测 | 否（仅更新起点/误解，不刷掌握度） | 否 | 否 |
| `socratic` | `SOCRATIC_QUESTION` 启发追问 | 否（过程诊断） | 否 | 否 |
| `recall` | `POP_QUIZ` 概念记忆/定义辨析题 | 是（独立且有效时） | 否 | 否 |
| `application` | `POP_QUIZ` 计算/推导/场景应用题 | 是（独立且有效时） | 否 | 是（独立 `correct` 时 +1） |
| `feynman` | `FEYNMAN_RETELL` 费曼复述检验 | 否（专注质性因果验证） | 是（独立 `correct` 时置 True） | 否 |
| `transfer` | `POP_QUIZ` 跨情境迁移变式题 | 是（独立且有效时） | 可按量规（默认否） | 是（独立 `correct` 时 +1） |

**证据防污染铁律**：
1. 只有 `evidence_type == 'evaluation_record'` 且 `is_scoring_evidence == 1`、`is_independent == 1`、`voided == 0`、`verdict != 'ungraded'` 且 `assessment_kind in ('recall', 'application', 'transfer')` 的记录才参与最近 5 次量化掌握度计算；`quiz_attempt` 仅作审计，绝不重复计分。
2. `verdict == 'ungraded'`（如学生追问干题符号含义）不加分、不扣分、不增加尝试次数或 `consecutive_failures`。
3. 经服务端 `POST /api/v1/quizzes/{quiz_id}/hint` 获取提示后，`assistance_used` 立即持久化为 `1`；后续即使答对也只能计为 `practiced_assisted`（`is_independent = 0`），绝不推进独立掌握度。原题查看解析后不可重复提交，需新出等价题进行独立验证。

### 3.2 量化掌握度公式与通关门槛
- 取最近 5 条符合上述条件的有效独立计分记录（`correct=1.0`, `partial=0.5`, `incorrect=0.0`），按时间从旧到新对齐尾部权重 `[0.50, 0.70, 0.85, 0.95, 1.00]` 计算加权均值 `weighted_avg`。
- **低置信度封顶**（相对 DeepTutor 原始 `0.50/0.80` 主动校准为 `0.55/0.85`，以适配演示节奏：1 次做对绝不通关，2 次连续独立全对可平滑达到 0.85 门槛）：
  - `n == 0` → `score = 0.0`, `confidence = 'low'`
  - `n == 1` → `score = min(weighted_avg, 0.55)`, `confidence = 'low'`
  - `n == 2` → `score = min(weighted_avg, 0.85)`, `confidence = 'medium'`
  - `n >= 3` → `score = weighted_avg`, `confidence = 'high'`
- **四类知识点通关判定 (`is_kp_mastered`)**：
  - `memory`：`mastery_score >= 0.85` 且 `independent_attempts >= 2`
  - `procedure`：`mastery_score >= 0.85` 且 `independent_attempts >= 2`
  - `concept`：`qualitative_verified == True` 且（`mastery_score >= 0.80` 或 `independent_application_successes >= 1`）
  - `design`：`qualitative_verified == True` 且 `mastery_score >= 0.80` 且 `independent_application_successes >= 1`
- **课程总进度计算口径**：`path_progress_pct = round(mastered_kp_count / total_kp_count * 100, 1)`，**暂缓（`deferred`）节点保留在分母中**。

### 3.3 双层状态机分离（彻底消除死锁）
- **知识点学习阶段 (`KPState.learning_stage`)**：描述学生对单个知识点的认知状态：`not_started` → `covered` → `practiced_assisted` → `practiced_independent` → `mastered`。
- **会话运行时交互状态 (`Session.interaction_state`)**：描述当前对话线程所处的交互等待态：
  - `idle`：可正常进入 Layer-1 护栏 + Layer-2 规划 + 执行。
  - `generating` / `grading`：互斥运行态，拒绝同会话并发写入（返回 `409 Conflict`）。
  - `awaiting_quiz`：当前存在未提交的测验卡，禁止普通规划流跳过；前端应提交作答、请求提示，或用户在对话框发追问时由协调器按 `ungraded` 澄清处理且保持 `awaiting_quiz`。
  - `awaiting_retell` / `awaiting_probe`：上一轮发起了费曼复述或摸底探测；下一条用户消息先经统一语义评估（同步输出 `user_intent`：`answer | ask_clarification | request_hint | skip | unrelated`），若是 `ask_clarification` 则记录 `ungraded`、不计失败，并回到常规教学解答；若是 `answer` 则更新状态并关闭当前待评价记录后回到 `idle` 再跑 Layer-1。
  - `completed`：全部知识点均已真实掌握（`all_mastered == True`），结束推进循环，仅支持复习问答或切换历史节点回看。

### 3.4 冻结的 Layer-1 确定性教学护栏（8 级严格优先级）

纯 Python 函数 `compute_policy_constraints(...) -> PolicyConstraints`，**数学不变量**：任何 `idle` 可执行状态下，`len(allowed_actions) >= 1`、`recommended_action in allowed_actions`、且未掌握时 `ADVANCE_NEXT not in allowed_actions`。

按以下优先级自上而下裁决：
1. **P0｜运行时锁与等待态校验**：非 `idle` 状态不得调用普通规划（由 `orchestrator` 在调用前处理 `awaiting_quiz` / `awaiting_retell` / `awaiting_probe` / `completed`）。
2. **P1｜课程终态与“全部暂缓”区分**：
   - 若所有 KP 均 `mastered` → 标记 `course_completed = True`，返回收官动作（或由会话转入 `completed`）；
   - 若无未掌握且未暂缓的 KP，但仍有 `deferred` 节点 → `all_remaining_deferred = True`，**严禁误判为结课**，提示学生选择某个暂缓节点恢复学习。
3. **P2｜掌握门槛硬门控**：
   - 若 `!is_kp_mastered(kp, state)` → `ADVANCE_NEXT` **绝不允许**出现；
   - 若 `is_kp_mastered(kp, state)` → `allowed_actions = [ADVANCE_NEXT, POP_QUIZ, EXPLAIN_CONCEPT]`，`recommended_action = ADVANCE_NEXT`（若当前已是最后一个未掌握节点，推进完成后即进入 `completed`）。
4. **P3｜连续失败补救（有限度覆盖普通连讲限制！）**：
   - 若 `state.consecutive_failures >= 2`：
     - 禁用无脚手架的 `SOCRATIC_QUESTION`；
     - 若存在未掌握的前置依赖 `unmastered_prereqs` → 允许 `[REMEDIATE_PREREQ, EXPLAIN_CONCEPT, POP_QUIZ]`，首选推荐 `REMEDIATE_PREREQ`（Phase 1 表现为针对前置知识点的重点回顾与提供手动跳转提示）；
     - 否则（无未掌握前置）：若 `state.rescue_explain_used == 0`，**允许并首选推荐 `EXPLAIN_CONCEPT`**（即使此前 `consecutive_explains >= 2`，放行 1 次脚手架重讲，执行后置 `rescue_explain_used = 1`）；若补救讲解已用完则推荐降低难度的 `POP_QUIZ` 或 `FEYNMAN_RETELL`。
5. **P4｜防连续灌输锁（Active Learning）**：
   - 非 P3 补救状态下，若 `state.consecutive_explains >= 2` → **移除 `EXPLAIN_CONCEPT`**，强制从检验动作中选择（优先按 P6 缺失证据推荐）。
6. **P5｜冷启动首轮策略**：
   - 仅当 `state.learning_stage == 'not_started'` 且 `state.probe_count == 0`：
     - `allowed_actions = [DIAGNOSE_PROBE, EXPLAIN_CONCEPT]`；
     - 默认推荐 `EXPLAIN_CONCEPT`（若 `learner_profile.teaching_strategy == 'probe_first'` 则推荐 `DIAGNOSE_PROBE`）。
     - 一旦执行过 `DIAGNOSE_PROBE`，`probe_count` 递增且不再重复冷启动摸底。
7. **P6｜证据缺口驱动的默认动作推荐**：
   - 已覆盖未达标时，精准推荐缺失的那块拼图：
     - `concept` / `design` 缺 `qualitative_verified` → 推荐 `FEYNMAN_RETELL`（允许 `[FEYNMAN_RETELL, SOCRATIC_QUESTION, POP_QUIZ, EXPLAIN_CONCEPT]`，受 P4 约束）；
     - `concept` / `design` 已有 `qualitative_verified == True` 但缺 `independent_application_successes` / 量化分 → 推荐 `POP_QUIZ`（`assessment_kind = application`），不再重复费曼复述；
     - `memory` / `procedure` 缺独立量化验证 → 推荐 `POP_QUIZ`。
8. **P7｜长循环熔断与用户偏好**：
   - 若 `state.turns_spent >= 8` 且仍未达标 → 在 `mandatory_guidance` 中注入提示（建议换全新类比或允许用户点击「暂缓跳过」）。

---

## 4. 前后端冻结共享 DTO 字典（公开契约 vs 服务端隔离）

> 后端 Pydantic 公开响应模型与前端 `frontend/src/types/tutor.ts` 必须与下列字段名和枚举值 **100% 严格一致**。

### 4.1 核心枚举
- `KnowledgeType`: `"memory" | "concept" | "procedure" | "design"`
- `LearningStage`: `"not_started" | "covered" | "practiced_assisted" | "practiced_independent" | "mastered"`
- `ConfidenceLevel`: `"low" | "medium" | "high"`
- `SessionInteractionState`: `"idle" | "generating" | "awaiting_quiz" | "awaiting_retell" | "awaiting_probe" | "grading" | "completed"`
- `TeachingAction`: `"DIAGNOSE_PROBE" | "EXPLAIN_CONCEPT" | "SOCRATIC_QUESTION" | "FEYNMAN_RETELL" | "POP_QUIZ" | "REMEDIATE_PREREQ" | "ADVANCE_NEXT"`
- `ScaffoldingLevel`: `"low" | "medium" | "high"`
- `LearnerLevel`: `"beginner" | "intermediate" | "advanced"`（基础入门 / 有一定基础 / 基础扎实）
- `DifficultyLevel`: `"easy" | "medium" | "hard"`（基础巩固 / 常规应用 / 变式迁移）
- `VisualMode`: `"none" | "step_svg" | "interactive_widget"`（Phase 1 固定 `"none"`）
- `DecisionSource`: `"llm_planner" | "guardrail_fastpath" | "user_intent_fastpath" | "fallback"`
- `AssessmentKind`: `"diagnostic" | "socratic" | "recall" | "application" | "feynman" | "transfer"`
- `QuestionType`: `"single_choice" | "numeric" | "short_answer" | "feynman_retell" | "diagnostic_probe"`
- `Verdict`: `"correct" | "partial" | "incorrect" | "ungraded"`
- `ErrorType`: `"structural" | "deviation" | "application" | "metacognitive"`
- `UserIntent`: `"answer" | "ask_clarification" | "request_hint" | "skip" | "unrelated"`
- `PathNodeAnnotation`: `"mastered" | "in_progress" | "recommended_prereq" | "ready" | "blocked_by_prereq" | "deferred"`（统一移除含糊的 `locked`）

### 4.2 核心结构 DTO
- `TextChunk`: `{ chunk_id: string, page_or_section: string, heading: string, text: string }`
- `CoursePublic`（公开课程元数据，**严禁下发 `raw_text` 与 `chunks_json`**）：
  ```ts
  {
    id: string;
    title: string;
    learning_goal: string;
    source_filename: string;
    source_format: "markdown" | "pdf" | "text";
    chunk_count: number;
    status: "parsing" | "ready" | "failed";
    error_message: string | null;
    created_at: string;
    updated_at: string;
  }
  ```
- `KnowledgePoint`:
  ```ts
  {
    id: string;
    name: string;
    type: KnowledgeType;
    summary: string;
    mastery_criteria: string;      // 一句话能力达成标准
    prerequisite_ids: string[];
    source_chunk_ids: string[];    // 至少包含 1 个真实存在的 chunk_id
  }
  ```
- `LearningModule`:
  ```ts
  {
    id: string;
    name: string;
    order: number;                 // 从 1 开始严格递增
    objective: string;             // 一句话模块能力目标
    knowledge_points: KnowledgePoint[];
  }
  ```
- `MasteryPathPublic`（将数据库 `modules_json` 反序列化为 `modules`）：
  ```ts
  {
    id: string;
    course_id: string;
    title: string;
    modules: LearningModule[];
    current_kp_id: string | null;
    revision: number;
    created_at: string;
    updated_at: string;
  }
  ```
- `SessionPublic`（公开会话元数据，**严禁下发内部 `summary_memory_json` 与原始 `learner_profile_json`**）：
  ```ts
  {
    id: string;
    path_id: string;
    mode: "study" | "feynman" | "remediation";
    interaction_state: SessionInteractionState;
    active_kp_id: string | null;
    learner_level: LearnerLevel;   // 仅暴露公开的分层档位，不泄露完整内部画像
    created_at: string;
    updated_at: string;
  }
  ```
- `LearnerProfile`（服务端内部结构，存于 `sessions.learner_profile_json`，自动映射教学策略与默认难度）：
  - `learner_level: LearnerLevel`（默认 `"beginner"`）
  - `prior_knowledge: string`（可选的一句话前置背景说明，默认 `""`）
  - `teaching_strategy: "teach_first" | "probe_first"`（`advanced` 默认自动映射为 `"probe_first"`，`beginner` / `intermediate` 默认 `"teach_first"`）
- `MisconceptionItem`:
  ```ts
  {
    id: string;
    tag: string;
    description: string;
    evidence_excerpt?: string;
    resolved: boolean;
    detected_at: string;
  }
  ```
- `KPStatePublic`:
  ```ts
  {
    kp_id: string;
    learning_stage: LearningStage;
    mastery_score: number;
    qualitative_verified: boolean;
    confidence: ConfidenceLevel;
    independent_attempts: number;
    independent_successes: number;
    independent_application_successes: number;
    assisted_attempts: number;
    consecutive_failures: number;
    turns_spent: number;
    deferred: boolean;
    active_misconceptions: MisconceptionItem[];
    state_version: number;
    annotation: PathNodeAnnotation;
  }
  ```
- `ContentBlockEnvelope`（`blocks_json` 数组元素，原生兼容 Phase 2）：
  ```ts
  {
    block_id: string;
    type: "quiz_card" | "step_svg" | "interactive_widget" | "feynman_diff";
    schema_version: 1;
    payload: Record<string, unknown>;
  }
  ```
- `QuizCardPublic`（**严禁含 `expected_answer` 与 `rubric`**；仅在 `status === "graded"` 时返回 `explanation`、`verdict`、`feedback_md`）：
  ```ts
  {
    quiz_id: string;
    kp_id: string;
    message_id: string | null;
    assessment_kind: AssessmentKind;
    question_type: QuestionType;
    prompt_md: string;
    options: Array<{ key: string; text: string }>;
    status: "awaiting_input" | "grading" | "graded" | "abandoned";
    assistance_used: boolean;
    hint_text: string | null;
    user_answer: string | null;
    verdict: Verdict | null;
    error_type: ErrorType | null;
    feedback_md: string | null;
    explanation: string | null;    // 仅 status === "graded" 时填充，其余为 null
  }
  ```
- `PublicDecisionSummary`（挂在 `assistant` 消息上，供前端折叠查看可解释性）：
  ```ts
  {
    turn_id: string;
    kp_id: string;
    action: TeachingAction;
    visual_mode: VisualMode;
    scaffolding_level: ScaffoldingLevel;
    target_difficulty: DifficultyLevel;
    decision_source: DecisionSource;
    allowed_actions: TeachingAction[];
    rationale: string;
  }
  ```
- `ChatMessagePublic`:
  ```ts
  {
    id: string;
    turn_id: string | null;
    thread_id: string;
    seq_no: number;
    role: "user" | "assistant" | "system";
    kp_id: string | null;
    status: "streaming" | "completed" | "aborted" | "failed";
    content_md: string;
    blocks: ContentBlockEnvelope[];
    decision: PublicDecisionSummary | null;
    created_at: string;
  }
  ```

---

## 5. REST & SSE 协议契约（含幂等、提示、断流恢复）

基础前缀：`/api/v1`。后端默认监听 `127.0.0.1:8000`，CORS 允许 `http://localhost:3000` / `http://127.0.0.1:3000`。

### 5.1 课程导入与主路径 API
- `GET /api/v1/health` → `{ status: "ok", llm_configured: bool, model: str, db_version: int }`
- `GET /api/v1/samples` → `[{ sample_id, title, description, filename, recommended_goal }]`
- `POST /api/v1/courses/ingest`
  - 支持 `multipart/form-data`（`file` + `learning_goal` + 可选 `title` + 可选 `learner_level` 默认 `"beginner"` + 可选 `prior_knowledge`）或 `application/json`（`raw_text` 或 `sample_id` + `learning_goal` + 可选 `title` + 可选 `learner_level` + 可选 `prior_knowledge`）。
  - 分层拆解要求：`learner_level` 必须透传给动态拆解 Prompt（`beginner` 拆细前置铺垫、`intermediate` 概念与应用均衡、`advanced` 合并基础琐碎点并强化原理深挖与迁移标准），并写入 `sessions.learner_profile_json`（`advanced` 自动设 `teaching_strategy="probe_first"`）。
  - 返回 `{ course, mastery_path, kp_states, session, path_progress_pct, course_completed, all_remaining_deferred }`。
  - 若文档解析为空、格式损坏或 DAG/来源校验经 1 次统一纠错后仍失败，返回明确 `422` 错误并将失败记录标记 `status='failed'` + `error_message`（禁止返回残缺/伪造路径）。
- `GET /api/v1/courses` → `[{ course_id, path_id, session_id, title, learning_goal, status, path_progress_pct, updated_at }]`
- `GET /api/v1/paths/{path_id}` → `{ course, mastery_path, kp_states, session, active_quiz, path_progress_pct, course_completed, all_remaining_deferred }`
- `POST /api/v1/paths/{path_id}/select-kp`
  - 请求体：`{ kp_id: string, action: "focus" | "defer" | "undefer" }`
  - 响应体（`SelectKpResponse`）：`{ path_id: string, current_kp_id: string | null, active_kp_id: string | null, session: SessionPublic, kp_states: KPStatePublic[], path_progress_pct: number, course_completed: boolean, all_remaining_deferred: boolean }`
  - 语义：`focus` 仅更新 `sessions.active_kp_id`（允许学生自由回看或切换到就绪节点，不伪造掌握度）；`defer` 标记暂缓并自动将推荐指针移向下一未暂缓未掌握节点；`undefer` 恢复暂缓节点并设为当前聚焦节点。

### 5.2 会话恢复与 SSE 流式教学 API
- `GET /api/v1/sessions/{session_id}/messages?thread_id=main`
  - 返回完整权威恢复快照：`{ session, messages: ChatMessagePublic[], active_quiz: QuizCardPublic | null, kp_states: KPStatePublic[], path_progress_pct, course_completed, all_remaining_deferred }`。
  - 前端刷新页面或 SSE 断流后调用此接口即可 100% 恢复未完成测验卡与最新状态。
- `POST /api/v1/sessions/{session_id}/turn`
  - 请求体：`{ request_id: string, intent: "start" | "continue" | "message", content?: string, thread_id?: "main", action_hint?: TeachingAction | null }`
    - `intent = "start"`：课程初始化后自动开启首次导学，**不伪造用户聊天消息气泡**；
    - `intent = "continue"`：测验提交后点击「继续下一步教学」，**不伪造用户聊天消息气泡**；
    - `intent = "message"`：普通学生消息（`content` 必填）。
  - 幂等性：相同 `(session_id, request_id)` 若已完成，返回已持久化结果的轻量重放/状态，绝不重复触发 LLM 或重复计分；若正在运行返回 `409`。
  - 响应类型：`text/event-stream`，按顺序发送以下标准 SSE 事件：
    1. `event: turn_started` → `data: { turn_id, message_id, request_id, kp_id }`
    2. `event: planning` → `data: { turn_id, decision: PublicDecisionSummary }`
    3. `event: token` → `data: { turn_id, message_id, seq, delta }`（流式正文增量；`POP_QUIZ` 直接进入下一步，不冗余生成长导语）
    4. `event: quiz_card` → `data: { turn_id, quiz: QuizCardPublic }`（不含答案/量规）
    5. `event: state_update` → `data: { turn_id, session_interaction_state, active_kp_id, current_kp_id, kp_states, path_progress_pct, course_completed, all_remaining_deferred }`
    6. `event: done` → `data: { turn_id, message_id, persisted: true, decision: PublicDecisionSummary }`
    7. `event: error` → `data: { turn_id, phase: "eval"|"plan"|"execute"|"persist", code, message, retryable: bool, recover_via_messages: true }`

### 5.3 测验提示与幂等提交 API
- `POST /api/v1/quizzes/{quiz_id}/hint`
  - 服务端**先持久化** `assistance_used = 1` 并生成/缓存 `hint_text`，再返回 `{ quiz_id, hint_text, assistance_used: true }`。重复调用幂等返回已缓存提示。
- `POST /api/v1/quizzes/{quiz_id}/submit`
  - 请求体：`{ request_id: string, answer: string }`
  - 原子流程：若 `status == 'graded'` 直接幂等返回已持久化判题结果；否则执行原子条件更新 `WHERE id = ? AND status = 'awaiting_input' SET status = 'grading', submit_request_id = ?`（影响行数为 0 则返回 `409` 或已判结果）→ 释放 DB 锁执行 Tier-1/Tier-2 判题 → 短事务原子提交 `quiz_interactions(graded)` + `learning_evidence(唯一计分记录)` + `kp_states(递增 state_version)` + `sessions(interaction_state='idle')`。
  - 响应体：`{ quiz: QuizCardPublic, kp_state: KPStatePublic, path_progress_pct: number, course_completed: boolean, all_remaining_deferred: boolean }`。

---

## 6. DeepSeek (`deepseek-flash`) 适配、降延迟与统一纠错规范

### 6.1 模型配置与按场景思考模式开关
- 默认模型：`LLM_MODEL=deepseek-flash`（`LLM_BASE_URL=https://api.deepseek.com`）。
- OpenAI SDK 通过 `extra_body={"thinking": {"type": "disabled" | "enabled"}}` 显式控制思考模式（思考模式开启时不传或忽略 `temperature` 依赖）：

| 调用场景 | 默认思考模式 | `max_tokens` 预算 | 延迟优化策略 |
|---|---|---|---|
| **DAG 路径拆解 (`M1-02`)** | 按配置（默认 `disabled`，长/复杂教材可切 `enabled`） | `4096–8192` | 允许短教材自适应生成 1–5 模块 × 1–5 KP |
| **Layer-2 教学规划** | `disabled` | `256–512` | 仅传紧凑状态摘要（不传完整教材切片）；**确定性快速通道**下直接跳过 LLM |
| **普通流式教学执行** | `disabled` | `1024–2048` | 首 token 即刻推送前端，阶段性落盘 |
| **`POP_QUIZ` 题卡生成** | `disabled` | `1024–1536` | 直接产出结构化题卡 JSON，不额外调用一次正文模型 |
| **Tier-2 语义评审** | `disabled` | `512–768` | 同一次调用同时返回 `user_intent` + `verdict` + `misconception` |

### 6.2 确定性快速通道（不绕过 Layer-1！）
在 Layer-1 算出 `allowed_actions` 后：
- 若 `len(allowed_actions) == 1` → 直接采用唯一合法动作（`decision_source = "guardrail_fastpath"`）；
- 若用户点击了前端快捷意图按钮（如 `action_hint = "POP_QUIZ"` / `"FEYNMAN_RETELL"`）且该动作在 `allowed_actions` 内 → 直接采纳（`decision_source = "user_intent_fastpath"`）；
- 仅当存在多个合理候选动作需要结合语境权衡时，才调用 Layer-2 LLM 规划器（`decision_source = "llm_planner"`）。

### 6.3 统一单次纠错流水线（严禁嵌套重试）
所有 `complete_json(..., validator=...)` 调用统一封装在 `backend/app/engine/llm_client.py` 中：
1. 发送请求（支持 `response_format={"type": "json_object"}`）；
2. **空响应/纯空白/截断检查**（DeepSeek JSON Mode 偶尔返回全空格或 `finish_reason == "length"`，必须显式拦截）；
3. 剥离 Markdown 代码围栏并截取首个平衡 JSON 对象；
4. Pydantic Schema 校验 + 可选业务领域校验器（如 `validate_mastery_path_dag` + `source_chunk_ids` 存在性校验）；
5. 任意一步失败，**至多执行 1 次统一纠错重试**（把具体错误反馈拼给模型）；
6. 重试仍失败 → 执行场景专属安全降级：
   - **DAG 拆解**：标记导入失败并返回明确 `422`，禁止静默删边或伪造路径；
   - **Layer-2 规划**：回退至 `constraints.recommended_action`（`decision_source = "fallback"`）；
   - **`POP_QUIZ` 生成**：不向前端展示残缺题目，安全降级为其他合法教学动作或返回可重试错误；
   - **Tier-2 语义评审**：返回 `verdict = "ungraded"`（不误扣分）；
   - **正文流式执行**：标记 `messages.status = 'aborted'/'failed'`，不推进覆盖/掌握状态。
