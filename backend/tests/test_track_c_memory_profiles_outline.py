"""Offline Track C contracts, including privacy, idempotency and transaction boundaries."""

import asyncio
import json
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
from test_analytics_and_export import env as env  # noqa: PLC0414 - shared pytest fixture
from test_analytics_and_export import quiz, sql, turn
from test_closed_loop_api import create_env, ingest_course, review_json, two_kp_dag
from test_remediation_stack import chain, save

from app.api import courses
from app.domain.models import SessionSummaryMemory
from app.domain.models import TeachingAction as A
from app.engine.memory_compressor import MemoryCompressor
from app.storage import migrations
from app.storage.course_repo import CourseRepository
from app.storage.database import connect_database
from app.storage.profile_repo import ProfileRepository

BASE = "/api/v1/courses"
PROFILE = "/api/v1/learner-profile"
INPUT = {"raw_text": "PRIVATE_SOURCE", "learning_goal": "了解材料", "title": "学习目标"}
SUMMARY = {
    "rolling_summary": "能用类比解释关系",
    "effective_analogies": ["天平"],
    "resolved_misconceptions": ["遗漏条件"],
    "key_breakthroughs": ["能独立复述"],
}


async def test_upgrade_v5(monkeypatch):
    async with connect_database(":memory:") as conn:
        with monkeypatch.context() as patch:
            patch.setattr(migrations, "_MIGRATIONS", migrations._MIGRATIONS[:5])
            assert await migrations.run_migrations(conn) == 5
        repo = CourseRepository(":memory:", conn)
        await save(repo, chain())
        before = dict((await conn.execute_fetchall("SELECT * FROM sessions"))[0])
        for _ in range(2):
            assert await migrations.run_migrations(conn) == 8
        assert (
            dict((await conn.execute_fetchall("SELECT * FROM sessions"))[0]) == before
        )
        assert not await conn.execute_fetchall("SELECT * FROM learner_profiles")
        assert (await ProfileRepository(repo.db).get_profile()).ability_theta == -0.6


async def test_profile_prior_evaluation_reset(env):
    default = (await env.client.get(PROFILE)).json()
    assert (
        default["profile_id"] == "default" and default["declared_level"] == "beginner"
    )
    assert default["ability_theta"] == -0.6 and default["total_independent_evals"] == 0
    sql(
        env,
        """UPDATE sessions SET learner_profile_json=json_set(learner_profile_json,
        '$.ability_theta',0.24,'$.independent_eval_count',1,'$.prior_knowledge','背景')""",
    )
    await turn(env, A.EXPLAIN_CONCEPT)
    await quiz(env, "A")
    first = (await env.client.get(PROFILE)).json()
    assert first["effective_level"] == "intermediate" and first["ability_theta"] > 0.25
    assert first["total_independent_evals"] == 1
    await turn(env, A.FEYNMAN_RETELL)
    env.fake.json_outputs = [
        review_json(verdict="partial", error_type="application"),
        {},
        {},
    ]
    await turn(env, A.EXPLAIN_CONCEPT, "我的理解")
    profile = (await env.client.get(PROFILE)).json()
    assert profile["total_independent_evals"] == 2
    assert profile["dominant_error_type"] == "application"
    assert profile["error_distribution"] == {"application": 1}
    env.fake.json_outputs = [two_kp_dag("下一门")]
    inherited = await ingest_course(env.client)
    assert inherited["session"]["ability_theta"] == profile["ability_theta"]
    assert inherited["session"]["effective_level"] == profile["effective_level"]
    assert "背景" not in str(inherited)
    assert (
        json.loads(env.fake.json_calls[-1]["messages"][-1]["content"])[
            "prior_knowledge"
        ]
        == "背景"
    )
    env.fake.json_outputs = [two_kp_dag("显式")]
    explicit = await env.client.post(
        BASE + "/ingest", json=INPUT | {"learner_level": "advanced"}
    )
    assert explicit.json()["session"]["ability_theta"] == 0.6
    history = sql(env, "SELECT * FROM sessions ORDER BY id")
    assert (await env.client.post(PROFILE + "/reset")).json() == default
    assert (await env.client.get(PROFILE)).json() == default
    assert sql(env, "SELECT * FROM sessions ORDER BY id") == history


@pytest.mark.parametrize(
    "total,cursor,due",
    [(7, 0, False), (8, 0, True), (11, 4, False), (12, 4, True), (12, 12, False)],
)
def test_compression_threshold(total, cursor, due):
    assert MemoryCompressor.should_compress(total, cursor) is due


