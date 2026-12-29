import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from uuid import uuid4

import pytest
from test_closed_loop_api import (
    choice_quiz,
    create_env,
    ingest_course,
    post_turn,
    review_json,
)
from test_domain_dag import module
from test_feynman_dual_diagram import diagram

from app.domain import models, policy
from app.domain.models import KnowledgeType as K
from app.domain.models import KPState, MisconceptionItem
from app.domain.models import TeachingAction as A
from app.domain.scheduler import (
    build_review_queue,
    forgetting_risk,
    initial_retention,
    project_retention_public,
    rescale_desired_retention,
    retrievability,
    schedule_review,
)
from app.engine import evaluator
from app.storage import course_repo, turn_repo

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)
DAY = timedelta(days=1)


@pytest.mark.parametrize(
    "kind,days,difficulty",
    [
        (K.MEMORY, 0, 0.3),
        (K.CONCEPT, 3, 0.4),
        (K.PROCEDURE, 3, 0.5),
        (K.DESIGN, 14, 0.6),
    ],
)
def test_cold_start_and_decay(kind, days, difficulty):
    state = initial_retention(kind, NOW)
    assert state.difficulty == difficulty
    assert state.next_review_at == (NOW + days * DAY).isoformat()
    assert not state.review_count and not state.last_review_at
    curve = [retrievability(state, NOW + n * DAY) for n in (0, 1, 2, 30)]
    assert curve[0] == 1 and all(a > b for a, b in pairwise(curve))
    factor = 0.9 ** (-1 / 0.1542) - 1
    assert curve[1] == pytest.approx((1 + factor / state.stability_days) ** -0.1542)
    assert retrievability(state, NOW - DAY) == 1
    assert retrievability(state, NOW.replace(tzinfo=None)) == 1
    assert initial_retention(kind, NOW, 0.99).stability_days == state.stability_days
    assert schedule_review(None, kind, "ungraded", now=NOW) is None
    assert schedule_review(state, kind, "ungraded", now=NOW) is state


@pytest.mark.parametrize("kind", list(K))
def test_same_session_guard_and_schedule_anchor(kind):
    first = schedule_review(None, kind, "correct", now=NOW)
    current = first
    for i in range(1, 6):
        current = schedule_review(
            current, kind, "correct", now=NOW + timedelta(hours=i)
        )
        assert current.stability_days == first.stability_days
        assert current.next_review_at == first.next_review_at
        assert current.last_scheduled_at == first.last_scheduled_at
        assert current.review_count == 1 + i and current.retrievability == 1
        assert current.interval_index == first.interval_index
    assert first.review_count == 1
    scaled = rescale_desired_retention(current, kind, 0.95, NOW + DAY)
    assert scaled.next_review_at < first.next_review_at
    assert rescale_desired_retention(scaled, kind, 0.90, NOW + 10 * DAY) == current
    boundary = schedule_review(current, kind, "correct", now=NOW + timedelta(hours=11))
    later = schedule_review(current, kind, "correct", now=NOW + 10 * DAY)
    assert later.stability_days > boundary.stability_days > first.stability_days
    assert later.next_review_at > first.next_review_at
    assert later.difficulty < first.difficulty


@pytest.mark.parametrize("verdict", ["partial", "incorrect"])
def test_lapse_and_projection_do_not_erase_mastery(verdict):
    state = schedule_review(None, K.CONCEPT, "correct", now=NOW)
    lapse = schedule_review(state, K.CONCEPT, verdict, now=NOW + timedelta(minutes=10))
    assert lapse.lapse_count == 1 and lapse.scheduled_after_failure
    assert lapse.stability_days < state.stability_days
    assert lapse.next_review_at < state.next_review_at
    kp = KPState(
        kp_id="k",
        learning_stage="mastered",
        mastery_score=0.85,
        qualitative_verified=True,
    )
    assert project_retention_public({}, kp, NOW) is None
    kp.retention = lapse.model_dump()
    before = kp.model_copy(deep=True)
    future = kp.to_public("mastered", NOW + DAY * 2000)
    assert future.retention.is_due and future.retention.forgetting_risk == 1
    assert future.learning_stage == "mastered" and future.mastery_score == 0.85
    assert kp == before
    assert forgetting_risk(lapse, kp, NOW) == pytest.approx(0.1)
    kp.active_misconceptions = [
        MisconceptionItem(id="m", tag="t", description="d", detected_at=NOW.isoformat())
    ]
    assert forgetting_risk(lapse, kp, NOW) == pytest.approx(0.3)
    kp.active_misconceptions[0].resolved = True
    assert forgetting_risk(lapse, kp, NOW) == pytest.approx(0.1)


