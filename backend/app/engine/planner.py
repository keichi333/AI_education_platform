import json
from dataclasses import dataclass
from typing import Literal

from openai import OpenAIError

from app.domain.learner_model import (
    initial_theta,
    learner_model_summary,
    select_zpd_difficulty,
)
from app.domain.models import (
    DecisionSource,
    DifficultyLevel,
    KPState,
    LearnerLevel,
    LearnerProfile,
    LearningStage,
    Model,
    PedagogicalDecision,
    PolicyConstraints,
    PublicDecisionSummary,
    RemediationFrame,
    ScaffoldingLevel,
    VisualMode,
)
from app.domain.models import StudentTurnIntent as I
from app.domain.models import TeachingAction as A
from app.domain.policy import (
    branch_constraints,
    clarification_constraints,
    compute_policy_constraints,
    redirect_constraints,
)
from app.engine import prompts
from app.engine.llm_client import LLMCallOptions, LLMClient


def difficulty(
    profile: LearnerProfile, state: KPState, scaffold_dependency: float = 0.0
) -> tuple[DifficultyLevel, ScaffoldingLevel]:
    return select_zpd_difficulty(
        profile, state, scaffold_dependency=scaffold_dependency
    )


def constraints_for(
    kp,
    data,
    profile: LearnerProfile,
    *,
    waiting_state: str | None = None,
    remediation_frame: RemediationFrame | None = None,
    remediation_ready_to_return: bool = False,
) -> PolicyConstraints:
    # The orchestrator holds the generating lock. Normal planning is reached only
    # after any preceding interaction has been resolved.
    if waiting_state:
        return clarification_constraints(waiting_state)
    return compute_policy_constraints(
        kp,
        data.states[kp.id],
        data.path.modules,
        data.states,
        "idle",
        profile.teaching_strategy,
        remediation_frame=remediation_frame,
        remediation_ready_to_return=remediation_ready_to_return,
    )


@dataclass(frozen=True)
class PlanResult:
    decision: PublicDecisionSummary
    effective_mode: str
    student_intent: I
    override_guidance: str | None = None


@dataclass(frozen=True)
class Alignment:
    action: A
    visual_mode: VisualMode
    effective_mode: str
    guidance: str | None = None
    rationale: str | None = None


class BranchVisualPlan(Model):
    visual_mode: Literal["none", "step_svg"]


