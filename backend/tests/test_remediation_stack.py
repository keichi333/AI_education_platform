import asyncio
import json
import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from test_closed_loop_api import choice_quiz, create_env, post_turn, review_json
from test_domain_dag import module
from test_feynman_dual_diagram import diagram

from app.domain.dag import find_ancestor_prerequisites
from app.domain.models import (
    Course,
    KnowledgeType,
    KPState,
    LearningStage,
    RemediationReason,
    TextChunk,
)
from app.domain.models import TeachingAction as A
from app.domain.policy import compute_policy_constraints
from app.domain.remediation import (
    RemediationConflict,
    RemediationError,
    is_remediation_ready_to_return,
    pop_remediation_frame,
    push_remediation_frame,
)
from app.storage import migrations
from app.storage.course_repo import CourseRepository, load_path
from app.storage.database import connect_database

MANUAL = RemediationReason.MANUAL_REMEDIATION


def chain():
    return [
        module(
            *[
                (key, [prev] if prev else [])
                for key, prev in zip("ABCDEFG", [None, *"ABCDEF"], strict=True)
            ],
            ("X", []),
        )
    ]


async def save(repo, modules):
    return await repo.save_course(
        Course(
            id="c",
            title="知识链",
            learning_goal="学会应用",
            source_filename="a.md",
            source_format="markdown",
            status="ready",
            created_at="t",
            updated_at="t",
            raw_text="知识链",
            chunks=[
                TextChunk(
                    chunk_id="source",
                    page_or_section="1",
                    heading="示例",
                    text="知识链",
                )
            ],
        ),
        modules,
    )


async def test_upgrade_v2_session(monkeypatch):
    async with connect_database(":memory:") as conn:
        with monkeypatch.context() as patch:
            patch.setattr(migrations, "_MIGRATIONS", migrations._MIGRATIONS[:2])
            assert await migrations.run_migrations(conn) == 2
        old = await save(CourseRepository(":memory:", conn), chain())
        before = dict((await conn.execute_fetchall("SELECT * FROM sessions"))[0])
        for _ in range(2):
            assert await migrations.run_migrations(conn) == 7
        after = dict((await conn.execute_fetchall("SELECT * FROM sessions"))[0])
        assert after == before | {"remediation_stack_json": "[]"}
        data = await load_path(conn, old.mastery_path.id, old.session.id)
        assert data.session == old.session and data.session.remediation_stack == []


def test_stack_invariants_and_topological_order():
    modules = [
        module(("A", []), ("B", ["A"]), ("C", ["A"]), ("D", ["C", "B"]), ("X", []))
    ]
    states = {k: KPState(kp_id=k) for k in "ABCDX"}
    assert find_ancestor_prerequisites("D", modules) == ["A", "B", "C"]
    assert find_ancestor_prerequisites("A", modules) == []
    empty = []
    stack = push_remediation_frame(empty, "D", "A", modules, states, MANUAL)
    top, rest = pop_remediation_frame(stack)
    assert top.prereq_kp_id == "A" and stack == [top] and empty == rest == []
    assert not is_remediation_ready_to_return(
        top, modules[0].knowledge_points[0], states["A"], True
    )
    for origin, target in [("D", "X"), ("A", "D"), ("unknown", "A"), ("A", "unknown")]:
        with pytest.raises(RemediationError):
            push_remediation_frame([], origin, target, modules, states, MANUAL)
    for target in ("A", "D"):
        with pytest.raises(RemediationConflict):
            push_remediation_frame(stack, "A", target, modules, states, MANUAL)
    with pytest.raises(RemediationConflict):
        pop_remediation_frame([])
    states = {k: KPState(kp_id=k) for k in "ABCDEFG"}
    for origin, target in zip("GFEDC", "FEDCB", strict=True):
        empty = push_remediation_frame(empty, origin, target, chain(), states, MANUAL)
    assert len(empty) == 5
    with pytest.raises(RemediationConflict):
        push_remediation_frame(empty, "B", "A", chain(), states, MANUAL)


def test_review_guardrail_and_return():
    modules = chain()
    kp = modules[0].knowledge_points[0]
    states = {k: KPState(kp_id=k) for k in "ABCDEFGX"}
    state = states["A"]
    state.learning_stage = LearningStage.MASTERED
    state.mastery_score = 1
    state.independent_attempts = 2
    state.consecutive_explains = 2
    frame = push_remediation_frame([], "C", "A", modules, states, MANUAL)[0]
    for passed in (False, True):
        assert is_remediation_ready_to_return(frame, kp, state, passed) is passed
        rules = compute_policy_constraints(
            kp,
            state,
            modules,
            states,
            "idle",
            remediation_frame=frame,
            remediation_ready_to_return=passed,
        )
        if passed:
            assert rules.allowed_actions == [
                A.ADVANCE_NEXT,
                A.POP_QUIZ,
                A.EXPLAIN_CONCEPT,
            ]
            assert rules.recommended_action == A.ADVANCE_NEXT
        else:
            assert rules.allowed_actions == [A.POP_QUIZ]
    assert not compute_policy_constraints(
        kp,
        state,
        modules,
        states,
        "grading",
        remediation_frame=frame,
        remediation_ready_to_return=True,
    ).allowed_actions


