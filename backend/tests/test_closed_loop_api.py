import asyncio
import json
import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import httpx
import pytest

from app.config import Settings
from app.engine.llm_client import OpenAICompatLLMClient
from app.main import create_app

INGEST = "/api/v1/courses/ingest"
SNAPSHOT_KEYS = {
    "session",
    "messages",
    "active_quiz",
    "kp_states",
    "path_progress_pct",
    "course_completed",
    "all_remaining_deferred",
}
FORBIDDEN_PUBLIC_KEYS = {
    "expected_answer",
    "accepted_answers",
    "accepted_answers_json",
    "rubric",
    "raw_text",
    "chunks",
    "chunks_json",
    "summary_memory",
    "summary_memory_json",
    "learner_profile",
    "learner_profile_json",
    "prior_knowledge",
    "teaching_strategy",
    "modules_json",
}


def make_settings(db_path: Path | str) -> Settings:
    return Settings(
        _env_file=None,
        database_path=str(db_path),
        embedding_provider="disabled",
        llm_api_key="",
        deepseek_api_key="",
        llm_dag_thinking=False,
    )


def two_kp_dag(
    module_name: str = "核心模块",
    kp1_type: str = "concept",
    kp2_type: str = "procedure",
    chunk_id: str = "chunk_0001",
) -> dict:
    return {
        "modules": [
            {
                "id": "mod_1",
                "order": 1,
                "name": module_name,
                "objective": "掌握核心概念与求解步骤",
                "knowledge_points": [
                    {
                        "id": "kp_1",
                        "name": f"{module_name}-概念",
                        "type": kp1_type,
                        "summary": "概念核心定义与因果关系",
                        "mastery_criteria": "能用自己的话解释概念并独立完成应用题",
                        "prerequisite_ids": [],
                        "source_chunk_ids": [chunk_id],
                    },
                    {
                        "id": "kp_2",
                        "name": f"{module_name}-应用",
                        "type": kp2_type,
                        "summary": "标准计算与推导步骤",
                        "mastery_criteria": "能连续两次独立完成标准应用题",
                        "prerequisite_ids": ["kp_1"],
                        "source_chunk_ids": [chunk_id],
                    },
                ],
            }
        ]
    }


def choice_quiz(**overrides) -> dict:
    return {
        "question_type": "single_choice",
        "prompt_md": "根据本节内容，哪一项表述最准确？",
        "options": [
            {"key": "A", "text": "保持等式两边同增同减"},
            {"key": "B", "text": "只改变等式左侧的系数"},
        ],
        "expected_answer": "A",
        "accepted_answers": ["A"],
        "distractor_misconceptions": {
            "B": {
                "misconception_tag": "忽略等式平衡",
                "error_type": "application",
                "diagnosis": "只关注了局部变化，请检查操作前后两边的关系。",
            }
        },
        "rubric": "SECRET_RUBRIC_ONLY_SERVER",
        "explanation": "SECRET_EXPLANATION_AFTER_GRADE",
    } | overrides


def numeric_quiz(**overrides) -> dict:
    return {
        "question_type": "numeric",
        "prompt_md": "求方程 $2x + 4 = 10$ 的解 $x$。",
        "options": [],
        "expected_answer": "3",
        "accepted_answers": ["3", "x=3"],
        "rubric": "SECRET_NUMERIC_RUBRIC",
        "explanation": "移项得 2x=6，两边除以 2 得 x=3。",
    } | overrides


def review_json(
    intent: str = "answer",
    verdict: str = "correct",
    feedback: str = "思路清晰。",
    error_type: str | None = None,
    misconception_tag: str | None = None,
) -> dict:
    return {
        "user_intent": intent,
        "verdict": verdict,
        "error_type": error_type,
        "misconception_tag": misconception_tag,
        "feedback_md": feedback,
    }


