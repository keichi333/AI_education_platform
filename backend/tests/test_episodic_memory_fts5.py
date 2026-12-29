"""Offline tests against the real SQLite trigram tokenizer and teaching transactions."""

import asyncio
import sys
import threading
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import test_branches_and_telemetry
import test_memory_and_evaluator
from test_branches_and_telemetry import SUMMARY, ask, branch, rows
from test_closed_loop_api import ingest_course, two_kp_dag
from test_memory_and_evaluator import create, review
from test_remediation_stack import chain, save

from app.config import BACKEND, Settings
from app.domain.models import SessionSummaryMemory
from app.engine.embeddings import (
    EmbeddingClient,
    cosine_similarity,
    pack_vector,
    unpack_vector,
)
from app.storage import migrations
from app.storage.course_repo import CourseRepository
from app.storage.database import connect_database, short_transaction
from app.storage.memory_repo import retrieve_episodic_memories, upsert_memory_entry

classroom = test_branches_and_telemetry.env
grading = test_memory_and_evaluator.env

ORIGIN = {
    "session_id": "old",
    "path_id": "p",
    "course_id": "c",
    "kp_id": "k",
    "kp_name": "通信协议",
}


@pytest.fixture
async def db():
    async with connect_database(":memory:") as conn:
        await migrations.run_migrations(conn)
        yield conn


async def add(conn, text, **fields):
    return await upsert_memory_entry(
        conn, **(ORIGIN | {"entry_type": "analogy", "content": text} | fields)
    )


async def recall(conn, query, limit=3, **kwargs):
    return await retrieve_episodic_memories(
        conn, query, session_id="new", kp_id="k", limit=limit, **kwargs
    )


async def test_migrate_v6(monkeypatch):
    async with connect_database(":memory:") as conn:
        with monkeypatch.context() as patch:
            patch.setattr(migrations, "_MIGRATIONS", migrations._MIGRATIONS[:6])
            assert await migrations.run_migrations(conn) == 6
        await save(CourseRepository(":memory:", conn), chain())
        before = await conn.execute_fetchall("SELECT * FROM sessions")
        for _ in range(2):
            assert await migrations.run_migrations(conn) == 8
        assert before and before == await conn.execute_fetchall(
            "SELECT * FROM sessions"
        )
        await add(conn, "三次握手")
        assert len(await recall(conn, "次握手")) == 1


@pytest.mark.parametrize(
    "query", ["三次握手", "光合作用", "握手", "方程", "tcp", "Session", '"TCP"* OR NOT']
)
async def test_literal_search(db, query):
    text = "TCP Session 三次握手 光合作用 方程"
    await add(db, text)
    await add(db, "无关内容")
    assert [r["content"] for r in await recall(db, query)] == [text]


async def test_continuous_chinese_title(db):
    analogy = "把三次握手类比成打电话确认双方听筒和话筒都正常"
    await add(db, analogy)
    found = await recall(db, "传输层建立可靠连接与三次握手原理")
    assert [item["content"] for item in found] == [analogy]


async def test_continuous_chinese_question(db):
    await add(db, "三次握手", entry_type="misconception", tag="次数混淆")
    await add(db, "为什么光合作用需要光照")
    found = await recall(db, "请问为什么这里需要三次握手而不是两次")
    assert [item["content"] for item in found] == ["三次握手"]


async def test_continuous_chinese_question_words_alone_do_not_match(db):
    await add(db, "为什么光合作用需要光照")
    assert await recall(db, "请问为什么会这样") == []


@pytest.mark.parametrize(
    "query", ["", "C++", "a*b", '"quoted"', "OR NOT", "* ) : NEAR(", "🔥", "x" * 10000]
)
async def test_special_queries(db, query):
    await add(db, "三次握手")
    assert await recall(db, query) == []


