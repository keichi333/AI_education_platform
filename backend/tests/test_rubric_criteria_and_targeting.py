"""Offline migration, public projections and targeted assessment loop."""

import json

import pytest
from pydantic import ValidationError
from test_analytics_and_export import download, sql, turn
from test_analytics_and_export import env as env  # noqa: PLC0414 - shared pytest fixture
from test_closed_loop_api import choice_quiz, post_turn, review_json
from test_remediation_stack import chain, save

from app.domain.grading import deterministic_grade
from app.domain.models import CriterionResult, QuizContract
from app.domain.models import TeachingAction as A
from app.engine.evaluator import _normalize_criteria_results, _safe_hint
from app.engine.executor import validate_quiz
from app.storage import migrations
from app.storage.course_repo import CourseRepository
from app.storage.database import connect_database
from app.storage.quiz_repo import read_quiz


def criteria(n=3, prefix="POINT"):
    return [
        {"id": f"c{i}", "description": f"{prefix}_{i}", "weight": float(i)}
        for i in range(1, n + 1)
    ]


def short_answer():
    return {
        "question_type": "short_answer",
        "prompt_md": "解释作者如何用证据支持结论。",
        "expected_answer": "PRIVATE_KEY",
        "rubric": "PRIVATE_RUBRIC",
        "explanation": "判后解析",
        "rubric_criteria": criteria(),
    }


def contract(**fields):
    return QuizContract(
        quiz_id="q",
        kp_id="k",
        assessment_kind="application",
        **(short_answer() | fields),
    )


async def test_upgrade_v4_existing_quiz(monkeypatch):
    async with connect_database(":memory:") as db:
        with monkeypatch.context() as patch:
            patch.setattr(migrations, "_MIGRATIONS", migrations._MIGRATIONS[:4])
            assert await migrations.run_migrations(db) == 4
        data = await save(CourseRepository(":memory:", db), chain())
        await db.execute(
            """INSERT INTO quiz_interactions
            (id,session_id,path_id,kp_id,question_type,assessment_kind,prompt_md,expected_answer,rubric,created_at)
            VALUES ('legacy',?,?,'A','short_answer','application','题干','旧答案','旧量规','t')""",
            (data.session.id, data.mastery_path.id),
        )
        before = dict((await db.execute_fetchall("SELECT * FROM quiz_interactions"))[0])
        assert await migrations.run_migrations(db) == 9
        assert await migrations.run_migrations(db) == 9
        after = dict((await db.execute_fetchall("SELECT * FROM quiz_interactions"))[0])
        assert after == before | {
            "rubric_criteria_json": "[]",
            "criteria_results_json": "[]",
            "distractor_misconceptions_json": "{}",
            "hints_given_json": "[]",
        }
        q = (await read_quiz(db, "legacy")).quiz
        assert (
            q.expected_answer == "旧答案"
            and not q.rubric_criteria
            and not q.criteria_results
        )


@pytest.mark.parametrize("status", ["awaiting_input", "grading", "abandoned", "graded"])
def test_private_projection(status):
    result = CriterionResult(id="c1", description="POINT_1", status="met")
    q = contract(status=status, criteria_results=[result])
    card = q.to_public()
    assert card.criteria_results == ([result] if status == "graded" else [])
    assert (
        not {"rubric_criteria", "rubric", "expected_answer"} & card.model_dump().keys()
    )
    assert q.criteria_results == [result]


@pytest.mark.parametrize(
    "items",
    [
        [],
        criteria(1),
        criteria(7),
        criteria(1) * 2,
        [*criteria(1), {"id": "c2", "description": "  "}],
        [*criteria(1), {"id": "c2", "description": "x", "weight": 0}],
    ],
)
def test_invalid_short_answer(items):
    with pytest.raises((ValidationError, ValueError)):
        validate_quiz(contract(rubric_criteria=items))


@pytest.mark.parametrize(
    "private", ["PRIVATE_KEY", "PRIVATE_RUBRIC", "POINT_2", "**POI**NT_1"]
)
def test_private_hint(private):
    with pytest.raises(ValueError):
        _safe_hint(contract(), f"考虑 {private}")