async def test_compression_fallback_and_projection():
    old = SessionSummaryMemory(rolling_summary="早期摘要", compressed_upto_seq=4)
    messages = [
        {
            "seq_no": 5,
            "role": "user",
            "content_md": "回顾类比",
            "expected_answer": "SECRET",
            "rubric": "SECRET",
            "blocks_json": "SECRET",
        },
        {"seq_no": 6, "role": "assistant", "content_md": "SECRET", "thread_id": "side"},
    ]
    assert await MemoryCompressor.compress(old, messages, None) is old
    client = AsyncMock()
    client.complete_json.side_effect = RuntimeError("offline")
    assert await MemoryCompressor.compress(old, messages, client) is old
    payload = client.complete_json.call_args.args[0][-1]["content"]
    assert "SECRET" not in payload and "早期摘要" in payload and "回顾类比" in payload


def seed_messages(env, seqs):
    for seq in seqs:
        sql(
            env,
            """INSERT INTO messages(id,session_id,seq_no,role,kp_id,content_md,blocks_json,created_at,updated_at)
            VALUES(?,?,?,'assistant','kp_1',?,'[{"expected_answer":"SECRET","rubric":"SECRET"}]','t','t')""",
            f"m{seq}",
            env.sid,
            seq,
            f"片段-{seq}",
        )


async def test_background_compression_and_incremental_window(env):
    seed_messages(env, range(1, 8))
    started, release = asyncio.Event(), asyncio.Event()
    original = env.fake._sdk.chat.completions.create

    async def slow(**kwargs):
        started.set()
        await release.wait()
        return await original(**kwargs)

    env.fake._sdk.chat.completions.create = slow
    env.fake.json_outputs = [SUMMARY]
    try:
        await asyncio.wait_for(turn(env, A.EXPLAIN_CONCEPT), 3)
        await asyncio.wait_for(started.wait(), 3)
        env.fake._assert_no_write_lock()
    finally:
        release.set()
    await env.app.state.orchestrator.close()
    saved = json.loads(sql(env, "SELECT summary_memory_json FROM sessions")[0][0])
    assert (
        saved["compressed_upto_seq"] == 4
        and saved["rolling_summary"] == SUMMARY["rolling_summary"]
    )
    call = env.fake.json_calls[-1]
    assert (
        call["max_tokens"] == 384
        and call["extra_body"]["thinking"]["type"] == "disabled"
    )
    payload = call["messages"][-1]["content"]
    assert "SECRET" not in payload and "rubric" not in payload
    assert [r["content_md"] for r in json.loads(payload)["messages"]] == [
        f"片段-{i}" for i in range(1, 5)
    ]
    service = env.app.state.memory_service
    ctx = await service.build_turn_context(env.sid, env.pid, "kp_1")
    assert (
        ctx.planner_summary["memory_summary"]
        == ctx.executor_context["summary_memory"]
        == SUMMARY
    )
    assert len(ctx.executor_context["messages"]) == 4
    assert ctx.executor_context["messages"][0]["content_md"] == "片段-5"
    other = await service.build_turn_context(env.sid, env.pid, "kp_1", "side")
    assert "summary_memory" not in other.executor_context
    seed_messages(env, range(9, 13))
    env.fake.json_outputs = [{}, {}]
    await service.compress_history(env.sid, env.fake)
    assert (
        json.loads(sql(env, "SELECT summary_memory_json FROM sessions")[0][0]) == saved
    )
    env.fake.json_outputs = [SUMMARY | {"rolling_summary": "合并后"}]
    await service.compress_history(env.sid, env.fake)
    next_payload = json.loads(env.fake.json_calls[-1]["messages"][-1]["content"])
    assert (
        next_payload["previous"] == SUMMARY
        and next_payload["messages"][0]["content_md"] == "片段-5"
    )
    assert (
        json.loads(sql(env, "SELECT summary_memory_json FROM sessions")[0][0])[
            "compressed_upto_seq"
        ]
        == 8
    )


async def preview(e, upload=False):
    e.fake.json_outputs = [two_kp_dag("教材", kp1_type="memory")]
    kwargs = (
        {
            "files": {"file": ("book.md", b"PRIVATE_SOURCE")},
            "data": {"learning_goal": "了解材料", "title": "学习目标"},
        }
        if upload
        else {"json": INPUT}
    )
    response = await e.client.post(BASE + "/preview-path", **kwargs)
    assert response.status_code == 200, response.text
    assert (
        "raw_text" not in response.text
        and "chunks" not in response.text
        and "PRIVATE_SOURCE" not in response.text
    )
    data = response.json()
    return {"draft_id": data["draft_id"], "modules": data["modules"]}


