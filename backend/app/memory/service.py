import json
from dataclasses import dataclass

from app.domain.learner_model import learner_model_summary
from app.domain.models import KPState, MicroPlan
from app.storage.branch_repo import BranchRepository
from app.storage.memory_repo import MemoryRepository


@dataclass(frozen=True)
class TurnContext:
    planner_summary: dict
    executor_context: dict


def _quiz_targeting(state: KPState, history: dict) -> dict:
    return {
        "active_misconceptions": [
            {"tag": m.tag, "description": m.description}
            for m in state.active_misconceptions
            if not m.resolved
        ][:3],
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
        self.branches = branches or BranchRepository(repo.db)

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
        ) = await self.repo.context_data(session_id, path_id, kp_id, thread_id)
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
        return TurnContext(
            summary,
            {
                "knowledge_point": kp.model_dump(mode="json"),
                "kp_state": state.model_dump(mode="json"),
                "source_chunks": chunks,
                "messages": messages,
                "last_feedback": feedback,
                **(
                    {"quiz_targeting": _quiz_targeting(state, targeting)}
                    if targeting
                    else {}
                ),
            },
        )
