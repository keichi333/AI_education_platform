import json

import pytest
import test_branches_and_telemetry
import test_remediation_stack
from test_analytics_and_export import env as env  # noqa: PLC0414 - shared fixture
from test_analytics_and_export import sql, turn
from test_branches_and_telemetry import ask, branch, messages
from test_closed_loop_api import choice_quiz, post_turn
from test_visuals_and_planner_v2 import plan

from app.domain.models import PedagogicalDecision, TeachingAction
from app.storage.turn_repo import _message_source_chunk_ids

classroom = test_branches_and_telemetry.env
remediation = test_remediation_stack.env
A = TeachingAction


async def test_limited_chunks(env):
    chunks = [
        {
            "chunk_id": key,
            "page_or_section": "1",
            "heading": key,
            "text": text,
            "internal": "secret",
        }
        for key, text in (("a", "甲" * 2500), ("b", "乙"), ("c", "未请求"))
    ]
    sql(env, "UPDATE courses SET chunks_json=?", json.dumps(chunks))
    course = sql(env, "SELECT id FROM courses")[0][0]
    url = f"/api/v1/courses/{course}/chunks"
    response = await env.client.get(
        url, params={"ids": " b, unknown, a,b, ,other,unknown"}
    )
    assert response.status_code == 200
    assert response.json() == {
        "course_id": course,
        "chunks": [
            {"chunk_id": "b", "page_or_section": "1", "heading": "b", "text": "乙"},
            {
                "chunk_id": "a",
                "page_or_section": "1",
                "heading": "a",
                "text": "甲" * 2000,
            },
        ],
        "missing_ids": ["unknown", "other"],
    }
    ten = ",".join(map(str, range(10)))
    assert (await env.client.get(url, params={"ids": ten + ",0"})).status_code == 200
    for params in ({}, {"ids": ""}, {"ids": " , "}, {"ids": ten + ",10"}):
        assert (await env.client.get(url, params=params)).status_code == 422
    assert (
        await env.client.get("/api/v1/courses/missing/chunks?ids=a")
    ).status_code == 404


async def test_repeated_ids_share_one_limit(env):
    course = sql(env, "SELECT id FROM courses")[0][0]
    url = f"/api/v1/courses/{course}/chunks"
    response = await env.client.get(
        url, params=[("ids", "x,chunk_0001"), ("ids", "y,x")]
    )
    assert response.status_code == 200
    assert [c["chunk_id"] for c in response.json()["chunks"]] == ["chunk_0001"]
    assert response.json()["missing_ids"] == ["x", "y"]
    response = await env.client.get(url, params=[("ids", str(i)) for i in range(11)])
    assert response.status_code == 422


async def test_replay_uses_original_point_after_focus_change(env):
    args = {"request_id": "first", "action_hint": A.EXPLAIN_CONCEPT}
    _, first = await post_turn(env.client, env.sid, **args)
    original = first[-1][1]["source_chunk_ids"]
    assert original
    sql(env, "UPDATE sessions SET active_kp_id='kp_2'")
    sql(
        env,
        """UPDATE mastery_paths SET modules_json=json_set(
        modules_json,'$[0].knowledge_points[1].source_chunk_ids',json('["other"]'))""",
    )
    _, again = await post_turn(env.client, env.sid, **args)
    assert again[-1][0] == "done"
    assert again[-1][1]["source_chunk_ids"] == original
    history = (await env.client.get(env.base + "/messages")).json()
    assert history["messages"][-1]["source_chunk_ids"] == original


@pytest.mark.parametrize("action", list(A))
def test_message_whitelist(action):
    decision = PedagogicalDecision(action=action, rationale="测试").to_public(
        "t", "k", "llm_planner", [action]
    )
    sources = {"k": ["s"]}
    expected = ["s"] if action in (A.EXPLAIN_CONCEPT, A.REMEDIATE_PREREQ) else []
    assert (
        _message_source_chunk_ids("assistant", "main", "k", decision, sources)
        == expected
    )
    assert not _message_source_chunk_ids("user", "main", "k", decision, sources)
    assert not _message_source_chunk_ids(
        "assistant", "main", "unknown", decision, sources
    )
    assert not _message_source_chunk_ids(
        "assistant", "main", "k", decision, sources, mode="redirect"
    )


async def test_explain_and_redirect_replay(env):
    for key, expected in (("teach", ["chunk_0001"]), ("redirect", [])):
        args = {"request_id": key, "action_hint": A.EXPLAIN_CONCEPT}
        if key == "redirect":
            args = {"request_id": key, "intent": "message", "content": "换个话题"}
            env.fake.json_outputs = [plan("none") | {"student_intent": "off_topic"}]
        for _ in range(2):
            _, events = await post_turn(env.client, env.sid, **args)
            assert (
                events[-1][0] == "done"
                and events[-1][1]["source_chunk_ids"] == expected
            )
        history = (await env.client.get(env.base + "/messages")).json()["messages"]
        assert history[-1]["source_chunk_ids"] == expected
    assert history[-2]["role"] == "user" and history[-2]["source_chunk_ids"] == []
    assert history[0]["source_chunk_ids"] == ["chunk_0001"]


async def test_branch_replay(classroom):
    bid = (await branch(classroom))["id"]
    for _ in range(2):
        events = await ask(classroom, bid, request_id="follow", compact=True)
        assert events[-1][1]["source_chunk_ids"] == ["chunk_0001"]
    user, assistant = (await messages(classroom, bid))["messages"]
    assert user["source_chunk_ids"] == []
    assert assistant["source_chunk_ids"] == ["chunk_0001"]


async def test_remediation_uses_bound_kp(remediation):
    test_remediation_stack.sql(
        remediation,
        "UPDATE kp_states SET consecutive_failures=2,rescue_explain_used=1 WHERE kp_id='C'",
    )
    for _ in range(2):
        events = await test_remediation_stack.turn(
            remediation, A.REMEDIATE_PREREQ, "retry"
        )
        assert events[-1][1]["source_chunk_ids"] == ["source"]
    msg = (await remediation.client.get(remediation.base + "/messages")).json()[
        "messages"
    ][-1]
    assert msg["kp_id"] == "C" and msg["source_chunk_ids"] == ["source"]


@pytest.mark.parametrize("action", [A.POP_QUIZ, A.FEYNMAN_RETELL, A.SOCRATIC_QUESTION])
async def test_recall_and_quiz_hidden(env, action):
    await turn(env, A.EXPLAIN_CONCEPT)
    if action == A.POP_QUIZ:
        env.fake.json_outputs = [choice_quiz()]
    events = await turn(env, action)
    assert events[1][1]["decision"]["action"] == action
    assert events[-1][1]["source_chunk_ids"] == []
    if action == A.POP_QUIZ:
        events = await turn(env, content="题意是什么？")
        assert events[-1][1]["source_chunk_ids"] == []
    history = (await env.client.get(env.base + "/messages")).json()["messages"]
    assert all(m["source_chunk_ids"] == [] for m in history[1:])
