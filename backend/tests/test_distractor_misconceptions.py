"""Private choice diagnoses, deterministic grading and the learning feedback loop."""

import json

import pytest
from pydantic import ValidationError
from test_analytics_and_export import download, sql, turn
from test_analytics_and_export import env as env  # noqa: PLC0414 - shared pytest fixture
from test_closed_loop_api import choice_quiz, numeric_quiz
from test_episodic_memory_fts5 import FakeEmbedder
from test_remediation_stack import chain, save
from test_rubric_criteria_and_targeting import criteria, issue, submit

from app.domain.grading import deterministic_grade
from app.domain.models import (
    DistractorDiagnosis,
    QuizCardPublic,
    QuizContract,
    _QuizFields,
)
from app.domain.models import TeachingAction as A
from app.engine.executor import validate_quiz
from app.engine.memory_compressor import _PRIVATE
from app.storage import migrations
from app.storage.course_repo import CourseRepository
from app.storage.database import connect_database
from app.storage.quiz_repo import read_quiz

FIELD = "distractor_misconceptions"
OTHER = {
    "misconception_tag": "移项方向混淆",
    "diagnosis": "请重新核对移项时的符号变化。",
}
HIT = choice_quiz()[FIELD]["B"]


def draft():
    data = choice_quiz(rubric_criteria=criteria(2))
    data["options"].append({"key": "C", "text": "移项时保持原符号"})
    data[FIELD]["C"] = OTHER.copy()
    return data


def contract(data):
    return QuizContract(quiz_id="q", kp_id="A", assessment_kind="application", **data)


async def test_v7_legacy_choice(monkeypatch):
    async with connect_database(":memory:") as db:
        with monkeypatch.context() as patch:
            patch.setattr(migrations, "_MIGRATIONS", migrations._MIGRATIONS[:7])
            assert await migrations.run_migrations(db) == 7
        course = await save(CourseRepository(":memory:", db), chain())
        await db.execute(
            """INSERT INTO quiz_interactions
            (id,session_id,path_id,kp_id,question_type,assessment_kind,prompt_md,expected_answer,options_json,created_at)
            VALUES ('old',?,?,'A','single_choice','application','旧题','A',?,'t')""",
            (
                course.session.id,
                course.mastery_path.id,
                json.dumps(choice_quiz()["options"]),
            ),
        )
        before = dict((await db.execute_fetchall("SELECT * FROM quiz_interactions"))[0])
        for _ in range(2):
            assert await migrations.run_migrations(db) == 9
        after = dict((await db.execute_fetchall("SELECT * FROM quiz_interactions"))[0])
        assert after == before | {
            "distractor_misconceptions_json": "{}",
            "hints_given_json": "[]",
        }
        quiz = (await read_quiz(db, "old")).quiz
        assert not quiz.distractor_misconceptions
        grade = deterministic_grade(quiz, "B")
        assert grade.verdict == "incorrect" and grade.feedback_md == ""
        assert grade.error_type is grade.misconception_tag is None


def test_private_projection_and_mapping():
    quiz = contract(draft())
    validate_quiz(quiz)
    assert quiz.distractor_misconceptions["C"].error_type == "structural"
    assert (
        FIELD not in _QuizFields.model_fields
        and FIELD not in QuizCardPublic.model_fields
    )
    assert _PRIVATE.search(FIELD.upper())
    for status in ("awaiting_input", "grading", "graded", "abandoned"):
        quiz.status = status
        card = quiz.to_public()
        assert FIELD not in card.model_dump()
        assert OTHER["misconception_tag"] not in card.model_dump_json()
    assert deterministic_grade(quiz, "c").feedback_md == OTHER["diagnosis"]


@pytest.mark.parametrize("keys", ["", "B", "ABC", "BCD", "bc"])
def test_exact_wrong_keys(keys):
    with pytest.raises(ValueError, match=FIELD):
        validate_quiz(contract(draft() | {FIELD: {k: OTHER for k in keys}}))


