"""Generate one validated interaction or stream one teaching action."""

import json
import re
from uuid import uuid4

from pydantic import Field

from app.domain.grading import deterministic_grade
from app.domain.models import (
    AssessmentKind,
    DistractorDiagnosis,
    Identifier,
    LearnerProfile,
    Model,
    PolicyConstraints,
    PublicDecisionSummary,
    QuestionType,
    QuizContract,
    QuizOption,
    RubricCriterion,
    Verdict,
    VisualMode,
)
from app.domain.models import TeachingAction as A
from app.engine import prompts
from app.engine.evaluator import _contains_private_text, _safe_hint
from app.engine.llm_client import LLMCallOptions, LLMClient


class QuizDraft(Model):
    question_type: QuestionType
    prompt_md: Identifier
    options: list[QuizOption] = Field(default_factory=list)
    expected_answer: Identifier
    accepted_answers: list[str] = Field(default_factory=list)
    rubric: str = ""
    rubric_criteria: list[RubricCriterion] = Field(default_factory=list)
    explanation: Identifier
    distractor_misconceptions: dict[str, DistractorDiagnosis] = Field(
        default_factory=dict
    )


def _validate_distractors(quiz: QuizContract) -> None:
    mapping = quiz.distractor_misconceptions
    wrong_keys = {o.key for o in quiz.options if o.key != quiz.expected_answer}
    if set(mapping) != wrong_keys:
        raise ValueError("distractor_misconceptions 必须且仅覆盖所有错误选项键")
    visible = [
        *(o.text for o in quiz.options),
        quiz.explanation,
        *(c.description for c in quiz.rubric_criteria),
        *(c.id for c in quiz.rubric_criteria),
    ]
    if any("distractor_misconceptions" in text.casefold() for text in visible):
        raise ValueError("公开内容不得包含内部诊断字段名")
    for diag in mapping.values():
        if _contains_private_text(quiz, diag.diagnosis) or _contains_private_text(
            quiz, diag.misconception_tag
        ):
            raise ValueError("干扰项诊断和标签不得透露答案、选项正误、量规或解析")
        if any(
            len(other.misconception_tag) >= 4
            and other.misconception_tag in diag.diagnosis
            for other in mapping.values()
            if other.misconception_tag != diag.misconception_tag
        ):
            raise ValueError("诊断不得包含其他选项的误解标签")
        for text in visible:
            if diag.diagnosis in text or (
                len(diag.misconception_tag) >= 4 and diag.misconception_tag in text
            ):
                raise ValueError("选项、解析或评分要点不得照抄干扰项诊断或误解标签")


def validate_quiz(quiz: QuizContract) -> None:
    if not quiz.prompt_md.strip() or not quiz.expected_answer.strip():
        raise ValueError("题干与标准答案不能为空")
    if (
        quiz.question_type != QuestionType.SINGLE_CHOICE
        and quiz.distractor_misconceptions
    ):
        raise ValueError("非单选题不能包含干扰项错因映射")
    criteria = quiz.rubric_criteria
    if len(criteria) > 6 or len({c.id for c in criteria}) != len(criteria):
        raise ValueError("评分要点最多六条，标识必须唯一")
    if any(not c.description.strip() or c.weight <= 0 for c in criteria):
        raise ValueError("评分要点描述不能为空，权重须为正数")
    if quiz.question_type == QuestionType.SHORT_ANSWER and len(criteria) < 2:
        raise ValueError("简答题至少需要两条 rubric_criteria 评分要点")
    if quiz.question_type == QuestionType.SINGLE_CHOICE:
        keys = {o.key.casefold() for o in quiz.options}
        texts = {o.text.strip().casefold() for o in quiz.options}
        if (
            len(keys) < 2
            or len(keys) != len(quiz.options)
            or len(texts) != len(quiz.options)
            or "" in texts
            or quiz.expected_answer not in {o.key for o in quiz.options}
        ):
            raise ValueError("单选题需要至少两个互异非空选项，标准答案必须是有效选项键")
        if any(
            not re.fullmatch("[A-Za-z]", o.key)
            or re.search(
                r"[✅✓✔❌✗✘]|[（(【\[]\s*(?:正确|错误|误区|错因)\s*[)）】\]]|干扰项",
                o.text,
            )
            for o in quiz.options
        ):
            raise ValueError("请使用单个字母作为选项键且不标记正误")
        if any(
            c.description in option.text for c in criteria for option in quiz.options
        ):
            raise ValueError("选项不得包含评分要点原文")
        correct = next(o for o in quiz.options if o.key == quiz.expected_answer)
        if any(
            a.strip().casefold()
            not in {correct.key.casefold(), correct.text.strip().casefold()}
            for a in quiz.accepted_answers
        ):
            raise ValueError("单选题只能有一个正确选项")
        _validate_distractors(quiz)
        # An option text such as "B" must not shadow another option's key.
        for option in quiz.options:
            if any(
                deterministic_grade(quiz, answer) is None
                for answer in (option.key, option.text)
            ):
                raise ValueError("选项键和选项全文必须能唯一确定作答")
    elif quiz.question_type in (QuestionType.NUMERIC, QuestionType.SHORT_ANSWER):
        if quiz.options:
            raise ValueError("非单选题不能带选项")
        if quiz.question_type == QuestionType.SHORT_ANSWER and not quiz.rubric.strip():
            raise ValueError("简答题必须包含评分标准")
    else:
        raise ValueError("随堂练习题型非法")
    if quiz.question_type != QuestionType.SHORT_ANSWER:
        check = deterministic_grade(quiz, quiz.expected_answer)
        if check is None or check.verdict != Verdict.CORRECT:
            raise ValueError("标准答案无法确定性判定")
    _safe_hint(quiz, quiz.prompt_md)
    if re.search(
        r"(?:参考答案|标准答案|正确答案|答案解析)\s*(?:是|为|[:：])", quiz.prompt_md
    ):
        raise ValueError("题干不能包含答案或解析")


