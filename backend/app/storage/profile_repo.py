"""Local, cross-course priors. Updates share the evaluation claim's transaction."""

import json
from collections import Counter

from app.domain.models import (
    LearnerDiagnosticsPublic,
    LearnerProfile,
    LongTermProfilePublic,
)
from app.storage.database import Database, fetch_one
from app.storage.memory_repo import clear_episodic_memories


async def _read(conn, profile_id):
    row = await fetch_one(
        conn, "SELECT * FROM learner_profiles WHERE profile_id=?", profile_id
    )
    if row is None:
        return LongTermProfilePublic(profile_id=profile_id), []
    fields = dict(row)
    extra = json.loads(fields.pop("profile_json"))
    completed = extra.pop("completed_course_ids", [])
    return LongTermProfilePublic(**fields, **extra), completed


class ProfileRepository:
    def __init__(self, db: Database):
        self.db = db

    async def get_profile(self, profile_id="default") -> LongTermProfilePublic:
        async with self.db.read() as conn:
            profile, _ = await _read(conn, profile_id)
            return profile

    async def reset_profile(self, profile_id="default") -> LongTermProfilePublic:
        async with self.db.write() as conn:
            await conn.execute(
                "DELETE FROM learner_profiles WHERE profile_id=?", (profile_id,)
            )
            if profile_id == "default":
                await clear_episodic_memories(conn)
        return LongTermProfilePublic(profile_id=profile_id)

    @staticmethod
    async def sync_from_session(
        conn,
        profile: LearnerProfile,
        diagnostics: LearnerDiagnosticsPublic | None,
        *,
        now: str,
        independent: bool = True,
        completed_course_id: str | None = None,
    ):
        """Accumulate only the newly claimed assessment's diagnostic delta."""
        current, completed = await _read(conn, "default")
        errors = Counter(current.error_distribution)
        if diagnostics:
            errors.update(diagnostics.error_distribution)
        if completed_course_id and completed_course_id not in completed:
            completed.append(completed_course_id)
        extra = {
            "prior_knowledge": profile.prior_knowledge,
            "total_independent_evals": current.total_independent_evals
            + int(independent),
            "courses_completed_count": len(completed),
            "completed_course_ids": completed,
            "dominant_error_type": errors.most_common(1)[0][0] if errors else None,
            "error_distribution": dict(errors),
        }
        await conn.execute(
            """INSERT INTO learner_profiles(profile_id,declared_level,effective_level,ability_theta,profile_json,updated_at)
            VALUES ('default',?,?,?,?,?) ON CONFLICT(profile_id) DO UPDATE SET
            declared_level=excluded.declared_level,effective_level=excluded.effective_level,
            ability_theta=excluded.ability_theta,profile_json=excluded.profile_json,updated_at=excluded.updated_at""",
            (
                profile.learner_level,
                profile.effective_level,
                profile.ability_theta,
                json.dumps(extra, ensure_ascii=False),
                now,
            ),
        )
