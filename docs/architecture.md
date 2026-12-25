# 系统架构、数据模型与接口契约 (Architecture Spec V1.0)

> 本文档为 **Phase 0 + Phase 1** 冻结契约，同时为 Phase 2/3 预留扩展字段（避免后期推表重来）。Codex 必须严格按本文档定义的表结构、枚举值与 API/SSE 协议实现。

---

## 1. 六大模块映射总览

| 教学闭环模块 | 后端代码归属 | 核心职责 | Phase 1 落地范围 | Phase 2/3 预留扩展 |
|---|---|---|---|---|
| **01 学习目标设定** | `backend/app/ingestion/` + `domain/dag.py` | 教材解析、动态拆解 DAG 主路径、节点标注 | 上传 Markdown/PDF → 动态生成章节与带 `prerequisite_ids` 的知识点主路径 | 自动前置回溯补学分支、大纲 preview/commit 编辑 |
| **02 学习记忆** | `backend/app/memory/` | L1 不可变证据账本、L2 会话摘要、L3 误解/偏好 | L1 完整落库（含 7 类证据类型）+ 近窗会话上下文组装 | L2 超长会话归档压缩、旁问 `BranchTakeaway` 回流 |
| **03 学生建模** | `backend/app/domain/mastery.py` | 覆盖度 vs 掌握度隔离、置信度封顶、误解追踪 | `learning_stage` 5 态 + 量化 `mastery_score` + 质性 `qualitative_verified` + 活跃误解列表 | 遗忘率 SRS (`retention_state`)、情绪/迁移维度 |
| **04 教学规划** | `backend/app/domain/policy.py` + `engine/planner.py` | 三层受约束自主决策（确定性护栏 + LLM 规划器） | Layer-1 硬护栏计算 `allowed_actions` + Layer-2 DeepSeek 结构化决策 | `visual_mode` 路由到 `step_svg` / `interactive_widget` |
| **05 教学执行** | `backend/app/engine/executor.py` + `prompts/` | 动作级专属执行模板、流式教学输出、练习卡触发 | 6 类核心教学动作专属模板 + Markdown/KaTeX 流式输出 + 随堂练习卡 | 分步 SVG、Websandbox 交互实验、划选旁问、费曼双图 |
| **06 学习评价** | `backend/app/domain/grading.py` + `engine/evaluator.py` | 服务端题目契约、Tier-1 确定性判题 + Tier-2 语义评审 | 选择/数值等价瞬时判题 + 开放题/费曼口述语义评审 + `ungraded` 免罚追问 | 交互实验遥测证据评分、延迟保持测试 |

---

## 2. 数据库 Schema（SQLite / `aiosqlite`）

数据库文件路径默认 `backend/data/runtime/tutor.db`（由 `DATABASE_PATH` 环境变量控制，测试时使用 `:memory:` 或临时文件）。所有时间采用 ISO-8601 UTC 字符串，主键采用 UUID/ULID 字符串。