class FakeLLMClient(OpenAICompatLLMClient):
    """Offline fake replacing only the transport layer, exercising production validation."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.model = "offline-fake"
        self.json_outputs: list = []
        self.stream_sequences: list[list] = []
        self.default_chunks: list = ["讲解片段一。", "讲解片段二。"]
        self.json_calls: list[dict] = []
        self.stream_calls: list[list[dict]] = []
        self._sdk = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=self.respond))
        )

    def _assert_no_write_lock(self) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=0.5)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.rollback()

    async def respond(self, *, messages, **kwargs):
        self._assert_no_write_lock()
        self.json_calls.append({"messages": list(messages), **kwargs})
        if self.json_outputs:
            output = self.json_outputs.pop(0)
        else:
            payload = json.loads(messages[-1]["content"])
            chunk = payload["chunks"][0]
            output = two_kp_dag(
                module_name=chunk["heading"] or chunk["text"][:16],
                chunk_id=chunk["chunk_id"],
            )
        if isinstance(output, Exception):
            raise output
        content = (
            output
            if isinstance(output, str)
            else json.dumps(output, ensure_ascii=False)
        )
        choice = SimpleNamespace(
            finish_reason="stop", message=SimpleNamespace(content=content)
        )
        return SimpleNamespace(model=self.model, choices=[choice])

    async def stream_text(self, messages, options):
        self._assert_no_write_lock()
        self.stream_calls.append(list(messages))
        chunks = (
            self.stream_sequences.pop(0)
            if self.stream_sequences
            else list(self.default_chunks)
        )
        for item in chunks:
            if isinstance(item, Exception):
                raise item
            if isinstance(item, asyncio.Event):
                item.set()
                await asyncio.Future()
            yield item


def parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    event_name = ""
    data_lines: list[str] = []
    for line in raw_text.splitlines():
        if line == "":
            if data_lines:
                events.append((event_name, json.loads("\n".join(data_lines))))
            event_name = ""
            data_lines = []
        elif line.startswith("event:"):
            event_name = line.partition(":")[2].strip()
        elif line.startswith("data:"):
            data_lines.append(line.partition(":")[2].lstrip(" "))
    if data_lines:
        events.append((event_name, json.loads("\n".join(data_lines))))
    return events


def assert_public_dto(obj, forbidden_values: tuple[str, ...] = ()) -> None:
    if isinstance(obj, dict):
        overlap = FORBIDDEN_PUBLIC_KEYS.intersection(obj.keys())
        assert not overlap, f"Leaked private keys: {overlap}"
        for value in obj.values():
            assert_public_dto(value, forbidden_values)
    elif isinstance(obj, list):
        for item in obj:
            assert_public_dto(item, forbidden_values)
    elif isinstance(obj, str) and forbidden_values:
        for secret in forbidden_values:
            assert secret not in obj, f"Leaked secret string: {secret}"


@asynccontextmanager
async def create_env(llm_client_factory=FakeLLMClient):
    with TemporaryDirectory() as directory:
        db_path = Path(directory) / "tutor.db"
        fake = llm_client_factory(db_path) if llm_client_factory else None
        app = create_app(make_settings(db_path), llm_client=fake)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                yield SimpleNamespace(client=client, fake=fake, db_path=db_path, app=app)


async def ingest_course(
    client: httpx.AsyncClient,
    *,
    sample_id: str | None = None,
    raw_text: str | None = "等式两边同时加减同一个数，等式仍然成立。",
    learning_goal: str = "理解并掌握核心知识点",
) -> dict:
    body: dict = {"learning_goal": learning_goal}
    if sample_id is not None:
        body["sample_id"] = sample_id
    else:
        body["raw_text"] = raw_text
    response = await client.post(INGEST, json=body)
    assert response.status_code == 200, response.text
    return response.json()


async def post_turn(
    client: httpx.AsyncClient,
    session_id: str,
    *,
    request_id: str,
    intent: str = "continue",
    content: str | None = None,
    action_hint: str | None = None,
) -> tuple[httpx.Response, list[tuple[str, dict]]]:
    payload: dict = {"request_id": request_id, "intent": intent}
    if content is not None:
        payload["content"] = content
    if action_hint is not None:
        payload["action_hint"] = action_hint
    response = await client.post(f"/api/v1/sessions/{session_id}/turn", json=payload)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
    return response, parse_sse(response.text)


async def test_scenario_01_two_samples_generate_distinct_dags():
    async with create_env() as env:
        samples = (await env.client.get("/api/v1/samples")).json()
        assert len(samples) >= 2
        paths = []
        for sample in samples[:2]:
            ingested = await ingest_course(
                env.client,
                sample_id=sample["sample_id"],
                learning_goal=sample["recommended_goal"],
            )
            assert_public_dto(ingested)
            paths.append(ingested)
        names_a = [
            kp["name"]
            for m in paths[0]["mastery_path"]["modules"]
            for kp in m["knowledge_points"]
        ]
        names_b = [
            kp["name"]
            for m in paths[1]["mastery_path"]["modules"]
            for kp in m["knowledge_points"]
        ]
        assert names_a != names_b
        for item in paths:
            snapshot = (
                await env.client.get(
                    f"/api/v1/sessions/{item['session']['id']}/messages?thread_id=main"
                )
            ).json()
            assert set(snapshot) == SNAPSHOT_KEYS
            assert snapshot["messages"] == []
            assert snapshot["active_quiz"] is None


async def test_scenario_02_start_intent_covers_without_fake_user_message():
    async with create_env() as env:
        ingested = await ingest_course(env.client)
        sid = ingested["session"]["id"]

        _, events = await post_turn(
            env.client,
            sid,
            request_id="turn-start-1",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )
        names = [name for name, _ in events]
        assert names == [
            "turn_started",
            "planning",
            "token",
            "token",
            "state_update",
            "done",
        ]
        state_payload = events[-2][1]
        kp1 = next(k for k in state_payload["kp_states"] if k["kp_id"] == "kp_1")
        assert kp1["learning_stage"] == "covered"
        assert kp1["mastery_score"] == 0.0
        assert state_payload["course_completed"] is False

        snapshot = (
            await env.client.get(f"/api/v1/sessions/{sid}/messages?thread_id=main")
        ).json()
        assert set(snapshot) == SNAPSHOT_KEYS
        assert_public_dto(snapshot)
        assert len(snapshot["messages"]) == 1
        assert snapshot["messages"][0]["role"] == "assistant"
        assert snapshot["messages"][0]["status"] == "completed"
        assert snapshot["messages"][0]["content_md"] == "讲解片段一。讲解片段二。"
        assert snapshot["messages"][0]["decision"]["action"] == "EXPLAIN_CONCEPT"

        # Idempotent replay of completed turn does not call LLM again or duplicate messages.
        stream_count_before = len(env.fake.stream_calls)
        _, replayed = await post_turn(
            env.client,
            sid,
            request_id="turn-start-1",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )
        assert len(env.fake.stream_calls) == stream_count_before
        assert replayed[0][1]["turn_id"] == events[0][1]["turn_id"]
        assert replayed[-1][0] == "done"
        snapshot_after = (
            await env.client.get(f"/api/v1/sessions/{sid}/messages?thread_id=main")
        ).json()
        assert len(snapshot_after["messages"]) == 1


async def test_scenario_03_guardrail_blocks_third_consecutive_explain():
    async with create_env() as env:
        ingested = await ingest_course(env.client)
        sid = ingested["session"]["id"]

        await post_turn(
            env.client,
            sid,
            request_id="exp-1",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )
        await post_turn(
            env.client,
            sid,
            request_id="exp-2",
            intent="continue",
            action_hint="EXPLAIN_CONCEPT",
        )

        # Turn 3: even if client hints EXPLAIN_CONCEPT, Layer-1 guardrail removes it.
        env.fake.json_outputs.append(
            {
                "action": "FEYNMAN_RETELL",
                "target_difficulty": "easy",
                "scaffolding_level": "high",
                "rationale": "已连续讲解两轮，切入费曼检验。",
            }
        )
        _, events = await post_turn(
            env.client,
            sid,
            request_id="exp-3",
            intent="continue",
            action_hint="EXPLAIN_CONCEPT",
        )
        decision = events[1][1]["decision"]
        assert "EXPLAIN_CONCEPT" not in decision["allowed_actions"]
        assert decision["action"] != "EXPLAIN_CONCEPT"
        assert decision["action"] == "FEYNMAN_RETELL"


async def test_scenario_04_pop_quiz_sse_and_messages_never_leak_secrets():
    async with create_env() as env:
        ingested = await ingest_course(env.client)
        sid = ingested["session"]["id"]
        await post_turn(
            env.client,
            sid,
            request_id="s4-exp",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )

        env.fake.json_outputs.append(choice_quiz())
        _, events = await post_turn(
            env.client,
            sid,
            request_id="s4-quiz",
            intent="continue",
            action_hint="POP_QUIZ",
        )
        assert [name for name, _ in events] == [
            "turn_started",
            "planning",
            "quiz_card",
            "state_update",
            "done",
        ]
        secrets = ("SECRET_RUBRIC_ONLY_SERVER", "SECRET_EXPLANATION_AFTER_GRADE")
        assert_public_dto([payload for _, payload in events], secrets)

        quiz_card = events[2][1]["quiz"]
        assert quiz_card["status"] == "awaiting_input"
        assert quiz_card["explanation"] is None
        assert quiz_card["verdict"] is None
        assert quiz_card["hint_text"] is None
        assert quiz_card["assistance_used"] is False

        # Even if a pre-generated hint exists in DB while assistance_used=0,
        # GET /messages must never expose it before /hint is called.
        with closing(sqlite3.connect(env.db_path)) as db:
            db.execute(
                "UPDATE quiz_interactions SET hint_text=? WHERE id=?",
                ("SECRET_PREGENERATED_HINT", quiz_card["quiz_id"]),
            )
            db.commit()

        snapshot = (
            await env.client.get(f"/api/v1/sessions/{sid}/messages?thread_id=main")
        ).json()
        assert_public_dto(snapshot, (*secrets, "SECRET_PREGENERATED_HINT"))
        assert snapshot["session"]["interaction_state"] == "awaiting_quiz"
        assert snapshot["active_quiz"]["quiz_id"] == quiz_card["quiz_id"]
        assert snapshot["active_quiz"]["hint_text"] is None
        assert snapshot["active_quiz"]["explanation"] is None
        quiz_block = snapshot["messages"][-1]["blocks"][0]
        assert quiz_block["type"] == "quiz_card"
        assert quiz_block["payload"]["hint_text"] is None
        assert quiz_block["payload"]["explanation"] is None


async def test_scenario_05_duplicate_quiz_submit_is_idempotent_single_score():
    async with create_env() as env:
        ingested = await ingest_course(env.client)
        sid = ingested["session"]["id"]
        await post_turn(
            env.client,
            sid,
            request_id="s5-exp",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )
        env.fake.json_outputs.append(choice_quiz())
        _, events = await post_turn(
            env.client,
            sid,
            request_id="s5-quiz",
            intent="continue",
            action_hint="POP_QUIZ",
        )
        quiz_id = events[2][1]["quiz"]["quiz_id"]

        first = await env.client.post(
            f"/api/v1/quizzes/{quiz_id}/submit",
            json={"request_id": "sub-1", "answer": "A"},
        )
        assert first.status_code == 200, first.text
        first_body = first.json()
        assert first_body["quiz"]["status"] == "graded"
        assert first_body["quiz"]["verdict"] == "correct"
        assert first_body["quiz"]["explanation"] == "SECRET_EXPLANATION_AFTER_GRADE"
        assert first_body["kp_state"]["independent_attempts"] == 1
        assert first_body["kp_state"]["independent_application_successes"] == 1
        assert first_body["kp_state"]["mastery_score"] == 0.55
        assert_public_dto(first_body, ("SECRET_RUBRIC_ONLY_SERVER",))

        # Double-click with same request_id and retry with different request_id/answer.
        for req_id, ans in (("sub-1", "A"), ("sub-2", "B")):
            dup = await env.client.post(
                f"/api/v1/quizzes/{quiz_id}/submit",
                json={"request_id": req_id, "answer": ans},
            )
            assert dup.status_code == 200
            assert dup.json() == first_body

        with closing(sqlite3.connect(env.db_path)) as db:
            scoring_count = db.execute(
                """SELECT COUNT(*) FROM learning_evidence
                WHERE assessment_id=? AND evidence_type='evaluation_record'
                  AND is_scoring_evidence=1 AND voided=0""",
                (quiz_id,),
            ).fetchone()[0]
            assert scoring_count == 1

        snapshot = (
            await env.client.get(f"/api/v1/sessions/{sid}/messages?thread_id=main")
        ).json()
        assert snapshot["active_quiz"] is None
        assert snapshot["session"]["interaction_state"] == "idle"
        assert snapshot["messages"][-1]["blocks"][0]["payload"]["status"] == "graded"
        assert snapshot["messages"][-1]["blocks"][0]["payload"]["verdict"] == "correct"


async def test_scenario_06_hint_persists_and_blocks_independent_mastery():
    async with create_env() as env:
        ingested = await ingest_course(env.client)
        sid = ingested["session"]["id"]
        await post_turn(
            env.client,
            sid,
            request_id="s6-exp",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )
        env.fake.json_outputs.append(numeric_quiz())
        _, events = await post_turn(
            env.client,
            sid,
            request_id="s6-quiz",
            intent="continue",
            action_hint="POP_QUIZ",
        )
        quiz_id = events[2][1]["quiz"]["quiz_id"]

        env.fake.json_outputs.append({"hint_text": "先把常数项移到等号右侧。"})
        hint_calls_before = len(env.fake.json_calls)
        hint_res = await env.client.post(f"/api/v1/quizzes/{quiz_id}/hint")
        assert hint_res.status_code == 200, hint_res.text
        assert hint_res.json() == {
            "quiz_id": quiz_id,
            "hint_text": "先把常数项移到等号右侧。",
            "hint_level": 1,
            "hints_given": ["先把常数项移到等号右侧。"],
            "max_hints": 3,
            "has_more_hints": True,
            "assistance_used": True,
        }
        # Repeat /hint is idempotent without calling LLM again.
        hint_again = await env.client.post(f"/api/v1/quizzes/{quiz_id}/hint")
        assert hint_again.status_code == 200
        assert hint_again.json() == hint_res.json()
        assert len(env.fake.json_calls) == hint_calls_before + 1

        # Refreshing /messages reflects assistance_used and hint_text.
        snapshot = (
            await env.client.get(f"/api/v1/sessions/{sid}/messages?thread_id=main")
        ).json()
        assert snapshot["active_quiz"]["assistance_used"] is True
        assert snapshot["active_quiz"]["hint_text"] == "先把常数项移到等号右侧。"

        # Submitting the right answer after /hint only advances practiced_assisted.
        submit = await env.client.post(
            f"/api/v1/quizzes/{quiz_id}/submit",
            json={"request_id": "s6-sub", "answer": "3"},
        )
        assert submit.status_code == 200
        body = submit.json()
        assert body["quiz"]["verdict"] == "correct"
        assert body["quiz"]["assistance_used"] is True
        assert body["kp_state"]["learning_stage"] == "practiced_assisted"
        assert body["kp_state"]["assisted_attempts"] == 1
        assert body["kp_state"]["independent_attempts"] == 0
        assert body["kp_state"]["mastery_score"] == 0.0


async def test_scenario_07_feynman_clarification_is_ungraded_zero_penalty():
    async with create_env() as env:
        ingested = await ingest_course(env.client)
        sid = ingested["session"]["id"]
        await post_turn(
            env.client,
            sid,
            request_id="s7-exp",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )
        _, retell_events = await post_turn(
            env.client,
            sid,
            request_id="s7-retell",
            intent="continue",
            action_hint="FEYNMAN_RETELL",
        )
        assert retell_events[-2][1]["session_interaction_state"] == "awaiting_retell"
        before_kps = retell_events[-2][1]["kp_states"]

        env.fake.json_outputs.append(
            review_json(intent="ask_clarification", verdict="ungraded", feedback="")
        )
        env.fake.stream_sequences.append(["这里指等式两边同时变化保持平衡。"])
        _, clarify_events = await post_turn(
            env.client,
            sid,
            request_id="s7-clarify",
            intent="message",
            content="我没听懂，能再讲下吗？",
        )
        assert clarify_events[-1][0] == "done"
        state = clarify_events[-2][1]
        assert state["session_interaction_state"] == "awaiting_retell"
        assert state["kp_states"] == before_kps

        with closing(sqlite3.connect(env.db_path)) as db:
            eval_rows = db.execute(
                "SELECT COUNT(*) FROM learning_evidence WHERE evidence_type='evaluation_record'"
            ).fetchone()[0]
            assert eval_rows == 0


async def test_scenario_08_full_mastery_advance_next_to_course_completed():
    async with create_env() as env:
        ingested = await ingest_course(env.client)
        sid = ingested["session"]["id"]

        # KP1 (concept): explain -> Feynman retell pass -> 1 independent application quiz pass.
        await post_turn(
            env.client,
            sid,
            request_id="s8-kp1-exp",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )
        await post_turn(
            env.client,
            sid,
            request_id="s8-kp1-retell",
            intent="continue",
            action_hint="FEYNMAN_RETELL",
        )
        # Student answers Feynman retell correctly; then orchestrator plans POP_QUIZ on same turn.
        env.fake.json_outputs.extend(
            [
                review_json(
                    intent="answer", verdict="correct", feedback="因果阐述准确"
                ),
                choice_quiz(),
                {
                    "title": "复述模型",
                    "verdict": "correct",
                    "summary": "因果阐述准确",
                    "covered_points": ["因果"],
                    "missing_points": [],
                    "misconceptions": [],
                    "learner_model_svg": '<svg viewBox="0 0 100 80"><text y="30">因果</text></svg>',
                    "standard_model_svg": None,
                },
            ]
        )
        _, kp1_quiz_events = await post_turn(
            env.client,
            sid,
            request_id="s8-kp1-retell-ans",
            intent="message",
            content="因为两边同步变化所以等式平衡不变。",
            action_hint="POP_QUIZ",
        )
        assert [event for event, _ in kp1_quiz_events] == [
            "turn_started",
            "planning",
            "token",
            "block_start",
            "content_block",
            "quiz_card",
            "state_update",
            "done",
        ]
        assert kp1_quiz_events[4][1]["block"]["type"] == "feynman_diff"
        kp1_quiz_id = kp1_quiz_events[5][1]["quiz"]["quiz_id"]
        history = (await env.client.get(f"/api/v1/sessions/{sid}/messages")).json()
        assert [b["type"] for b in history["messages"][-1]["blocks"]] == [
            "feynman_diff",
            "quiz_card",
        ]
        assert history["active_quiz"]["quiz_id"] == kp1_quiz_id

        kp1_submit = (
            await env.client.post(
                f"/api/v1/quizzes/{kp1_quiz_id}/submit",
                json={"request_id": "s8-kp1-sub", "answer": "A"},
            )
        ).json()
        assert kp1_submit["kp_state"]["learning_stage"] == "mastered"
        assert kp1_submit["kp_state"]["qualitative_verified"] is True
        assert kp1_submit["kp_state"]["independent_application_successes"] == 1
        assert kp1_submit["path_progress_pct"] == 50.0
        assert kp1_submit["course_completed"] is False

        # Now kp_1 is mastered -> ADVANCE_NEXT advances to kp_2.
        _, adv_events = await post_turn(
            env.client,
            sid,
            request_id="s8-advance",
            intent="continue",
            action_hint="ADVANCE_NEXT",
        )
        assert adv_events[1][1]["decision"]["action"] == "ADVANCE_NEXT"
        assert adv_events[-2][1]["active_kp_id"] == "kp_2"
        assert adv_events[-2][1]["current_kp_id"] == "kp_2"

        # KP2 (procedure): explain + 2 independent correct quizzes -> mastered (0.85, 2 attempts).
        await post_turn(
            env.client,
            sid,
            request_id="s8-kp2-exp",
            intent="continue",
            action_hint="EXPLAIN_CONCEPT",
        )
        for idx in (1, 2):
            env.fake.json_outputs.append(numeric_quiz())
            _, q_events = await post_turn(
                env.client,
                sid,
                request_id=f"s8-kp2-q{idx}",
                intent="continue",
                action_hint="POP_QUIZ",
            )
            qid = q_events[2][1]["quiz"]["quiz_id"]
            sub = (
                await env.client.post(
                    f"/api/v1/quizzes/{qid}/submit",
                    json={"request_id": f"s8-kp2-sub{idx}", "answer": "3"},
                )
            ).json()
            if idx == 1:
                assert sub["kp_state"]["learning_stage"] == "practiced_independent"
                assert sub["course_completed"] is False
            else:
                assert sub["kp_state"]["learning_stage"] == "mastered"
                assert sub["kp_state"]["mastery_score"] == 0.85
                assert sub["path_progress_pct"] == 100.0
                assert sub["course_completed"] is True
                assert sub["all_remaining_deferred"] is False

        # Trigger terminal turn -> session enters completed.
        _, terminal_events = await post_turn(
            env.client, sid, request_id="s8-complete", intent="continue"
        )
        assert terminal_events[-2][1]["session_interaction_state"] == "completed"
        assert terminal_events[-2][1]["course_completed"] is True
        assert terminal_events[-2][1]["all_remaining_deferred"] is False

        snapshot = (
            await env.client.get(f"/api/v1/sessions/{sid}/messages?thread_id=main")
        ).json()
        assert snapshot["course_completed"] is True
        assert snapshot["all_remaining_deferred"] is False
        assert snapshot["path_progress_pct"] == 100.0
        assert snapshot["session"]["interaction_state"] == "completed"


async def test_scenario_09_all_deferred_distinguished_from_course_completed():
    async with create_env() as env:
        ingested = await ingest_course(env.client)
        path_id = ingested["mastery_path"]["id"]
        sid = ingested["session"]["id"]

        for kp_id in ("kp_1", "kp_2"):
            res = await env.client.post(
                f"/api/v1/paths/{path_id}/select-kp",
                json={"kp_id": kp_id, "action": "defer"},
            )
            assert res.status_code == 200

        snapshot = (
            await env.client.get(f"/api/v1/sessions/{sid}/messages?thread_id=main")
        ).json()
        assert snapshot["all_remaining_deferred"] is True
        assert snapshot["course_completed"] is False
        assert snapshot["path_progress_pct"] == 0.0
        assert snapshot["session"]["interaction_state"] == "idle"

        _, events = await post_turn(
            env.client, sid, request_id="s9-deferred", intent="continue"
        )
        state = events[-2][1]
        assert state["all_remaining_deferred"] is True
        assert state["course_completed"] is False
        assert state["session_interaction_state"] == "idle"


async def test_scenario_10_midstream_error_and_disconnect_recovery():
    async with create_env() as env:
        ingested = await ingest_course(env.client)
        sid = ingested["session"]["id"]

        # 10a: Mid-stream exception -> error(recover_via_messages=True), clean DB recovery.
        env.fake.stream_sequences.append(
            ["部分讲解内容", RuntimeError("internal_secret_boom")]
        )
        _, events = await post_turn(
            env.client,
            sid,
            request_id="s10-err",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )
        assert [name for name, _ in events] == [
            "turn_started",
            "planning",
            "token",
            "error",
        ]
        err = events[-1][1]
        assert err["phase"] == "execute"
        assert err["retryable"] is True
        assert err["recover_via_messages"] is True
        assert "internal_secret_boom" not in json.dumps(err)

        snap_after_err = (
            await env.client.get(f"/api/v1/sessions/{sid}/messages?thread_id=main")
        ).json()
        assert snap_after_err["session"]["interaction_state"] == "idle"
        assert snap_after_err["messages"][-1]["status"] == "failed"
        assert snap_after_err["messages"][-1]["content_md"] == "部分讲解内容"
        kp1 = next(k for k in snap_after_err["kp_states"] if k["kp_id"] == "kp_1")
        assert kp1["learning_stage"] == "not_started"

        # 10b: Client disconnects mid-stream (real ASGI http.disconnect) ->
        # StreamingResponse cancels body_iterator, aclose cleans up turn & restores idle.
        blocked = asyncio.Event()
        env.fake.stream_sequences.append(["已推送片段", blocked])

        body_bytes = json.dumps(
            {
                "request_id": "s10-abort",
                "intent": "start",
                "action_hint": "EXPLAIN_CONCEPT",
            }
        ).encode("utf-8")
        request_sent = False
        disconnect = asyncio.Event()
        chunks_received: list[str] = []

        async def receive():
            nonlocal request_sent
            if not request_sent:
                request_sent = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            await disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.body":
                text = message.get("body", b"").decode("utf-8")
                chunks_received.append(text)
                if "event: token" in "".join(chunks_received):
                    disconnect.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": f"/api/v1/sessions/{sid}/turn",
            "raw_path": f"/api/v1/sessions/{sid}/turn".encode(),
            "query_string": b"",
            "headers": [
                (b"content-type", b"application/json"),
                (b"accept", b"text/event-stream"),
            ],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        await asyncio.wait_for(env.app(scope, receive, send), timeout=5)
        assert "已推送片段" in "".join(chunks_received)

        snap_after_abort = (
            await env.client.get(f"/api/v1/sessions/{sid}/messages?thread_id=main")
        ).json()
        assert snap_after_abort["session"]["interaction_state"] == "idle"
        assert snap_after_abort["messages"][-1]["status"] == "aborted"
        assert snap_after_abort["messages"][-1]["content_md"] == "已推送片段"

        # Session is not stuck: a new turn succeeds cleanly.
        _, recovered = await post_turn(
            env.client,
            sid,
            request_id="s10-recover",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )
        assert recovered[-1][0] == "done"


async def test_error_mappings_prestream_and_quizzes():
    async with create_env() as env:
        ingested = await ingest_course(env.client)
        sid = ingested["session"]["id"]

        # 404: unknown session & unknown quiz -> { code, message }
        for method, url, payload in [
            ("GET", "/api/v1/sessions/missing/messages", None),
            (
                "POST",
                "/api/v1/sessions/missing/turn",
                {"request_id": "r404", "intent": "start"},
            ),
            ("POST", "/api/v1/quizzes/missing/hint", None),
            (
                "POST",
                "/api/v1/quizzes/missing/submit",
                {"request_id": "r404", "answer": "A"},
            ),
        ]:
            res = await env.client.request(method, url, json=payload)
            assert res.status_code == 404
            assert set(res.json()) == {"code", "message"}
            assert res.json()["code"] and res.json()["message"]

        # 422: blank content for message intent, blank request_id, blank thread_id, blank answer
        for method, url, payload in [
            (
                "POST",
                f"/api/v1/sessions/{sid}/turn",
                {"request_id": "r422-1", "intent": "message", "content": "   "},
            ),
            (
                "POST",
                f"/api/v1/sessions/{sid}/turn",
                {"request_id": "r422-2", "intent": "message"},
            ),
            (
                "POST",
                f"/api/v1/sessions/{sid}/turn",
                {"request_id": "  ", "intent": "start"},
            ),
            ("GET", f"/api/v1/sessions/{sid}/messages?thread_id=%20%20", None),
            (
                "POST",
                "/api/v1/quizzes/any/submit",
                {"request_id": "r422-3", "answer": "   "},
            ),
        ]:
            res = await env.client.request(method, url, json=payload)
            assert res.status_code == 422
            assert set(res.json()) == {"code", "message"}
            assert res.json()["code"] == "validation_error"

        # 409: concurrent turn while another turn is streaming
        paused = asyncio.Event()
        env.fake.stream_sequences.append(["阻塞中", paused])

        async def hold_turn():
            async with env.client.stream(
                "POST",
                f"/api/v1/sessions/{sid}/turn",
                json={
                    "request_id": "r409-active",
                    "intent": "start",
                    "action_hint": "EXPLAIN_CONCEPT",
                },
            ) as response:
                async for _ in response.aiter_text():
                    pass

        holder = asyncio.create_task(hold_turn())
        await asyncio.wait_for(paused.wait(), timeout=5)
        try:
            conflict = await env.client.post(
                f"/api/v1/sessions/{sid}/turn",
                json={"request_id": "r409-second", "intent": "continue"},
            )
            assert conflict.status_code == 409
            assert set(conflict.json()) == {"code", "message"}
            assert conflict.json()["code"] == "turn_conflict"
        finally:
            holder.cancel()
            with pytest.raises(asyncio.CancelledError):
                await holder

        # 409: continue while quiz is awaiting input + hint after quiz is graded
        await post_turn(
            env.client,
            sid,
            request_id="r409-exp",
            intent="start",
            action_hint="EXPLAIN_CONCEPT",
        )
        env.fake.json_outputs.append(choice_quiz())
        _, q_events = await post_turn(
            env.client,
            sid,
            request_id="r409-quiz",
            intent="continue",
            action_hint="POP_QUIZ",
        )
        quiz_id = q_events[2][1]["quiz"]["quiz_id"]

        skip_attempt = await env.client.post(
            f"/api/v1/sessions/{sid}/turn",
            json={"request_id": "r409-skip", "intent": "continue"},
        )
        assert skip_attempt.status_code == 409
        assert skip_attempt.json()["code"] == "turn_conflict"

        # 503: transient LLM error on /hint
        env.fake.json_outputs.append(TimeoutError("upstream timeout"))
        hint_err = await env.client.post(f"/api/v1/quizzes/{quiz_id}/hint")
        assert hint_err.status_code == 503
        assert set(hint_err.json()) == {"code", "message"}
        assert hint_err.json()["code"] == "service_unavailable"
        assert "upstream timeout" not in hint_err.json()["message"]

        # Grade quiz, then /hint must return 409.
        graded = await env.client.post(
            f"/api/v1/quizzes/{quiz_id}/submit",
            json={"request_id": "r409-sub", "answer": "A"},
        )
        assert graded.status_code == 200
        late_hint = await env.client.post(f"/api/v1/quizzes/{quiz_id}/hint")
        assert late_hint.status_code == 409
        assert set(late_hint.json()) == {"code", "message"}
        assert late_hint.json()["code"] == "quiz_conflict"

        # 503: /hint when llm_client is unconfigured (None)
        env.fake.json_outputs.append(numeric_quiz())
        _, q2_events = await post_turn(
            env.client,
            sid,
            request_id="r503-quiz",
            intent="continue",
            action_hint="POP_QUIZ",
        )
        q2_id = q2_events[2][1]["quiz"]["quiz_id"]
        env.app.state.evaluator.client = None
        no_llm_hint = await env.client.post(f"/api/v1/quizzes/{q2_id}/hint")
        assert no_llm_hint.status_code == 503
        assert no_llm_hint.json()["code"] == "service_unavailable"
