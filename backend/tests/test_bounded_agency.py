import json
import sqlite3
from contextlib import closing

import pytest
from test_closed_loop_api import create_env, ingest_course, post_turn
from test_visuals_and_planner_v2 import WIDGET, plan

from app.domain.models import PolicyConstraints
from app.domain.models import StudentTurnIntent as I
from app.domain.models import TeachingAction as A
from app.domain.models import VisualMode as V
from app.engine import prompts
from app.engine.planner import align_plan


def rules(*actions):
    return PolicyConstraints(
        allowed_actions=list(actions), recommended_action=actions[0]
    )


OPEN = rules(A.FEYNMAN_RETELL, A.SOCRATIC_QUESTION, A.POP_QUIZ, A.EXPLAIN_CONCEPT)
CAPPED = rules(A.FEYNMAN_RETELL, A.SOCRATIC_QUESTION, A.POP_QUIZ)
RESCUE = rules(A.POP_QUIZ)
INITIAL = rules(A.EXPLAIN_CONCEPT, A.DIAGNOSE_PROBE)
MASTERED = rules(A.ADVANCE_NEXT, A.POP_QUIZ, A.EXPLAIN_CONCEPT)


@pytest.mark.parametrize("intent", list(I))
@pytest.mark.parametrize("policy", [OPEN, CAPPED, RESCUE, INITIAL, MASTERED])
def test_intent_guardrails(policy, intent):
    result = align_plan(
        policy,
        intent,
        A.ADVANCE_NEXT,
        V.INTERACTIVE_WIDGET,
        user_message="自由文本",
        previous_widget=True,
    )
    allowed = policy.allowed_actions
    if intent == I.OFF_TOPIC:
        assert result.effective_mode == "redirect"
        assert result.action == A.EXPLAIN_CONCEPT and result.guidance
    else:
        assert result.action in allowed
    if intent == I.SEEK_ANSWER:
        assert result.guidance and "拒绝代答" in result.guidance
        if A.SOCRATIC_QUESTION in allowed:
            assert result.action == A.SOCRATIC_QUESTION
        elif A.EXPLAIN_CONCEPT in allowed:
            assert result.effective_mode == "redirect"
        else:
            assert result.action == policy.recommended_action
    if intent == I.READY_TO_ADVANCE:
        if policy is MASTERED:
            assert result.action == A.ADVANCE_NEXT
        else:
            assert result.action in (A.POP_QUIZ, A.FEYNMAN_RETELL, A.DIAGNOSE_PROBE)
            assert "暂缓跳过" in result.guidance
    if intent == I.REQUEST_PRACTICE and A.POP_QUIZ in allowed:
        assert result.action == A.POP_QUIZ
    if intent == I.REQUEST_RETELL and A.FEYNMAN_RETELL in allowed:
        assert result.action == A.FEYNMAN_RETELL
    if intent == I.CONTINUE_LESSON:
        assert result.action == policy.recommended_action
    visual = V.NONE
    if intent in (I.REQUEST_WIDGET, I.REQUEST_VISUAL, I.ASK_EXPLAIN):
        if A.EXPLAIN_CONCEPT in allowed:
            assert result.action == A.EXPLAIN_CONCEPT
            visual = {
                I.REQUEST_WIDGET: V.INTERACTIVE_WIDGET,
                I.REQUEST_VISUAL: V.STEP_SVG,
            }.get(intent, V.NONE)
        else:
            assert result.action == policy.recommended_action and result.guidance
    assert result.visual_mode == visual


@pytest.mark.parametrize("intent", list(I))
def test_decline_visual(intent):
    result = align_plan(
        OPEN, intent, A.EXPLAIN_CONCEPT, V.STEP_SVG, decline_visual=True
    )
    assert result.visual_mode == V.NONE