def align_plan(
    constraints: PolicyConstraints,
    student_intent: I,
    proposed_action: A,
    proposed_visual: VisualMode,
    *,
    decline_visual: bool = False,
    mode: str = "teach",
    previous_widget: bool = False,
    user_message: str = "",
) -> Alignment:
    allowed = constraints.allowed_actions
    recommended = constraints.recommended_action
    if recommended not in allowed:
        raise ValueError("No legal teaching action")
    action = proposed_action if proposed_action in allowed else recommended
    none = VisualMode.NONE
    visual = proposed_visual
    reason = None
    if mode not in {"teach", "review", "branch"}:
        return Alignment(action, none, mode)

    if mode == "teach" and student_intent == I.OFF_TOPIC and user_message.strip():
        return Alignment(
            A.EXPLAIN_CONCEPT,
            none,
            "redirect",
            "用一两句轻松接话并桥接回当前知识点，不陪聊、不出题、不要求复述。",
            "先把注意力带回当前知识点。",
        )
    if student_intent == I.SEEK_ANSWER:
        guidance = "先用一句话温和拒绝代答，只引导最小一步思考，不透露答案、公式、解法或最终结果。"
        if A.SOCRATIC_QUESTION in allowed:
            action = A.SOCRATIC_QUESTION
            guidance += "第二句只问学生能先找出哪个已知条件，随即停止。禁止类比、讲解或给出选项。"
        elif A.EXPLAIN_CONCEPT in allowed:
            action = A.EXPLAIN_CONCEPT
            if mode == "teach":
                mode = "redirect"
        else:
            action = recommended
        return Alignment(action, none, mode, guidance, "保留独立思考的机会。")
    if student_intent in (I.REQUEST_WIDGET, I.REQUEST_VISUAL, I.ASK_EXPLAIN):
        if A.EXPLAIN_CONCEPT not in allowed:
            return Alignment(
                action,
                none,
                mode,
                "先用一句话友好说明刚才已连续讲解，先花半分钟检验理解，通过后马上回应刚才的请求。随后只执行本轮检验。",
                "先简短确认理解，再回应你的请求。",
            )
        action = A.EXPLAIN_CONCEPT
        reason = "按你的需要换一种方式理解当前知识点。"
        if student_intent == I.REQUEST_WIDGET:
            visual = VisualMode.INTERACTIVE_WIDGET
        elif student_intent == I.REQUEST_VISUAL:
            visual = VisualMode.STEP_SVG
    elif student_intent == I.REQUEST_PRACTICE and A.POP_QUIZ in allowed:
        return Alignment(A.POP_QUIZ, none, mode, rationale="用一道练习检验理解。")
    elif student_intent == I.REQUEST_RETELL and A.FEYNMAN_RETELL in allowed:
        return Alignment(
            A.FEYNMAN_RETELL, none, mode, rationale="用自己的话梳理关键关系。"
        )
    elif student_intent in (I.CLAIM_UNDERSTOOD, I.READY_TO_ADVANCE) and mode == "teach":
        claim = student_intent == I.CLAIM_UNDERSTOOD
        if not claim and A.ADVANCE_NEXT in allowed:
            return Alignment(
                A.ADVANCE_NEXT, none, mode, rationale="已达掌握标准，进入下一节。"
            )
        checks = (A.FEYNMAN_RETELL, A.POP_QUIZ, A.SOCRATIC_QUESTION, A.DIAGNOSE_PROBE)
        candidates = (action, recommended, *checks) if claim else (recommended, *checks)
        action = next(
            (a for a in candidates if a in checks and a in allowed),
            recommended,
        )
        if claim:
            reason = "用一次简短检验确认理解。" if action in checks else None
            return Alignment(
                action,
                none,
                mode,
                "学生自称理解但尚未经过独立检验，严禁夸赞其「已经掌握」，请温和自然地发起本轮简短检验确认理解。",
                rationale=reason,
            )
        return Alignment(
            action,
            none,
            mode,
            "学生希望推进但尚未达到掌握标准，严禁迎合或夸赞其「已经掌握」，平静说明通过简短检验即可进入下一节，也可点击「暂缓跳过」。随后执行本轮检验。",
            "先快速验证理解，达标即可推进。",
        )

    block_widget = visual == VisualMode.INTERACTIVE_WIDGET and (
        mode == "branch" or (previous_widget and student_intent != I.REQUEST_WIDGET)
    )
    if (
        decline_visual
        or block_widget
        or action not in (A.EXPLAIN_CONCEPT, A.REMEDIATE_PREREQ)
    ):
        visual = none
    return Alignment(action, visual, mode, rationale=reason)


async def plan_branch(
    client: LLMClient, turn_id: str, kp_id: str, question: str, compact: bool
) -> PublicDecisionSummary:
    rules = branch_constraints()
    visual = VisualMode.NONE
    source = DecisionSource.GUARDRAIL_FASTPATH
    if not compact and question.strip():
        try:
            result, _ = await client.complete_json(
                [
                    {"role": "system", "content": prompts.BRANCH_VISUAL},
                    {"role": "user", "content": question},
                ],
                BranchVisualPlan,
                LLMCallOptions(max_tokens=96, json_mode=True),
            )
            visual = VisualMode(result.visual_mode)
            source = DecisionSource.LLM_PLANNER
        except (OpenAIError, OSError, ValueError, RuntimeError):
            source = DecisionSource.FALLBACK
    return PedagogicalDecision(
        action=rules.recommended_action,
        visual_mode=visual,
        target_difficulty=DifficultyLevel.MEDIUM,
        scaffolding_level=ScaffoldingLevel.MEDIUM,
        rationale=rules.mandatory_guidance[0],
    ).to_public(turn_id, kp_id, source, rules.allowed_actions)


