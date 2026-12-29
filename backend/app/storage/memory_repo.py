"""Append-only learning evidence and scoped reads for teaching context."""

import json
import re
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

from aiosqlite import Connection

from app.domain.models import (
    AssessmentKind,
    AttemptRecord,
    EvidenceType,
    Identifier,
    Model,
    Verdict,
)
from app.engine.embeddings import (
    EmbeddingClient,
    cosine_similarity,
    embed_entries,
    pack_vector,
    unpack_vector,
)
from app.engine.memory_compressor import _PRIVATE, read_summary
from app.storage.course_repo import load_path
from app.storage.database import Database, fetch_one

SCORING_KINDS = {
    AssessmentKind.RECALL,
    AssessmentKind.APPLICATION,
    AssessmentKind.TRANSFER,
}
SCORES = {Verdict.CORRECT: 1.0, Verdict.PARTIAL: 0.5, Verdict.INCORRECT: 0.0}


class Evidence(Model):
    path_id: Identifier
    session_id: Identifier
    kp_id: Identifier
    thread_id: Identifier = "main"
    turn_id: Identifier | None = None
    assessment_id: Identifier | None = None
    assessment_kind: AssessmentKind | None = None
    evidence_type: EvidenceType
    is_independent: bool = False
    is_scoring_evidence: bool = False
    payload: dict