def execution_messages(
    decision: PublicDecisionSummary,
    profile: LearnerProfile,
    constraints: PolicyConstraints,
    context: dict,
    *,
    mode: str = "teach",
    override_guidance: str | None = None,
    diagnosis_shown: bool = False,
):
    if decision.action not in constraints.allowed_actions:
        raise ValueError("Action outside guardrail")
    instruction = {
        "clarify": prompts.CLARIFY,
        "redirect": prompts.REDIRECT,
    }.get(mode, prompts.ACTIONS[decision.action])
    if diagnosis_shown:
        instruction += (
            "\n系统已在正文前展示本次复述诊断。不要重述学生观点、复判、致谢或夸赞。"
            "直接接续下一步，避免重复 last_feedback 中已讲过的内容。"
        )
        if decision.action == A.FEYNMAN_RETELL:
            instruction += (
                "只用一句追问让学生自己补上缺失的因果环节，不再解释错因或给出答案。"
            )
        elif decision.action == A.EXPLAIN_CONCEPT:
            instruction += "用两三句直接展示一个新的例子、边界条件或验证方法，不加标题和前情回顾，不把拓展说成学生答错或遗漏。"
    elif mode == "teach" and (context.get("last_feedback") or {}).get("verdict") in (
        "incorrect",
        "partial",
    ):
        instruction += "\n学生上一轮作答存在错误或遗漏，严禁空洞夸赞或附和错误前提，须温和而明确地直指具体偏差后再引导。"
    if profile.micro_plan:
        instruction += "\nmicro_plan 仅供参考，只执行本轮指定动作，遵守 mandatory_guidance，不提前执行后续步骤。"
    if decision.visual_mode != VisualMode.NONE:
        instruction += (
            "\n系统将在正文后另行渲染视觉组件。正文只用 2–4 句介绍核心关系和观察重点，"
            "禁止输出代码、模拟界面、实验步骤或表格。"
        )
    if override_guidance:
        instruction += "\n" + override_guidance
        if decision.action == A.POP_QUIZ:
            instruction += "\n过渡语只放在 prompt_md 开头，仍只输出规定的 JSON。"
    if mode == "teach" and decision.action == A.FEYNMAN_RETELL:
        # A recall prompt needs the topic and latest learner input, not prior worked solutions.
        point = context.get("knowledge_point", {})
        # A reviewed answer is already represented by last_feedback. Re-sending the
        # student's claim can trigger a second correction instead of a follow-up.
        recent = [] if diagnosis_shown else context.get("messages", [])
        if recent and recent[-1]["role"] == "user":
            instruction += "若学生主动坚持错误前提，先用一句话指出该前提不成立，保留理由让学生推导。"
        context = {
            "knowledge_point": {
                k: point[k] for k in ("id", "name", "type", "summary") if k in point
            },
            "messages": [m for m in recent[-1:] if m["role"] == "user"],
            "last_feedback": context.get("last_feedback"),
        }
    payload = {
        **context,
        **profile.model_dump(mode="json"),
        "scaffolding_level": decision.scaffolding_level,
        "target_difficulty": decision.target_difficulty,
        "visual_mode": decision.visual_mode,
        "mandatory_guidance": constraints.mandatory_guidance,
    }
    if decision.action == A.POP_QUIZ:
        payload["assessment_kind"] = quiz_kind(decision, constraints)
    else:
        payload.pop("quiz_targeting", None)
    return [
        {"role": "system", "content": prompts.BASE + "\n" + instruction},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def quiz_kind(decision, constraints):
    if constraints.assessment_kind:
        return constraints.assessment_kind
    return (
        AssessmentKind.TRANSFER
        if decision.target_difficulty == "hard"
        else AssessmentKind.APPLICATION
    )


async def generate_quiz(
    client: LLMClient,
    messages,
    decision: PublicDecisionSummary,
    constraints: PolicyConstraints,
    message_id: str,
) -> QuizContract:
    identity = {
        "quiz_id": str(uuid4()),
        "message_id": message_id,
        "kp_id": decision.kp_id,
        "assessment_kind": quiz_kind(decision, constraints),
    }

    def validate(draft: QuizDraft):
        validate_quiz(QuizContract(**identity, **draft.model_dump()))

    draft, _ = await client.complete_json(
        messages,
        QuizDraft,
        LLMCallOptions(max_tokens=1536, json_mode=True),
        domain_validator=validate,
    )
    return QuizContract(**identity, **draft.model_dump())


def stream_action(client: LLMClient, messages):
    return client.stream_text(
        messages, LLMCallOptions(temperature=0.4, max_tokens=2048)
    )


def conversation_contract(
    action: A, kp, content: str, message_id: str
) -> QuizContract | None:
    if action not in (A.DIAGNOSE_PROBE, A.FEYNMAN_RETELL):
        return None
    retell = action == A.FEYNMAN_RETELL
    return QuizContract(
        quiz_id=str(uuid4()),
        kp_id=kp.id,
        message_id=message_id,
        assessment_kind=AssessmentKind.FEYNMAN if retell else AssessmentKind.DIAGNOSTIC,
        question_type=QuestionType.FEYNMAN_RETELL
        if retell
        else QuestionType.DIAGNOSTIC_PROBE,
        prompt_md=content,
        expected_answer=kp.summary,
        rubric=kp.mastery_criteria,
    )
