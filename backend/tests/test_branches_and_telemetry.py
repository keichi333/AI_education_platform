import asyncio
import json
import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from test_closed_loop_api import (
    choice_quiz,
    create_env,
    ingest_course,
    parse_sse,
    post_turn,
)
from test_visuals_and_planner_v2 import STEP, WIDGET, plan


@pytest.fixture
async def env():
    async with create_env() as e:
        course = await ingest_course(e.client)
        e.sid = course["session"]["id"]
        e.path = course["mastery_path"]["id"]
        e.base = f"/api/v1/sessions/{e.sid}"
        e.services = e.app.state
        e.fake.stream_sequences = [["主线说明" + "长" * 510 + "限外内容"]]
        _, events = await post_turn(
            e.client, e.sid, request_id="intro", action_hint="EXPLAIN_CONCEPT"
        )
        e.mid = events[0][1]["message_id"]
        yield e


def rows(env, sql, *params):
    with closing(sqlite3.connect(env.db_path)) as db:
        return db.execute(sql, params).fetchall()


def text_anchor(mid):
    return {
        "message_id": mid,
        "block_id": "body",
        "text": "说明",
        "start": 2,
        "end": 4,
        "prefix": "",
        "suffix": "",
    }


async def branch(env, parent="main", mid=None, status=200, **changes):
    body = {
        "parent_thread_id": parent,
        "kp_id": "kp_1",
        "anchor_type": "text",
        "anchor": text_anchor(mid or env.mid),
    } | changes
    reply = await env.client.post(env.base + "/branches", json=body)
    assert reply.status_code == status, reply.text
    return reply.json()


async def ask(env, bid, question="解释一下", status=200, **kwargs):
    if status == 200 and not kwargs.get("compact") and not env.fake.json_outputs:
        env.fake.json_outputs = [{"visual_mode": "none"}]
    reply = await env.client.post(
        env.base + "/turn",
        json={
            "thread_id": bid,
            "request_id": str(uuid4()),
            "intent": "message",
            "content": question,
            **kwargs,
        },
    )
    assert reply.status_code == status, reply.text
    return parse_sse(reply.text)


async def messages(env, thread="main"):
    reply = await env.client.get(env.base + "/messages", params={"thread_id": thread})
    assert reply.status_code == 200
    return reply.json()


async def test_lineage_and_scoped_history(env):
    first = await branch(env)
    sibling = await branch(env)
    await ask(env, sibling["id"], "兄弟机密")
    env.fake.stream_sequences = [["父回答说明"]]
    events = await ask(env, first["id"], "父对话不相关内容")
    child = await branch(env, first["id"], events[0][1]["message_id"])
    for i in range(7):
        await ask(env, child["id"], f"追问{i}", compact=True)
    ctx = await env.services.memory_service.build_branch_context(
        env.sid, env.path, child["id"]
    )
    assert [len(line["parent_excerpt"]) for line in ctx["lineage"]] == [500, 5]
    assert ctx["lineage"][1]["parent_excerpt"] == "父回答说明"
    assert [r["content_md"] for r in ctx["messages"] if r["role"] == "user"] == [
        f"追问{i}" for i in range(1, 7)
    ]
    for forbidden in (
        "兄弟机密",
        "父对话不相关内容",
        "限外内容",
        "mastery_criteria",
        "rubric",
        "expected_answer",
        "追问0",
    ):
        assert forbidden not in str(ctx)
    result = (await env.client.get(env.base + "/branches")).json()
    assert [b["id"] for b in result] == [first["id"], sibling["id"], child["id"]]
    assert [b["message_count"] for b in result] == [2, 2, 14]
    assert len((await messages(env, child["id"]))["messages"]) == 14
    assert rows(
        env,
        "SELECT DISTINCT parent_thread_id FROM messages WHERE thread_id=?",
        child["id"],
    ) == [(first["id"],)]