async def test_index_refresh_resolution_and_recurrence(db):
    fields = {"entry_type": "misconception", "tag": "  分不清   握手 "}
    key = await add(db, "旧的误解", **fields)
    assert key == await add(
        db, "三次握手", entry_type="misconception", tag="分不清 握手"
    )
    assert not await recall(db, "旧的误解")
    assert len(await db.execute_fetchall("SELECT * FROM memory_entries_fts")) == 1
    await add(db, "三次握手", resolved=True, **fields)
    (item,) = await recall(db, "三次握手")
    assert item == {
        "entry_type": "misconception",
        "kp_name": "通信协议",
        "content": "三次握手",
        "tag": "分不清 握手",
        "resolved": True,
        "reoccurred_count": 2,
        "cross_course": True,
    }
    await add(db, "三次握手", **fields)
    await add(db, "三次握手", entry_type="breakthrough", tag="普通 内容")
    first, second = await recall(db, "三次握手")
    assert first["reoccurred_count"] == 3 and not first["resolved"]
    assert second["reoccurred_count"] == 1


async def test_priority_and_short_fallback(db):
    key = await add(db, "TCP 方程 甲")
    assert key == await add(db, " TCP   方程 甲 ")
    await add(db, "TCP 方程 乙", session_id="new")
    await add(db, "TCP 方程 丙", session_id="new", entry_type="branch_takeaway")
    await add(db, "方程" + "长" * 300)
    assert (
        len(
            (
                await db.execute_fetchall(
                    "SELECT content FROM memory_entries ORDER BY rowid DESC"
                )
            )[0][0]
        )
        == 240
    )
    found = await recall(db, "TCP 方程", 12)
    assert [r["content"] for r in found] == [
        "TCP 方程 甲",
        "TCP 方程 乙",
        "方程" + "长" * 158,
    ]
    assert [r["cross_course"] for r in found] == [True, False, True]
    assert await recall(db, "TCP 方程", 1) == found[:1]
    assert await recall(db, "TCP", 0) == []


@pytest.mark.parametrize(
    "secret",
    [
        "expected_answer",
        "标准答案",
        "sk-1234567890",
        "rubric",
        "criteria_results",
        "API_KEY",
    ],
)
async def test_private_guard_before_truncation_and_after_read(db, secret):
    assert await add(db, "可检索" + "长" * 250 + secret) is None
    assert await add(db, "可检索", tag=secret) is None
    assert await add(db, "可检索", kp_name=secret) is None
    assert not await db.execute_fetchall("SELECT * FROM memory_entries_fts")
    await add(db, "可检索 方程")
    await db.execute(
        "UPDATE memory_entries SET content=content||?", ("长" * 170 + secret,)
    )
    assert await recall(db, "可检索 方程") == []


async def test_rollback_and_missing_index(db):
    with pytest.raises(RuntimeError):
        async with short_transaction(db):
            await add(db, "光合作用")
            raise RuntimeError
    assert not await db.execute_fetchall("SELECT * FROM memory_entries")
    assert not await db.execute_fetchall("SELECT * FROM memory_entries_fts")
    await db.execute("DROP TABLE memory_entries_fts")
    assert await recall(db, "光合作用") == []


async def test_grading_upsert(grading):
    for key in ("one", "two"):
        q = await create(
            grading, key=key, kind="diagnostic", question="diagnostic_probe"
        )
        grading.fake.outputs = [review(verdict="incorrect", tag="因果颠倒")]
        await grading.evaluator.evaluate_conversational_response(q, "学生回答")
    (item,) = await recall(grading.conn, "因果颠倒")
    assert item["reoccurred_count"] == 2 and item["content"] == "检查因果关系"


async def test_branch_merge_once(classroom):
    bid = (await branch(classroom))["id"]
    await ask(classroom, bid)
    classroom.fake.json_outputs = [SUMMARY]
    for _ in range(2):
        result = await classroom.client.post(
            classroom.base + f"/branches/{bid}/resolve", json={}
        )
        assert result.status_code == 200
    assert rows(
        classroom,
        "SELECT entry_type,content,reoccurred_count FROM memory_entries ORDER BY entry_type",
    ) == [("branch_takeaway", "理解方向", 1), ("misconception", "正负颠倒", 1)]


