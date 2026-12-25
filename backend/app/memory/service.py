from dataclasses import dataclass

from app.storage.memory_repo import MemoryRepository


@dataclass(frozen=True)
class TurnContext:
    planner_summary: dict
    executor_context: dict


class MemoryService:
    def __init__(self, repo: MemoryRepository):
        self.repo = repo

    async def append_evidence(self, **fields) -> str:
        return await self.repo.append_evidence(**fields)

    async def list_scoring_attempts(self, path_id: str, kp_id: str):
        return await self.repo.list_scoring_attempts(path_id, kp_id)

    async def build_turn_context(
        self, session_id: str, path_id: str, kp_id: str, thread_id: str = "main"
    ) -> TurnContext:
        kp, state, chunks, messages, feedback = await self.repo.context_data(
            session_id, path_id, kp_id, thread_id
        )
        summary = {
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
                {"role": m["role"], "excerpt": m["content_md"][:120]}
                for m in messages[-4:]
            ],
            "last_verdict": feedback["verdict"] if feedback else None,
        }
        return TurnContext(
            summary,
            {
                "knowledge_point": kp.model_dump(mode="json"),
                "kp_state": state.model_dump(mode="json"),
                "source_chunks": chunks,
                "messages": messages,
                "last_feedback": feedback,
            },
        )
