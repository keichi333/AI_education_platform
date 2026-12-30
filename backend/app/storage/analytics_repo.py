"""Read one session snapshot, then aggregate and serialize outside SQLite."""

import csv
import io
import json
import re
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime
from enum import StrEnum
from statistics import median
from typing import Literal

from app.domain.models import (
    AnalyticsDistributionsPublic,
    AnalyticsSummaryPublic,
    AssessmentKind,
    DecisionSource,
    DifficultyLevel,
    EvidenceType,
    KPSnapshotAnalyticsPublic,
    LearningStage,
    ScaffoldingLevel,
    SessionAnalyticsPublic,
    StudentTurnIntent,
    TeachingAction,
    TurnAuditPublic,
    Verdict,
    VisualMode,
)
from app.storage.course_repo import load_path
from app.storage.database import Database, fetch_one
from app.storage.turn_repo import SessionNotFound

_EVENTS = frozenset(
    {
        "remediation_pushed",
        "remediation_popped",
        "hint_used",
        "hint_escalated",
        "retell_peeked",
        "clarification",
        "claim_understood",
        "pre_mastered_declared",
        "level_adjusted",
    }
)
# Titles and KP labels may come from user-supplied headings.
_CREDENTIAL = re.compile(
    r"(?i)(?<![a-z0-9])sk-[a-z0-9_.-]{8,}|bearer\s+\S+|"
    r"(?:api[_-]?key|access_token|password)[\"']?\s*[:=]\s*\S+"
)


def _label(value: str) -> str:
    return _CREDENTIAL.sub("[已隐藏]", value)


def _known(enum: type[StrEnum], value):
    try:
        return enum(value)
    except ValueError:
        return None


def _median_ms(values: Iterable[int | None]) -> int | None:
    samples = [v for v in values if v is not None]
    return round(median(samples)) if samples else None


def _csv_cell(value):
    if isinstance(value, str) and value.lstrip().lstrip("\ufeff").lstrip().startswith(
        ("=", "+", "-", "@")
    ):
        return "'" + value
    return value


def _csv_bytes(turns: list[TurnAuditPublic]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(TurnAuditPublic.model_fields))
    writer.writeheader()
    for turn in turns:
        writer.writerow(
            {k: _csv_cell(v) for k, v in turn.model_dump(mode="json").items()}
        )
    return output.getvalue().encode("utf-8-sig")


def _turn(row, seq, names, intents) -> TurnAuditPublic:
    try:
        decision = json.loads(row["decision_json"] or "{}")
    except json.JSONDecodeError:
        decision = {}
    if not isinstance(decision, dict):
        decision = {}
    return TurnAuditPublic(
        seq=seq,
        turn_id=row["id"],
        thread_id=row["thread_id"],
        kp_id=_label(row["kp_id"]) if row["kp_id"] else None,
        kp_name=names.get(row["kp_id"]),
        intent=row["intent"],
        action=_known(TeachingAction, decision.get("action")),
        decision_source=_known(
            DecisionSource, row["decision_source"] or decision.get("decision_source")
        ),
        student_intent=intents.get(row["id"], "unknown"),
        visual_mode=_known(VisualMode, decision.get("visual_mode")),
        target_difficulty=_known(DifficultyLevel, decision.get("target_difficulty")),
        scaffolding_level=_known(ScaffoldingLevel, decision.get("scaffolding_level")),
        first_token_ms=row["first_token_ms"],
        total_duration_ms=row["total_duration_ms"],
        llm_call_count=row["llm_call_count"],
        retry_count=row["retry_count"],
        status=row["status"],
        created_at=row["created_at"],
    )


