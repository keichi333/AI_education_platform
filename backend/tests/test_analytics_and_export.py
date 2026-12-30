import codecs
import csv
import io
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from test_branches_and_telemetry import SUMMARY, ask, branch
from test_closed_loop_api import (
    choice_quiz,
    create_env,
    ingest_course,
    post_turn,
    review_json,
    two_kp_dag,
)
from test_feynman_dual_diagram import diagram
from test_visuals_and_planner_v2 import STEP, plan

from app.domain.models import SessionAnalyticsPublic
from app.domain.models import TeachingAction as A
from app.storage import analytics_repo

COLUMNS = [
    "seq",
    "turn_id",
    "thread_id",
    "kp_id",
    "kp_name",
    "intent",
    "action",
    "decision_source",
    "student_intent",
    "visual_mode",
    "target_difficulty",
    "scaffolding_level",
    "first_token_ms",
    "total_duration_ms",
    "llm_call_count",
    "retry_count",
    "status",
    "created_at",
]


def sql(env, query, *params):
    with closing(sqlite3.connect(env.db_path)) as db, db:
        return db.execute(query, params).fetchall()


@pytest.fixture
async def env():
    async with create_env() as e:
        e.fake.json_outputs = [two_kp_dag("等式")]
        course = await ingest_course(
            e.client, raw_text="内部教材标记_PRIVATE_SOURCE，全篇内容仅服务端可读。"
        )
        e.sid = course["session"]["id"]
        e.pid = course["mastery_path"]["id"]
        e.base = f"/api/v1/sessions/{e.sid}"
        e.analytics = e.base + "/analytics"
        e.export = e.base + "/export"
        yield e


async def get_analytics(env):
    response = await env.client.get(env.analytics)
    assert response.status_code == 200, response.text
    return response.json()


async def download(env, fmt):
    response = await env.client.get(env.export, params={"format": fmt})
    assert response.status_code == 200
    assert (
        response.headers["content-disposition"]
        == f'attachment; filename="tutor-session-{env.sid[:8]}.{fmt}"'
    )
    assert response.headers["cache-control"] == "no-store"
    if fmt == "csv":
        assert response.headers["content-type"].startswith("text/csv")
        assert response.content.startswith(codecs.BOM_UTF8)
    else:
        assert response.headers["content-type"] == "application/json"
    return response


def table(response):
    reader = csv.DictReader(
        io.StringIO(response.content.decode("utf-8-sig"), newline="")
    )
    assert reader.fieldnames == COLUMNS
    return list(reader)


async def turn(env, action=None, content=None):
    _, events = await post_turn(
        env.client,
        env.sid,
        request_id=str(uuid4()),
        intent="message" if content else "continue",
        content=content,
        action_hint=action,
    )
    assert events[-1][0] == "done", events[-1]
    return events


async def quiz(env, answer, assisted=False):
    env.fake.json_outputs = [choice_quiz()]
    events = await turn(env, A.POP_QUIZ)
    qid = events[2][1]["quiz"]["quiz_id"]
    url = f"/api/v1/quizzes/{qid}"
    if assisted:
        env.fake.json_outputs = [{"hint_text": "先比较两侧变化。"}]
        assert (await env.client.post(url + "/hint")).status_code == 200
    for _ in range(2):
        r = await env.client.post(
            url + "/submit", json={"request_id": str(uuid4()), "answer": answer}
        )
        assert r.status_code == 200, r.text


async def test_empty_session_and_exports(env):
    body = await get_analytics(env)
    assert body["session_id"] == env.sid and body["path_id"] == env.pid
    assert body["learner_level"] == "beginner" and body["path_progress_pct"] == 0
    for key, value in body["summary"].items():
        if key.startswith("median_"):
            assert value is None
        else:
            assert value == 0
    assert body["turn_timeline"] == [] and not any(body["distributions"].values())
    assert len(body["kp_snapshots"]) == 2
    assert all(
        k["retrievability"] is None and not k["is_due"] for k in body["kp_snapshots"]
    )
    package = (await download(env, "json")).json()
    assert set(package) == {
        "schema_version",
        "exported_at",
        "course_meta",
        "analytics",
        "evidence_timeline",
    }
    assert package["schema_version"] == "3.0"
    assert datetime.fromisoformat(package["exported_at"]).tzinfo == UTC
    assert package["course_meta"]["title"] == body["course_title"]
    assert package["analytics"] == body and not package["evidence_timeline"]
    assert table(await download(env, "csv")) == []
    assert not env.fake.stream_calls and len(env.fake.json_calls) == 1