@pytest.mark.parametrize("upload", [False, True])
async def test_preview_commit_reorder_declare_and_consume(upload):
    async with create_env() as e:
        body = await preview(e, upload)
        assert (await e.client.get(BASE)).json() == []
        assert not sql(e, "SELECT id FROM sessions")
        module = body["modules"][0]
        k2 = module["knowledge_points"].pop()
        k2["name"] = "修改后"
        body["modules"].insert(
            0, module | {"id": "other", "order": 0, "knowledge_points": [k2]}
        )
        body.update(title="新标题", pre_mastered_kp_ids=["kp_1"])
        response = await e.client.post(BASE + "/commit-path", json=body)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["course"]["title"] == "新标题"
        path = result["mastery_path"]
        assert [m["order"] for m in path["modules"]] == [1, 2]
        assert path["modules"][0]["knowledge_points"][0]["name"] == "修改后"
        assert result["session"]["active_kp_id"] == path["current_kp_id"] == "kp_2"
        assert result["path_progress_pct"] == 50
        restored = (await e.client.get("/api/v1/paths/" + path["id"])).json()
        states = {k["kp_id"]: k for k in restored["kp_states"]}
        assert (
            states["kp_1"]["annotation"] == "mastered"
            and states["kp_1"]["qualitative_verified"]
        )
        assert (
            states["kp_1"]["mastery_score"] == 1
            and states["kp_1"]["independent_attempts"] == 0
        )
        assert sql(
            e,
            "SELECT kp_id,evidence_type,is_scoring_evidence,json_extract(payload_json,'$.event') FROM learning_evidence",
        ) == [("kp_1", "intervention_log", 0, "pre_mastered_declared")]
        assert (
            await e.client.post(BASE + "/commit-path", json=body)
        ).status_code == 404
        assert len(e.fake.json_calls) == 1


async def test_invalid_edits_preserve_draft_and_all_skipped():
    async with create_env() as e:
        original = await preview(e)
        for invalid in ("cycle", "dangling", "source", "empty", "unknown", "duplicate"):
            body = deepcopy(original)
            points = body["modules"][0]["knowledge_points"]
            if invalid == "cycle":
                points[0]["prerequisite_ids"] = ["kp_2"]
            elif invalid == "dangling":
                points.pop(0)
            elif invalid == "source":
                points[0]["source_chunk_ids"] = ["not_found"]
            elif invalid == "empty":
                points.clear()
            elif invalid == "unknown":
                body["pre_mastered_kp_ids"] = ["missing"]
            else:
                points.append(points[0])
            assert (
                await e.client.post(BASE + "/commit-path", json=body)
            ).status_code == 422
        assert not sql(e, "SELECT id FROM courses")
        original["modules"][0]["knowledge_points"].pop()
        original["pre_mastered_kp_ids"] = ["kp_1"]
        responses = await asyncio.gather(
            *(e.client.post(BASE + "/commit-path", json=original) for _ in range(2))
        )
        assert sorted(r.status_code for r in responses) == [200, 404]
        result = next(r.json() for r in responses if r.status_code == 200)
        assert result["course_completed"] and result["path_progress_pct"] == 100
        assert result["session"]["interaction_state"] == "completed"
        assert (
            result["session"]["active_kp_id"]
            is result["mastery_path"]["current_kp_id"]
            is None
        )
        assert len(sql(e, "SELECT id FROM courses")) == 1


async def test_ttl_cache_and_preview_failure(monkeypatch):
    async with create_env() as e:
        e.fake.json_outputs = [{}, {}]
        assert (
            await e.client.post(BASE + "/preview-path", json=INPUT)
        ).status_code == 422
        assert not sql(e, "SELECT id FROM courses")
        monkeypatch.setattr(courses, "monotonic", lambda: 0)
        first = await preview(e)
        cache = e.app.state.path_drafts
        seed = cache.get(first["draft_id"])
        for _ in range(20):
            key = cache.store(seed.course, seed.profile)
        assert (
            await e.client.post(BASE + "/commit-path", json=first)
        ).status_code == 404
        monkeypatch.setattr(courses, "monotonic", lambda: 1800)
        assert (
            await e.client.post(BASE + "/commit-path", json=first | {"draft_id": key})
        ).status_code == 404


async def test_completion_and_assistance_counts(env):
    # First node is declared via the preview flow. The second needs two independent attempts.
    body = await preview(env)
    result = await env.client.post(
        BASE + "/commit-path", json=body | {"pre_mastered_kp_ids": ["kp_1"]}
    )
    env.sid = result.json()["session"]["id"]
    await turn(env, A.EXPLAIN_CONCEPT)
    await quiz(env, "A", assisted=True)
    assert (await env.client.get(PROFILE)).json()["total_independent_evals"] == 0
    await quiz(env, "A")
    await quiz(env, "A")
    profile = (await env.client.get(PROFILE)).json()
    assert profile["courses_completed_count"] == 1
    assert profile["total_independent_evals"] == 2
    assert "completed_course_ids" not in profile


async def test_summary_write_compare_and_swap(env):
    repo = env.app.state.memory_service.repo
    raw, _, _ = await repo.compression_window(env.sid)
    newer = SessionSummaryMemory(compressed_upto_seq=12, rolling_summary="最新")
    await repo.save_summary(env.sid, raw, newer)
    await repo.save_summary(
        env.sid,
        raw,
        SessionSummaryMemory(compressed_upto_seq=4, rolling_summary="过期"),
    )
    assert (await repo.compression_window(env.sid))[1] == newer
