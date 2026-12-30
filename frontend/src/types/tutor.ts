// Public wire types, architecture V1.1 §§4–5.
export type KnowledgeType = "memory" | "concept" | "procedure" | "design";
export type LearningStage = "not_started" | "covered" | "practiced_assisted" | "practiced_independent" | "mastered";
export type ConfidenceLevel = "low" | "medium" | "high";
export type SessionInteractionState = "idle" | "generating" | "awaiting_quiz" | "awaiting_retell" | "awaiting_probe" | "grading" | "completed";
export type TeachingAction = "DIAGNOSE_PROBE" | "EXPLAIN_CONCEPT" | "SOCRATIC_QUESTION" | "FEYNMAN_RETELL" | "POP_QUIZ" | "REMEDIATE_PREREQ" | "ADVANCE_NEXT";
export type ScaffoldingLevel = "low" | "medium" | "high";
export type LearnerLevel = "beginner" | "intermediate" | "advanced";
export type DifficultyLevel = "easy" | "medium" | "hard";
export type VisualMode = "none" | "step_svg" | "interactive_widget";
export type DecisionSource = "llm_planner" | "guardrail_fastpath" | "user_intent_fastpath" | "fallback";
export type AssessmentKind = "diagnostic" | "socratic" | "recall" | "application" | "feynman" | "transfer";
export type QuestionType = "single_choice" | "numeric" | "short_answer" | "feynman_retell" | "diagnostic_probe";
export type Verdict = "correct" | "partial" | "incorrect" | "ungraded";
export type ErrorType = "structural" | "deviation" | "application" | "metacognitive";
export type UserIntent = "answer" | "ask_clarification" | "request_hint" | "skip" | "unrelated";
export type PathNodeAnnotation = "mastered" | "in_progress" | "recommended_prereq" | "ready" | "blocked_by_prereq" | "deferred";

export interface TextChunk {
  chunk_id: string;
  page_or_section: string;
  heading: string;
  text: string;
}