@pytest.mark.parametrize(
    ("action", "content", "expected"),
    [
        (A.POP_QUIZ, "出题检验一下", "request_practice"),
        (A.FEYNMAN_RETELL, "我来复述试试", "request_retell"),
        (A.EXPLAIN_CONCEPT, "换个例子讲", "ask_explain"),
    ],
)
async def test_shortcut_intent_audit(env, action, content, expected):
    await turn(env, A.EXPLAIN_CONCEPT)  # Empty continue stays neutral.
    env.fake.json_calls.clear()
    if action == A.POP_QUIZ:
        env.fake.json_outputs = [choice_quiz()]
    await turn(env, action, content)
    assert len(env.fake.json_calls) == int(action in (A.POP_QUIZ, A.FEYNMAN_RETELL))
    intents = ["continue_lesson", expected]
    assert sql(
        env,
        """SELECT json_extract(payload_json, '$.student_intent') FROM learning_evidence
           WHERE evidence_type='intervention_log' ORDER BY rowid""",
    ) == [(i,) for i in intents]
    analytics = await get_analytics(env)
    assert analytics["distributions"]["student_intents"] == {
        "continue_lesson": 1, expected: 1
    }
    row = analytics["turn_timeline"][-1]
    assert row["decision_source"] == "user_intent_fastpath"
    assert row["action"] == action and row["student_intent"] == expected
    assert (await download(env, "json")).json()["analytics"] == analytics
    assert [r["student_intent"] for r in table(await download(env, "csv"))] == intents


async def test_blocked_shortcut_keeps_planner_intent(env):
    env.fake.json_outputs = [plan("none") | {"student_intent": "ask_explain"}]
    await turn(env, A.POP_QUIZ, "出题检验一下")
    row = (await get_analytics(env))["turn_timeline"][0]
    assert row["decision_source"] == "llm_planner"
    assert row["action"] == A.EXPLAIN_CONCEPT
    assert row["student_intent"] == "ask_explain"


