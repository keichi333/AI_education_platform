import asyncio
import json
import sqlite3
from contextlib import closing

import pytest
from test_closed_loop_api import create_env, ingest_course, post_turn, review_json

SVG = '<svg viewBox="0 0 200 100"><text x="10" y="30">学生原话</text></svg>'
UNSAFE = '<svg viewBox="0 0 200 100"><script>alert(1)</script></svg>'


def diagram(verdict="correct", **changes):
    correct = verdict == "correct"
    return {
        "title": "复述",
        "verdict": verdict,
        "summary": "因果关系",
        "covered_points": ["起点"],
        "missing_points": [] if correct else ["结果"],
        "misconceptions": [],
        "learner_model_svg": SVG,
        "standard_model_svg": None if correct else SVG.replace("学生原话", "修正模型"),
    } | changes


@pytest.fixture
async def env():
    async with create_env() as e:
        e.sid = (await ingest_course(e.client))["session"]["id"]
        e.base = f"/api/v1/sessions/{e.sid}"
        for hint in ("EXPLAIN_CONCEPT", "FEYNMAN_RETELL"):
            await post_turn(e.client, e.sid, request_id=hint, action_hint=hint)
        e.before = await snapshot(e)
        e.qid = e.before["active_quiz"]["quiz_id"]
        e.peek = f"/api/v1/quizzes/{e.qid}/peek"
        yield e


async def snapshot(env):
    return (await env.client.get(env.base + "/messages")).json()


def rows(env, query):
    with closing(sqlite3.connect(env.db_path)) as db:
        return db.execute(query).fetchall()


async def answer(env, hint="EXPLAIN_CONCEPT"):
    _, events = await post_turn(
        env.client,
        env.sid,
        request_id="retelling",
        intent="message",
        content="我认为起点导致结果。",
        action_hint=hint,
    )
    assert events[-1][0] == "done", events
    return events


async def test_concurrent_peek_and_assisted_grade(env):
    n = len(env.fake.json_calls)
    replies = await asyncio.gather(*(env.client.post(env.peek) for _ in range(3)))
    for reply in replies:
        assert reply.status_code == 200
        assert reply.json() == {"quiz_id": env.qid, "assistance_used": True}
    assert len(env.fake.json_calls) == n
    assert (await snapshot(env))["active_quiz"]["assistance_used"]
    assert rows(
        env,
        """SELECT assessment_id,is_independent,is_scoring_evidence,json_extract(payload_json,'$.event')
        FROM learning_evidence WHERE evidence_type='behavior_signal'""",
    ) == [(env.qid, 0, 0, "retell_peeked")]
    env.fake.json_outputs = [review_json(), diagram()]
    events = await answer(env)
    state = events[-2][1]["kp_states"][0]
    assert not state["qualitative_verified"] and state["assisted_attempts"] == 1
    assert state["learning_stage"] == "practiced_assisted"
    assert rows(
        env,
        "SELECT is_independent,is_scoring_evidence FROM learning_evidence WHERE evidence_type='evaluation_record'",
    ) == [(0, 0)]
    assert (await env.client.post(env.peek)).status_code == 409
    assert (await env.client.post("/api/v1/quizzes/missing/peek")).status_code == 404


async def test_peek_after_hint_is_a_distinct_event(env):
    await env.app.state.quiz_repo.mark_hint_used(env.qid, "回忆前提")
    for _ in range(2):
        assert (await env.client.post(env.peek)).status_code == 200
    assert rows(
        env,
        """SELECT json_extract(payload_json,'$.event') FROM learning_evidence
        WHERE evidence_type='behavior_signal' ORDER BY rowid""",
    ) == [("hint_used",), ("retell_peeked",)]


async def test_not_feynman():
    async with create_env() as e:
        sid = (await ingest_course(e.client))["session"]["id"]
        await post_turn(e.client, sid, request_id="probe", action_hint="DIAGNOSE_PROBE")
        qid = (await e.client.get(f"/api/v1/sessions/{sid}/messages")).json()[
            "active_quiz"
        ]["quiz_id"]
        assert (await e.client.post(f"/api/v1/quizzes/{qid}/peek")).status_code == 409
        assert rows(e, "SELECT assistance_used FROM quiz_interactions") == [(0,)]