export interface CoursePublic {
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

export interface KnowledgePoint {
  id: string;
  name: string;
  type: KnowledgeType;
  summary: string;
  mastery_criteria: string;      // 一句话能力达成标准
  prerequisite_ids: string[];
  source_chunk_ids: string[];    // 至少包含 1 个真实存在的 chunk_id
}

export interface LearningModule {
  id: string;
  name: string;
  order: number;                 // 从 1 开始严格递增
  objective: string;             // 一句话模块能力目标
  knowledge_points: KnowledgePoint[];
}

export interface MasteryPathPublic {
  id: string;
  course_id: string;
  title: string;
  modules: LearningModule[];
  current_kp_id: string | null;
  revision: number;
  created_at: string;
  updated_at: string;
}

export type RemediationReason = "consecutive_failures" | "branch_prereq_gap" | "manual_remediation";

export interface RemediationFrame {
  origin_kp_id: string;
  prereq_kp_id: string;
  reason: RemediationReason;
  trigger_detail: string;
  initial_stage: LearningStage;
  pushed_at: string;
}

export interface PushRemediationRequest {
  prereq_kp_id: string;
  reason: Exclude<RemediationReason, "consecutive_failures">;
  trigger_detail?: string;
}

export interface LevelTransition {
  from_level: LearnerLevel;
  to_level: LearnerLevel;
  theta: number;
  reason: string;
  changed_at: string;
}

export interface LearnerDiagnosticsPublic {
  declared_level: LearnerLevel;
  effective_level: LearnerLevel;
  ability_theta: number;
  scaffold_dependency: number;
  dominant_error_type: ErrorType | null;
  error_distribution: Record<string, number>;
  visual_engagement_count: number;
  metacognitive_calibration: number | null;
  level_transitions: LevelTransition[];
}

export interface SessionPublic {
  effective_level?: LearnerLevel;
  ability_theta?: number;
  diagnostics?: LearnerDiagnosticsPublic | null;
  id: string;
  path_id: string;
  mode: "study" | "feynman" | "remediation";
  remediation_stack?: RemediationFrame[];
  interaction_state: SessionInteractionState;
  learner_level: LearnerLevel;
  active_kp_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface MisconceptionItem {
  id: string;
  tag: string;
  description: string;
  evidence_excerpt?: string;
  resolved: boolean;
  detected_at: string;
}

export interface AnalyticsSummaryPublic {
  total_turns: number;
  completed_turns: number;
  total_llm_calls: number;
  total_retries: number;
  median_first_token_ms: number | null;
  median_duration_ms: number | null;
  independent_attempts: number;
  independent_successes: number;
  independent_success_rate: number;
  assisted_attempts: number;
  branch_count: number;
  resolved_branch_count: number;
  remediation_push_count: number;
  remediation_pop_count: number;
  due_review_count: number;
}

export interface AnalyticsDistributionsPublic {
  decision_sources: Record<string, number>;
  actions: Record<string, number>;
  student_intents: Record<string, number>;
  visual_modes: Record<string, number>;
}

export interface TurnAuditPublic {
  seq: number;
  turn_id: string;
  thread_id: string;
  kp_id: string | null;
  kp_name: string | null;
  intent: "start" | "continue" | "message";
  action: TeachingAction | null;
  decision_source: DecisionSource | null;
  student_intent: "ask_explain" | "request_visual" | "request_widget" | "request_practice" |
    "request_retell" | "ready_to_advance" | "off_topic" | "seek_answer" | "continue_lesson" | "unknown";
  visual_mode: VisualMode | null;
  target_difficulty: DifficultyLevel | null;
  scaffolding_level: ScaffoldingLevel | null;
  first_token_ms: number | null;
  total_duration_ms: number | null;
  llm_call_count: number;
  retry_count: number;
  status: "running" | "completed" | "failed" | "aborted";
  created_at: string;
}

export interface KPSnapshotAnalyticsPublic {
  bkt_p_mastery?: number | null;
  kp_id: string;
  name: string;
  type: KnowledgeType;
  learning_stage: LearningStage;
  mastery_score: number;
  qualitative_verified: boolean;
  independent_attempts: number;
  assisted_attempts: number;
  active_misconception_count: number;
  retrievability: number | null;
  is_due: boolean;
}

export interface SessionAnalyticsPublic {
  learner_diagnostics?: LearnerDiagnosticsPublic | null;
  session_id: string;
  path_id: string;
  course_title: string;
  learner_level: LearnerLevel;
  path_progress_pct: number;
  summary: AnalyticsSummaryPublic;
  distributions: AnalyticsDistributionsPublic;
  turn_timeline: TurnAuditPublic[];
  kp_snapshots: KPSnapshotAnalyticsPublic[];
}

export interface RetentionPublic {
  stability_days: number;
  difficulty: number;
  retrievability: number;
  desired_retention: number;
  next_review_at: string | null;
  last_review_at: string | null;
  review_count: number;
  lapse_count: number;
  forgetting_risk: number;
  is_due: boolean;
}

export interface ReviewTaskPublic {
  kp_id: string;
  kp_name: string;
  kp_type: KnowledgeType;
  module_name: string;
  learning_stage: LearningStage;
  mastery_score: number;
  due_at: string;
  is_due: boolean;
  forgetting_risk: number;
  retrievability: number;
  priority: number;
  reason: string;
}

export type ReviewStrategyId = "daily_long_term" | "exam_sprint" | "science_reasoning" | "memory_intensive";

export interface ReviewStrategyPreset {
  id: ReviewStrategyId;
  name: string;
  description: string;
  desired_retention: number;
}

export interface ReviewQueueResponse {
  strategy_id?: ReviewStrategyId;
  available_strategies?: ReviewStrategyPreset[];
  path_id: string;
  desired_retention: number;
  due_count: number;
  items: ReviewTaskPublic[];
}

export interface KPStatePublic {
  bkt_p_mastery?: number | null;
  retention?: RetentionPublic | null;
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

export interface CourseChunkPublic {
  chunk_id: string;
  page_or_section: string;
  heading: string;
  text: string;
}

export interface CourseChunksResponse {
  course_id: string;
  chunks: CourseChunkPublic[];
  missing_ids: string[];
}

export interface FeynmanPersonaPayload {
  persona_name: string;
  stance: string;
  confused_statement: string;
  guiding_prompt: string;
}

export interface ContentBlockEnvelope {
  block_id: string;
  type: "quiz_card" | "step_svg" | "interactive_widget" | "feynman_diff" | "feynman_persona";
  schema_version: 1;
  payload: Record<string, unknown>;
}

export interface StepSvgItem {
  step: number;
  say: string;
}

export interface StepSvgPayload {
  title: string;
  alt: string;
  steps: StepSvgItem[];
  svg: string;
}

export interface InteractiveWidgetPayload {
  title: string;
  summary: string;
  initial_height: number;
  css: string;
  html: string;
  js_functions: string;
  js_init: string;
}

export interface FeynmanDiffPayload {
  title: string;
  verdict: Verdict;
  summary: string;
  covered_points: string[];
  missing_points: string[];
  misconceptions: string[];
  learner_model_svg: string;
  standard_model_svg: string | null;
}

export interface TextAnchor {
  message_id: string;
  block_id: string;
  start: number;
  end: number;
  text: string;
  prefix: string;
  suffix: string;
}

export interface WidgetAnchor {
  message_id: string;
  block_id: string;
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

export type CreateBranchRequest = {
  parent_thread_id?: string;
  kp_id: string;
  title?: string;
} & (
  | { anchor_type: "text"; anchor: TextAnchor }
  | { anchor_type: "widget"; anchor: WidgetAnchor }
);

export interface ResolveBranchResponse {
  branch: BranchPublic;
  kp_state: KPStatePublic | null;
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

export interface WidgetTelemetry {
  kp_id: string;
  block_id: string;
  thread_id?: string;
  action: string;
  params_snapshot: WidgetAnchor["params_snapshot"];
  summary?: string;
}

export type CriterionStatus = "met" | "partial" | "missed";

export interface CriterionResult {
  id: string;
  description: string;
  status: CriterionStatus;
  note: string;
}

export interface QuizCardPublic {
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
  hints_given?: string[];
  max_hints?: number;
  user_answer: string | null;
  verdict: Verdict | null;
  error_type: ErrorType | null;
  feedback_md: string | null;
  criteria_results?: CriterionResult[];
  explanation: string | null;    // 仅 status === "graded" 时填充，其余为 null
}

export interface PublicDecisionSummary {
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

export interface ChatMessagePublic {
  source_chunk_ids?: string[];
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

export type Course = CoursePublic;
export type MasteryPath = MasteryPathPublic;
export type Session = SessionPublic;

export interface CourseSummary {
  course_id: string;
  path_id: string | null;
  session_id: string | null;
  title: string;
  learning_goal: string;
  status: CoursePublic["status"];
  path_progress_pct: number;
  updated_at: string;
}

interface LearningSnapshot extends PathProgress {
  session: SessionPublic;
  kp_states: KPStatePublic[];
}

export interface IngestResponse extends LearningSnapshot {
  course: CoursePublic;
  mastery_path: MasteryPathPublic;
}

export interface PathSnapshot extends IngestResponse {
  active_quiz: QuizCardPublic | null;
}

export interface SelectKpResponse extends LearningSnapshot {
  path_id: string;
  current_kp_id: string | null;
  active_kp_id: string | null;
}

export interface SessionMessagesSnapshot extends LearningSnapshot {
  messages: ChatMessagePublic[];
  active_quiz: QuizCardPublic | null;
}

export interface Health {
  status: "ok";
  llm_configured: boolean;
  model: string;
  db_version: number;
}

export interface Sample {
  sample_id: string;
  title: string;
  description: string;
  filename: string;
  recommended_goal: string;
}

export interface LongTermProfilePublic {
  profile_id: string;
  declared_level: LearnerLevel;
  effective_level: LearnerLevel;
  ability_theta: number;
  prior_knowledge: string;
  courses_completed_count: number;
  total_independent_evals: number;
  dominant_error_type: ErrorType | null;
  error_distribution: Record<string, number>;
  updated_at: string | null;
}

export interface PreviewPathPublic {
  draft_id: string;
  title: string;
  learning_goal: string;
  source_filename: string;
  source_format: CoursePublic["source_format"];
  chunk_count: number;
  modules: LearningModule[];
  learner_level: LearnerLevel;
  prior_knowledge: string;
}

export interface CommitPathRequest {
  draft_id: string;
  title?: string | null;
  modules: LearningModule[];
  pre_mastered_kp_ids?: string[];
  learner_level?: LearnerLevel | null;
  prior_knowledge?: string | null;
}

export type IngestRequest = {
  learning_goal: string;
  title?: string;
  learner_level?: LearnerLevel;
  prior_knowledge?: string;
} & (
  | { raw_text: string; sample_id?: never }
  | { sample_id: string; raw_text?: never }
);

export interface SelectKpRequest {
  kp_id: string;
  action: "focus" | "defer" | "undefer";
}

export interface PathProgress {
  path_progress_pct: number;
  course_completed: boolean;
  all_remaining_deferred: boolean;
}

export interface QuizHint {
  quiz_id: string;
  hint_text: string;
  hint_level: number;
  max_hints: number;
  hints_given: string[];
  has_more_hints: boolean;
  assistance_used: true;
}

export interface QuizSubmission {
  request_id: string;
  answer: string;
}

export interface QuizResult extends PathProgress {
  quiz: QuizCardPublic;
  kp_state: KPStatePublic;
}

export type TurnRequest = {
  request_id: string;
  thread_id?: string;
  compact?: boolean;
  action_hint?: TeachingAction | null;
} & (
  | { intent: "message"; content: string }
  | { intent: "start" | "continue"; content?: string }
);

interface EventPayloads {
  block_start: {
    message_id: string;
    block_id: string;
    block_type: "step_svg" | "interactive_widget" | "feynman_diff" | "feynman_persona";
  };
  content_block: { message_id: string; block: ContentBlockEnvelope };
  turn_started: { message_id: string; request_id: string; kp_id: string };
  planning: { decision: PublicDecisionSummary };
  token: { message_id: string; seq: number; delta: string };
  quiz_card: { quiz: QuizCardPublic };
  state_update: PathProgress & {
    remediation_stack?: RemediationFrame[];
    session_interaction_state: SessionInteractionState;
    active_kp_id: string | null;
    current_kp_id: string | null;
    kp_states: KPStatePublic[];
  };
  done: { message_id: string; persisted: true; decision: PublicDecisionSummary; source_chunk_ids?: string[] };
  error: {
    phase: "eval" | "plan" | "execute" | "persist";
    code: string;
    message: string;
    retryable: boolean;
    recover_via_messages: true;
  };
}

export type SSEEvent = {
  [K in keyof EventPayloads]: { event: K; data: { turn_id: string } & EventPayloads[K] };
}[keyof EventPayloads];
