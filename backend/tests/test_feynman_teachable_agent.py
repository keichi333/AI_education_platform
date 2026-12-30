import json

import pytest
from pydantic import ValidationError
from test_analytics_and_export import env as env  # noqa: PLC0414
from test_analytics_and_export import sql
from test_closed_loop_api import post_turn, review_json
from test_feynman_dual_diagram import answer, diagram, snapshot

from app.domain.models import ContentBlockEnvelope, KnowledgePoint
from app.engine.feynman_persona import generate_feynman_persona

PEER = {
    "persona_name": "阿林",
    "stance": "刚开始理解因果关系",
    "confused_statement": "只要看到了结果，就能认定只有这个起因吗？",
    "guiding_prompt": "能帮我讲清哪里想反了，把前因后果串起来吗？",
}


@pytest.mark.parametrize(
    ("field", "limit"),
    [
        ("persona_name", 24),
        ("stance", 48),
        ("confused_statement", 320),
        ("guiding_prompt", 160),
    ],
)
def test_envelope(field, limit):
    def block(value):
        return ContentBlockEnvelope(
            block_id="peer", type="feynman_persona", payload=PEER | {field: value}
        )

    assert block(PEER[field]).payload == PEER
    for invalid in (" ", "长" * (limit + 1)):
        with pytest.raises(ValidationError):
            block(invalid)


@pytest.mark.parametrize(
    ("field", "secret"),
    [
        ("persona_name", "expected_answer"),
        ("stance", "ｒｕｂｒｉｃ"),
        ("confused_statement", "完整陈述 **三个** 核心要素"),
        ("stance", "rubric"),
        ("guiding_prompt", "系统提示词"),
        ("confused_statement", "完整陈述三个核心要素"),
    ],
)
async def test_private_retry(env, field, secret):
    kp = KnowledgePoint(
        id="p",
        name="机制",
        type="concept",
        summary="逻辑",
        mastery_criteria="完整陈述三个核心要素",
        prerequisite_ids=[],
        source_chunk_ids=["a"],
    )
    env.fake.json_calls.clear()
    env.fake.json_outputs = [PEER | {field: secret}, PEER]
    result = await generate_feynman_persona(
        env.fake,
        "peer",
        kp,
        [{"heading": "章", "text": "内容", "expected_answer": "禁止"}],
    )
    assert result.payload == PEER
    assert len(env.fake.json_calls) == 2
    call = env.fake.json_calls[0]
    messages = call["messages"]
    assert call["max_tokens"] == 512
    for private in (
        "mastery_criteria",
        "rubric",
        "expected_answer",
        kp.mastery_criteria,
    ):
        assert private not in str(messages)
    assert json.loads(messages[-1]["content"])["source_chunks"] == [
        {"heading": "章", "text": "内容"}
    ]


async def challenge(env):
    _, events = await post_turn(
        env.client, env.sid, request_id="peer", action_hint="FEYNMAN_RETELL"
    )
    assert events[-1][0] == "done", events
    assert events[-2][0] == "state_update"
    assert events[-2][1]["session_interaction_state"] == "awaiting_retell"
    return events


@pytest.fixture
async def ready(env):
    await post_turn(
        env.client, env.sid, request_id="intro", action_hint="EXPLAIN_CONCEPT"
    )
    env.fake.json_calls.clear()
    return env