def _audit_evidence(row) -> dict:
    # No free-form payloads, snapshots, telemetry, rationale or quiz text.
    return {
        "id": row["id"],
        "turn_id": row["turn_id"],
        "thread_id": row["thread_id"],
        "kp_id": _label(row["kp_id"]),
        "assessment_id": row["assessment_id"],
        "assessment_kind": _known(AssessmentKind, row["assessment_kind"]),
        "evidence_type": _known(EvidenceType, row["evidence_type"]),
        "is_independent": bool(row["is_independent"]),
        "is_scoring_evidence": bool(row["is_scoring_evidence"]),
        "voided": bool(row["voided"]),
        "score": row["score"],
        "created_at": row["created_at"],
        "event": row["event"] if row["event"] in _EVENTS else None,
        "verdict": _known(Verdict, row["verdict"]),
        "student_intent": _known(StudentTurnIntent, row["student_intent"]),
    }


class AnalyticsRepository:
    def __init__(self, db: Database):
        self.db = db

    async def _snapshot(self, session_id: str, *, include_evidence: bool = False):
        async with self.db.read() as conn:
            course = await fetch_one(
                conn,
                """
                SELECT s.path_id,c.id AS course_id,c.title,c.source_format,c.created_at
                FROM sessions s JOIN mastery_paths p ON p.id=s.path_id
                JOIN courses c ON c.id=p.course_id WHERE s.id=?""",
                session_id,
            )
            if course is None:
                raise SessionNotFound("会话不存在")
            now = datetime.now(UTC)
            data = await load_path(conn, course["path_id"], session_id)
            turns = await conn.execute_fetchall(
                """
                SELECT id,thread_id,kp_id,intent,status,decision_source,decision_json,
                       first_token_ms,total_duration_ms,llm_call_count,retry_count,created_at
                FROM teaching_turns WHERE session_id=? ORDER BY created_at,rowid""",
                (session_id,),
            )
            branches = await fetch_one(
                conn,
                """
                SELECT count(*) AS total,count(*) FILTER (WHERE status='resolved_merged') AS merged
                FROM branches WHERE session_id=?""",
                session_id,
            )
            evidence = await conn.execute_fetchall(
                """
                SELECT id,turn_id,thread_id,kp_id,assessment_id,assessment_kind,evidence_type,
                       is_independent,is_scoring_evidence,score,voided,created_at,
                       CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.event') END AS event,
                       CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.verdict') END AS verdict,
                       CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.student_intent') END AS student_intent
                FROM learning_evidence WHERE session_id=? AND path_id=?
                AND (? OR evidence_type IN ('intervention_log','evaluation_record'))
                ORDER BY created_at,rowid""",
                (session_id, data.path.id, include_evidence),
            )

        intents = {}
        events = Counter()
        attempts = {}
        for row in evidence:
            if row["voided"]:
                continue
            if row["evidence_type"] == EvidenceType.INTERVENTION_LOG:
                events[row["event"]] += 1
                intent = _known(StudentTurnIntent, row["student_intent"])
                if intent and row["turn_id"]:
                    intents[row["turn_id"]] = intent
            elif (
                row["evidence_type"] == EvidenceType.EVALUATION_RECORD
                and row["assessment_id"]
                and row["verdict"] in ("correct", "partial", "incorrect")
            ):
                # Count each graded interaction once, including independent SRS and retell.
                attempts[row["assessment_id"]] = row
        independent = [r for r in attempts.values() if r["is_independent"]]
        successes = sum(r["verdict"] == "correct" for r in independent)

        selection = data.selection(now)
        points = {
            kp.id: kp for module in data.path.modules for kp in module.knowledge_points
        }
        names = {key: _label(kp.name) for key, kp in points.items()}
        snapshots = [
            KPSnapshotAnalyticsPublic(
                kp_id=_label(s.kp_id),
                name=names[s.kp_id],
                type=points[s.kp_id].type,
                learning_stage=s.learning_stage,
                mastery_score=s.mastery_score,
                bkt_p_mastery=s.bkt_p_mastery,
                qualitative_verified=s.qualitative_verified,
                independent_attempts=s.independent_attempts,
                assisted_attempts=s.assisted_attempts,
                active_misconception_count=sum(
                    not m.resolved for m in s.active_misconceptions
                ),
                retrievability=s.retention.retrievability if s.retention else None,
                is_due=bool(
                    s.retention
                    and s.retention.is_due
                    and s.learning_stage != LearningStage.NOT_STARTED
                ),
            )
            for s in selection.kp_states
        ]
        timeline = [_turn(row, i, names, intents) for i, row in enumerate(turns, 1)]
        summary = AnalyticsSummaryPublic(
            total_turns=len(timeline),
            completed_turns=sum(t.status == "completed" for t in timeline),
            total_llm_calls=sum(t.llm_call_count for t in timeline),
            total_retries=sum(t.retry_count for t in timeline),
            median_first_token_ms=_median_ms(t.first_token_ms for t in timeline),
            median_duration_ms=_median_ms(t.total_duration_ms for t in timeline),
            independent_attempts=len(independent),
            independent_successes=successes,
            independent_success_rate=successes / len(independent)
            if independent
            else 0.0,
            assisted_attempts=len(attempts) - len(independent),
            branch_count=branches["total"],
            resolved_branch_count=branches["merged"],
            remediation_push_count=events["remediation_pushed"],
            remediation_pop_count=events["remediation_popped"],
            due_review_count=sum(k.is_due for k in snapshots),
        )
        diagnostics = data.session.diagnostics
        if diagnostics and diagnostics.level_transitions:
            # Apply the same credential filtering to free text in historical profiles.
            diagnostics = diagnostics.model_copy(
                update={
                    "level_transitions": [
                        t.model_copy(
                            update={
                                "reason": _label(t.reason),
                                "changed_at": _label(t.changed_at),
                            }
                        )
                        for t in diagnostics.level_transitions
                    ]
                }
            )
        analytics = SessionAnalyticsPublic(
            session_id=session_id,
            path_id=data.path.id,
            course_title=_label(course["title"]),
            learner_level=data.session.learner_level,
            learner_diagnostics=diagnostics,
            path_progress_pct=selection.path_progress_pct,
            summary=summary,
            turn_timeline=timeline,
            kp_snapshots=snapshots,
            distributions=AnalyticsDistributionsPublic(
                actions=Counter(t.action for t in timeline if t.action),
                decision_sources=Counter(
                    t.decision_source for t in timeline if t.decision_source
                ),
                student_intents=Counter(t.student_intent for t in timeline),
                visual_modes=Counter(t.visual_mode for t in timeline if t.visual_mode),
            ),
        )
        return analytics, course, evidence, now

    async def load_session_analytics(self, session_id: str) -> SessionAnalyticsPublic:
        analytics, *_ = await self._snapshot(session_id)
        return analytics

    async def build_session_export(
        self, session_id: str, fmt: Literal["json", "csv"]
    ) -> tuple[bytes, str, str]:
        if fmt not in ("json", "csv"):
            raise ValueError("不支持的导出格式")
        analytics, course, evidence, now = await self._snapshot(
            session_id, include_evidence=fmt == "json"
        )
        short_id = re.sub(r"[^A-Za-z0-9_-]", "_", session_id[:8])
        filename = f"tutor-session-{short_id}.{fmt}"
        if fmt == "csv":
            return _csv_bytes(analytics.turn_timeline), "text/csv", filename
        package = {
            "schema_version": "3.0",
            "exported_at": now.isoformat(),
            "course_meta": {
                "course_id": course["course_id"],
                "title": analytics.course_title,
                "source_format": course["source_format"],
                "created_at": course["created_at"],
            },
            "analytics": analytics.model_dump(mode="json"),
            "evidence_timeline": [_audit_evidence(r) for r in evidence],
        }
        return (
            json.dumps(package, ensure_ascii=False, allow_nan=False).encode("utf-8"),
            "application/json",
            filename,
        )