def test_queue_ties_and_not_started():
    m = module(*[(k, []) for k in "zyxabc"])
    m.knowledge_points[0].type = K.DESIGN
    states = {
        k.id: KPState(
            kp_id=k.id,
            learning_stage="covered",
            retention=initial_retention(k.type, NOW - 1000 * DAY).model_dump(),
        )
        for k in m.knowledge_points
    }
    states["a"].retention = {}
    states["b"].learning_stage = models.LearningStage.NOT_STARTED
    states["z"].retention["next_review_at"] = states["x"].retention["next_review_at"]
    states["c"].retention["next_review_at"] = (NOW - 1001 * DAY).isoformat()
    items = build_review_queue([m], states, NOW)
    assert [task.kp_id for task in items] == ["c", "x", "y", "z"]
    assert all(item.is_due and "已到期" in item.reason for item in items)


class Clock(datetime):
    instant = NOW

    @classmethod
    def now(cls, tz=None):
        return cls.instant.astimezone(tz)


@pytest.fixture
async def env(monkeypatch):
    for component in (course_repo, policy, evaluator, models, turn_repo):
        monkeypatch.setattr(component, "datetime", Clock)
    monkeypatch.setattr(Clock, "instant", NOW)
    async with create_env() as e:
        course = await ingest_course(e.client)
        e.sid = course["session"]["id"]
        e.pid = course["mastery_path"]["id"]
        e.path = f"/api/v1/paths/{e.pid}"
        e.queue = e.path + "/review-queue"
        e.settings = e.path + "/review-settings"
        e.snapshot = f"/api/v1/sessions/{e.sid}/messages"
        yield e


def rows(env, query, *params):
    with closing(sqlite3.connect(env.db_path)) as db, db:
        return db.execute(query, params).fetchall()


def stored(env):
    return json.loads(
        rows(env, "SELECT retention_json FROM kp_states WHERE kp_id='kp_1'")[0][0]
    )


async def turn(env, action, content=None):
    _, events = await post_turn(
        env.client,
        env.sid,
        request_id=str(uuid4()),
        action_hint=action,
        intent="message" if content else "continue",
        content=content,
    )
    assert events[-1][0] == "done", events
    return events


async def quiz(env, answer="A", assisted=False):
    env.fake.json_outputs = [choice_quiz()]
    events = await turn(env, A.POP_QUIZ)
    qid = events[2][1]["quiz"]["quiz_id"]
    url = f"/api/v1/quizzes/{qid}"
    if assisted:
        env.fake.json_outputs = [{"hint_text": "先看等式两侧。"}]
        assert (await env.client.post(url + "/hint")).status_code == 200
    r = await env.client.post(
        url + "/submit", json={"request_id": str(uuid4()), "answer": answer}
    )
    assert r.status_code == 200, r.text
    replay = await env.client.post(
        url + "/submit", json={"request_id": str(uuid4()), "answer": "B"}
    )
    assert replay.json() == r.json()
    return r.json()["kp_state"]