async def test_claim_wins_before_peek(env):
    repo = env.app.state.quiz_repo
    claimed = await repo.claim_for_grading(env.qid, "claimed")
    try:
        assert (await env.client.post(env.peek)).status_code == 409
        assert not (await repo.get_quiz(env.qid)).assistance_used
    finally:
        await repo.release_claim(claimed)


async def test_peek_evidence_rollback(env):
    async with env.app.state.quiz_repo.db.write() as conn:
        await conn.execute("""CREATE TRIGGER reject_peek BEFORE INSERT ON learning_evidence
            BEGIN SELECT RAISE(ABORT,'event unavailable'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="event unavailable"):
        await env.client.post(env.peek)
    assert not (await snapshot(env))["active_quiz"]["assistance_used"]


@pytest.mark.parametrize("verdict", ["correct", "partial", "incorrect"])
async def test_diff_recovery_replay_and_branch(env, verdict):
    correct = verdict == "correct"
    env.fake.json_outputs = [
        review_json(verdict=verdict, misconception_tag=None if correct else "因果倒置"),
        diagram(verdict),
    ]
    events = await answer(env)
    assert [n for n, _ in events] == [
        "turn_started",
        "planning",
        "token",
        "token",
        "token",
        "block_start",
        "content_block",
        "state_update",
        "done",
    ]
    block = events[-3][1]["block"]
    assert events[-4][1] == {
        "turn_id": events[0][1]["turn_id"],
        "message_id": events[0][1]["message_id"],
        "block_id": block["block_id"],
        "block_type": "feynman_diff",
    }
    assert (
        block["type"] == "feynman_diff"
        and block["schema_version"] == 1
        and block["payload"] == diagram(verdict)
    )
    state = events[-2][1]["kp_states"][0]
    assert state["qualitative_verified"] == correct
    assert [m["tag"] for m in state["active_misconceptions"]] == (
        [] if correct else ["因果倒置"]
    )
    assert rows(
        env,
        "SELECT is_independent,is_scoring_evidence FROM learning_evidence WHERE evidence_type='evaluation_record'",
    ) == [(1, 0)]
    saved = (await snapshot(env))["messages"][-1]
    assert saved["blocks"] == [block]
    assert saved["content_md"] == "".join(
        data["delta"] for name, data in events if name == "token"
    )
    calls = len(env.fake.json_calls), len(env.fake.stream_calls)
    replay = await answer(env)
    assert ("content_block", events[-3][1]) in replay
    assert not any(name == "block_start" for name, _ in replay)
    assert calls == (len(env.fake.json_calls), len(env.fake.stream_calls))
    assert rows(
        env,
        "SELECT count(*) FROM learning_evidence WHERE evidence_type='evaluation_record'",
    ) == [(1,)]
    anchor = {
        "message_id": saved["id"],
        "block_id": block["block_id"],
        "text": "学生原话",
        "start": 0,
        "end": 4,
        "prefix": "",
        "suffix": "",
    }
    reply = await env.client.post(
        env.base + "/branches",
        json={"kp_id": "kp_1", "anchor_type": "text", "anchor": anchor},
    )
    assert reply.status_code == 200 and reply.json()["anchor"] == anchor


async def test_disconnect_before_diagram_preserves_grade(env):
    env.fake.json_outputs = [review_json()]
    stream = env.app.state.orchestrator.run_teaching_turn(
        env.sid, "abort", "message", "复述内容", action_hint="EXPLAIN_CONCEPT"
    )
    async for event in stream:
        if event.event == "block_start":
            break
    await stream.aclose()
    result = await snapshot(env)
    assert result["kp_states"][0]["qualitative_verified"]
    assert result["session"]["interaction_state"] == "idle"
    assert result["messages"][-1]["status"] == "aborted"
    assert result["messages"][-1]["blocks"] == []


async def test_second_retell_does_not_include_previous_feedback_in_prompt(env):
    env.fake.json_outputs = [
        review_json(verdict="partial", feedback="还缺一个环节"),
        diagram("partial"),
    ]
    events = await answer(env, hint="FEYNMAN_RETELL")
    assert events[-2][1]["session_interaction_state"] == "awaiting_retell"
    result = await snapshot(env)
    assert result["messages"][-1]["content_md"].startswith("还缺一个环节")
    assert result["active_quiz"]["prompt_md"] == "".join(env.fake.default_chunks)
    assert result["active_quiz"]["quiz_id"] != env.qid


async def test_grade_committed_before_visual_and_no_other_visual(env):
    env.fake.json_outputs = [
        review_json(),
        {
            "action": "EXPLAIN_CONCEPT",
            "visual_mode": "interactive_widget",
            "scaffolding_level": "medium",
            "rationale": "理解",
        },
        diagram(),
    ]
    stream = env.app.state.orchestrator.run_teaching_turn(
        env.sid, "r", "message", "我的原话"
    )
    async for event in stream:
        if event.event == "planning":
            assert event.data["decision"]["visual_mode"] == "none"
        if event.event == "block_start":
            assert event.data["block_type"] == "feynman_diff"
            assert rows(
                env, "SELECT qualitative_verified FROM kp_states WHERE kp_id='kp_1'"
            ) == [(1,)]
            assert rows(env, "SELECT status FROM quiz_interactions") == [("graded",)]
            assert len(env.fake.json_outputs) == 1
            break
    remaining = [e.event async for e in stream]
    assert remaining == ["content_block", "state_update", "done"]
    call = env.fake.json_calls[-1]
    assert call["extra_body"]["thinking"]["type"] == "disabled"
    material = json.loads(call["messages"][-1]["content"])
    assert material["retelling"] == "我的原话" and material["source_chunks"]
    for key in ("rubric", "expected_answer", "mastery_criteria"):
        assert key not in str(material)


@pytest.mark.parametrize(
    "bad",
    [
        diagram("incorrect", learner_model_svg=UNSAFE),
        diagram("partial", standard_model_svg=UNSAFE),
        diagram("partial", standard_model_svg=None),
        diagram("partial", standard_model_svg=SVG.replace("200", "600")),
        diagram("correct"),
    ],
)
async def test_retry_rejects_invalid_or_inconsistent_diff(env, bad):
    env.fake.json_outputs = [review_json(verdict="partial"), bad, diagram("partial")]
    events = await answer(env)
    assert events[-3][1]["block"]["payload"] == diagram("partial")
    assert rows(
        env,
        "SELECT retry_count,llm_call_count FROM teaching_turns WHERE request_id='retelling'",
    ) == [(1, 4)]
    assert "<script" not in str(await snapshot(env))


@pytest.mark.parametrize(
    "outputs", [[diagram(learner_model_svg=UNSAFE)] * 2, [TimeoutError()]]
)
async def test_visual_failure_keeps_diagnosis_and_pass(env, outputs, caplog):
    env.fake.json_outputs = [review_json(feedback="准确概括了核心因果。"), *outputs]
    events = await answer(env)
    assert [k for k, _ in events][-3:] == ["block_start", "state_update", "done"]
    assert "omitted" in caplog.text
    result = await snapshot(env)
    assert result["kp_states"][0]["qualitative_verified"]
    assert result["messages"][-1]["blocks"] == []
    assert "准确概括了核心因果。" in result["messages"][-1]["content_md"]
    assert result["session"]["interaction_state"] == "idle"
    assert rows(
        env, "SELECT retry_count FROM teaching_turns WHERE request_id='retelling'"
    ) == [(len(outputs) - 1,)]


@pytest.mark.parametrize(
    ("intent", "verdict"),
    [
        ("ask_clarification", "ungraded"),
        ("unrelated", "incorrect"),
        ("answer", "ungraded"),
    ],
)
async def test_no_diagrams_or_penalty_on_ungraded(env, intent, verdict):
    env.fake.json_outputs = [review_json(intent=intent, verdict=verdict)]
    count = len(env.fake.json_calls)
    events = await answer(env)
    assert not any(name in ("block_start", "content_block") for name, _ in events)
    assert len(env.fake.json_calls) == count + 1
    assert events[-2][1]["kp_states"] == env.before["kp_states"]
    assert events[-2][1]["session_interaction_state"] == "awaiting_retell"
    assert not rows(
        env, "SELECT 1 FROM learning_evidence WHERE evidence_type='evaluation_record'"
    )
