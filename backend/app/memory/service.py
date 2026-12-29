import json
from dataclasses import dataclass

from app.domain.learner_model import learner_model_summary
from app.domain.models import KPState, MicroPlan
from app.engine.embeddings import safe_embed
from app.engine.memory_compressor import MemoryCompressor, summary_context
from app.storage.branch_repo import BranchRepository
from app.storage.memory_repo import MemoryRepository, retrieve_episodic_memories


@dataclass(frozen=True)
class TurnContext:
    planner_summary: dict
    executor_context: dict


def _quiz_targeting(state: KPState, history: dict) -> dict:
    recent = sorted(
        (m for m in state.active_misconceptions if not m.resolved),
        key=lambda m: m.detected_at,
        reverse=True,
    )
    return {
        "active_misconceptions": [
            {"tag": m.tag, "description": m.description} for m in recent[:3]
        ],
        "recent_error_type": history["recent_error_type"],
        "recent_missed_criteria": [
            r["description"]
            for r in json.loads(history["results"] or "[]")
            if r["status"] != "met"
        ][:4],
    }


class MemoryService:
    def __init__(
        self, repo: MemoryRepository, branches: BranchRepository | None = None
    ):
        self.repo = repo
        self.branches = branches or BranchRepository(repo.db, repo.embedder)

    async def compress_history(self, session_id, client):
        if client is None:
            return
        previous, existing, rows = await self.repo.compression_window(session_id)
        if not MemoryCompressor.should_compress(len(rows), 0):
            return
        updated = await MemoryCompressor.compress(existing, rows[:-4], client)
        if updated.compressed_upto_seq > existing.compressed_upto_seq:
            await self.repo.save_summary(session_id, previous, updated)

    async def build_branch_context(
        self, session_id: str, path_id: str, branch_id: str
    ) -> dict:
        return await self.branches.context(session_id, path_id, branch_id)

    async def append_evidence(self, **fields) -> str:
        return await self.repo.append_evidence(**fields)

    async def list_scoring_attempts(self, path_id: str, kp_id: str):
        return await self.repo.list_scoring_attempts(path_id, kp_id)

    async def build_turn_context(
        self,
        session_id: str,
        path_id: str,
        kp_id: str,
        thread_id: str = "main",
        *,
        micro_plan: MicroPlan | None = None,
    ) -> TurnContext:
        (
            kp,
            state,
            chunks,
            messages,
            feedback,
            takeaways,
            previous_widget,
            profile,
            diagnostics,
            targeting,
            memory,
        ) = await self.repo.context_data(session_id, path_id, kp_id, thread_id)
        episodic = []
        if thread_id == "main":
            latest = next(
                (m["content_md"] for m in reversed(messages) if m["role"] == "user"), ""
            )
            query = f"{kp.name} {latest[:480]} {kp.summary[:480]}"
            vector = await safe_embed(self.repo.embedder, query)
            async with self.repo.db.read() as conn:
                episodic = await retrieve_episodic_memories(
                    conn,
                    query,
                    session_id=session_id,
                    kp_id=kp_id,
                    query_embedding=vector,
                )
        recent = messages[-4:]
        latest_user = next((m for m in reversed(recent) if m["role"] == "user"), None)
        if micro_plan is not None:
            profile.micro_plan = micro_plan
        summary = {
            "learner_model": learner_model_summary(profile, state, diagnostics),
            "kp_id": kp.id,
            "name": kp.name,
            "type": kp.type,
            "learning_stage": state.learning_stage,
            "mastery_score": state.mastery_score,
            "qualitative_verified": state.qualitative_verified,
            "independent_application_successes": state.independent_application_successes,
            "consecutive_failures": state.consecutive_failures,
            "active_misconceptions": [
                m.tag[:80] for m in state.active_misconceptions if not m.resolved
            ][:5],
            "recent_dialogue": [
                {
                    "role": m["role"],
                    "excerpt": m["content_md"][: 480 if m is latest_user else 160],
                }
                for m in recent
            ],
            "recent_branch_takeaways": takeaways,
            "previous_widget": previous_widget,
            "last_verdict": feedback["verdict"] if feedback else None,
        }
        compact = summary_context(memory) if memory and memory.rolling_summary else None
        if compact:
            summary["memory_summary"] = compact
        if episodic:
            summary["episodic_memories"] = episodic
        return TurnContext(
            summary,
            {
                "knowledge_point": kp.model_dump(mode="json"),
                "kp_state": state.model_dump(mode="json"),
                "source_chunks": chunks,
                **({"summary_memory": compact} if compact else {}),
                **({"episodic_memories": episodic} if episodic else {}),
                "messages": messages,
                "last_feedback": feedback,
                **(
                    {"quiz_targeting": _quiz_targeting(state, targeting)}
                    if targeting
                    else {}
                ),
            },
        )
