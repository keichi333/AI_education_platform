"""V1.1 domain types. Only public projections belong in API responses."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)


class KnowledgeType(StrEnum):
    MEMORY = "memory"
    CONCEPT = "concept"
    PROCEDURE = "procedure"
    DESIGN = "design"


class LearningStage(StrEnum):
    NOT_STARTED = "not_started"
    COVERED = "covered"
    PRACTICED_ASSISTED = "practiced_assisted"
    PRACTICED_INDEPENDENT = "practiced_independent"
    MASTERED = "mastered"


class ConfidenceLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class SessionInteractionState(StrEnum):
    IDLE = "idle"
    GENERATING = "generating"
    AWAITING_QUIZ = "awaiting_quiz"
    AWAITING_RETELL = "awaiting_retell"
    AWAITING_PROBE = "awaiting_probe"
    GRADING = "grading"
    COMPLETED = "completed"


class TeachingAction(StrEnum):
    DIAGNOSE_PROBE = "DIAGNOSE_PROBE"
    EXPLAIN_CONCEPT = "EXPLAIN_CONCEPT"
    SOCRATIC_QUESTION = "SOCRATIC_QUESTION"
    FEYNMAN_RETELL = "FEYNMAN_RETELL"
    POP_QUIZ = "POP_QUIZ"
    REMEDIATE_PREREQ = "REMEDIATE_PREREQ"
    ADVANCE_NEXT = "ADVANCE_NEXT"


class ScaffoldingLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class VisualMode(StrEnum):
    NONE = "none"
    STEP_SVG = "step_svg"
    INTERACTIVE_WIDGET = "interactive_widget"


class DecisionSource(StrEnum):
    LLM_PLANNER = "llm_planner"
    GUARDRAIL_FASTPATH = "guardrail_fastpath"
    USER_INTENT_FASTPATH = "user_intent_fastpath"
    FALLBACK = "fallback"


class AssessmentKind(StrEnum):
    DIAGNOSTIC = "diagnostic"
    SOCRATIC = "socratic"
    RECALL = "recall"
    APPLICATION = "application"
    FEYNMAN = "feynman"
    TRANSFER = "transfer"


class QuestionType(StrEnum):
    SINGLE_CHOICE = "single_choice"
    NUMERIC = "numeric"
    SHORT_ANSWER = "short_answer"
    FEYNMAN_RETELL = "feynman_retell"
    DIAGNOSTIC_PROBE = "diagnostic_probe"


class Verdict(StrEnum):
    CORRECT = "correct"
    PARTIAL = "partial"
    INCORRECT = "incorrect"
    UNGRADED = "ungraded"


class ErrorType(StrEnum):
    STRUCTURAL = "structural"
    DEVIATION = "deviation"
    APPLICATION = "application"
    METACOGNITIVE = "metacognitive"


class StudentTurnIntent(StrEnum):
    ASK_EXPLAIN = "ask_explain"
    REQUEST_VISUAL = "request_visual"
    REQUEST_WIDGET = "request_widget"
    REQUEST_PRACTICE = "request_practice"
    REQUEST_RETELL = "request_retell"
    CLAIM_UNDERSTOOD = "claim_understood"
    READY_TO_ADVANCE = "ready_to_advance"
    OFF_TOPIC = "off_topic"
    SEEK_ANSWER = "seek_answer"
    CONTINUE_LESSON = "continue_lesson"


class UserIntent(StrEnum):
    ANSWER = "answer"
    ASK_CLARIFICATION = "ask_clarification"
    REQUEST_HINT = "request_hint"
    SKIP = "skip"
    UNRELATED = "unrelated"


class PathNodeAnnotation(StrEnum):
    MASTERED = "mastered"
    IN_PROGRESS = "in_progress"
    RECOMMENDED_PREREQ = "recommended_prereq"
    READY = "ready"
    BLOCKED_BY_PREREQ = "blocked_by_prereq"
    DEFERRED = "deferred"


class EvidenceType(StrEnum):
    LEARNING_EXPOSURE = "learning_exposure"
    QUIZ_ATTEMPT = "quiz_attempt"
    SOLUTION_TRACE = "solution_trace"
    BEHAVIOR_SIGNAL = "behavior_signal"
    DIALOGUE_SIGNAL = "dialogue_signal"
    INTERVENTION_LOG = "intervention_log"
    EVALUATION_RECORD = "evaluation_record"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Count = Annotated[int, Field(ge=0)]


class TextChunk(Model):
    chunk_id: Identifier
    page_or_section: str
    heading: str
    text: str


class CourseChunkPublic(Model):
    chunk_id: Identifier
    page_or_section: str
    heading: str
    text: str


class CourseChunksResponse(Model):
    course_id: Identifier
    chunks: list[CourseChunkPublic] = Field(default_factory=list)
    missing_ids: list[str] = Field(default_factory=list)


class KnowledgePoint(Model):
    id: Identifier
    name: str
    type: KnowledgeType
    summary: str
    mastery_criteria: str
    prerequisite_ids: list[Identifier]
    source_chunk_ids: list[Identifier]


class LearningModule(Model):
    id: Identifier
    name: str
    order: int = Field(ge=1)
    objective: str
    knowledge_points: list[KnowledgePoint] = Field(min_length=1)


class _CourseFields(Model):
    id: Identifier
    title: str
    learning_goal: str
    source_filename: str
    source_format: Literal["markdown", "pdf", "text"]
    status: Literal["parsing", "ready", "failed"]
    error_message: str | None = None
    created_at: str
    updated_at: str


class CoursePublic(_CourseFields):
    chunk_count: Count


class Course(_CourseFields):
    raw_text: str
    chunks: list[TextChunk]

    def to_public(self) -> CoursePublic:
        return CoursePublic(
            **self.model_dump(include=set(_CourseFields.model_fields)),
            chunk_count=len(self.chunks),
        )


class MasteryPathPublic(Model):
    id: Identifier
    course_id: Identifier
    title: str
    modules: list[LearningModule] = Field(min_length=1)
    current_kp_id: str | None = None
    revision: int = Field(default=1, ge=1)
    created_at: str
    updated_at: str


class MasteryPath(MasteryPathPublic):
    def to_public(self) -> MasteryPathPublic:
        return MasteryPathPublic(
            **self.model_dump(include=set(MasteryPathPublic.model_fields))
        )


class LearnerLevel(StrEnum):
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class DifficultyLevel(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


DesiredRetention = Annotated[float, Field(ge=0.70, le=0.99)]
Probability = Annotated[float, Field(ge=0, le=1)]
Ability = Annotated[float, Field(ge=-2, le=2)]


class ReviewStrategyId(StrEnum):
    DAILY_LONG_TERM = "daily_long_term"
    EXAM_SPRINT = "exam_sprint"
    SCIENCE_REASONING = "science_reasoning"
    MEMORY_INTENSIVE = "memory_intensive"


class ReviewStrategyPreset(Model):
    id: ReviewStrategyId
    name: str
    description: str
    desired_retention: DesiredRetention


class CognitiveState(Model):
    p_mastery: Probability
    p_transit: Probability
    p_slip: Probability
    p_guess: Probability
    observation_count: Count = 0
    updated_at: str | None = None


class LevelTransition(Model):
    from_level: LearnerLevel
    to_level: LearnerLevel
    theta: Ability
    reason: str
    changed_at: str


class LearnerDiagnosticsPublic(Model):
    declared_level: LearnerLevel
    effective_level: LearnerLevel
    ability_theta: Ability
    scaffold_dependency: Probability
    dominant_error_type: ErrorType | None = None
    error_distribution: dict[str, int] = Field(default_factory=dict)
    visual_engagement_count: Count = 0
    metacognitive_calibration: Probability | None = None
    level_transitions: list[LevelTransition] = Field(default_factory=list)


def _profile_theta(data: dict) -> float:
    from .learner_model import initial_theta

    return initial_theta(data.get("learner_level", LearnerLevel.BEGINNER))


class MicroPlan(Model):
    kp_id: Identifier
    steps: list[TeachingAction] = Field(min_length=1, max_length=3)
    rationale: str = ""
    updated_at: str


class LearnerProfile(Model):
    micro_plan: MicroPlan | None = None
    learner_level: LearnerLevel = LearnerLevel.BEGINNER
    effective_level: LearnerLevel = Field(
        default_factory=lambda data: data.get("learner_level", LearnerLevel.BEGINNER)
    )
    ability_theta: Ability = Field(default_factory=_profile_theta)
    independent_eval_count: Count = 0
    level_transitions: list[LevelTransition] = Field(default_factory=list)
    review_strategy_id: ReviewStrategyId = ReviewStrategyId.DAILY_LONG_TERM
    prior_knowledge: str = ""
    teaching_strategy: Literal["teach_first", "probe_first"] = Field(
        default_factory=lambda data: (
            "probe_first"
            if data.get("learner_level") == LearnerLevel.ADVANCED
            else "teach_first"
        )
    )


class SessionSummaryMemory(Model):
    compressed_upto_seq: Count = 0
    rolling_summary: str = ""
    effective_analogies: list[str] = Field(default_factory=list)
    resolved_misconceptions: list[str] = Field(default_factory=list)
    key_breakthroughs: list[str] = Field(default_factory=list)
    updated_at: str | None = None


class LongTermProfilePublic(Model):
    profile_id: str = "default"
    declared_level: LearnerLevel = LearnerLevel.BEGINNER
    effective_level: LearnerLevel = LearnerLevel.BEGINNER
    ability_theta: Ability = -0.6
    prior_knowledge: str = ""
    courses_completed_count: Count = 0
    total_independent_evals: Count = 0
    dominant_error_type: ErrorType | None = None
    error_distribution: dict[str, Count] = Field(default_factory=dict)
    updated_at: str | None = None


class PreviewPathPublic(Model):
    draft_id: Identifier
    title: str
    learning_goal: str
    source_filename: str
    source_format: Literal["markdown", "pdf", "text"]
    chunk_count: Count
    modules: list[LearningModule]
    learner_level: LearnerLevel
    prior_knowledge: str = ""


class CommitPathRequest(Model):
    @field_validator("modules", mode="before")
    @classmethod
    def normalize_order(cls, value):
        # The edited array, not stale or missing order numbers, defines the new order.
        if isinstance(value, list):
            return [
                m | {"order": idx} if isinstance(m, dict) else m
                for idx, m in enumerate(value, 1)
            ]
        return value

    draft_id: Identifier
    title: str | None = None
    modules: list[LearningModule] = Field(min_length=1)
    pre_mastered_kp_ids: list[Identifier] = Field(default_factory=list)
    learner_level: LearnerLevel | None = None
    prior_knowledge: str | None = None


class RemediationReason(StrEnum):
    CONSECUTIVE_FAILURES = "consecutive_failures"
    BRANCH_PREREQ_GAP = "branch_prereq_gap"
    MANUAL_REMEDIATION = "manual_remediation"


class RemediationFrame(Model):
    origin_kp_id: Identifier
    prereq_kp_id: Identifier
    reason: RemediationReason
    trigger_detail: str = ""
    initial_stage: LearningStage
    pushed_at: str


class _SessionFields(Model):
    id: Identifier
    path_id: Identifier
    mode: Literal["study", "feynman", "remediation"] = "study"
    remediation_stack: list[RemediationFrame] = Field(default_factory=list)
    interaction_state: SessionInteractionState = SessionInteractionState.IDLE
    active_kp_id: str | None = None
    created_at: str
    updated_at: str


class SessionPublic(_SessionFields):
    """Only session metadata may cross the public boundary."""

    learner_level: LearnerLevel = LearnerLevel.BEGINNER
    effective_level: LearnerLevel = LearnerLevel.BEGINNER
    ability_theta: Ability = 0.0
    diagnostics: LearnerDiagnosticsPublic | None = None


class Session(_SessionFields):
    learner_profile: LearnerProfile = Field(default_factory=LearnerProfile)
    summary_memory: dict = Field(default_factory=dict)

    def to_public(self) -> SessionPublic:
        return SessionPublic(
            **self.model_dump(include=set(_SessionFields.model_fields)),
            learner_level=self.learner_profile.learner_level,
            effective_level=self.learner_profile.effective_level,
            ability_theta=self.learner_profile.ability_theta,
        )


class MisconceptionItem(Model):
    id: Identifier
    tag: str
    description: str
    evidence_excerpt: str | None = None
    resolved: bool = False
    detected_at: str


class _StateFields(Model):
    kp_id: Identifier
    learning_stage: LearningStage = LearningStage.NOT_STARTED
    mastery_score: float = Field(default=0, ge=0, le=1)
    qualitative_verified: bool = False
    confidence: ConfidenceLevel = ConfidenceLevel.LOW
    independent_attempts: Count = 0
    independent_successes: Count = 0
    independent_application_successes: Count = 0
    assisted_attempts: Count = 0
    consecutive_failures: Count = 0
    turns_spent: Count = 0
    deferred: bool = False
    active_misconceptions: list[MisconceptionItem] = Field(default_factory=list)
    state_version: int = Field(default=1, ge=1)


class _RetentionFields(Model):
    stability_days: float = Field(gt=0, allow_inf_nan=False)
    difficulty: Probability
    retrievability: Probability
    desired_retention: DesiredRetention = 0.9
    next_review_at: str | None = None
    last_review_at: str | None = None
    review_count: Count = 0
    lapse_count: Count = 0


class RetentionState(_RetentionFields):
    algorithm: str = "fsrs6"
    fsrs_decay: float | None = Field(default=None, gt=0.0, le=1.0)
    fsrs_difficulty: float | None = Field(default=None, ge=1, le=10)
    strategy_id: ReviewStrategyId = ReviewStrategyId.DAILY_LONG_TERM
    interval_index: Count = 0
    consecutive_correct: Count = 0
    consecutive_wrong: Count = 0
    last_scheduled_at: str | None = None
    scheduled_after_failure: bool = False


class RetentionPublic(_RetentionFields):
    forgetting_risk: Probability
    is_due: bool


class ReviewTaskPublic(Model):
    kp_id: Identifier
    kp_name: str
    kp_type: KnowledgeType
    module_name: str
    learning_stage: LearningStage
    mastery_score: Probability
    due_at: str
    is_due: bool
    forgetting_risk: Probability
    retrievability: Probability
    priority: int
    reason: str


class ReviewQueueResponse(Model):
    strategy_id: ReviewStrategyId = ReviewStrategyId.DAILY_LONG_TERM
    available_strategies: list[ReviewStrategyPreset] = Field(default_factory=list)
    path_id: Identifier
    desired_retention: DesiredRetention
    due_count: Count
    items: list[ReviewTaskPublic]


class AnalyticsSummaryPublic(Model):
    total_turns: Count
    completed_turns: Count
    total_llm_calls: Count
    total_retries: Count
    median_first_token_ms: Count | None
    median_duration_ms: Count | None
    independent_attempts: Count
    independent_successes: Count
    independent_success_rate: Probability
    assisted_attempts: Count
    branch_count: Count
    resolved_branch_count: Count
    remediation_push_count: Count
    remediation_pop_count: Count
    due_review_count: Count


class AnalyticsDistributionsPublic(Model):
    decision_sources: dict[str, Count]
    actions: dict[str, Count]
    student_intents: dict[str, Count]
    visual_modes: dict[str, Count]


class TurnAuditPublic(Model):
    seq: int = Field(ge=1)
    turn_id: Identifier
    thread_id: Identifier
    kp_id: Identifier | None
    kp_name: str | None
    intent: Literal["start", "continue", "message"]
    action: TeachingAction | None
    decision_source: DecisionSource | None
    student_intent: StudentTurnIntent | Literal["unknown"]
    visual_mode: VisualMode | None
    target_difficulty: DifficultyLevel | None
    scaffolding_level: ScaffoldingLevel | None
    first_token_ms: Count | None
    total_duration_ms: Count | None
    llm_call_count: Count
    retry_count: Count
    status: Literal["running", "completed", "failed", "aborted"]
    created_at: str


class KPSnapshotAnalyticsPublic(Model):
    bkt_p_mastery: Probability | None = None
    kp_id: Identifier
    name: str
    type: KnowledgeType
    learning_stage: LearningStage
    mastery_score: Probability
    qualitative_verified: bool
    independent_attempts: Count
    assisted_attempts: Count
    active_misconception_count: Count
    retrievability: Probability | None
    is_due: bool


class SessionAnalyticsPublic(Model):
    learner_diagnostics: LearnerDiagnosticsPublic | None = None
    session_id: Identifier
    path_id: Identifier
    course_title: str
    learner_level: LearnerLevel
    path_progress_pct: float = Field(ge=0, le=100)
    summary: AnalyticsSummaryPublic
    distributions: AnalyticsDistributionsPublic
    turn_timeline: list[TurnAuditPublic]
    kp_snapshots: list[KPSnapshotAnalyticsPublic]


class KPStatePublic(_StateFields):
    bkt_p_mastery: Probability | None = None
    annotation: PathNodeAnnotation
    retention: RetentionPublic | None = None


class SelectKpResponse(Model):
    path_id: Identifier
    current_kp_id: str | None
    active_kp_id: str | None
    session: SessionPublic
    kp_states: list[KPStatePublic]
    path_progress_pct: float = Field(ge=0, le=100)
    course_completed: bool
    all_remaining_deferred: bool


class KPState(_StateFields):
    pre_mastered: bool = Field(default=False, exclude=True)
    cognitive: dict = Field(default_factory=dict)
    probe_count: Count = 0
    consecutive_explains: Count = 0
    rescue_explain_used: bool = False
    retention: dict = Field(default_factory=dict)

    def to_public(
        self, annotation: PathNodeAnnotation, now: datetime | None = None
    ) -> KPStatePublic:
        from .scheduler import project_retention_public

        return KPStatePublic(
            **self.model_dump(include=set(_StateFields.model_fields)),
            annotation=annotation,
            bkt_p_mastery=self.cognitive.get("p_mastery"),
            retention=project_retention_public(
                self.retention, self, now or datetime.now(UTC)
            ),
        )


class AttemptRecord(Model):
    assessment_id: Identifier
    assessment_kind: AssessmentKind
    verdict: Verdict
    is_independent: bool
    evidence_type: EvidenceType = EvidenceType.EVALUATION_RECORD
    is_scoring_evidence: bool
    voided: bool = False


class RubricCriterion(Model):
    id: Identifier
    description: Identifier
    weight: float = Field(default=1.0, gt=0, allow_inf_nan=False)


class CriterionResult(Model):
    id: Identifier
    description: str
    status: Literal["met", "partial", "missed"]
    note: str = ""


class GradeResult(Model):
    criteria_results: list[CriterionResult] = Field(default_factory=list)
    verdict: Verdict
    error_type: ErrorType | None = None
    feedback_md: str = ""
    user_intent: UserIntent = UserIntent.ANSWER
    misconception_tag: str | None = None


class PolicyConstraints(Model):
    allowed_actions: list[TeachingAction]
    recommended_action: TeachingAction | None
    is_retention_review: bool = False
    blocked_reasons: list[str] = Field(default_factory=list)
    mandatory_guidance: list[str] = Field(default_factory=list)
    course_completed: bool = False
    all_remaining_deferred: bool = False
    assessment_kind: AssessmentKind | None = None

    @model_validator(mode="after")
    def check_recommendation(self):
        if self.allowed_actions and self.recommended_action not in self.allowed_actions:
            raise ValueError("Recommendation must be allowed")
        if not self.allowed_actions and self.recommended_action is not None:
            raise ValueError("Locked interactions cannot recommend an action")
        return self


class QuizOption(Model):
    key: Identifier
    text: str


class _QuizFields(Model):
    quiz_id: Identifier
    kp_id: Identifier
    message_id: str | None = None
    assessment_kind: AssessmentKind
    question_type: QuestionType
    prompt_md: str
    options: list[QuizOption] = Field(default_factory=list)
    status: Literal["awaiting_input", "grading", "graded", "abandoned"] = (
        "awaiting_input"
    )
    assistance_used: bool = False
    hint_text: str | None = None
    hints_given: list[str] = Field(default_factory=list)
    max_hints: int = Field(default=3, ge=1, le=3)
    user_answer: str | None = None

    @model_validator(mode="after")
    def sync_hint_history(self):
        if self.assistance_used:
            if self.hints_given:
                self.hint_text = self.hints_given[-1]
            elif self.hint_text:  # V8 stored just one hint.
                self.hints_given = [self.hint_text]
        return self


class QuizCardPublic(_QuizFields):
    criteria_results: list[CriterionResult] = Field(default_factory=list)
    verdict: Verdict | None = None
    error_type: ErrorType | None = None
    feedback_md: str | None = None
    explanation: str | None = None

    @model_validator(mode="after")
    def hide_pending_results(self):
        if self.status != "graded":
            self.criteria_results = []
        if self.status != "graded" and any(
            x is not None
            for x in (self.verdict, self.error_type, self.feedback_md, self.explanation)
        ):
            raise ValueError("Unpublished grading results")
        return self


class DistractorDiagnosis(Model):
    misconception_tag: Identifier = Field(max_length=80)
    error_type: ErrorType = ErrorType.STRUCTURAL
    diagnosis: Identifier = Field(max_length=240)


class QuizContract(_QuizFields):
    distractor_misconceptions: dict[str, DistractorDiagnosis] = Field(
        default_factory=dict
    )
    rubric_criteria: list[RubricCriterion] = Field(default_factory=list)
    criteria_results: list[CriterionResult] = Field(default_factory=list)
    expected_answer: str = ""
    accepted_answers: list[str] = Field(default_factory=list)
    rubric: str = ""
    explanation: str = ""
    verdict: Verdict | None = None
    error_type: ErrorType | None = None
    feedback_md: str | None = None

    def to_public(self) -> QuizCardPublic:
        fields = (
            QuizCardPublic.model_fields
            if self.status == "graded"
            else _QuizFields.model_fields
        )
        data = self.model_dump(include=set(fields))
        if not self.assistance_used:
            data["hint_text"] = None
            data["hints_given"] = []
        return QuizCardPublic(**data)


class StepSvgItem(Model):
    step: int = Field(strict=True)
    say: Identifier


class StepSvgPayload(Model):
    title: Identifier
    alt: Identifier
    steps: list[StepSvgItem]
    svg: str


class InteractiveWidgetPayload(Model):
    title: Identifier
    summary: Identifier
    initial_height: int = Field(strict=True)
    css: str
    html: str
    js_functions: str
    js_init: str


class FeynmanDiffPayload(Model):
    title: Identifier
    verdict: Literal["correct", "partial", "incorrect"]
    summary: Identifier
    covered_points: list[str]
    missing_points: list[str]
    misconceptions: list[str]
    learner_model_svg: str
    standard_model_svg: str | None

    @model_validator(mode="after")
    def check_diagrams(self):
        from .visuals import validate_svg_markup

        if (self.verdict == "correct") != (self.standard_model_svg is None):
            raise ValueError("仅全对时省略标准模型图")
        validate_svg_markup(self.learner_model_svg)
        if self.standard_model_svg is not None:
            validate_svg_markup(self.standard_model_svg)
        return self


class TextAnchor(Model):
    message_id: Identifier
    block_id: Identifier
    start: Count
    end: Count
    text: str = Field(min_length=1)
    prefix: str = Field(max_length=24)
    suffix: str = Field(max_length=24)

    @model_validator(mode="after")
    def check_range(self):
        if self.end <= self.start:
            raise ValueError("划选区间不能为空或倒置")
        return self


class WidgetAnchor(Model):
    message_id: Identifier
    block_id: Identifier
    widget_title: Identifier
    params_snapshot: dict[str, str | int | float | bool]
    summary: str | None = None


class BranchTakeaway(Model):
    resolved: bool
    one_line_summary: Identifier
    clarified_points: list[str]
    exposed_misconceptions: list[str]
    prereq_gap_kp_id: Identifier | None


class BranchPublic(Model):
    id: Identifier
    session_id: Identifier
    parent_thread_id: Identifier
    kp_id: Identifier
    anchor_type: Literal["text", "widget"]
    anchor: TextAnchor | WidgetAnchor
    title: str
    status: Literal["open", "resolved_merged", "closed"]
    takeaway: BranchTakeaway | None
    message_count: Count
    created_at: str
    updated_at: str
    resolved_at: str | None

    @model_validator(mode="after")
    def check_anchor(self):
        if (self.anchor_type == "text") != isinstance(self.anchor, TextAnchor):
            raise ValueError("锚点与类型不匹配")
        return self


class FeynmanPersonaPayload(Model):
    persona_name: Identifier = Field(max_length=24)
    stance: Identifier = Field(max_length=48)
    confused_statement: Identifier = Field(max_length=320)
    guiding_prompt: Identifier = Field(max_length=160)


class ContentBlockEnvelope(Model):
    block_id: Identifier
    type: Literal[
        "quiz_card", "step_svg", "interactive_widget", "feynman_diff", "feynman_persona"
    ]
    schema_version: Literal[1] = 1
    payload: dict[str, object]

    @model_validator(mode="after")
    def validate_payload(self):
        from .visuals import validate_step_svg, validate_widget_payload

        schema = {
            "quiz_card": QuizCardPublic,
            "step_svg": StepSvgPayload,
            "interactive_widget": InteractiveWidgetPayload,
            "feynman_diff": FeynmanDiffPayload,
            "feynman_persona": FeynmanPersonaPayload,
        }[self.type]
        payload = schema.model_validate(self.payload)
        if isinstance(payload, StepSvgPayload):
            validate_step_svg(payload)
        elif isinstance(payload, InteractiveWidgetPayload):
            validate_widget_payload(payload)
        self.payload = payload.model_dump(mode="json")
        return self


class _DecisionFields(Model):
    action: TeachingAction
    target_difficulty: DifficultyLevel = DifficultyLevel.EASY
    visual_mode: VisualMode = VisualMode.NONE
    scaffolding_level: ScaffoldingLevel
    rationale: str


class PedagogicalDecision(_DecisionFields):
    scaffolding_level: ScaffoldingLevel = ScaffoldingLevel.MEDIUM
    student_intent: StudentTurnIntent = StudentTurnIntent.CONTINUE_LESSON
    decline_visual: bool = False

    def to_public(
        self,
        turn_id: str,
        kp_id: Identifier,
        decision_source: DecisionSource,
        allowed_actions: list[TeachingAction],
    ) -> "PublicDecisionSummary":
        return PublicDecisionSummary(
            **self.model_dump(include=set(_DecisionFields.model_fields)),
            turn_id=turn_id,
            kp_id=kp_id,
            decision_source=decision_source,
            allowed_actions=allowed_actions,
        )


class PublicDecisionSummary(_DecisionFields):
    turn_id: Identifier
    kp_id: Identifier
    decision_source: DecisionSource
    allowed_actions: list[TeachingAction]


class ChatMessagePublic(Model):
    source_chunk_ids: list[Identifier] = Field(default_factory=list)
    id: Identifier
    turn_id: str | None
    thread_id: str
    seq_no: int
    role: Literal["user", "assistant", "system"]
    kp_id: str | None
    status: Literal["streaming", "completed", "aborted", "failed"]
    content_md: str
    blocks: list[ContentBlockEnvelope]
    decision: PublicDecisionSummary | None
    created_at: str
