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