def sql(env, query, *params):
    with closing(sqlite3.connect(env.db_path)) as db, db:
        return db.execute(query, params).fetchall()


@pytest.fixture
async def env():
    async with create_env() as e:
        modules = chain()
        modules[0].knowledge_points[0].type = KnowledgeType.CONCEPT
        data = await save(e.app.state.course_repo, modules)
        e.sid = data.session.id
        e.base = f"/api/v1/sessions/{e.sid}"
        e.path = f"/api/v1/paths/{data.mastery_path.id}"
        sql(e, "UPDATE sessions SET active_kp_id='C'")
        sql(e, "UPDATE mastery_paths SET current_kp_id='C'")
        sql(e, "UPDATE kp_states SET learning_stage='covered'")
        yield e


async def push(env, target, code=200, **extra):
    r = await env.client.post(
        env.base + "/remediation/push", json={"prereq_kp_id": target, **extra}
    )
    assert r.status_code == code, r.text
    return r.json()


async def pop(env, code=200, **extra):
    r = await env.client.post(env.base + "/remediation/pop", json=extra)
    assert r.status_code == code, r.text
    return r.json()


async def turn(env, action, key=None, **kwargs):
    _, events = await post_turn(
        env.client,
        env.sid,
        request_id=key or str(uuid4()),
        action_hint=action,
        **kwargs,
    )
    assert events[-1][0] == "done", events[-1]
    assert events[-2][0] == "state_update"
    return events


async def quiz(env, answer="A", assisted=False):
    env.fake.json_outputs = [choice_quiz()]
    events = await turn(env, A.POP_QUIZ)
    qid = events[2][1]["quiz"]["quiz_id"]
    url = f"/api/v1/quizzes/{qid}"
    if assisted:
        env.fake.json_outputs = [{"hint_text": "留意两侧的关系。"}]
        assert (await env.client.post(url + "/hint")).status_code == 200
    r = await env.client.post(
        url + "/submit", json={"request_id": str(uuid4()), "answer": answer}
    )
    assert r.status_code == 200, r.text
    return r.json()["kp_state"]


async def session(env):
    return (await env.client.get(env.base + "/messages")).json()["session"]


def log(env):
    return [
        r[0]
        for r in sql(
            env,
            """SELECT json_extract(payload_json,'$.event')
        FROM learning_evidence WHERE evidence_type='intervention_log'
        AND json_extract(payload_json,'$.event') IS NOT NULL ORDER BY rowid""",
        )
    ]


async def test_two_actual_failures_push_and_replay(env):
    await quiz(env, "B")
    assert (await quiz(env, "B"))["consecutive_failures"] == 2
    env.fake.json_outputs = [{"action": "REMEDIATE_PREREQ", "rationale": "回顾"}]
    events = await turn(env, None, "auto")
    state = events[-2][1]
    assert state["current_kp_id"] == "C" and state["active_kp_id"] == "B"
    (frame,) = state["remediation_stack"]
    assert frame["origin_kp_id"] == "C" and frame["prereq_kp_id"] == "B"
    assert frame["reason"] == "consecutive_failures" and frame["pushed_at"]
    assert (await session(env))["mode"] == "remediation"
    context = json.loads(env.fake.stream_calls[-1][-1]["content"])
    assert context["remediation_target"]["id"] == "B"
    assert (await turn(env, None, "auto"))[-2][1] == state
    assert log(env) == ["remediation_pushed"]


