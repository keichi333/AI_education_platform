import json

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
from app.domain.policy import clarification_constraints, compute_policy_constraints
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


async def plan(
    client: LLMClient,
    turn_id: str,
    profile: LearnerProfile,
    state: KPState,
    constraints: PolicyConstraints,
    summary: dict,
    action_hint: TeachingAction | None,
) -> PublicDecisionSummary:
    allowed = constraints.allowed_actions
    recommended = constraints.recommended_action
    if not allowed or recommended not in allowed:
        raise ValueError("No legal teaching action")
    target, scaffold = difficulty(profile, state)
    action = recommended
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
            if decision.action in allowed and decision.visual_mode == VisualMode.NONE:
                source = DecisionSource.LLM_PLANNER
                action = decision.action
                reason = decision.rationale
    # Server owns difficulty, scaffolding, and identity, including on fast paths.
    return PedagogicalDecision(
        action=action,
        target_difficulty=target,
        scaffolding_level=scaffold,
        rationale=reason,
    ).to_public(turn_id, state.kp_id, source, allowed)