async def test_depth_limit(env):
    parent = "main"
    mid = env.mid
    for _ in range(10):
        parent = (await branch(env, parent, mid))["id"]
        mid = (await ask(env, parent))[0][1]["message_id"]
    await branch(env, parent, mid, status=409)


async def test_ownership_and_errors(env):
    b = await branch(env)
    await branch(env, status=404, kp_id="missing")
    await branch(env, status=404, mid="missing")
    await branch(env, status=422, anchor_type="widget")
    await branch(env, b["id"], env.mid, status=404)
    await ask(env, "missing", status=404)
    await ask(env, b["id"], request_id="intro", status=409)
    second = (await ingest_course(env.client))["session"]["id"]
    env.base = f"/api/v1/sessions/{second}"
    await branch(env, b["id"], status=404)
    await ask(env, b["id"], status=404)
    assert (
        await env.client.get(env.base + "/messages", params={"thread_id": b["id"]})
    ).status_code == 404
    assert (
        await env.client.post(env.base + "/branches/" + b["id"] + "/resolve")
    ).status_code == 404


@pytest.mark.parametrize(
    ("action", "waiting"),
    [("POP_QUIZ", "awaiting_quiz"), ("FEYNMAN_RETELL", "awaiting_retell")],
)
async def test_pending_main_is_untouched(env, action, waiting):
    env.fake.json_outputs = [choice_quiz()]
    await post_turn(env.client, env.sid, request_id="verify", action_hint=action)
    before = await messages(env)
    assert before["session"]["interaction_state"] == waiting
    snapshots = {
        table: rows(env, f"SELECT * FROM {table}")
        for table in ("sessions", "quiz_interactions", "kp_states", "learning_evidence")
    }
    bid = (await branch(env))["id"]
    events = await ask(
        env, bid, "请画图", request_id="side", compact=True, action_hint="POP_QUIZ"
    )
    assert [x[0] for x in events] == [
        "turn_started",
        "planning",
        "token",
        "token",
        "done",
    ]
    assert events[1][1]["decision"]["allowed_actions"] == ["EXPLAIN_CONCEPT"]
    assert "2–4" in env.fake.stream_calls[-1][0]["content"]
    prompt = str(env.fake.stream_calls[-1])
    for forbidden in (
        "SECRET_",
        "expected_answer",
        "rubric",
        "哪一项表述最准确",
        "mastery_criteria",
    ):
        assert forbidden not in prompt
    count = len(env.fake.stream_calls)
    replay = await ask(env, bid, request_id="side")
    assert replay[0] == events[0] and len(env.fake.stream_calls) == count
    assert (await messages(env, bid))["active_quiz"] is None
    assert await messages(env) == before
    for table, original in snapshots.items():
        assert rows(env, f"SELECT * FROM {table}") == original


async def test_branch_svg(env):
    bid = (await branch(env))["id"]
    env.fake.json_outputs = [{"visual_mode": "step_svg"}, STEP]
    events = await ask(env, bid, "请画一个流程图")
    assert env.fake.json_calls[-2]["max_tokens"] == 96
    assert [n for n, _ in events][-3:] == ["block_start", "content_block", "done"]
    block = events[-2][1]["block"]
    assert block["type"] == "step_svg"
    assert (await messages(env, bid))["messages"][-1]["blocks"] == [block]
    assert len((await messages(env))["messages"]) == 1


@pytest.mark.parametrize("compact", [True, False])
async def test_branch_visual_fallback_and_compact_fast_path(env, compact):
    bid = (await branch(env))["id"]
    count = len(env.fake.json_calls)
    env.fake.json_outputs = [TimeoutError()]
    events = await ask(env, bid, "请配图", compact=compact)
    assert events[-1][0] == "done"
    assert events[1][1]["decision"]["visual_mode"] == "none"
    assert len(env.fake.json_calls) == count + (0 if compact else 1)