async def test_mixed_session(env, monkeypatch):
    env.fake.stream_sequences = [["主线说明"]]
    env.fake.json_outputs = [plan("step_svg"), {}, STEP]
    intro = await turn(env)
    assert "content_block" in [name for name, _ in intro]
    env.mid = intro[0][1]["message_id"]
    bid = (await branch(env))["id"]
    assert (await ask(env, bid, compact=True))[-1][0] == "done"
    env.fake.json_outputs = [SUMMARY]
    resolved = await env.client.post(env.base + f"/branches/{bid}/resolve", json={})
    assert resolved.json()["branch"]["status"] == "resolved_merged"
    env.fake.json_outputs = [plan("none") | {"student_intent": "off_topic"}]
    await turn(env, content="聊电影")
    await quiz(env, "A")
    await quiz(env, "A", assisted=True)
    await quiz(env, "B")
    await turn(env, A.FEYNMAN_RETELL)
    env.fake.json_outputs = [review_json(), diagram()]
    await turn(env, A.EXPLAIN_CONCEPT, "用自己的话解释")
    focus = await env.client.post(
        f"/api/v1/paths/{env.pid}/select-kp", json={"kp_id": "kp_2", "action": "focus"}
    )
    assert focus.status_code == 200
    assert (
        await env.client.post(
            env.base + "/remediation/push", json={"prereq_kp_id": "kp_1"}
        )
    ).status_code == 200
    assert (await env.client.post(env.base + "/remediation/pop")).status_code == 200

    class Future(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2100, 1, 1, tzinfo=UTC)

    monkeypatch.setattr(analytics_repo, "datetime", Future)
    sql(
        env,
        """UPDATE teaching_turns SET first_token_ms=CASE WHEN rowid<=4 THEN rowid*10 END,
        total_duration_ms=rowid*100""",
    )
    before = sql(env, "SELECT * FROM learning_evidence ORDER BY rowid")
    body = await get_analytics(env)
    assert body["summary"] == {
        "total_turns": 8,
        "completed_turns": 8,
        "total_llm_calls": 15,
        "total_retries": 1,
        "median_first_token_ms": 25,
        "median_duration_ms": 450,
        "independent_attempts": 3,
        "independent_successes": 2,
        "independent_success_rate": 2 / 3,
        "assisted_attempts": 1,
        "branch_count": 1,
        "resolved_branch_count": 1,
        "remediation_push_count": 1,
        "remediation_pop_count": 1,
        "due_review_count": 1,
    }
    assert body["distributions"] == {
        "actions": {"EXPLAIN_CONCEPT": 4, "POP_QUIZ": 3, "FEYNMAN_RETELL": 1},
        "decision_sources": {
            "llm_planner": 2,
            "guardrail_fastpath": 1,
            "user_intent_fastpath": 5,
        },
        "student_intents": {
            "unknown": 1, "off_topic": 1, "continue_lesson": 5, "ask_explain": 1
        },
        "visual_modes": {"step_svg": 1, "none": 7},
    }
    assert body["path_progress_pct"] == 50
    timeline = body["turn_timeline"]
    assert [t["seq"] for t in timeline] == list(range(1, 9))
    assert [t["turn_id"] for t in timeline] == [
        r[0]
        for r in sql(env, "SELECT id FROM teaching_turns ORDER BY created_at,rowid")
    ]
    assert (
        timeline[1]["thread_id"] == bid and timeline[2]["student_intent"] == "off_topic"
    )
    first, second = body["kp_snapshots"]
    assert first["active_misconception_count"] == 2  # 旁问与选错干扰项各一条
    assert first["independent_attempts"] == 2 and first["assisted_attempts"] == 1
    assert first["qualitative_verified"] and first["learning_stage"] == "mastered"
    retention = json.loads(
        sql(env, "SELECT retention_json FROM kp_states WHERE kp_id='kp_1'")[0][0]
    )
    elapsed = (
        Future.now() - datetime.fromisoformat(retention["last_review_at"])
    ).total_seconds() / 86400
    factor = 0.9 ** (-1 / 0.1542) - 1
    expected = (1 + factor * elapsed / retention["stability_days"]) ** -0.1542
    assert first["is_due"] and first["retrievability"] == round(expected, 6)
    assert second["retrievability"] is None
    package = (await download(env, "json")).json()
    assert package["analytics"] == body
    evidence = package["evidence_timeline"]
    assert [e["id"] for e in evidence] == [
        r[0]
        for r in sql(env, "SELECT id FROM learning_evidence ORDER BY created_at,rowid")
    ]
    assert [e["event"] for e in evidence if e["event"]] == [
        "hint_used",
        "remediation_pushed",
        "remediation_popped",
    ]
    exported = table(await download(env, "csv"))
    assert len(exported) == len(timeline)
    for row, t in zip(exported, timeline, strict=True):
        assert row == {k: str(v) if v is not None else "" for k, v in t.items()}
    assert before == sql(env, "SELECT * FROM learning_evidence ORDER BY rowid")


async def test_private_data_and_unknown_history(env):
    await turn(env, A.EXPLAIN_CONCEPT)
    env.fake.json_outputs = [choice_quiz()]
    await turn(env, A.POP_QUIZ)
    sql(
        env,
        """UPDATE quiz_interactions SET expected_answer='PRIVATE_ANSWER',
        accepted_answers_json='["PRIVATE_VARIANT"]',hint_text='PRIVATE_HINT',
        rubric='PRIVATE_RUBRIC',explanation='PRIVATE_EXPLANATION'
        WHERE status='awaiting_input' AND assistance_used=0""",
    )
    sql(
        env,
        "UPDATE teaching_turns SET decision_json=json_set(decision_json,'$.rationale','PRIVATE_RATIONALE')",
    )
    sql(env, "UPDATE courses SET title='课程 sk-fakecredential12345678'")
    sql(
        env,
        "UPDATE learning_evidence SET payload_json=?",
        json.dumps(
            {
                "nested": {"expected_answer": "PRIVATE_NESTED"},
                "event": "PRIVATE_EVENT",
                "student_intent": "PRIVATE_INTENT",
                "raw_text": "PRIVATE_TEXT",
                "api_key": "PRIVATE_TOKEN",
            }
        ),
    )
    sql(env, "UPDATE learning_evidence SET payload_json='{}' WHERE rowid=1")
    sql(
        env,
        "UPDATE teaching_turns SET status='failed',decision_json=NULL,decision_source=NULL WHERE rowid=1",
    )
    analytics = await get_analytics(env)
    assert analytics["turn_timeline"][0]["action"] is None
    assert analytics["distributions"]["student_intents"] == {"unknown": 2}
    assert analytics["summary"]["completed_turns"] == 1
    assert (
        analytics["summary"]["independent_attempts"]
        == analytics["summary"]["assisted_attempts"]
        == 0
    )
    for response in (
        await env.client.get(env.analytics),
        await download(env, "json"),
        await download(env, "csv"),
    ):
        for banned in (
            "PRIVATE_",
            "expected_answer",
            "accepted_answers",
            "explanation",
            "rubric",
            "hint_text",
            "raw_text",
            "chunks_json",
            "api_key",
            "fakecredential",
            "payload_json",
            "decision_json",
            "learner_profile_json",
        ):
            assert banned not in response.text
    with pytest.raises(ValueError):
        SessionAnalyticsPublic.model_validate(analytics | {"unexpected": "private"})


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t=", "  @"])
async def test_excel_formula_escape_and_quoted_unicode(env, prefix):
    await turn(env, A.EXPLAIN_CONCEPT)
    name = prefix + '函数("变量",1)\n第二行'
    sql(
        env,
        "UPDATE mastery_paths SET modules_json=json_set(modules_json,'$[0].knowledge_points[0].name',?)",
        name,
    )
    (row,) = table(await download(env, "csv"))
    assert row["kp_name"] == "'" + name
    assert (await get_analytics(env))["turn_timeline"][0]["kp_name"] == name