async def test_summary_cas_context_and_reset(classroom):
    service = classroom.services.memory_service
    repo = service.repo
    args = classroom.sid, classroom.path, "kp_1"
    empty = await service.build_turn_context(*args)
    assert "episodic_memories" not in empty.planner_summary
    name = empty.planner_summary["name"]
    previous, _, _ = await repo.compression_window(classroom.sid)
    summary = SessionSummaryMemory(
        rolling_summary="学习经历",
        effective_analogies=["天平", "天平"],
        key_breakthroughs=["变形"],
        resolved_misconceptions=["忽略条件"],
    )
    await repo.save_summary(classroom.sid, previous, summary)
    await repo.save_summary(
        classroom.sid, previous, SessionSummaryMemory(key_breakthroughs=["过时记录"])
    )
    assert rows(
        classroom, "SELECT entry_type,resolved FROM memory_entries ORDER BY entry_type"
    ) == [("analogy", 0), ("breakthrough", 0), ("misconception", 1)]
    assert rows(classroom, "SELECT DISTINCT kp_name FROM memory_entries") == [(name,)]
    main = await service.build_turn_context(*args)
    assert len(main.planner_summary["episodic_memories"]) == 3
    assert (
        main.planner_summary["episodic_memories"]
        == main.executor_context["episodic_memories"]
    )
    side = await service.build_turn_context(*args, "side")
    assert (
        "episodic_memories" not in side.planner_summary
        and "episodic_memories" not in side.executor_context
    )
    assert (
        await classroom.client.post("/api/v1/learner-profile/reset")
    ).status_code == 200
    assert not rows(classroom, "SELECT * FROM memory_entries")
    assert not rows(classroom, "SELECT * FROM memory_entries_fts")
    assert (
        "episodic_memories"
        not in (await service.build_turn_context(*args)).executor_context
    )


async def test_latest_message_recalls_another_course(classroom):
    service = classroom.services.memory_service
    args = classroom.sid, classroom.path, "kp_1"
    async with service.repo.db.write() as conn:
        await add(conn, "TCP 三次握手", entry_type="branch_takeaway")
    assert (
        "episodic_memories"
        not in (await service.build_turn_context(*args)).executor_context
    )
    async with service.repo.db.write() as conn:
        await conn.execute(
            """INSERT INTO messages(id,session_id,seq_no,role,kp_id,content_md,created_at,updated_at)
            VALUES('new-question',?,100,'user','kp_1','还记得 TCP 吗','t','t')""",
            (classroom.sid,),
        )
    ctx = await service.build_turn_context(*args)
    (item,) = ctx.planner_summary["episodic_memories"]
    assert item["cross_course"] and item["content"] == "TCP 三次握手"
    assert "session_id" not in item and "course_id" not in item


class FakeEmbedder:
    def __init__(self, db, monkeypatch):
        self.calls = []
        self.active = []
        original = db.connection

        @asynccontextmanager
        async def tracked():
            async with original() as conn:
                self.active.append(conn)
                try:
                    yield conn
                finally:
                    self.active.remove(conn)

        monkeypatch.setattr(db, "connection", tracked)

    async def embed_many(self, texts):
        self.calls.append((texts, any(conn.in_transaction for conn in self.active)))
        return [
            [1.0, 0.0]
            if any(word in text for word in ("天平", "质量守恒"))
            else [0.0, 1.0]
            for text in texts
        ]

    async def embed(self, text):
        return (await self.embed_many([text]))[0]


def test_embedding_settings_and_codec(monkeypatch):
    for key in ("PROVIDER", "CACHE_DIR", "MODEL"):
        monkeypatch.delenv("EMBEDDING_" + key, raising=False)
    client = EmbeddingClient.from_settings(Settings(_env_file=None))
    assert client.provider == "local" and client.model == "BAAI/bge-small-zh-v1.5"
    assert client.cache_dir == str(BACKEND / "data/runtime/models")
    assert pack_vector([1.0]) == bytes.fromhex("0000803f")
    vec = [0.12345, -0.87654] * 256
    assert len(pack_vector(vec)) == 2048
    assert unpack_vector(pack_vector(vec)) == pytest.approx(vec)
    assert cosine_similarity(vec, vec) == pytest.approx(1)
    assert cosine_similarity([0, 0], [1, 1]) == cosine_similarity([1], [1, 2]) == 0