def test_non_choice_forbids_mapping():
    with pytest.raises(ValueError, match="非单选题"):
        validate_quiz(contract(numeric_quiz() | {FIELD: {"B": OTHER}}))


@pytest.mark.parametrize(
    "field,bad",
    [
        ("misconception_tag", " "),
        ("misconception_tag", "长" * 81),
        ("diagnosis", ""),
        ("diagnosis", "长" * 241),
        ("error_type", "other"),
    ],
)
def test_diagnosis_contract(field, bad):
    with pytest.raises(ValidationError):
        DistractorDiagnosis(**(OTHER | {field: bad}))


@pytest.mark.parametrize(
    "text",
    [
        "答案是 A",
        "正确选项为Ａ",
        "保持等式两边同增同减",
        "SECRET_RUBRIC_ONLY_SERVER",
        "SECRET_EXPLANATION_AFTER_GRADE",
        "POINT_1",
        "C是错误的",
        "rubric",
        FIELD,
    ],
)
def test_secret_in_diagnosis_or_tag(text):
    for field in ("misconception_tag", "diagnosis"):
        data = draft()
        data[FIELD]["B"][field] = text
        with pytest.raises(ValueError):
            validate_quiz(contract(data))


@pytest.mark.parametrize(
    "mark",
    [
        "（误区）",
        "(错误)",
        "（错误）",
        "(误区)",
        "干扰项",
        "✅",
        HIT["misconception_tag"],
    ],
)
def test_no_option_markers(mark):
    data = draft()
    data["options"][1]["text"] += mark
    with pytest.raises(ValueError):
        validate_quiz(contract(data))


@pytest.mark.parametrize("answer", ["B", "b", choice_quiz()["options"][1]["text"], "A"])
async def test_tier_one_no_review(env, answer):
    qid = await issue(env, draft())
    quiz = await env.app.state.quiz_repo.get_quiz(qid)
    grade = deterministic_grade(quiz, answer)
    calls = len(env.fake.json_calls)
    result = await submit(env, qid, answer)
    assert len(env.fake.json_calls) == calls
    card = result["quiz"]
    assert FIELD not in card and "misconception_tag" not in card
    assert all(text not in str(result) for text in OTHER.values())
    assert card["criteria_results"] == grade.model_dump()["criteria_results"]
    if answer == "A":
        assert card["verdict"] == "correct" and card["feedback_md"] == ""
        assert grade.misconception_tag is card["error_type"] is None
        assert not result["kp_state"]["active_misconceptions"]
        assert not sql(env, "SELECT * FROM memory_entries")
    else:
        assert (
            card["verdict"] == "incorrect" and card["error_type"] == HIT["error_type"]
        )
        assert grade.misconception_tag == HIT["misconception_tag"]
        assert card["feedback_md"] == HIT["diagnosis"]
        assert [r["status"] for r in card["criteria_results"]] == ["missed", "missed"]


def test_no_indirect_exposure_or_ambiguous_label():
    data = draft()
    data[FIELD]["B"]["diagnosis"] = OTHER["misconception_tag"]
    with pytest.raises(ValueError, match="其他选项"):
        validate_quiz(contract(data))
    with pytest.raises(ValueError, match="公开内容"):
        validate_quiz(contract(draft() | {"explanation": FIELD}))
    data = draft()
    data["options"][2]["text"] = "B"
    with pytest.raises(ValueError, match="唯一"):
        validate_quiz(contract(data))