async def test_nested_automatic_returns(env):
    sql(
        env,
        "UPDATE kp_states SET consecutive_failures=2,rescue_explain_used=1 WHERE kp_id IN ('B','C')",
    )
    for key in ("B", "A"):
        state = (await turn(env, A.REMEDIATE_PREREQ))[-2][1]
        assert state["active_kp_id"] == key and state["current_kp_id"] == "C"
    assert len(state["remediation_stack"]) == 2
    sql(env, "UPDATE kp_states SET qualitative_verified=1 WHERE kp_id='A'")
    assert (await quiz(env))["learning_stage"] == "mastered"
    for key, depth in [("B", 1), ("C", 0)]:
        if key == "C":
            await quiz(env)
            assert (await quiz(env))["learning_stage"] == "mastered"
        before = sql(env, "SELECT state_version FROM kp_states WHERE kp_id=?", key)[0][
            0
        ]
        state = (await turn(env, A.ADVANCE_NEXT, key))[-2][1]
        assert state["active_kp_id"] == key and state["current_kp_id"] == "C"
        assert len(state["remediation_stack"]) == depth
        current = await session(env)
        assert current["mode"] == ("remediation" if depth else "study")
        assert current["remediation_stack"] == state["remediation_stack"]
        payload = json.loads(env.fake.stream_calls[-1][-1]["content"])
        assert payload["next_kp"]["id"] == key and payload["remediation_return"]
        assert sql(
            env,
            "SELECT consecutive_failures,rescue_explain_used,state_version FROM kp_states WHERE kp_id=?",
            key,
        ) == [(0, 0, before + 1)]
        assert (await turn(env, A.ADVANCE_NEXT, key))[-2][1] == state
    assert log(env) == ["remediation_pushed"] * 2 + ["remediation_popped"] * 2


@pytest.mark.parametrize("feynman", [False, True])
async def test_mastered_requires_new_independent_pass(env, feynman):
    sql(env, "UPDATE sessions SET active_kp_id='A'")
    sql(env, "UPDATE kp_states SET qualitative_verified=1 WHERE kp_id='A'")
    assert (await quiz(env))["learning_stage"] == "mastered"
    sql(env, "UPDATE sessions SET active_kp_id='C'")
    result = await push(env, "A", reason="branch_prereq_gap", trigger_detail="补前置")
    (frame,) = result["session"]["remediation_stack"]
    assert frame["initial_stage"] == "mastered" and frame["trigger_detail"] == "补前置"
    await quiz(env, assisted=True)
    env.fake.json_outputs = [
        {"action": "ADVANCE_NEXT", "rationale": "跳过"},
        choice_quiz(),
    ]
    events = await turn(env, A.ADVANCE_NEXT)
    assert A.ADVANCE_NEXT not in events[1][1]["decision"]["allowed_actions"]
    qid = events[2][1]["quiz"]["quiz_id"]
    r = await env.client.post(
        f"/api/v1/quizzes/{qid}/submit",
        json={"request_id": "q", "answer": "B" if feynman else "A"},
    )
    assert r.status_code == 200
    if feynman:
        await turn(env, A.FEYNMAN_RETELL)
        env.fake.json_outputs = [review_json(), diagram()]
        events = await turn(
            env, A.ADVANCE_NEXT, intent="message", content="我认为前因导致后果"
        )
    else:
        events = await turn(env, A.ADVANCE_NEXT)
    assert events[-2][1]["active_kp_id"] == "C"
    assert events[-2][1]["remediation_stack"] == []
    assert log(env) == ["remediation_pushed", "remediation_popped"]


async def test_invalid_requests_and_concurrent_push(env):
    for op in ("push", "pop"):
        r = await env.client.post(
            f"/api/v1/sessions/missing/remediation/{op}",
            json={"prereq_kp_id": "B"} if op == "push" else {},
        )
        assert r.status_code == 404
    await pop(env, 409)
    await pop(env, 422, action="discard")
    await push(env, "A", 422, reason="consecutive_failures")
    for key in ("D", "X", "unknown"):
        await push(env, key, 422)
    await push(env, "C", 409)
    replies = await asyncio.gather(
        *(
            env.client.post(env.base + "/remediation/push", json={"prereq_kp_id": "B"})
            for _ in range(2)
        )
    )
    assert sorted(r.status_code for r in replies) == [200, 409]
    await push(env, "C", 409)
    assert log(env) == ["remediation_pushed"]
    assert (await session(env))["remediation_stack"][0][
        "reason"
    ] == "manual_remediation"
    result = await env.client.post(env.base + "/remediation/pop")
    assert result.status_code == 200 and result.json()["active_kp_id"] == "C"


@pytest.mark.parametrize("lock", ["generating", "grading", "quiz", "retell", "probe"])
async def test_lock_blocks_both_operations(env, lock):
    await push(env, "B")
    if lock in ("generating", "grading"):
        sql(env, "UPDATE sessions SET interaction_state=?", lock)
    else:
        if lock == "quiz":
            env.fake.json_outputs = [choice_quiz()]
            await turn(env, A.POP_QUIZ)
        elif lock == "probe":
            sql(
                env, "UPDATE kp_states SET learning_stage='not_started' WHERE kp_id='B'"
            )
            await turn(env, A.DIAGNOSE_PROBE)
        else:
            await push(env, "A")
            await turn(env, A.FEYNMAN_RETELL)
        # A pending server contract must still block even if the session flag is stale.
        sql(env, "UPDATE sessions SET interaction_state='idle'")
    before = await session(env)
    await push(env, "A", 409)
    await pop(env, 409)
    assert await session(env) == before