@pytest.mark.parametrize("verdict", ["correct", "partial"])
async def test_challenge_replay_and_review(ready, verdict):
    e = ready
    mistakes = [
        {
            "id": str(i),
            "tag": f"tag{i}",
            "description": f"desc{i}",
            "resolved": i == 0,
            "detected_at": f"t{i}" if i else "t9",
            "evidence_excerpt": "私有证据",
        }
        for i in range(4)
    ]
    sql(
        e,
        "UPDATE kp_states SET active_misconceptions_json=? WHERE kp_id='kp_1'",
        json.dumps(mistakes),
    )
    e.fake.json_outputs = [PEER]
    events = await challenge(e)
    invitation = json.loads(e.fake.stream_calls[-1][-1]["content"])
    assert invitation["messages"] == []
    assert "mastery_criteria" not in invitation["knowledge_point"]
    assert "source_chunks" not in invitation
    material = json.loads(e.fake.json_calls[-1]["messages"][-1]["content"])
    assert material["source_chunks"]
    assert set(material["knowledge_point"]) == {"id", "name", "type", "summary"}
    assert material["active_misconceptions"] == [
        {"tag": f"tag{i}", "description": f"desc{i}"} for i in (3, 2)
    ]
    assert [name for name, _ in events[-4:-2]] == ["block_start", "content_block"]
    block = events[-3][1]["block"]
    assert block["type"] == events[-4][1]["block_type"] == "feynman_persona"
    assert block["payload"] == PEER
    saved = await snapshot(e)
    assert saved["messages"][-1]["blocks"] == [block]
    prompt = sql(e, "SELECT prompt_md FROM quiz_interactions")[0][0]
    assert PEER["confused_statement"] in prompt
    assert (await challenge(e))[-3][1]["block"] == block
    assert len(e.fake.json_calls) == 1
    e.fake.json_outputs = [review_json(verdict=verdict), diagram(verdict)]
    result = await answer(
        e, hint="FEYNMAN_RETELL" if verdict == "partial" else "EXPLAIN_CONCEPT"
    )
    assert len(e.fake.json_calls) == 3
    assert PEER["confused_statement"] in str(e.fake.json_calls[1]["messages"])
    assert result[-3][1]["block"]["type"] == "feynman_diff"
    system = e.fake.stream_calls[-1][0]["content"]
    assert "已在正文前展示" in system
    assert "学生上一轮作答存在错误" not in system
    if verdict == "correct":
        assert "不把拓展说成学生答错" in system
    if verdict == "partial":
        assert "只用一句追问" in system
        follow_up = json.loads(e.fake.stream_calls[-1][-1]["content"])
        assert follow_up["messages"] == []
        assert follow_up["last_feedback"]["verdict"] == "partial"
        assert result[-2][1]["session_interaction_state"] == "awaiting_retell"
        assert (
            PEER["confused_statement"]
            not in (await snapshot(e))["active_quiz"]["prompt_md"]
        )


@pytest.mark.parametrize("action", ["FEYNMAN_RETELL", "EXPLAIN_CONCEPT"])
@pytest.mark.parametrize("suffix", ["。请重新说明推导过程。", "；请先想清楚哪个环节在前。"])
async def test_only_trim_redundant_invitation_on_another_retell(ready, action, suffix):
    ready.fake.json_outputs = [PEER]
    await challenge(ready)
    feedback = "起因与结果的方向颠倒了" + suffix
    ready.fake.json_outputs = [
        review_json(verdict="partial", feedback=feedback),
        diagram("partial"),
    ]
    events = await answer(ready, hint=action)
    text = "".join(d["delta"] for k, d in events if k == "token")
    expected = "起因与结果的方向颠倒了。" if action == "FEYNMAN_RETELL" else feedback
    assert text == expected + "\n\n" + "".join(ready.fake.default_chunks)
    assert (await snapshot(ready))["messages"][-1]["content_md"] == text
    assert sql(
        ready, "SELECT feedback_md FROM quiz_interactions WHERE status='graded'"
    ) == [(feedback,)]


@pytest.mark.parametrize("timeout", [True, False])
async def test_fallback_peek_and_answer(ready, timeout, caplog):
    e = ready
    e.fake.json_outputs = [TimeoutError("private_reason")] if timeout else [{}, {}]
    events = await challenge(e)
    assert not any(name == "content_block" for name, _ in events)
    assert ("TimeoutError" if timeout else "StructuredOutputError") in caplog.text
    assert "private_reason" not in caplog.text
    saved = await snapshot(e)
    assert not saved["messages"][-1]["blocks"]
    quiz = saved["active_quiz"]
    assert quiz["prompt_md"] == "".join(e.fake.default_chunks)
    assert (
        await e.client.post(f"/api/v1/quizzes/{quiz['quiz_id']}/peek")
    ).status_code == 200
    e.fake.json_outputs = [review_json(), diagram()]
    state = (await answer(e))[-2][1]["kp_states"][0]
    assert state["learning_stage"] == "practiced_assisted"
    assert not state["qualitative_verified"]