async def test_assisted_ungraded_and_independent_retell(env):
    await turn(env, A.EXPLAIN_CONCEPT)
    assert stored(env) == {}
    assert (await quiz(env, assisted=True))["retention"] is None
    assert stored(env) == {}
    await turn(env, A.FEYNMAN_RETELL)
    env.fake.json_outputs = [review_json("ask_clarification", "ungraded")]
    await turn(env, A.EXPLAIN_CONCEPT, "是什么意思？")
    assert stored(env) == {}
    qid = (await env.client.get(env.snapshot)).json()["active_quiz"]["quiz_id"]
    assert (await env.client.post(f"/api/v1/quizzes/{qid}/peek")).status_code == 200
    env.fake.json_outputs = [review_json(), diagram()]
    await turn(env, A.EXPLAIN_CONCEPT, "我认为前因导致后果。")
    assert stored(env) == {}
    await turn(env, A.FEYNMAN_RETELL)
    env.fake.json_outputs = [review_json(), diagram()]
    await turn(env, A.EXPLAIN_CONCEPT, "这次是我自己回答。")
    baseline = stored(env)
    assert baseline["review_count"] == 1
    await quiz(env, assisted=True)
    assert stored(env) == baseline


async def test_due_review_full_course_and_projection(env):
    await turn(env, A.EXPLAIN_CONCEPT)
    await turn(env, A.FEYNMAN_RETELL)
    env.fake.json_outputs = [review_json(), diagram()]
    await turn(env, A.EXPLAIN_CONCEPT, "我能解释这个概念。")
    state = await quiz(env)
    assert (
        state["learning_stage"] == "mastered"
        and state["retention"]["review_count"] == 2
    )
    rows(
        env,
        "UPDATE kp_states SET learning_stage='mastered',mastery_score=1,independent_attempts=2 WHERE kp_id='kp_2'",
    )
    rows(env, "UPDATE sessions SET interaction_state='completed'")
    Clock.instant = NOW + 5 * DAY
    queue = (await env.client.get(env.queue)).json()
    assert queue["due_count"] == 1 and "已到期 2 天" in queue["items"][0]["reason"]
    focus = await env.client.post(
        env.path + "/select-kp", json={"kp_id": "kp_1", "action": "focus"}
    )
    kp = focus.json()["kp_states"][0]
    assert kp["retention"]["is_due"] and kp["mastery_score"] == state["mastery_score"]
    for url in (env.snapshot, env.path):
        assert (await env.client.get(url)).json()["kp_states"][0] == kp
    assert "last_scheduled_at" not in kp["retention"]
    assert kp["retention"]["retrievability"] < 0.90
    updated = await quiz(env)
    assert updated["learning_stage"] == "mastered"
    assert updated["retention"]["review_count"] == 3
    assert not updated["retention"]["is_due"]
    assert updated["retention"]["next_review_at"] > Clock.instant.isoformat()
    assert (await env.client.get(env.queue)).json()["due_count"] == 0


async def test_due_procedure_lapse_preserves_mastery_and_issue_time_policy(env):
    rows(env, "UPDATE sessions SET active_kp_id='kp_2'")
    await turn(env, A.EXPLAIN_CONCEPT)
    await quiz(env)
    before = await quiz(env)
    assert before["learning_stage"] == "mastered"
    Clock.instant = NOW + 4 * DAY
    env.fake.json_outputs = [choice_quiz()]
    events = await turn(env, A.POP_QUIZ)
    qid = events[2][1]["quiz"]["quiz_id"]
    # Relaxing the target makes the KP no longer due, but cannot change the issued task.
    settings = await env.client.post(env.settings, json={"desired_retention": 0.7})
    assert settings.json()["due_count"] == 0
    response = await env.client.post(
        f"/api/v1/quizzes/{qid}/submit", json={"request_id": "lapse", "answer": "B"}
    )
    result = response.json()["kp_state"]
    assert result["bkt_p_mastery"] == before["bkt_p_mastery"]
    assert (
        json.loads(rows(env, "SELECT learner_profile_json FROM sessions")[0][0])[
            "independent_eval_count"
        ]
        == 2
    )
    assert result["learning_stage"] == "mastered"
    assert result["mastery_score"] == before["mastery_score"]
    assert result["retention"]["lapse_count"] == 1
    assert result["retention"]["stability_days"] < before["retention"]["stability_days"]
    assert result["retention"]["desired_retention"] == 0.7
    assert rows(
        env,
        "SELECT is_independent,is_scoring_evidence FROM learning_evidence WHERE assessment_id=? AND evidence_type='evaluation_record'",
        qid,
    ) == [(1, 0)]