def test_semantic_visual_gates():
    assert (
        align_plan(
            OPEN, I.REQUEST_WIDGET, A.FEYNMAN_RETELL, V.NONE, mode="branch"
        ).visual_mode
        == V.NONE
    )
    assert (
        align_plan(OPEN, I.ASK_EXPLAIN, A.FEYNMAN_RETELL, V.STEP_SVG).visual_mode
        == V.STEP_SVG
    )
    assert (
        align_plan(OPEN, I.OFF_TOPIC, A.FEYNMAN_RETELL, V.NONE).effective_mode
        == "teach"
    )


@pytest.fixture
async def env():
    async with create_env() as e:
        e.sid = (await ingest_course(e.client))["session"]["id"]
        e.fake.json_calls.clear()
        yield e


def read(env, sql):
    with closing(sqlite3.connect(env.db_path)) as db:
        return db.execute(sql).fetchall()


async def message(env, intent, content, action=A.FEYNMAN_RETELL, extra=()):
    env.fake.json_outputs = [
        plan("interactive_widget")
        | {
            "student_intent": intent,
            "action": action,
            "rationale": "不应展示的错误建议",
        },
        *extra,
    ]
    _, events = await post_turn(
        env.client, env.sid, request_id="msg", intent="message", content=content
    )
    assert events[-1][0] == "done"
    payload = json.loads(env.fake.json_calls[0]["messages"][-1]["content"])
    assert payload["latest_user_message"] == content
    decision = events[1][1]["decision"]
    assert (
        not {"student_intent", "decline_visual", "override_guidance"} & decision.keys()
    )
    assert "错误建议" not in decision["rationale"]
    log = read(
        env,
        "SELECT payload_json FROM learning_evidence WHERE evidence_type='intervention_log' ORDER BY rowid DESC",
    )[0][0]
    assert json.loads(log)["student_intent"] == intent
    return decision, events, json.loads(log)


async def explain(env, n=1):
    for i in range(n):
        await post_turn(
            env.client, env.sid, request_id=str(i), action_hint="EXPLAIN_CONCEPT"
        )


@pytest.mark.parametrize("count", [0, 1, 2])
async def test_redirect_preserves_entire_state_and_replay(env, count):
    await explain(env, count)
    before = read(env, "SELECT * FROM kp_states")
    content = "聊聊电影吧"
    d, events, log = await message(env, I.OFF_TOPIC, content)
    assert d["action"] == A.EXPLAIN_CONCEPT and d["visual_mode"] == V.NONE
    assert log["mode"] == "redirect"
    assert prompts.REDIRECT in env.fake.stream_calls[-1][0]["content"]
    assert {k for k, _ in events} == {
        "turn_started",
        "planning",
        "token",
        "state_update",
        "done",
    }
    assert read(env, "SELECT interaction_state FROM sessions") == [("idle",)]
    assert not read(env, "SELECT * FROM quiz_interactions")
    assert before == read(env, "SELECT * FROM kp_states")
    assert (
        len(
            read(
                env,
                "SELECT * FROM learning_evidence WHERE evidence_type='learning_exposure'",
            )
        )
        == count
    )
    _, replay = await post_turn(
        env.client, env.sid, request_id="msg", intent="message", content=content
    )
    assert replay[-1] == events[-1] and len(env.fake.json_calls) == 1


async def test_widget_overrules_retell(env):
    await explain(env)
    d, events, _ = await message(
        env, I.REQUEST_WIDGET, "能让我亲手拨动参数看看吗", extra=[WIDGET]
    )
    assert d["action"] == A.EXPLAIN_CONCEPT and d["visual_mode"] == V.INTERACTIVE_WIDGET
    assert events[-3][0] == "content_block"
    assert len(env.fake.json_calls) == 2