async def plan(
    client: LLMClient,
    turn_id: str,
    profile: LearnerProfile,
    state: KPState,
    constraints: PolicyConstraints,
    summary: dict,
    action_hint: A | None,
    *,
    mode: str = "teach",
    user_message: str = "",
) -> PlanResult:
    allowed = constraints.allowed_actions
    recommended = constraints.recommended_action
    if recommended not in allowed:
        raise ValueError("No legal teaching action")
    model = summary.get("learner_model")
    if model is None:
        model = learner_model_summary(profile, state)
        summary = {**summary, "learner_model": model}
    dependency = model.get("scaffold_dependency", 0.0)
    target, scaffold = difficulty(profile, state, dependency)
    # Preserve the declared entry placement only before any learner observations.
    if (
        state.learning_stage == LearningStage.NOT_STARTED
        and not state.turns_spent
        and not state.cognitive
        and not state.mastery_score
        and not state.consecutive_failures
        and not profile.independent_eval_count
        and not dependency
        and profile.ability_theta == initial_theta(profile.learner_level)
        and profile.effective_level == profile.learner_level
    ):
        if profile.effective_level == LearnerLevel.ADVANCED:
            target, scaffold = DifficultyLevel.HARD, ScaffoldingLevel.LOW
        elif profile.effective_level == LearnerLevel.INTERMEDIATE:
            target, scaffold = DifficultyLevel.MEDIUM, ScaffoldingLevel.MEDIUM
    proposal = PedagogicalDecision(
        action=recommended,
        scaffolding_level=scaffold,
        rationale="按当前知识点的学习进度选择下一步。",
    )
    if action_hint in allowed:
        proposal.action = A(action_hint)
        proposal.student_intent = {
            A.POP_QUIZ: I.REQUEST_PRACTICE,
            A.FEYNMAN_RETELL: I.REQUEST_RETELL,
            A.EXPLAIN_CONCEPT: I.ASK_EXPLAIN,
        }.get(proposal.action, I.CONTINUE_LESSON)
        source = DecisionSource.USER_INTENT_FASTPATH
        proposal.rationale = "按你的选择继续学习。"
    elif len(allowed) == 1 and not (
        user_message.strip()
        and (mode == "teach" or (mode == "review" and action_hint is None))
    ):
        source = DecisionSource.GUARDRAIL_FASTPATH
        if constraints.mandatory_guidance:
            proposal.rationale = constraints.mandatory_guidance[0]
    else:
        payload = {
            "planner_summary": summary,
            "learner_level": profile.learner_level,
            "allowed_actions": allowed,
            "recommended_action": recommended,
            "mandatory_guidance": constraints.mandatory_guidance,
            "target_difficulty": target,
            "scaffolding_level": scaffold,
        }
        if user_message.strip():
            payload["latest_user_message"] = user_message
        source = DecisionSource.FALLBACK
        try:
            result, _ = await client.complete_json(
                [
                    {"role": "system", "content": prompts.PLANNER},
                    {
                        "role": "user",
                        "content": json.dumps(payload, ensure_ascii=False),
                    },
                ],
                PedagogicalDecision,
                LLMCallOptions(max_tokens=384, json_mode=True),
            )
        except (OpenAIError, OSError, ValueError, RuntimeError):
            pass
        else:
            if result.action in allowed:
                proposal = result
                source = DecisionSource.LLM_PLANNER
            else:
                # Keep the classification even when the action violates Layer 1.
                proposal.student_intent = result.student_intent
                proposal.decline_visual = result.decline_visual
    if not user_message.strip():
        proposal.student_intent = I.CONTINUE_LESSON
    aligned = align_plan(
        constraints,
        proposal.student_intent,
        proposal.action,
        proposal.visual_mode,
        decline_visual=proposal.decline_visual,
        mode=mode,
        previous_widget=summary.get("previous_widget", False),
        user_message=user_message,
    )
    if aligned.effective_mode == "redirect":
        allowed = redirect_constraints().allowed_actions
    decision = PedagogicalDecision(
        action=aligned.action,
        visual_mode=aligned.visual_mode,
        target_difficulty=target,
        scaffolding_level=scaffold,
        rationale=aligned.rationale or proposal.rationale,
    ).to_public(turn_id, state.kp_id, source, allowed)
    return PlanResult(
        decision, aligned.effective_mode, proposal.student_intent, aligned.guidance
    )