async def test_local_lazy_thread_and_filtering(monkeypatch):
    thread = threading.get_ident()
    loads = []
    calls = []

    class Model:
        def __init__(self, **options):
            loads.append((options, threading.get_ident()))

        def embed(self, texts):
            calls.extend(texts)
            return [[1, 2] for _ in texts]

    monkeypatch.setitem(sys.modules, "fastembed", SimpleNamespace(TextEmbedding=Model))
    client = EmbeddingClient(cache_dir="offline")
    assert await client.embed("rubric") is None
    assert not loads
    results = await asyncio.gather(
        client.embed("天平"),
        client.embed_many([" ", "api_key", "配平", "sk-1234567890"]),
    )
    assert results == [[1.0, 2.0], [None, None, [1.0, 2.0], None]]
    assert len(loads) == 1 and loads[0][1] != thread
    assert sorted(calls) == ["天平", "配平"]
    assert await EmbeddingClient(provider="disabled").embed("天平") is None


async def test_remote_batch_filter_and_failure(monkeypatch):
    create = AsyncMock(
        return_value=SimpleNamespace(
            data=[
                SimpleNamespace(index=1, embedding=[0, 1]),
                SimpleNamespace(index=0, embedding=[1, 0]),
            ]
        )
    )
    sdk = SimpleNamespace(embeddings=SimpleNamespace(create=create), close=AsyncMock())
    monkeypatch.setattr("app.engine.embeddings.AsyncOpenAI", lambda **kwargs: sdk)
    client = EmbeddingClient(
        provider="openai", model="fake", base_url="https://offline.invalid"
    )
    assert await client.embed_many(["one", "expected_answer", "two"]) == [
        [1, 0],
        None,
        [0, 1],
    ]
    create.assert_awaited_once_with(model="fake", input=["one", "two"])
    create.side_effect = TimeoutError
    assert await client.embed("one") is None
    await client.close()
    sdk.close.assert_awaited_once()


async def test_cross_subject_semantics_and_dimension_filter(db):
    analogy = "把等式看作天平保持两端平衡"
    query = "化学方程式配平质量守恒"
    await add(db, analogy, embedding=[1, 0])
    await add(db, "无关历史", embedding=[0.44, 0.9])
    await add(db, "不同维度", embedding=[1, 0, 0])
    await add(
        db, "本地结论", embedding=[1, 0], session_id="new", entry_type="branch_takeaway"
    )
    assert not await recall(db, query)
    found = await recall(db, query, query_embedding=[1, 0])
    assert (
        len(found) == 1 and found[0]["cross_course"] and found[0]["content"] == analogy
    )
    assert len(await recall(db, query, query_embedding=[1, 0], min_similarity=0.4)) == 2
    await db.execute(
        "UPDATE memory_entries SET tag='rubric' WHERE content=?", (analogy,)
    )
    assert not await recall(db, query, query_embedding=[1, 0])


async def test_hybrid_ranking_and_lexical_fill(db):
    await add(db, "三次握手", embedding=[0.96, 0.28])
    await add(db, "另一种类比", embedding=[1, 0])
    await add(db, "三次握手旧条目")
    found = await recall(db, "三次握手", query_embedding=[1, 0])
    assert [x["content"] for x in found] == ["三次握手", "另一种类比", "三次握手旧条目"]
    kwargs = {"tag": "混淆", "entry_type": "misconception"}
    await add(db, "误解", embedding=[0, 1], **kwargs)
    await add(db, "更新的误解", embedding=[1, 0], **kwargs)
    assert (await recall(db, "三次握手", query_embedding=[1, 0]))[0][
        "reoccurred_count"
    ] == 2


async def test_summary_and_context_embedding_transaction_boundaries(
    classroom, monkeypatch
):
    service = classroom.services.memory_service
    repo = service.repo
    fake = FakeEmbedder(repo.db, monkeypatch)
    repo.embedder = fake
    previous, _, _ = await repo.compression_window(classroom.sid)
    summary = SessionSummaryMemory(
        effective_analogies=["把等式看作天平保持两端平衡"],
        key_breakthroughs=["突破"],
        resolved_misconceptions=["已化解"],
    )
    await repo.save_summary(classroom.sid, previous, summary)
    assert (
        rows(
            classroom, "SELECT embedding_dim,length(embedding_blob) FROM memory_entries"
        )
        == [(2, 8)] * 3
    )
    chemistry = two_kp_dag("化学")
    chemistry["modules"][0]["knowledge_points"][0].update(
        name="化学方程式配平", summary="质量守恒"
    )
    classroom.fake.json_outputs = [chemistry]
    course = await ingest_course(classroom.client, raw_text="化学方程式配平与质量守恒")
    args = course["session"]["id"], course["mastery_path"]["id"], "kp_1"
    assert args[0] != classroom.sid
    ctx = await service.build_turn_context(*args)
    (item,) = ctx.executor_context["episodic_memories"]
    assert item["cross_course"] and item["entry_type"] == "analogy"
    await service.build_turn_context(*args, "side")
    assert len(fake.calls) == 2 and not any(active for _, active in fake.calls)
    assert (
        await classroom.client.post("/api/v1/learner-profile/reset")
    ).status_code == 200
    assert not rows(classroom, "SELECT embedding_blob FROM memory_entries")