async def insert_evidence(conn: Connection, event: Evidence) -> str:
    """Also usable inside the orchestrator's own atomic write."""
    verdict = event.payload.get("verdict")
    evaluation = event.evidence_type == EvidenceType.EVALUATION_RECORD
    if event.is_scoring_evidence and not (
        evaluation
        and event.is_independent
        and event.assessment_id
        and event.assessment_kind in SCORING_KINDS
        and verdict in SCORES
    ):
        raise ValueError("Invalid scoring evidence")
    key = str(uuid4())
    await conn.execute(
        """INSERT INTO learning_evidence(
        id,path_id,session_id,thread_id,turn_id,kp_id,assessment_id,assessment_kind,
        evidence_type,is_independent,is_scoring_evidence,score,payload_json,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            key,
            event.path_id,
            event.session_id,
            event.thread_id,
            event.turn_id,
            event.kp_id,
            event.assessment_id,
            event.assessment_kind,
            event.evidence_type,
            event.is_independent,
            event.is_scoring_evidence,
            SCORES.get(verdict) if evaluation else None,
            json.dumps(event.payload, ensure_ascii=False),
            datetime.now(UTC).isoformat(),
        ),
    )
    return key


async def scoring_history(
    conn: Connection, path_id: str, kp_id: str
) -> list[AttemptRecord]:
    rows = await conn.execute_fetchall(
        """
        SELECT assessment_id,assessment_kind,json_extract(payload_json,'$.verdict') AS verdict,
               is_independent,is_scoring_evidence
        FROM learning_evidence
        WHERE path_id=? AND kp_id=? AND evidence_type='evaluation_record'
          AND is_independent=1 AND is_scoring_evidence=1 AND voided=0
          AND assessment_id IS NOT NULL AND assessment_kind IN ('recall','application','transfer')
          AND json_extract(payload_json,'$.verdict') IN ('correct','partial','incorrect')
        ORDER BY created_at,rowid""",
        (path_id, kp_id),
    )
    return [AttemptRecord(**dict(row)) for row in rows]


async def recent_takeaways(conn, session_id, kp_id=None, limit=3):
    rows = await conn.execute_fetchall(
        """
        SELECT json_extract(takeaway_json, '$.one_line_summary') AS summary
        FROM branches WHERE session_id=? AND status='resolved_merged'
        AND (? IS NULL OR kp_id=?) AND json_valid(takeaway_json) AND summary IS NOT NULL
        ORDER BY resolved_at DESC, rowid DESC LIMIT ?""",
        (session_id, kp_id, kp_id, max(0, limit)),
    )
    return [row["summary"] for row in rows]


def _compact(text: str) -> str:
    return " ".join(text.split())[:240]


async def upsert_memory_entry(
    conn: Connection,
    *,
    session_id: str,
    path_id: str,
    course_id: str,
    kp_id: str,
    kp_name: str,
    entry_type: str,
    content: str,
    tag: str = "",
    resolved: bool = False,
    embedding: Sequence[float] | None = None,
    now: str | None = None,
) -> str | None:
    """Write both copies using the caller's transaction. Filter before truncation."""
    if any(_PRIVATE.search(value) for value in (content, tag, kp_name, entry_type)):
        return None
    content, tag, kp_name = map(_compact, (content, tag, kp_name))
    if not content:
        return None
    stamp = now or datetime.now(UTC).isoformat()
    dim = len(embedding) if embedding is not None else 0
    blob = pack_vector(embedding) if dim else None
    tagged = entry_type == "misconception" and bool(tag)
    if tagged:
        existing = await fetch_one(
            conn,
            "SELECT id FROM memory_entries WHERE entry_type=? AND tag=?",
            entry_type,
            tag,
        )
    else:
        existing = await fetch_one(
            conn,
            "SELECT id FROM memory_entries WHERE entry_type=? AND content=?",
            entry_type,
            content,
        )
    if existing:
        key = existing["id"]
        if not tagged:
            await conn.execute(
                """UPDATE memory_entries SET updated_at=?, embedding_blob=coalesce(?,embedding_blob),
                   embedding_dim=CASE WHEN ?>0 THEN ? ELSE embedding_dim END WHERE id=?""",
                (stamp, blob, dim, dim, key),
            )
            return key
        await conn.execute(
            """UPDATE memory_entries SET content=?,kp_name=?,resolved=?,updated_at=?,
            embedding_blob=?,embedding_dim=?,reoccurred_count=reoccurred_count+? WHERE id=?""",
            (content, kp_name, resolved, stamp, blob, dim, not resolved, key),
        )
        await conn.execute("DELETE FROM memory_entries_fts WHERE entry_id=?", (key,))
    else:
        key = str(uuid4())
        await conn.execute(
            """INSERT INTO memory_entries(id, session_id, path_id, course_id, kp_id, kp_name,
            entry_type, tag, content, resolved, created_at, updated_at, embedding_blob, embedding_dim)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                key,
                session_id,
                path_id,
                course_id,
                kp_id,
                kp_name,
                entry_type,
                tag,
                content,
                resolved,
                stamp,
                stamp,
                blob,
                dim,
            ),
        )
    await conn.execute(
        "INSERT INTO memory_entries_fts(entry_id,kp_name,tag,content) VALUES(?,?,?,?)",
        (key, kp_name, tag, content),
    )
    return key


async def clear_episodic_memories(conn: Connection) -> None:
    await conn.execute("DELETE FROM memory_entries_fts")
    await conn.execute("DELETE FROM memory_entries")


_TERMS = re.compile(r"[\u3400-\u9fff]+|[a-zA-Z0-9]+")
_MAX_PHRASES = 24


def _trigrams(word: str):
    for i in range(len(word) - 2):
        yield word[i : i + 3]


_STOP_TRIGRAMS = {
    gram
    for phrase in [
        "请问为什么会这样",
        "是什么",
        "能不能",
        "会不会",
        "怎么样",
        "有没有",
        "可以吗",
        "的时候",
        "里面的",
        "这句话",
        "怎么会",
        "为什么这里",
        "什么是",
        "什么意思",
    ]
    for gram in _trigrams(phrase)
}


def _search_terms(query_text: str) -> tuple[list[str], list[str]]:
    # Keep first occurrences: the knowledge point name precedes dialogue and summary.
    phrases = {}
    short = {}
    for word in _TERMS.findall(query_text[:2048].lower()):
        if len(word) == 2:
            if len(short) < 8:
                short[word] = None
        elif len(phrases) < _MAX_PHRASES and len(word) >= 3:
            if word.isascii():
                if len(word) <= 240:
                    phrases[word] = None
                continue
            for gram in _trigrams(word):
                if gram not in _STOP_TRIGRAMS:
                    phrases[gram] = None
                if len(phrases) == _MAX_PHRASES:
                    break
    # The allowlist excludes quotes and wildcards. Quote even operators such as NOT.
    return [f'"{term}"' for term in phrases], list(short)


# Both passes exclude local branch summaries already in recent_branch_takeaways.
_RANK = """
    AND NOT (e.entry_type='branch_takeaway' AND e.session_id=? AND e.kp_id=?)
    ORDER BY relevance * (1 + 0.25 * min(e.reoccurred_count-1, 4)
        + 0.2 * (e.session_id!=?) + 0.1 * (e.kp_id!=?)) DESC,
        e.updated_at DESC, e.rowid DESC LIMIT 24"""


def _private_entry(row) -> bool:
    return any(
        _PRIVATE.search(row[field])
        for field in ("entry_type", "kp_name", "tag", "content")
    )


def _memory_context(row, session_id: str) -> dict:
    return {
        "entry_type": row["entry_type"],
        "kp_name": row["kp_name"],
        "tag": row["tag"],
        "content": row["content"][:160],
        "reoccurred_count": row["reoccurred_count"],
        "resolved": bool(row["resolved"]),
        "cross_course": row["session_id"] != session_id,
    }


async def _semantic_hits(conn, vector, session_id, kp_id, min_similarity, phrases):
    # Only score recent, compatible rows. A literal hit boosts but cannot bypass the threshold.
    rows = await conn.execute_fetchall(
        """SELECT * FROM memory_entries
        WHERE embedding_dim=? AND typeof(embedding_blob)='blob' AND length(embedding_blob)=?
        AND NOT (entry_type='branch_takeaway' AND session_id=? AND kp_id=?)
        ORDER BY updated_at DESC, rowid DESC LIMIT 500""",
        (len(vector), len(vector) * 4, session_id, kp_id),
    )
    if not rows:
        return []
    matches = set()
    if phrases:
        try:
            matches = {
                r[0]
                for r in await conn.execute_fetchall(
                    """SELECT entry_id FROM memory_entries_fts WHERE memory_entries_fts MATCH ?
                       AND entry_id IN (SELECT value FROM json_each(?))""",
                    (" OR ".join(phrases), json.dumps([r["id"] for r in rows])),
                )
            }
        except sqlite3.Error:
            pass  # Semantic recall is still usable without the lexical index.
    ranked = []
    for row in rows:
        if _private_entry(row):
            continue
        sim = cosine_similarity(vector, unpack_vector(row["embedding_blob"]))
        if sim < min_similarity:
            continue
        bonus = 0.10 if row["id"] in matches else 0.0
        weight = (
            1
            + 0.15 * min(row["reoccurred_count"] - 1, 4)
            + 0.10 * (row["session_id"] != session_id)
        )
        ranked.append(((sim + bonus) * weight, row))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [row for _, row in ranked]


async def retrieve_episodic_memories(
    conn: Connection,
    query_text: str,
    *,
    session_id: str,
    kp_id: str,
    query_embedding: Sequence[float] | None = None,
    min_similarity: float = 0.45,
    limit: int = 3,
) -> list[dict]:
    limit = min(limit, 3)
    if limit <= 0 or not query_text.strip() or _PRIVATE.search(query_text):
        return []
    phrases, short = _search_terms(query_text)
    queries = []
    if phrases:
        queries.append(
            (
                """SELECT e.*, -bm25(memory_entries_fts) AS relevance
            FROM memory_entries_fts JOIN memory_entries e ON e.id=entry_id
            WHERE memory_entries_fts MATCH ?""",
                [" OR ".join(phrases)],
            )
        )
    if short:
        clause = "(e.kp_name LIKE ? OR e.tag LIKE ? OR e.content LIKE ?)"
        queries.append(
            (
                "SELECT e.*, 1.0 AS relevance FROM memory_entries e WHERE ("
                + " OR ".join([clause] * len(short))
                + ")",
                [f"%{word}%" for word in short for _ in range(3)],
            )
        )
    results = {}
    if query_embedding is not None and len(query_embedding):
        try:
            semantic = await _semantic_hits(
                conn, query_embedding, session_id, kp_id, min_similarity, phrases
            )
            for row in semantic[:limit]:
                results[row["id"]] = _memory_context(row, session_id)
        except sqlite3.Error:
            pass  # Older stores may only have the lexical index.
    for sql, params in queries:
        if len(results) >= limit:
            break
        try:
            rows = await conn.execute_fetchall(
                sql + _RANK, (*params, session_id, kp_id, session_id, kp_id)
            )
        except sqlite3.Error:
            continue
        for row in rows:
            if row["id"] in results or _private_entry(row):
                continue
            results[row["id"]] = _memory_context(row, session_id)
            if len(results) == limit:
                break
    return list(results.values())


class MemoryRepository:
    def __init__(self, db: Database, embedder: EmbeddingClient | None = None):
        self.embedder = embedder
        self.db = db

    async def append_evidence(self, **fields) -> str:
        event = Evidence(**fields)
        async with self.db.write() as conn:
            return await insert_evidence(conn, event)

    async def list_scoring_attempts(
        self, path_id: str, kp_id: str
    ) -> list[AttemptRecord]:
        async with self.db.connection() as conn:
            return await scoring_history(conn, path_id, kp_id)

    async def compression_window(self, session_id: str):
        async with self.db.read() as conn:
            row = await fetch_one(
                conn, "SELECT summary_memory_json FROM sessions WHERE id=?", session_id
            )
            previous = row["summary_memory_json"]
            summary = read_summary(previous)
            # Count real rows after the cursor: failed turns can leave gaps in seq_no.
            rows = await conn.execute_fetchall(
                """SELECT m.seq_no,m.role,m.content_md FROM messages m
                WHERE m.session_id=? AND m.thread_id='main' AND m.status='completed'
                AND m.seq_no>? AND m.role IN ('user','assistant') AND trim(m.content_md)!=''
                AND NOT EXISTS (SELECT 1 FROM quiz_interactions q WHERE q.session_id=m.session_id
                    AND q.thread_id='main' AND (q.message_id=m.id OR q.user_answer=m.content_md))
                ORDER BY m.seq_no LIMIT 28""",
                (session_id, summary.compressed_upto_seq),
            )
        return previous, summary, [dict(row) for row in rows]

    async def save_summary(self, session_id, previous, summary):
        if _PRIVATE.search(summary.model_dump_json()):
            return
        groups = (
            ("analogy", summary.effective_analogies),
            ("breakthrough", summary.key_breakthroughs),
            ("misconception", summary.resolved_misconceptions),
        )
        vectors = await embed_entries(
            self.embedder, [text for _, items in groups for text in items]
        )
        async with self.db.write() as conn:
            # A slower worker must not replace a more recent summary.
            updated = await conn.execute(
                """UPDATE sessions SET summary_memory_json=?
                    WHERE id=? AND summary_memory_json=?""",
                (summary.model_dump_json(), session_id, previous),
            )

            if not updated.rowcount:
                return
            # A background summary may finish after the learner changed focus.
            origin = await fetch_one(
                conn,
                """
                SELECT p.id AS path_id,p.course_id,k.value->>'id' AS kp_id,k.value->>'name' AS kp_name
                FROM sessions s JOIN mastery_paths p ON p.id=s.path_id,
                     json_each(p.modules_json) m, json_each(m.value,'$.knowledge_points') k
                WHERE s.id=? AND k.value->>'id'=coalesce(
                    (SELECT kp_id FROM messages WHERE session_id=s.id AND thread_id='main'
                    AND seq_no=?), s.active_kp_id, p.current_kp_id, json_extract(p.modules_json,'$[0].knowledge_points[0].id'))
                """,
                session_id,
                summary.compressed_upto_seq,
            )
            if origin is None:
                return
            for kind, items in groups:
                resolved = kind == "misconception"
                for text in items:
                    await upsert_memory_entry(
                        conn,
                        session_id=session_id,
                        **dict(origin),
                        entry_type=kind,
                        content=text,
                        tag=text if resolved else "",
                        resolved=resolved,
                        embedding=vectors.get(text),
                    )

    async def context_data(
        self, session_id: str, path_id: str, kp_id: str, thread_id: str
    ):
        async with self.db.read() as conn:
            data = await load_path(conn, path_id, session_id)
            kp = next(
                (
                    k
                    for m in data.path.modules
                    for k in m.knowledge_points
                    if k.id == kp_id
                ),
                None,
            )
            if kp is None:
                raise LookupError("知识点不属于当前路径")
            source = await fetch_one(
                conn, "SELECT chunks_json FROM courses WHERE id=?", data.path.course_id
            )
            summary = None
            if thread_id == "main":
                row = await fetch_one(
                    conn,
                    "SELECT summary_memory_json FROM sessions WHERE id=?",
                    session_id,
                )
                summary = read_summary(row["summary_memory_json"])
            # Keep the uncompressed tail only. A missing/invalid summary preserves the old window.
            cursor = (
                summary.compressed_upto_seq
                if summary and summary.rolling_summary
                else -1
            )
            # Select only conversational text. Never load card blocks, decisions, answer keys or rubrics.
            messages = await conn.execute_fetchall(
                """
                WITH history AS (
                    SELECT role,content_md,seq_no,
                        dense_rank() OVER (ORDER BY last_seq DESC) AS recent
                    FROM (
                        SELECT role,content_md,seq_no,
                            MAX(seq_no) OVER (PARTITION BY COALESCE(turn_id,id)) AS last_seq
                        FROM messages WHERE session_id=? AND thread_id=? AND seq_no>?
                        AND role IN ('user','assistant') AND status='completed' AND content_md!=''
                    )
                )
                SELECT role,content_md FROM history WHERE recent<=10 ORDER BY seq_no""",
                (session_id, thread_id, cursor),
            )
            takeaways = (
                await recent_takeaways(conn, session_id) if thread_id == "main" else []
            )
            previous = await fetch_one(
                conn,
                """
                SELECT EXISTS(SELECT 1 FROM json_each(m.blocks_json)
                    WHERE type='object' AND json_extract(value,'$.type')='interactive_widget') AS widget
                FROM messages m WHERE session_id=? AND thread_id=? AND kp_id=?
                AND role='assistant' AND status='completed' ORDER BY seq_no DESC LIMIT 1""",
                session_id,
                thread_id,
                kp_id,
            )
            feedback = await fetch_one(
                conn,
                """SELECT verdict,error_type,feedback_md FROM quiz_interactions
                WHERE session_id=? AND path_id=? AND kp_id=? AND thread_id=? AND status='graded'
                ORDER BY graded_at DESC,rowid DESC LIMIT 1""",
                session_id,
                path_id,
                kp_id,
                thread_id,
            )
            targeting = None
            if thread_id == "main":
                targeting = await fetch_one(
                    conn,
                    """WITH history AS (
                        SELECT rowid AS seq,graded_at,verdict,error_type,criteria_results_json
                        FROM quiz_interactions
                        WHERE session_id=? AND path_id=? AND kp_id=? AND thread_id='main'
                          AND status='graded'
                    )
                    SELECT (SELECT error_type FROM history
                            WHERE verdict IN ('incorrect','partial')
                            ORDER BY graded_at DESC,seq DESC LIMIT 1) AS recent_error_type,
                           (SELECT criteria_results_json FROM history
                            ORDER BY graded_at DESC,seq DESC LIMIT 1) AS results""",
                    session_id,
                    path_id,
                    kp_id,
                )
        chunks = {c["chunk_id"]: c for c in json.loads(source["chunks_json"])}
        return (
            kp,
            data.states[kp_id],
            [chunks[key] for key in kp.source_chunk_ids],
            [dict(row) for row in messages],
            dict(feedback) if feedback else None,
            takeaways,
            bool(previous and previous["widget"]),
            data.profile,
            data.session.diagnostics,
            dict(targeting) if targeting else None,
            summary,
        )