@pytest.mark.parametrize(
    "action,mastered,reset",
    [
        ("return", False, True),
        ("cancel", False, False),
        ("cancel", True, True),
    ],
)
async def test_focus_does_not_discard_stack_and_pop_semantics(
    env, action, mastered, reset
):
    sql(
        env,
        "UPDATE kp_states SET consecutive_failures=2,rescue_explain_used=1 WHERE kp_id='C'",
    )
    data = await push(env, "B")
    if mastered:
        await quiz(env)
        await quiz(env)
    for key in ("C", "X"):
        r = await env.client.post(
            env.path + "/select-kp", json={"kp_id": key, "action": "focus"}
        )
        assert r.status_code == 200
        assert (
            r.json()["session"]["remediation_stack"]
            == data["session"]["remediation_stack"]
        )
    result = await pop(env, action=action)
    assert result["session"]["mode"] == "study" and result["active_kp_id"] == "C"
    assert result["session"]["remediation_stack"] == []
    assert sql(
        env,
        "SELECT consecutive_failures,rescue_explain_used,state_version FROM kp_states WHERE kp_id='C'",
    ) == ([(0, 0, 2)] if reset else [(2, 1, 1)])
    assert log(env) == ["remediation_pushed", "remediation_popped"]


async def test_focus_and_advance_from_outside_stack_preserve_main_path(env):
    sql(env, "UPDATE kp_states SET learning_stage='not_started' WHERE kp_id='B'")
    before = await push(env, "B")
    sql(
        env,
        "UPDATE kp_states SET learning_stage='mastered',mastery_score=1,independent_attempts=2 WHERE kp_id='X'",
    )
    for key in ("X", "B", "X"):
        r = await env.client.post(
            env.path + "/select-kp", json={"kp_id": key, "action": "focus"}
        )
        assert r.status_code == 200
    state = (await turn(env, A.ADVANCE_NEXT))[-2][1]
    assert state["current_kp_id"] == "C" and state["active_kp_id"] == "B"
    assert state["remediation_stack"] == before["session"]["remediation_stack"]
    assert log(env) == ["remediation_pushed"]


async def test_full_stack_falls_back_to_oral_review(env):
    sql(env, "UPDATE sessions SET active_kp_id='G'")
    for key in "FEDCB":
        await push(env, key)
    await push(env, "A", 409)
    sql(env, "UPDATE kp_states SET consecutive_failures=2 WHERE kp_id='B'")
    before = await session(env)
    state = (await turn(env, A.REMEDIATE_PREREQ))[-2][1]
    assert state["remediation_stack"] == before["remediation_stack"]
    assert state["active_kp_id"] == "B" and state["current_kp_id"] == "C"
    context = json.loads(env.fake.stream_calls[-1][-1]["content"])
    assert context["prerequisite"]["knowledge_point"]["id"] == "A"
    assert "remediation_target" not in context
    assert log(env) == ["remediation_pushed"] * 5


async def test_interrupted_remediation_keeps_origin(env):
    sql(env, "UPDATE kp_states SET consecutive_failures=2 WHERE kp_id='C'")
    stream = env.app.state.orchestrator.run_teaching_turn(
        env.sid, "stop", "continue", action_hint=A.REMEDIATE_PREREQ
    )
    try:
        for event in ("turn_started", "planning", "token"):
            assert (await anext(stream)).event == event
        await push(env, "A", 409)
    finally:
        await stream.aclose()
    current = await session(env)
    assert current["active_kp_id"] == "C" and current["interaction_state"] == "idle"
    assert current["remediation_stack"] == [] and not log(env)


async def test_topological_priority_among_direct_prerequisites(env):
    modules = chain()
    modules[0].knowledge_points[2].prerequisite_ids = ["B", "A"]
    sql(
        env,
        "UPDATE mastery_paths SET modules_json=?",
        json.dumps([m.model_dump() for m in modules]),
    )
    sql(env, "UPDATE kp_states SET consecutive_failures=2 WHERE kp_id='C'")
    state = (await turn(env, A.REMEDIATE_PREREQ))[-2][1]
    assert state["active_kp_id"] == "A" and state["current_kp_id"] == "C"
    assert state["remediation_stack"][0]["prereq_kp_id"] == "A"