async def test_query_failure_and_private_filter(classroom):
    service = classroom.services.memory_service
    repo = service.repo
    fake = AsyncMock()
    fake.embed.side_effect = RuntimeError("unavailable")
    repo.embedder = fake
    args = classroom.sid, classroom.path, "kp_1"
    async with repo.db.write() as conn:
        await add(conn, "三次握手")
        await conn.execute(
            """INSERT INTO messages(id,session_id,seq_no,role,kp_id,content_md,created_at,updated_at)
            VALUES('ask',?,100,'user','kp_1','请问为什么需要三次握手','t','t')""",
            (classroom.sid,),
        )
    ctx = await service.build_turn_context(*args)
    assert ctx.planner_summary["episodic_memories"][0]["content"] == "三次握手"
    async with repo.db.write() as conn:
        await conn.execute(
            "UPDATE messages SET content_md='expected_answer 三次握手' WHERE id='ask'"
        )
    assert (
        "episodic_memories"
        not in (await service.build_turn_context(*args)).planner_summary
    )
    fake.embed.assert_awaited_once()


async def test_grade_vector_outside_write(grading, monkeypatch):
    fake = FakeEmbedder(grading.repo.db, monkeypatch)
    grading.evaluator.embedder = fake
    q = await create(grading, kind="diagnostic", question="diagnostic_probe")
    grading.fake.outputs = [review(verdict="incorrect", tag="因果颠倒")]
    await grading.evaluator.evaluate_conversational_response(q, "学生回答")
    assert fake.calls == [(["kp 因果颠倒 检查因果关系"], False)]
    assert (
        await grading.conn.execute_fetchall("SELECT embedding_dim FROM memory_entries")
    )[0][0] == 2


async def test_branch_batch_outside_write(classroom, monkeypatch):
    repo = classroom.services.branch_repo
    fake = FakeEmbedder(repo.db, monkeypatch)
    repo.embedder = fake
    bid = (await branch(classroom))["id"]
    await ask(classroom, bid)
    classroom.fake.json_outputs = [SUMMARY]
    response = await classroom.client.post(
        classroom.base + f"/branches/{bid}/resolve", json={}
    )
    assert response.status_code == 200
    assert fake.calls == [(["理解方向", "正负颠倒"], False)]
    assert rows(classroom, "SELECT embedding_dim FROM memory_entries") == [(2,), (2,)]


async def test_recent_vector_window_and_malformed_blob(db):
    await add(db, "过期记忆", embedding=[1, 0], now="2025-01-01")
    await db.execute(
        """WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<500)
        INSERT INTO memory_entries(id,session_id,path_id,course_id,kp_id,kp_name,entry_type,
        content,created_at,updated_at,embedding_dim,embedding_blob)
        SELECT i,'s','p','c','k','历史','analogy','无关','2026','2026',2,? FROM n""",
        (pack_vector([0, 1]),),
    )
    await add(db, "损坏记录", embedding=[1, 0], now="2027")
    await db.execute(
        "UPDATE memory_entries SET embedding_blob=x'00' WHERE updated_at='2027'"
    )
    assert await recall(db, "无字面匹配", query_embedding=[1, 0]) == []


async def test_local_failure_cooldown(monkeypatch):
    loads = []

    def fail(**kwargs):
        loads.append(kwargs)
        raise OSError("offline")

    monkeypatch.setitem(sys.modules, "fastembed", SimpleNamespace(TextEmbedding=fail))
    client = EmbeddingClient()
    assert await client.embed("one") is None
    assert await client.embed_many(["two", "three"]) == [None, None]
    assert len(loads) == 1