async def test_thread_locks_and_abort(env):
    first = (await branch(env))["id"]
    second = (await branch(env))["id"]
    service = env.services.orchestrator
    branch_stream = service.run_teaching_turn(
        env.sid, "busy", "message", "问题", thread_id=first
    )
    assert (await anext(branch_stream)).event == "turn_started"
    await ask(env, first, status=409)
    assert (
        await env.client.post(env.base + f"/branches/{first}/resolve")
    ).status_code == 409
    main = service.run_teaching_turn(
        env.sid, "main", "continue", action_hint="SOCRATIC_QUESTION"
    )
    assert (await anext(main)).event == "turn_started"
    try:
        assert (await ask(env, second))[-1][0] == "done"
        await branch_stream.aclose()
        assert (await messages(env))["session"]["interaction_state"] == "generating"
        assert (await messages(env, first))["messages"][-1]["status"] == "aborted"
    finally:
        await main.aclose()
        await branch_stream.aclose()
    env.fake.stream_sequences = [["部分", RuntimeError("fail")]]
    assert (await ask(env, first))[-1][0] == "error"
    assert (await messages(env))["session"]["interaction_state"] == "idle"
    assert (await ask(env, first))[-1][0] == "done"


SUMMARY = {
    "resolved": True,
    "one_line_summary": "理解方向",
    "clarified_points": ["方向"],
    "exposed_misconceptions": ["正负颠倒", "正负颠倒"],
    "prereq_gap_kp_id": "outside",
}


async def test_merge_back_and_repeated_resolution(env):
    bid = (await branch(env))["id"]
    await ask(env, bid)
    env.fake.json_outputs = [SUMMARY]
    url = env.base + f"/branches/{bid}/resolve"
    original = (await messages(env))["kp_states"][0]
    reply = await env.client.post(url, json={})
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["branch"]["status"] == "resolved_merged"
    assert body["branch"]["takeaway"]["prereq_gap_kp_id"] is None
    assert body["kp_state"]["state_version"] == original["state_version"] + 1
    assert body["kp_state"]["mastery_score"] == original["mastery_score"]
    call = env.fake.json_calls[-1]
    assert (
        call["max_tokens"] == 384
        and call["extra_body"]["thinking"]["type"] == "disabled"
    )
    count = len(env.fake.json_calls)
    assert (await env.client.post(url)).json()["branch"] == body["branch"]
    assert len(env.fake.json_calls) == count
    await ask(env, bid, status=409)
    assert rows(
        env,
        "SELECT thread_id,is_scoring_evidence FROM learning_evidence WHERE evidence_type='dialogue_signal'",
    ) == [(bid, 0)]
    ctx = await env.services.memory_service.build_turn_context(
        env.sid, env.path, "kp_1"
    )
    assert ctx.planner_summary["recent_branch_takeaways"] == ["理解方向"]
    assert ctx.planner_summary["active_misconceptions"] == ["正负颠倒"]
    assert await env.services.branch_repo.list_recent_takeaways(env.sid, "kp_2") == []


@pytest.mark.parametrize("scenario", ["empty", "close", "timeout", "correction"])
async def test_resolve_fallback(env, scenario):
    bid = (await branch(env))["id"]
    if scenario != "empty":
        await ask(env, bid)
    count = len(env.fake.json_calls)
    env.fake.json_outputs = [{}, {}] if scenario == "correction" else [TimeoutError()]
    action = "close" if scenario == "close" else "merge"
    reply = await env.client.post(
        env.base + f"/branches/{bid}/resolve", json={"action": action}
    )
    assert reply.status_code == 200
    result = reply.json()["branch"]
    if scenario == "close":
        assert result["status"] == "closed" and result["takeaway"] is None
        assert not await env.services.branch_repo.list_recent_takeaways(env.sid)
    else:
        assert (
            result["takeaway"]["one_line_summary"]
            and not result["takeaway"]["resolved"]
        )
    assert len(env.fake.json_calls) == count + {"timeout": 1, "correction": 2}.get(
        scenario, 0
    )


