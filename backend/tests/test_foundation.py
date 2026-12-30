import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.config import Settings
from app.engine.llm_client import (
    LLMCallOptions,
    OpenAICompatLLMClient,
    StructuredOutputError,
    extract_json_payload,
)
from app.main import create_app
from app.storage.database import connect_database, short_transaction
from app.storage.migrations import run_migrations


@pytest.fixture
def db_path():
    with TemporaryDirectory() as directory:
        yield Path(directory) / "runtime/test.db"


async def test_migrations(db_path):
    path = db_path
    async with connect_database(path) as db:
        assert await run_migrations(db) == 9
    async with connect_database(path) as db:
        assert await run_migrations(db) == 9
        for name, expected in [
            ("journal_mode", "wal"),
            ("foreign_keys", 1),
            ("busy_timeout", 5000),
            ("synchronous", 1),
        ]:
            assert (await db.execute_fetchall(f"PRAGMA {name}"))[0][0] == expected
        assert len(await db.execute_fetchall("SELECT * FROM schema_migrations")) == 9
        tables = await db.execute_fetchall(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        assert {row[0] for row in tables} == {
            "courses",
            "mastery_paths",
            "sessions",
            "messages",
            "kp_states",
            "teaching_turns",
            "learning_evidence",
            "quiz_interactions",
            "schema_migrations",
            "learner_profiles",
            "memory_entries",
            "memory_entries_fts",
            "memory_entries_fts_data",
            "memory_entries_fts_idx",
            "memory_entries_fts_content",
            "memory_entries_fts_docsize",
            "memory_entries_fts_config",
            "branches",
        }
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            await db.execute(
                "INSERT INTO sessions(id,path_id,created_at,updated_at) VALUES('s','p','t','t')"
            )
        with pytest.raises(RuntimeError):
            async with short_transaction(db):
                await db.execute("CREATE TABLE rollback_test(id TEXT)")
                raise RuntimeError()
        assert not await db.execute_fetchall(
            "SELECT name FROM sqlite_master WHERE name='rollback_test'"
        )


async def test_partial_indexes_and_turn_idempotency():
    async with connect_database(":memory:") as db:
        await run_migrations(db)
        await db.execute("""INSERT INTO courses
            (id,title,learning_goal,source_filename,source_format,raw_text,chunks_json,created_at,updated_at)
            VALUES ('c','title','goal','file','text','body','[]','t','t')""")
        await db.execute("""INSERT INTO mastery_paths
            (id,course_id,title,modules_json,created_at,updated_at) VALUES('p','c','title','[]','t','t')""")
        await db.execute(
            "INSERT INTO sessions(id,path_id,created_at,updated_at) VALUES('s','p','t','t')"
        )
        turn = "INSERT INTO teaching_turns(id,session_id,request_id,created_at) VALUES(?,'s','request','t')"
        await db.execute(turn, ("t1",))
        with pytest.raises(sqlite3.IntegrityError, match="request_id"):
            await db.execute(turn, ("t2",))

        quiz = """INSERT INTO quiz_interactions
            (id,session_id,thread_id,path_id,kp_id,assessment_kind,question_type,prompt_md,status,created_at)
            VALUES(?,'s',?,'p','k','recall','numeric','question',?,'t')"""
        await db.execute(quiz, ("q1", "main", "awaiting_input"))
        await db.execute(quiz, ("q2", "branch", "awaiting_input"))
        with pytest.raises(sqlite3.IntegrityError, match="thread_id"):
            await db.execute(quiz, ("q3", "main", "grading"))
        await db.execute("UPDATE quiz_interactions SET status='graded' WHERE id='q1'")
        await db.execute(quiz, ("q3", "main", "grading"))

        evidence = """INSERT INTO learning_evidence
            (id,path_id,session_id,kp_id,assessment_id,evidence_type,is_scoring_evidence,payload_json,created_at)
            VALUES(?,'p','s','k','q1','evaluation_record',?,'{}','t')"""
        await db.execute(evidence, ("e1", 1))
        await db.execute(evidence, ("audit", 0))
        with pytest.raises(sqlite3.IntegrityError, match="assessment_id"):
            await db.execute(evidence, ("e2", 1))
        await db.execute("UPDATE learning_evidence SET voided=1 WHERE id='e1'")
        await db.execute(evidence, ("e2", 1))


def test_api_without_key():
    config = Settings(
        _env_file=None,
        database_path=":memory:",
        llm_api_key="",
        deepseek_api_key="",
        llm_model="deepseek-flash",
    )
    with TestClient(create_app(config)) as client:
        response = client.get(
            "/api/v1/health", headers={"Origin": "http://localhost:3000"}
        )
        assert (
            response.headers["access-control-allow-origin"] == "http://localhost:3000"
        )
        assert response.json() == {
            "status": "ok",
            "model": "deepseek-flash",
            "db_version": 9,
            "llm_configured": False,
        }
        samples = client.get("/api/v1/samples").json()
        assert {s["sample_id"] for s in samples} == {
            "linear_equation_intro",
            "neural_network_intro",
        }
        for sample in samples:
            assert set(sample) == {
                "sample_id",
                "title",
                "description",
                "filename",
                "recommended_goal",
            }
            assert all(sample.values())


def test_workspace_key_is_official_only():
    config = Settings(
        _env_file=None,
        deepseek_api_key="test",
        llm_api_key="",
        llm_base_url="https://example.org",
    )
    assert not config.llm_api_key


class Answer(BaseModel):
    value: int


@pytest.fixture
async def client(monkeypatch):
    settings = Settings(_env_file=None, llm_api_key="offline", deepseek_api_key="")
    llm = OpenAICompatLLMClient(settings)
    monkeypatch.setattr(llm._sdk.chat.completions, "create", AsyncMock())
    try:
        yield llm
    finally:
        await llm.close()


def completion(content, reason="stop"):
    choice = SimpleNamespace(
        finish_reason=reason, message=SimpleNamespace(content=content)
    )
    return SimpleNamespace(choices=[choice], model="fake")


def validate_positive(answer):
    if answer.value <= 0:
        raise ValueError("expected positive")


@pytest.mark.parametrize(
    "first,reason",
    [
        (None, "stop"),
        ("    ", "stop"),
        ('{"value":3}', "length"),
        ("{", "stop"),
        ('{"other":1}', "stop"),
        ('{"value":0}', "stop"),
    ],
)
async def test_single_correction(client, first, reason):
    create = client._sdk.chat.completions.create
    create.side_effect = [completion(first, reason), completion('{"value":2}')]
    messages = [{"role": "user", "content": "Return JSON"}]
    answer, metrics = await client.complete_json(
        messages, Answer, LLMCallOptions(json_mode=True), validate_positive
    )
    assert answer.value == 2 and metrics.retry_count == 1
    assert metrics.model == "fake" and metrics.finish_reason == "stop"
    assert len(messages) == 1 and create.await_count == 2
    params = create.await_args.kwargs
    assert params["extra_body"]["thinking"]["type"] == "disabled"
    assert (
        params["temperature"] == 0.2
        and params["response_format"]["type"] == "json_object"
    )
    assert "修正" in params["messages"][-1]["content"]


async def test_json_fences_and_thinking(client):
    nested = '{"v":{"s":"}"}}'
    assert extract_json_payload("text " + nested + " {}") == nested
    create = client._sdk.chat.completions.create
    create.return_value = completion('```json\n{"value":1}\n```')
    obj, metrics = await client.complete_json([], Answer, LLMCallOptions(thinking=True))
    assert obj.value == 1 and metrics.retry_count == 0 and create.await_count == 1
    assert "temperature" not in create.await_args.kwargs
    assert create.await_args.kwargs["extra_body"]["thinking"]["type"] == "enabled"


async def test_shared_retry_limit(client):
    create = client._sdk.chat.completions.create
    create.side_effect = [completion(" "), completion('{"value":0}')]
    with pytest.raises(StructuredOutputError, match="expected positive"):
        await client.complete_json([], Answer, LLMCallOptions(), validate_positive)
    assert create.await_count == 2


@pytest.mark.parametrize("finish", ["stop", "length", None])
async def test_stream(client, finish):
    stream = AsyncMock()
    stream.__aiter__.return_value = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=end)
            ]
        )
        for text, end in [(None, None), ("你好", None), ("", finish)]
    ]
    client._sdk.chat.completions.create.return_value = stream
    output = client.stream_text([], LLMCallOptions())
    assert await anext(output) == "你好"
    with pytest.raises(StopAsyncIteration if finish == "stop" else RuntimeError):
        await anext(output)
    stream.__aexit__.assert_awaited_once()