@pytest.mark.parametrize(
    "verdict,fallback",
    [("correct", "met"), ("partial", "missed"), ("incorrect", "missed")],
)
def test_normalize(verdict, fallback):
    q = contract()
    raw = [
        CriterionResult(id=i, description="伪造描述", status=s, note=n)
        for i, s, n in [
            ("other", "met", "忽略"),
            ("c2", "partial", "PRIVATE_KEY"),
            ("c2", "met", "重复"),
            ("c1", "met", "表述清楚"),
        ]
    ]
    aligned = _normalize_criteria_results(q.rubric_criteria, raw, verdict, quiz=q)
    assert [r.description for r in aligned] == ["POINT_1", "POINT_2", "POINT_3"]
    assert [r.status for r in aligned] == ["met", "partial", fallback]
    assert [r.note for r in aligned] == ["表述清楚", "", ""]
    assert not _normalize_criteria_results(q.rubric_criteria, raw, "ungraded", quiz=q)


async def issue(env, draft):
    await turn(env, A.EXPLAIN_CONCEPT)
    env.fake.json_outputs = [draft]
    events = await turn(env, A.POP_QUIZ)
    assert "rubric_criteria" not in str(events) and "POINT_" not in str(events)
    card = events[2][1]["quiz"]
    assert card["criteria_results"] == []
    return card["quiz_id"]