async def test_atomic_merge_rollback(env):
    bid = (await branch(env))["id"]
    await ask(env, bid)
    repo = env.services.branch_repo
    branch_before = await repo.get_branch(env.sid, bid)
    before = rows(env, "SELECT * FROM kp_states")
    async with repo.db.write() as conn:
        await conn.execute("""CREATE TRIGGER reject_update BEFORE UPDATE ON kp_states
            BEGIN SELECT RAISE(ABORT,'state unavailable'); END""")
    env.fake.json_outputs = [SUMMARY]
    with pytest.raises(sqlite3.IntegrityError, match="state unavailable"):
        await env.client.post(env.base + f"/branches/{bid}/resolve")
    assert await repo.get_branch(env.sid, bid) == branch_before
    assert rows(env, "SELECT * FROM kp_states") == before
    assert not rows(
        env, "SELECT 1 FROM learning_evidence WHERE evidence_type='dialogue_signal'"
    )


async def test_no_stale_merge(env):
    bid = (await branch(env))["id"]
    await ask(env, bid)
    started = asyncio.Event()
    resume = asyncio.Event()
    respond = env.fake.respond

    async def paused(**kwargs):
        started.set()
        await resume.wait()
        return await respond(**kwargs)

    env.fake._sdk.chat.completions.create = paused
    env.fake.json_outputs = [SUMMARY]
    task = asyncio.create_task(env.client.post(env.base + f"/branches/{bid}/resolve"))
    try:
        await asyncio.wait_for(started.wait(), 2)
        await ask(env, bid, "补充问题", compact=True)
    finally:
        resume.set()
    assert (await task).status_code == 409
    assert (await env.services.branch_repo.get_branch(env.sid, bid)).status == "open"
    assert not rows(
        env, "SELECT 1 FROM learning_evidence WHERE evidence_type='dialogue_signal'"
    )


async def test_widget_anchor_and_telemetry(env):
    env.fake.json_outputs = [plan("interactive_widget"), WIDGET]
    _, events = await post_turn(env.client, env.sid, request_id="widget")
    block_id = events[-3][1]["block"]["block_id"]
    params = {"x": 1.5, "check": False}
    anchor = {
        "message_id": events[0][1]["message_id"],
        "widget_title": "实验",
        "block_id": block_id,
        "params_snapshot": params,
    }
    bid = (await branch(env, anchor_type="widget", anchor=anchor))["id"]
    await ask(env, bid)
    ctx = json.loads(env.fake.stream_calls[-1][1]["content"])
    assert ctx["lineage"][0]["anchor"]["params_snapshot"] == params
    assert "js_functions" not in str(ctx)
    before = rows(env, "SELECT * FROM kp_states")
    body = {
        "kp_id": "kp_1",
        "block_id": block_id,
        "params_snapshot": params,
        "action": "adjust",
    }
    url = env.base + "/widget-telemetry"
    assert (await env.client.post(url, json=body)).json() == {"recorded": True}
    for changes in (
        {"action": " "},
        {"params_snapshot": {"a": [1]}},
        {"summary": "a" * 501},
        {"params_snapshot": {str(i): "字" * 500 for i in range(10)}},
        {"is_independent": True},
    ):
        assert (await env.client.post(url, json=body | changes)).status_code == 422
    for changes in ({"block_id": "unknown"}, {"kp_id": "kp_2"}, {"thread_id": bid}):
        assert (await env.client.post(url, json=body | changes)).status_code == 404
    assert rows(env, "SELECT * FROM kp_states") == before
    assert rows(
        env,
        "SELECT is_independent,is_scoring_evidence,score FROM learning_evidence WHERE evidence_type='behavior_signal'",
    ) == [(0, 0, None)]
