import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import aiosqlite

from .database import short_transaction

_HISTORY = """CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);"""
_MIGRATIONS = (
    "001_baseline.sql",
    "002_phase2_branches.sql",
    "003_phase3_remediation_and_srs.sql",
    "004_phase4_dynamic_modeling.sql",
    "005_phase4_rubric_criteria.sql",
    "006_phase4_memory_and_profiles.sql",
    "007_memory_fts5.sql",
    "008_phase5_distractor_misconceptions.sql",
    "009_phase5_progressive_hints.sql",
)


async def run_migrations(conn: aiosqlite.Connection) -> int:
    async with short_transaction(conn):
        await conn.execute(_HISTORY)
        rows = await conn.execute_fetchall(
            "SELECT version FROM schema_migrations ORDER BY version"
        )
        if len(rows) > len(_MIGRATIONS) or [r[0] for r in rows] != list(
            range(1, len(rows) + 1)
        ):
            raise RuntimeError("Unsupported or incomplete database migration history")

        for version, name in enumerate(_MIGRATIONS, start=1):
            if version <= len(rows):
                continue
            # executescript can implicitly commit. Keep DDL and version in one transaction.
            sql = Path(__file__).with_name(name).read_text(encoding="utf-8")
            statement = ""
            for line in sql.splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    await conn.execute(statement)
                    statement = ""
            if statement.strip():
                raise ValueError(f"Incomplete migration: {name}")
            await conn.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, datetime.now(UTC).isoformat()),
            )
    return len(_MIGRATIONS)