### 2.1 `courses`（课程与导入教材）
```sql
CREATE TABLE IF NOT EXISTS courses (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    learning_goal TEXT NOT NULL,
    source_filename TEXT NOT NULL,
    source_format TEXT NOT NULL,          -- 'markdown' | 'pdf' | 'text'
    raw_text TEXT NOT NULL,               -- 解析后的全量干净文本
    chunks_json TEXT NOT NULL,            -- JSON: [{chunk_id, page_or_section, heading, text}]
    status TEXT NOT NULL DEFAULT 'ready', -- 'parsing' | 'ready' | 'failed'
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

### 2.2 `mastery_paths`（动态拆解的知识点 DAG 主路径）
```sql
CREATE TABLE IF NOT EXISTS mastery_paths (
    id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    modules_json TEXT NOT NULL,           -- JSON: list[LearningModule]，内含 KnowledgePoint 与 prerequisite_ids
    current_kp_id TEXT,                   -- 当前主线推进到的知识点 ID
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

### 2.3 `kp_states`（03 学生建模：各知识点实时掌握状态）
```sql
CREATE TABLE IF NOT EXISTS kp_states (
    path_id TEXT NOT NULL REFERENCES mastery_paths(id) ON DELETE CASCADE,
    kp_id TEXT NOT NULL,
    learning_stage TEXT NOT NULL DEFAULT 'not_started',
        -- 'not_started' | 'covered' | 'practiced_assisted' | 'practiced_independent' | 'mastered'
    mastery_score REAL NOT NULL DEFAULT 0.0,
    qualitative_verified INTEGER NOT NULL DEFAULT 0, -- 0/1
    confidence TEXT NOT NULL DEFAULT 'low',          -- 'low' | 'medium' | 'high'
    independent_attempts INTEGER NOT NULL DEFAULT 0,
    assisted_attempts INTEGER NOT NULL DEFAULT 0,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    consecutive_explains INTEGER NOT NULL DEFAULT 0,
    turns_spent INTEGER NOT NULL DEFAULT 0,
    deferred INTEGER NOT NULL DEFAULT 0,             -- 0/1 学生主动暂缓跳过（不等于掌握）
    active_misconceptions_json TEXT NOT NULL DEFAULT '[]', -- JSON: list[MisconceptionItem]
    retention_json TEXT NOT NULL DEFAULT '{}',       -- Phase 3 SRS 预留
    updated_at TEXT NOT NULL,
    PRIMARY KEY (path_id, kp_id)
);
```

### 2.4 `sessions` & `messages`（主线对话与未来分支统一载体）
```sql
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    path_id TEXT NOT NULL REFERENCES mastery_paths(id) ON DELETE CASCADE,
    mode TEXT NOT NULL DEFAULT 'study',   -- 'study' | 'feynman' | 'remediation'
    active_kp_id TEXT,
    learner_profile_json TEXT NOT NULL DEFAULT '{}',
    summary_memory_json TEXT NOT NULL DEFAULT '{}', -- Phase 2 L2 压缩摘要预留
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    thread_id TEXT NOT NULL DEFAULT 'main', -- 'main' 为主线；Phase 2 旁问/补学使用独立 branch_id
    parent_anchor_json TEXT,                -- Phase 2 旁问锚点预留: {message_id, start, end, text}
    role TEXT NOT NULL,                     -- 'user' | 'assistant' | 'system'
    kp_id TEXT,
    content_md TEXT NOT NULL,               -- 文本/Markdown/LaTeX 主体
    blocks_json TEXT NOT NULL DEFAULT '[]', -- 扩展块：quiz_card / step_svg / interactive_widget / feynman_diff
    decision_json TEXT,                     -- 本轮 assistant 消息对应的 PedagogicalDecision（可观测审计）
    created_at TEXT NOT NULL
);
```

### 2.5 `quiz_interactions`（06 服务端不可篡改题目契约）
```sql
CREATE TABLE IF NOT EXISTS quiz_interactions (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    path_id TEXT NOT NULL REFERENCES mastery_paths(id) ON DELETE CASCADE,
    kp_id TEXT NOT NULL,
    message_id TEXT,
    question_type TEXT NOT NULL,          -- 'single_choice' | 'numeric' | 'short_answer' | 'feynman_retell'
    prompt_md TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',         -- JSON: [{key: "A", text: "..."}]
    expected_answer TEXT NOT NULL,
    accepted_answers_json TEXT NOT NULL DEFAULT '[]',
    rubric TEXT NOT NULL DEFAULT '',
    explanation TEXT NOT NULL DEFAULT '',
    assistance_used INTEGER NOT NULL DEFAULT 0,      -- 是否在答题前使用了提示
    status TEXT NOT NULL DEFAULT 'awaiting_input',   -- 'awaiting_input' | 'graded' | 'abandoned'
    user_answer TEXT,
    verdict TEXT,                                    -- 'correct' | 'partial' | 'incorrect' | 'ungraded'
    error_type TEXT,                                 -- 'structural' | 'deviation' | 'application' | 'metacognitive' | null
    feedback_md TEXT,
    created_at TEXT NOT NULL,
    graded_at TEXT
);
```

### 2.6 `learning_evidence`（02 不可变学习证据账本 L1）
```sql
CREATE TABLE IF NOT EXISTS learning_evidence (
    id TEXT PRIMARY KEY,
    path_id TEXT NOT NULL REFERENCES mastery_paths(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL,
    thread_id TEXT NOT NULL DEFAULT 'main',
    kp_id TEXT NOT NULL,
    evidence_type TEXT NOT NULL,
        -- 'learning_exposure' | 'quiz_attempt' | 'solution_trace' | 'behavior_signal'
        -- | 'dialogue_signal' | 'intervention_log' | 'evaluation_record'
    is_independent INTEGER NOT NULL DEFAULT 1,
    score REAL,                           -- 可选 0.0~1.0
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
```

---

## 3. 核心领域枚举与决策规则契约

### 3.1 知识点类型（`KnowledgeType`）与通关门槛
- `memory`（记忆概念）：需量化 `mastery_score >= 0.85` 且 `independent_attempts >= 2`
- `concept`（核心原理）：需 `qualitative_verified == True` 且（`mastery_score >= 0.80` 或至少 1 次独立应用正确）
- `procedure`（步骤/计算）：需 `mastery_score >= 0.85` 且 `independent_attempts >= 2`
- `design`（综合/迁移）：需 `qualitative_verified == True` 且 `mastery_score >= 0.80`

### 3.2 量化掌握度公式（移植自 `DeepTutor/mastery.py` 思想）
- 仅统计最近 **5 次独立（`is_independent=True`）且非 `ungraded`** 的评测证据（`correct=1.0`, `partial=0.5`, `incorrect=0.0`）。
- 近因权重：`[0.50, 0.70, 0.85, 0.95, 1.00]`（按时间从旧到新对齐尾部）。
- **低置信度封顶（防一次蒙对即通关）**：
  - `count == 0` → `0.0`, `confidence = 'low'`
  - `count == 1` → `min(weighted_avg, 0.55)`, `confidence = 'low'`
  - `count == 2` → `min(weighted_avg, 0.85)`, `confidence = 'medium'`
  - `count >= 3` → `weighted_avg`, `confidence = 'high'`

### 3.3 七大教学动作枚举（`TeachingAction`）
```python
class TeachingAction(str, Enum):
    DIAGNOSE_PROBE = "DIAGNOSE_PROBE"          # 摸底探测
    EXPLAIN_CONCEPT = "EXPLAIN_CONCEPT"        # 概念讲解（可带示例）
    SOCRATIC_QUESTION = "SOCRATIC_QUESTION"    # 苏格拉底启发提问（严禁泄底）
    FEYNMAN_RETELL = "FEYNMAN_RETELL"          # 费曼复述检验
    POP_QUIZ = "POP_QUIZ"                      # 随堂练习卡（服务端契约）
    REMEDIATE_PREREQ = "REMEDIATE_PREREQ"      # 前置补学引导
    ADVANCE_NEXT = "ADVANCE_NEXT"              # 结课并推进下一知识点
```

### 3.4 Layer-1 确定性教学护栏规则（必须有完整单元测试覆盖）
输入：当前 `KnowledgePoint`、其 `KPState`、前置 `KPState` 列表、是否有 `pending_quiz`、本节点连续行为计数。
输出：`PolicyConstraints(allowed_actions, recommended_action, blocked_reasons, mandatory_guidance)`。
核心规则：
1. **未达标禁推**：若 `!is_kp_mastered(kp, state)`，则 `ADVANCE_NEXT` **绝不出现在** `allowed_actions` 中。
2. **达标必推**：若 `is_kp_mastered(kp, state)`，优先推荐 `ADVANCE_NEXT`（允许学生追问巩固，但明确提示已达标可推进）。
3. **防灌输锁**：若 `state.consecutive_explains >= 2`，从 `allowed_actions` 中**移除 `EXPLAIN_CONCEPT`**，推荐检验动作（`concept`/`design` 推荐 `FEYNMAN_RETELL` 或 `SOCRATIC_QUESTION`，`memory`/`procedure` 推荐 `POP_QUIZ`）。
4. **连错兜底与前置检测**：若 `state.consecutive_failures >= 2`：
   - 禁止纯抽象反问（移除 `SOCRATIC_QUESTION` 若无脚手架）；
   - 若存在任意未掌握前置节点（`prereq.learning_stage != 'mastered'`），加入并首选推荐 `REMEDIATE_PREREQ`；
   - 否则强制放行并推荐 `EXPLAIN_CONCEPT`（附带“换角度拆解 + 一步步示例”指示）。
5. **冷启动首轮**：`learning_stage == 'not_started'` 时，允许 `[DIAGNOSE_PROBE, EXPLAIN_CONCEPT]`，默认推荐 `EXPLAIN_CONCEPT`（若用户画像为 `probe_first` 则推荐 `DIAGNOSE_PROBE`）。
6. **防长循环熔断**：`turns_spent >= 8` 且仍未掌握时，在 `mandatory_guidance` 中注入提示，允许系统建议学生“先标记暂缓或换个例子”。

---

## 4. 前后端 REST & SSE API 契约

基础前缀：`/api/v1`。后端默认监听 `127.0.0.1:8000`，前端默认 `127.0.0.1:3000` 并开启 CORS 允许 `http://localhost:3000` / `http://127.0.0.1:3000`。

### 4.1 课程导入与主路径 API
- `GET /api/v1/health` → `{ status: "ok", llm_configured: bool, model: str }`
- `GET /api/v1/samples` → 返回 `backend/data/samples/` 下可一键试用的样例教材元信息列表（仅返回文本，导入时仍完整走动态解析与 LLM 拆解流程！）
- `POST /api/v1/courses/ingest`
  - 支持 `multipart/form-data`（上传 `.md`/`.txt`/`.pdf` 文件 + `learning_goal` + 可选 `title`）或 `application/json`（直接传 `raw_text` / `sample_id` + `learning_goal` + `title`）。
  - 行为：解析文档切片 → 调用 LLM 动态拆解为带 `prerequisite_ids` 的 DAG 主路径（经 DFS 校验）→ 初始化所有 `kp_states` 与默认 `session` → 返回 `{ course, mastery_path, kp_states, session }`。
- `GET /api/v1/courses` → 返回已有课程与进度摘要列表。
- `GET /api/v1/paths/{path_id}` → 返回完整 `mastery_path` + 所有 `kp_states` + `session` + 节点路径标注（`mastered` / `in_progress` / `recommended_prereq` / `deferred` / `locked`）。
- `POST /api/v1/paths/{path_id}/select-kp` (`{ kp_id }`) → 支持学生手动切换当前回看/学习节点或标记 `defer`。

### 4.2 教学对话与 SSE 流式契约
- `GET /api/v1/sessions/{session_id}/messages?thread_id=main` → 返回历史消息与未完成测验卡。
- `POST /api/v1/sessions/{session_id}/turn`
  - 请求体：`{ content: str, thread_id?: "main", action_hint?: str | null }`
  - 响应类型：`text/event-stream`（SSE），统一事件格式：
    - `event: planning` → `data: { kp_id, allowed_actions, decision: { action, visual_mode, rationale, scaffolding_level } }`
    - `event: token` → `data: { delta: "..." }`（流式正文增量）
    - `event: quiz_card` → `data: { quiz_id, kp_id, question_type, prompt_md, options }`（**注意：严禁下发 `expected_answer` 给前端！**）
    - `event: state_update` → `data: { current_kp_id, kp_states: [...], path_progress_pct: float }`
    - `event: done` → `data: { message_id, decision }`
    - `event: error` → `data: { code, message }`

### 4.3 随堂测验提交与判题 API
- `POST /api/v1/quizzes/{quiz_id}/submit`
  - 请求体：`{ answer: str, requested_hint?: bool }`
  - 响应体：`{ quiz_id, verdict, error_type, feedback_md, explanation, kp_state, path_progress_pct }`
  - 说明：先走 Tier-1 确定性判题，无法确定时自动走 Tier-2 DeepSeek 语义评审；结果立即写入 `learning_evidence` 并刷新 `kp_states`。前端拿到即时评分反馈后，可自动或按需触发下一轮 AI 教学跟进。

---

## 5. DeepSeek API 适配与容错规范

1. **客户端封装** (`backend/app/engine/llm_client.py`)：
   - 基于 `openai.AsyncOpenAI(api_key=..., base_url=...)`。
   - 提供两个高层方法：
     - `complete_json(messages, schema_model: type[T], temperature=0.2, max_tokens=2048) -> T`：尝试启用 `response_format={"type": "json_object"}`，对响应执行 Markdown 代码块剥离 + 首尾 `{...}` 提取 + Pydantic 校验；若失败自动携带校验错误信息追加 1 次纠错重试。
     - `stream_text(messages, temperature=0.4, max_tokens=4096) -> AsyncIterator[str]`：纯异步流式输出文本增量。
2. **可测试性**：所有单测与集成测试通过依赖注入传入 `FakeLLMClient`，**不依赖真实网络和 API Key 即可跑完 100% 自动化测试**；同时提供手动烟雾测试脚本用于接真实 DeepSeek Key 联调。