@pytest.mark.parametrize(
    "intent,count,action,phrase",
    [
        (I.REQUEST_WIDGET, 2, A.FEYNMAN_RETELL, "半分钟"),
        (I.SEEK_ANSWER, 1, A.SOCRATIC_QUESTION, "拒绝代答"),
        (I.SEEK_ANSWER, 0, A.EXPLAIN_CONCEPT, "拒绝代答"),
        (I.READY_TO_ADVANCE, 1, A.FEYNMAN_RETELL, "暂缓跳过"),
    ],
)
async def test_execution_guidance(env, intent, count, action, phrase):
    await explain(env, count)
    d, events, _ = await message(env, intent, "本轮最新请求")
    assert d["action"] == action and d["visual_mode"] == V.NONE
    system = env.fake.stream_calls[-1][0]["content"]
    assert phrase in system
    if intent == I.SEEK_ANSWER:
        context = json.loads(env.fake.stream_calls[-1][-1]["content"])
        assert not {"messages", "source_chunks", "last_feedback"} & context.keys()
        assert context["knowledge_point"].keys() == {"name"}
        assert "本轮最新请求" not in str(context)
    if action == A.FEYNMAN_RETELL:
        assert len(env.fake.json_calls) == 2
        assert env.fake.json_calls[-1]["messages"][0]["content"] == prompts.FEYNMAN_PERSONA_SYSTEM
    else:
        assert len(env.fake.json_calls) == 1
    assert read(env, "SELECT active_kp_id FROM sessions") == [("kp_1",)]
    assert not read(
        env, "SELECT 1 FROM kp_states WHERE mastery_score>0 OR qualitative_verified=1"
    )
    assert all(k != "quiz_card" for k, _ in events)
    starts = [data["block_type"] for k, data in events if k == "block_start"]
    assert starts == (["feynman_persona"] if action == A.FEYNMAN_RETELL else [])


async def test_mastered_advance_applies_to_path(env):
    with closing(sqlite3.connect(env.db_path)) as db:
        db.execute(
            "UPDATE kp_states SET qualitative_verified=1,mastery_score=1 WHERE kp_id='kp_1'"
        )
        db.commit()
    d, _, _ = await message(env, I.READY_TO_ADVANCE, "下一节", A.EXPLAIN_CONCEPT)
    assert d["action"] == A.ADVANCE_NEXT
    assert read(env, "SELECT active_kp_id FROM sessions") == [("kp_2",)]


async def test_five_field_semantic_review(env):
    with closing(sqlite3.connect(env.db_path)) as db:
        db.execute(
            "UPDATE kp_states SET qualitative_verified=1,mastery_score=1,independent_attempts=2"
        )
        db.commit()
    _, finish = await post_turn(env.client, env.sid, request_id="finish")
    assert finish[-1][0] == "done" and finish[-2][1]["course_completed"]
    env.fake.json_outputs = [
        {
            "student_intent": "request_widget",
            "decline_visual": False,
            "action": A.EXPLAIN_CONCEPT,
            "visual_mode": "none",
            "rationale": "复习",
        },
        WIDGET,
    ]
    _, events = await post_turn(
        env.client, env.sid, request_id="review", intent="message", content="想动手试试"
    )
    assert events[-1][0] == "done" and events[-3][0] == "content_block"
    assert read(env, "SELECT interaction_state FROM sessions") == [("completed",)]


@pytest.mark.parametrize("scenario", ["hint", "message", "fallback"])
async def test_single_action_routes(env, scenario):
    with closing(sqlite3.connect(env.db_path)) as db:
        db.execute("UPDATE kp_states SET consecutive_explains=2 WHERE kp_id='kp_1'")
        db.commit()
    if scenario == "message":
        d, _, log = await message(env, I.OFF_TOPIC, "看电影", A.DIAGNOSE_PROBE)
        assert log["mode"] == "redirect" and d["action"] == A.EXPLAIN_CONCEPT
        return
    hint = scenario == "hint"
    env.fake.json_outputs = [TimeoutError()]
    _, events = await post_turn(
        env.client,
        env.sid,
        request_id="r",
        intent="message",
        content="继续",
        action_hint="DIAGNOSE_PROBE" if hint else None,
    )
    assert events[-1][0] == "done"
    d = events[1][1]["decision"]
    assert d["action"] == A.DIAGNOSE_PROBE
    assert d["decision_source"] == ("user_intent_fastpath" if hint else "fallback")
    assert len(env.fake.json_calls) == (0 if hint else 1)
