import json
import re

from openai import OpenAIError

from app.domain.models import (
    DecisionSource,
    DifficultyLevel,
    KPState,
    LearnerLevel,
    LearnerProfile,
    PedagogicalDecision,
    PolicyConstraints,
    PublicDecisionSummary,
    ScaffoldingLevel,
    TeachingAction,
    VisualMode,
)
from app.domain.policy import (
    branch_constraints,
    clarification_constraints,
    compute_policy_constraints,
)
from app.engine import prompts
from app.engine.llm_client import LLMCallOptions, LLMClient, StructuredOutputError


def difficulty(
    profile: LearnerProfile, state: KPState
) -> tuple[DifficultyLevel, ScaffoldingLevel]:
    if state.consecutive_failures >= 2:
        return DifficultyLevel.EASY, ScaffoldingLevel.HIGH
    if state.mastery_score >= 0.80 or profile.learner_level == LearnerLevel.ADVANCED:
        return DifficultyLevel.HARD, ScaffoldingLevel.LOW
    if profile.learner_level == LearnerLevel.BEGINNER and state.mastery_score < 0.55:
        return DifficultyLevel.EASY, ScaffoldingLevel.HIGH
    return DifficultyLevel.MEDIUM, ScaffoldingLevel.MEDIUM


def constraints_for(
    kp, data, profile: LearnerProfile, *, waiting_state: str | None = None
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
    )


def route_visual(
    action: TeachingAction,
    proposed: VisualMode,
    mode: str,
    user_message: str,
    previous_widget: bool,
) -> VisualMode:
    if mode not in {"teach", "review", "branch"} or action not in {
        TeachingAction.EXPLAIN_CONCEPT,
        TeachingAction.REMEDIATE_PREREQ,
    }:
        return VisualMode.NONE
    if re.search(
        r"(?:不要|不必|不用|无需|别).{0,6}(?:图|实验|交互)|只用文字", user_message
    ):
        return VisualMode.NONE
    if re.search(
        r"(?:想|要|请|给|做|来|用|再|能否|可以).{0,10}(?:交互实验|互动实验|可调参|滑块|交互演示|小实验)",
        user_message,
    ):
        return VisualMode.NONE if mode == "branch" else VisualMode.INTERACTIVE_WIDGET
    if re.search(
        r"(?:画|绘制|用|给|请).{0,8}(?:图示|图解|图表|流程图|示意图|张图|个图)|画图",
        user_message,
    ):
        return VisualMode.STEP_SVG
    if proposed == VisualMode.INTERACTIVE_WIDGET and (
        previous_widget or mode == "branch"
    ):
        return VisualMode.NONE
    return proposed


def plan_branch(
    turn_id: str, kp_id: str, question: str, compact: bool
) -> PublicDecisionSummary:
    rules = branch_constraints()
    action = rules.recommended_action
    visual = (
        VisualMode.NONE
        if compact
        else route_visual(action, VisualMode.NONE, "branch", question, False)
    )
    return PedagogicalDecision(
        action=action,
        visual_mode=visual,
        target_difficulty=DifficultyLevel.MEDIUM,
        scaffolding_level=ScaffoldingLevel.MEDIUM,
        rationale=rules.mandatory_guidance[0],
    ).to_public(
        turn_id, kp_id, DecisionSource.GUARDRAIL_FASTPATH, rules.allowed_actions
    )


async def plan(
    client: LLMClient,
    turn_id: str,
    profile: LearnerProfile,
    state: KPState,
    constraints: PolicyConstraints,
    summary: dict,
    action_hint: TeachingAction | None,
    *,
    mode: str = "teach",
    user_message: str = "",
) -> PublicDecisionSummary:
    allowed = constraints.allowed_actions
    recommended = constraints.recommended_action
    if not allowed or recommended not in allowed:
        raise ValueError("No legal teaching action")
    target, scaffold = difficulty(profile, state)
    action = recommended
    proposed = VisualMode.NONE
    if len(allowed) == 1:
        source = DecisionSource.GUARDRAIL_FASTPATH
        reason = (
            constraints.mandatory_guidance[0]
            if constraints.mandatory_guidance
            else "按当前学习阶段进行检验。"
        )
    elif action_hint in allowed:
        action = TeachingAction(action_hint)
        source = DecisionSource.USER_INTENT_FASTPATH
        reason = "按你的选择继续学习。"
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
        source = DecisionSource.FALLBACK
        reason = "按当前知识点的学习进度选择下一步。"
        try:
            decision, _ = await client.complete_json(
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
        except (StructuredOutputError, OpenAIError, TimeoutError):
            pass
        else:
            if decision.action in allowed:
                proposed = decision.visual_mode
                source = DecisionSource.LLM_PLANNER
                action = decision.action
                reason = decision.rationale
    # Server owns difficulty, scaffolding, and identity, including on fast paths.
    return PedagogicalDecision(
        action=action,
        visual_mode=route_visual(
            action, proposed, mode, user_message, summary.get("previous_widget", False)
        ),
        target_difficulty=target,
        scaffolding_level=scaffold,
        rationale=reason,
    ).to_public(turn_id, state.kp_id, source, allowed)