async def submit(env, qid, answer, request="first"):
    response = await env.client.post(
        f"/api/v1/quizzes/{qid}/submit", json={"request_id": request, "answer": answer}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def assert_exports_safe(env):
    for fmt in ("csv", "json"):
        response = await download(env, fmt)
        for private in (
            "POINT_",
            "PRIVATE_",
            "rubric_criteria",
            "criteria_results",
            "expected_answer",
            "SECRET_RUBRIC",
        ):
            assert private not in response.text


async def test_pending_api_and_memory(env):
    qid = await issue(env, short_answer())
    repo = env.app.state.quiz_repo
    q = await repo.get_quiz(qid)
    assert [c.model_dump() for c in q.rubric_criteria] == criteria()
    for status in ("awaiting_input", "grading"):
        if status == "grading":
            claim = await repo.claim_for_grading(qid, "hold")
        for url in (f"/api/v1/paths/{env.pid}", env.base + "/messages"):
            response = await env.client.get(url)
            assert response.status_code == 200
            assert not any(
                s in response.text for s in ("rubric_criteria", "PRIVATE_", "POINT_")
            )
            card = response.json()["active_quiz"]
            assert card["status"] == status and card["criteria_results"] == []
        ctx = await env.app.state.memory_service.build_turn_context(
            env.sid, env.pid, "kp_1"
        )
        assert not any(
            token in str(ctx)
            for token in (
                "POINT_",
                "PRIVATE_KEY",
                "PRIVATE_RUBRIC",
                "rubric_criteria",
                "expected_answer",
            )
        )
        await assert_exports_safe(env)
    await repo.release_claim(claim)
    env.fake.json_outputs = [{"hint_text": "POINT_2"}, {"hint_text": "先梳理材料。"}]
    response = await env.client.post(f"/api/v1/quizzes/{qid}/hint")
    assert response.json()["hint_text"] == "先梳理材料。"
    assert "rubric_criteria" not in str(env.fake.json_calls[-2]["messages"])


@pytest.mark.parametrize("answer,status", [("A", "met"), ("B", "missed")])
async def test_tier_one(env, answer, status):
    qid = await issue(env, choice_quiz(rubric_criteria=criteria(2)))
    q = await env.app.state.quiz_repo.get_quiz(qid)
    expected = deterministic_grade(q, answer)
    assert [r.status for r in expected.criteria_results] == [status, status]
    calls = len(env.fake.json_calls)
    result = await submit(env, qid, answer)
    assert (
        result["quiz"]["criteria_results"] == expected.model_dump()["criteria_results"]
    )
    assert len(env.fake.json_calls) == calls


async def test_tier_two_targeted_followup_and_replay(env):
    qid = await issue(env, short_answer())
    env.fake.json_outputs = [
        review_json(
            verdict="partial",
            feedback="区分论据和结论。",
            error_type="structural",
            misconception_tag="混淆论据",
        )
        | {
            "criteria_results": [
                {
                    "id": "c2",
                    "description": "伪造描述",
                    "status": "partial",
                    "note": "PRIVATE_RUBRIC",
                },
                {"id": "c1", "status": "met", "note": "定位准确"},
                {"id": "fake", "status": "met", "note": "伪造"},
                {"id": "c3", "status": "missed", "note": "PRIVATE_KEY"},
            ]
        }
    ]
    result = await submit(env, qid, "我的说明")
    body = json.loads(env.fake.json_calls[-1]["messages"][-1]["content"])
    assert body["rubric_criteria"] == criteria()
    results = result["quiz"]["criteria_results"]
    assert [r["status"] for r in results] == ["met", "partial", "missed"]
    assert [r["note"] for r in results] == ["定位准确", "", ""]
    assert [r["description"] for r in results] == ["POINT_1", "POINT_2", "POINT_3"]
    assert "rubric_criteria" not in str(result) and "PRIVATE_" not in str(result)
    saved = sql(
        env, "SELECT criteria_results_json FROM quiz_interactions WHERE id=?", qid
    )
    assert json.loads(saved[0][0]) == results
    assert await submit(env, qid, "另一次作答", "second") == result
    messages = (await env.client.get(env.base + "/messages")).json()
    assert messages["messages"][-1]["blocks"][0]["payload"] == result["quiz"]
    request = sql(
        env, "SELECT request_id FROM teaching_turns ORDER BY rowid DESC LIMIT 1"
    )[0][0]
    _, events = await post_turn(
        env.client, env.sid, request_id=request, action_hint=A.POP_QUIZ
    )
    assert events[2][1]["quiz"] == result["quiz"]
    evidence = sql(
        env,
        "SELECT payload_json FROM learning_evidence WHERE evidence_type='evaluation_record'",
    )
    assert len(evidence) == 1 and "POINT_" not in str(evidence)
    counts = json.loads(evidence[0][0])
    assert counts["criteria_met_count"] == 1 and counts["criteria_total_count"] == 3
    await assert_exports_safe(env)

    env.fake.json_outputs = [choice_quiz(rubric_criteria=criteria(2, "PENDING"))]
    await turn(env, A.POP_QUIZ)
    payload = json.loads(env.fake.json_calls[-1]["messages"][-1]["content"])
    targeting = {
        "active_misconceptions": [
            {"tag": "混淆论据", "description": "区分论据和结论。"}
        ],
        "recent_error_type": "structural",
        "recent_missed_criteria": ["POINT_2", "POINT_3"],
    }
    assert payload["quiz_targeting"] == targeting
    memory = env.app.state.memory_service
    ctx = await memory.build_turn_context(env.sid, env.pid, "kp_1")
    assert ctx.executor_context["quiz_targeting"] == targeting
    assert "PENDING" not in str(ctx) and "POINT_1" not in str(ctx)
    assert "quiz_targeting" not in ctx.planner_summary
    other = await memory.build_turn_context(env.sid, env.pid, "kp_2")
    assert not other.executor_context["quiz_targeting"]["recent_missed_criteria"]
    assert (
        "quiz_targeting"
        not in (
            await memory.build_turn_context(env.sid, env.pid, "kp_1", "side")
        ).executor_context
    )


async def test_retry_and_targeting_limits(env):
    await turn(env, A.EXPLAIN_CONCEPT)
    env.fake.json_calls.clear()
    env.fake.json_outputs = [
        short_answer() | {"rubric_criteria": criteria(1)},
        short_answer() | {"rubric_criteria": criteria(6)},
    ]
    events = await turn(env, A.POP_QUIZ)
    assert len(env.fake.json_calls) == 2
    qid = events[2][1]["quiz"]["quiz_id"]
    env.fake.json_outputs = [review_json(verdict="incorrect", error_type="application")]
    result = await submit(env, qid, "未能完成")
    assert [r["status"] for r in result["quiz"]["criteria_results"]] == ["missed"] * 6
    misconceptions = [
        {
            "id": str(i),
            "tag": f"tag{i}",
            "description": f"text{i}",
            "detected_at": "t",
            "resolved": i == 0,
        }
        for i in range(5)
    ]
    sql(
        env,
        "UPDATE kp_states SET active_misconceptions_json=? WHERE kp_id='kp_1'",
        json.dumps(misconceptions),
    )
    memory = env.app.state.memory_service
    ctx = await memory.build_turn_context(env.sid, env.pid, "kp_1")
    targets = ctx.executor_context["quiz_targeting"]
    assert targets["recent_missed_criteria"] == [f"POINT_{i}" for i in range(1, 5)]
    assert [m["tag"] for m in targets["active_misconceptions"]] == [
        "tag1",
        "tag2",
        "tag3",
    ]
    env.fake.json_outputs = [choice_quiz(rubric_criteria=criteria(2, "NEW"))]
    follow = await turn(env, A.POP_QUIZ)
    await submit(env, follow[2][1]["quiz"]["quiz_id"], "A")
    latest = (
        await memory.build_turn_context(env.sid, env.pid, "kp_1")
    ).executor_context["quiz_targeting"]
    assert latest["recent_error_type"] == "application"
    assert latest["recent_missed_criteria"] == []