async def test_cross_session_and_errors(env):
    await turn(env, A.EXPLAIN_CONCEPT)
    await quiz(env, "A")
    second = (await ingest_course(env.client))["session"]["id"]
    other = await env.client.get(f"/api/v1/sessions/{second}/export?format=json")
    assert other.json()["evidence_timeline"] == []
    assert other.json()["analytics"]["turn_timeline"] == []
    assert (await env.client.get(env.export + "?format=xlsx")).status_code == 422
    for route in ("analytics", "export?format=json", "export?format=csv"):
        response = await env.client.get("/api/v1/sessions/missing/" + route)
        assert response.status_code == 404
        assert "content-disposition" not in response.headers


async def test_voided_and_srs_only_evidence(env):
    await turn(env, A.EXPLAIN_CONCEPT)
    await quiz(env, "A")
    sql(
        env,
        """UPDATE kp_states SET qualitative_verified=1,learning_stage='mastered',
        retention_json=json_set(retention_json,'$.next_review_at','2000-01-01T00:00:00+00:00',
        '$.last_review_at','1999-12-25T00:00:00+00:00') WHERE kp_id='kp_1'""",
    )
    await quiz(env, "B")
    body = await get_analytics(env)
    assert body["summary"]["independent_attempts"] == 2
    assert body["summary"]["independent_success_rate"] == 0.5
    assert body["kp_snapshots"][0]["independent_attempts"] == 1
    sql(env, "UPDATE learning_evidence SET voided=1 WHERE is_scoring_evidence=1")
    summary = (await get_analytics(env))["summary"]
    assert summary["independent_attempts"] == 1
    assert summary["independent_successes"] == 0
    assert summary["independent_success_rate"] == 0


async def test_legacy_intents_same_timestamp_and_cors(env):
    await turn(env, A.EXPLAIN_CONCEPT)
    await turn(env, A.SOCRATIC_QUESTION)
    ids = sql(env, "SELECT id FROM teaching_turns ORDER BY rowid")
    sql(env, "UPDATE teaching_turns SET created_at='2026-01-01T00:00:00+00:00'")
    sql(
        env,
        """UPDATE learning_evidence SET payload_json=json_remove(payload_json,'$.student_intent')
                WHERE turn_id=?""",
        ids[0][0],
    )
    sql(
        env,
        """INSERT INTO learning_evidence(id,path_id,session_id,thread_id,turn_id,kp_id,
              evidence_type,payload_json,created_at) VALUES ('event',?,?,'main',?,'kp_1',
              'intervention_log','{"event":"remediation_popped"}','2099-01-01T00:00:00+00:00')""",
        env.pid,
        env.sid,
        ids[1][0],
    )
    body = await get_analytics(env)
    assert [t["turn_id"] for t in body["turn_timeline"]] == [r[0] for r in ids]
    assert body["distributions"]["student_intents"] == {
        "unknown": 1,
        "continue_lesson": 1,
    }
    assert body["summary"]["remediation_pop_count"] == 1
    response = await env.client.get(
        env.export, headers={"Origin": "http://localhost:3000"}
    )
    assert response.headers["access-control-expose-headers"] == "Content-Disposition"
    assert response.headers["content-disposition"].endswith('.json"')
