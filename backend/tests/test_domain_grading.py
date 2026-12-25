import pytest
from pydantic import ValidationError

from app.domain.grading import deterministic_grade
from app.domain.models import ContentBlockEnvelope, QuizContract, QuizOption


def quiz(kind="single_choice", key="A", **kwargs):
    return QuizContract(
        quiz_id="q",
        kp_id="k",
        assessment_kind="application",
        question_type=kind,
        prompt_md="prompt",
        expected_answer=key,
        rubric="secret",
        explanation="analysis",
        options=[QuizOption(key="A", text="正数"), QuizOption(key="B", text="负数")]
        if kind == "single_choice"
        else [],
        **kwargs,
    )


@pytest.mark.parametrize("status", ["awaiting_input", "grading", "abandoned", "graded"])
def test_public_projection(status):
    private = quiz(
        status=status,
        verdict="correct",
        feedback_md="private",
        accepted_answers=["hidden"],
    )
    data = private.to_public().model_dump(mode="json")
    assert not {"expected_answer", "rubric", "accepted_answers"} & data.keys()
    assert data["explanation"] == ("analysis" if status == "graded" else None)
    assert data["verdict"] == ("correct" if status == "graded" else None)
    assert data["feedback_md"] == ("private" if status == "graded" else None)
    ContentBlockEnvelope(block_id="q", type="quiz_card", payload=data)
    with pytest.raises(ValidationError):
        ContentBlockEnvelope(
            block_id="q", type="quiz_card", payload=private.model_dump()
        )


@pytest.mark.parametrize("answer", ["A", "a.", "选A", "（Ａ）", "  正数  "])
def test_choice(answer):
    assert deterministic_grade(quiz(), answer).verdict == "correct"
    assert deterministic_grade(quiz(key="负数"), answer).verdict == "incorrect"


@pytest.mark.parametrize("answer", ["A或B", "A B", "选C", "", "A，可能是B"])
def test_uncertain_choice(answer):
    assert deterministic_grade(quiz(), answer) is None


@pytest.mark.parametrize(
    "key,answer,correct",
    [
        ("1/2", "50%", True),
        ("0.50", " 1 / 2 ", True),
        ("0.5", "5e-1", True),
        ("1/3", "0.3333333", True),
        ("1/3", "0.33", False),
        ("−3.5", "-3.5", True),
        ("5 kg", "5千克", True),
        ("2 m²", "2 平方米", True),
        ("0", "1e-10", True),
        ("1000000", "1000000.1", True),
        ("50%", "50", False),
        ("1", "-1", False),
    ],
)
def test_numeric(key, answer, correct):
    grade = deterministic_grade(quiz("numeric", key), answer)
    assert grade.verdict == ("correct" if correct else "incorrect")


@pytest.mark.parametrize(
    "answer",
    ["NaN", "inf", "1/0", "1 或 2", "约1", "1 2", "", "1 kg", "1e99999", "2+3"],
)
def test_uncertain_numbers(answer):
    assert deterministic_grade(quiz("numeric", "1"), answer) is None


@pytest.mark.parametrize("kind", ["short_answer", "feynman_retell", "diagnostic_probe"])
def test_open_answers(kind):
    assert deterministic_grade(quiz(kind), "A") is None


def test_powers_are_not_digits():
    assert deterministic_grade(quiz("numeric", "23"), "2³") is None
    assert deterministic_grade(quiz("numeric", "0.5"), "５０％").verdict == "correct"


def test_alternate_keys_and_conflicting_options():
    contract = quiz("numeric", "1 m", accepted_answers=["100 cm"])
    assert deterministic_grade(contract, "100厘米").verdict == "correct"
    assert deterministic_grade(contract, "100 kg") is None
    ambiguous = quiz()
    ambiguous.options[1].text = "A"
    assert deterministic_grade(ambiguous, "A") is None