async def test_replay_clock_is_stable_and_live_snapshot_ages(env):
    await turn(env, A.EXPLAIN_CONCEPT)
    await quiz(env)

    async def play():
        _, events = await post_turn(
            env.client, env.sid, request_id="same", action_hint=A.EXPLAIN_CONCEPT
        )
        return events[-2][1]["kp_states"][0]["retention"]

    snapshot = await play()
    Clock.instant = NOW + 4 * DAY
    assert await play() == snapshot
    assert not snapshot["is_due"]
    assert (await env.client.get(env.snapshot)).json()["kp_states"][0]["retention"][
        "is_due"
    ]


async def test_settings_and_queue(env):
    queue = (await env.client.get(env.queue)).json()
    assert queue.pop("strategy_id") == "daily_long_term"
    assert len(queue.pop("available_strategies")) == 4
    assert queue == {
        "path_id": env.pid,
        "items": [],
        "due_count": 0,
        "desired_retention": 0.9,
    }
    await turn(env, A.EXPLAIN_CONCEPT)
    first = await quiz(env)
    previous = stored(env)
    rows(
        env,
        "UPDATE kp_states SET learning_stage='covered',retention_json=? WHERE kp_id='kp_2'",
        initial_retention(K.PROCEDURE, NOW - 6 * DAY).model_dump_json(),
    )
    queue = (await env.client.get(env.queue)).json()
    assert queue["due_count"] == 1 and [t["kp_id"] for t in queue["items"]] == [
        "kp_2",
        "kp_1",
    ]
    assert queue["items"][0]["forgetting_risk"] > queue["items"][1]["forgetting_risk"]
    assert "当前记忆保持率" in queue["items"][0]["reason"]
    evidence = rows(env, "SELECT * FROM learning_evidence")
    for target in (0.7, 0.99, 0.90):
        r = await env.client.post(env.settings, json={"desired_retention": target})
        assert r.status_code == 200 and r.json()["desired_retention"] == target
        assert (await env.client.get(env.queue)).json() == r.json()
        new = stored(env)
        assert new == previous | {
            "desired_retention": target,
            "next_review_at": new["next_review_at"],
        }
        assert (new["next_review_at"] < previous["next_review_at"]) == (target > 0.9)
        assert rows(env, "SELECT * FROM learning_evidence") == evidence
        assert (await env.client.get(env.path)).json()["kp_states"][0][
            "state_version"
        ] == first["state_version"]
    assert stored(env) == previous


async def test_preference_before_first_review_and_invalid_requests(env):
    for target in (0.6999, 0.9901, None, "oops"):
        assert (
            await env.client.post(env.settings, json={"desired_retention": target})
        ).status_code == 422
    assert (
        await env.client.get("/api/v1/paths/missing/review-queue")
    ).status_code == 404
    assert (
        await env.client.post(
            "/api/v1/paths/missing/review-settings", json={"desired_retention": 0.9}
        )
    ).status_code == 404
    r = await env.client.post(env.settings, json={"desired_retention": 0.95})
    assert (
        r.json()["items"] == [] and (await env.client.get(env.queue)).json() == r.json()
    )
    assert not rows(env, "SELECT * FROM learning_evidence")
    assert all(
        k["retention"] is None
        for k in (await env.client.get(env.path)).json()["kp_states"]
    )
    await turn(env, A.EXPLAIN_CONCEPT)
    state = await quiz(env)
    assert state["retention"]["desired_retention"] == 0.95
    assert state["retention"]["next_review_at"] < (NOW + 3 * DAY).isoformat()