async def test_private_boundaries_and_assisted_miss(env):
    await turn(env, A.EXPLAIN_CONCEPT)
    env.fake.json_calls.clear()
    env.fake.json_outputs = [choice_quiz(distractor_misconceptions={}), draft()]
    events = await turn(env, A.POP_QUIZ)
    assert len(env.fake.json_calls) == 2
    card = events[2][1]["quiz"]
    assert card.get("error_type") is card.get("feedback_md") is None
    qid = card["quiz_id"]
    before = await env.client.get(env.base + "/messages")
    env.fake.json_outputs = [
        {"hint_text": OTHER["diagnosis"]},
        {"hint_text": "想想两侧变化的关系。"},
    ]
    hint = await env.client.post(f"/api/v1/quizzes/{qid}/hint")
    assert hint.json()["hint_text"] == "想想两侧变化的关系。"
    for content in (
        str(events),
        before.text,
        str(env.fake.json_calls[-2]["messages"]),
        hint.text,
    ):
        for token in (
            FIELD,
            HIT["misconception_tag"],
            HIT["diagnosis"],
            *OTHER.values(),
        ):
            assert token not in content
    calls = len(env.fake.json_calls)
    result = await submit(env, qid, "B")
    assert len(env.fake.json_calls) == calls
    state = result["kp_state"]
    assert state["independent_attempts"] == state["mastery_score"] == 0
    assert state["assisted_attempts"] == 1 and state["retention"] is None
    assert state["active_misconceptions"][0]["tag"] == HIT["misconception_tag"]
    assert result["quiz"]["feedback_md"] == HIT["diagnosis"]
    after = await env.client.get(env.base + "/messages")
    for response in (after, await download(env, "json"), await download(env, "csv")):
        assert FIELD not in response.text
        assert all(token not in response.text for token in OTHER.values())


async def test_memory_targeting_recurrence_and_replay(env, monkeypatch):
    services = env.app.state
    fake = FakeEmbedder(services.quiz_repo.db, monkeypatch)
    services.evaluator.embedder = fake
    qid = await issue(env, draft())
    old = [
        {
            "id": str(i),
            "tag": str(i),
            "description": "旧记录",
            "detected_at": "2020-01-01",
        }
        for i in range(3)
    ]
    sql(
        env,
        "UPDATE kp_states SET active_misconceptions_json=? WHERE kp_id='kp_1'",
        json.dumps(old),
    )
    result = await submit(env, qid, "B")
    assert result == await submit(env, qid, "B")
    assert len(fake.calls) == 1 and not fake.calls[0][1]
    assert HIT["diagnosis"] in fake.calls[0][0][0]
    assert sql(
        env, "SELECT tag, content, embedding_dim, reoccurred_count FROM memory_entries"
    ) == [(HIT["misconception_tag"], HIT["diagnosis"], 2, 1)]
    assert sql(
        env,
        """SELECT json_extract(payload_json,'$.error_type') FROM learning_evidence
        WHERE evidence_type='evaluation_record'""",
    ) == [("application",)]
    analytics = (await env.client.get(env.analytics)).json()
    assert analytics["learner_diagnostics"]["error_distribution"] == {"application": 1}
    assert (await env.client.get("/api/v1/learner-profile")).json()[
        "error_distribution"
    ] == {"application": 1}
    ctx = await services.memory_service.build_turn_context(env.sid, env.pid, "kp_1")
    targets = ctx.executor_context["quiz_targeting"]
    assert targets["recent_error_type"] == "application"
    assert targets["active_misconceptions"][0] == {
        "tag": HIT["misconception_tag"],
        "description": HIT["diagnosis"],
    }
    env.fake.json_outputs = [draft()]
    events = await turn(env, A.POP_QUIZ)
    assert (
        json.loads(env.fake.json_calls[-1]["messages"][-1]["content"])["quiz_targeting"]
        == targets
    )
    await submit(env, events[2][1]["quiz"]["quiz_id"], "B", "another")
    assert sql(env, "SELECT reoccurred_count FROM memory_entries") == [(2,)]


async def test_corrupt_stored_diagnosis_is_scrubbed(env):
    qid = await issue(env, draft())
    bad = {
        "B": {"misconception_tag": "答案是 A", "diagnosis": "SECRET_RUBRIC_ONLY_SERVER"}
    }
    sql(
        env,
        "UPDATE quiz_interactions SET distractor_misconceptions_json=? WHERE id=?",
        json.dumps(bad),
        qid,
    )
    result = await submit(env, qid, "B")
    assert result["quiz"]["feedback_md"] == ""
    assert not result["kp_state"]["active_misconceptions"]
    assert not sql(env, "SELECT * FROM memory_entries")
