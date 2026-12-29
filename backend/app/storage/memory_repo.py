"""Append-only learning evidence and scoped reads for teaching context."""

import json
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
from app.engine.memory_compressor import read_summary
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


class MemoryRepository:
    def __init__(self, db: Database):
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
        async with self.db.write() as conn:
            # A slower worker must not replace a more recent summary.
            await conn.execute(
                """UPDATE sessions SET summary_memory_json=?
                    WHERE id=? AND summary_memory_json=?""",
                (summary.model_dump_json(), session_id, previous),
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
