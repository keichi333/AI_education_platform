from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field, FiniteFloat, model_validator

from app.domain.models import (
    BranchPublic,
    Identifier,
    KPStatePublic,
    Model,
    TextAnchor,
    WidgetAnchor,
)

router = APIRouter(prefix="/sessions")


class CreateBranch(Model):
    parent_thread_id: Identifier = "main"
    kp_id: Identifier
    anchor_type: Literal["text", "widget"]
    anchor: TextAnchor | WidgetAnchor
    title: str = Field(default="", max_length=160)

    @model_validator(mode="after")
    def validate_anchor(self):
        if len(self.anchor.model_dump_json().encode()) > 16384:
            raise ValueError("锚点超过 16KB")
        return self


class ResolveBranch(Model):
    action: Literal["merge", "close"] = "merge"


class Resolution(Model):
    branch: BranchPublic
    kp_state: KPStatePublic | None


class Telemetry(Model):
    kp_id: Identifier = Field(max_length=128)
    block_id: Identifier = Field(max_length=128)
    thread_id: Identifier = Field(default="main", max_length=128)
    action: Identifier = Field(max_length=80)
    params_snapshot: dict[str, str | int | FiniteFloat | bool] = Field(max_length=64)
    summary: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def check_size(self):
        if len(self.model_dump_json().encode()) > 8192 or any(
            not k.strip() or len(k) > 80 or isinstance(v, str) and len(v) > 512
            for k, v in self.params_snapshot.items()
        ):
            raise ValueError("参数字段过长或遥测载荷超过 8KB")
        return self


@router.post("/{session_id}/branches")
async def create_branch(
    session_id: str, body: CreateBranch, request: Request
) -> BranchPublic:
    return await request.app.state.branch_repo.create_branch(
        session_id,
        body.parent_thread_id,
        body.kp_id,
        body.anchor_type,
        body.anchor,
        body.title,
    )


@router.get("/{session_id}/branches")
async def list_branches(session_id: str, request: Request) -> list[BranchPublic]:
    return await request.app.state.branch_repo.list_branches(session_id)


@router.post("/{session_id}/branches/{branch_id}/resolve")
async def resolve_branch(
    session_id: str,
    branch_id: str,
    request: Request,
    body: ResolveBranch | None = None,
) -> Resolution:
    services = request.app.state
    repo = services.branch_repo
    branch, path_id, kp_ids = await repo.resolution_input(session_id, branch_id)
    if branch.status != "open":
        return Resolution(branch=branch, kp_state=None)
    takeaway = None
    if body is None or body.action == "merge":
        context = await services.memory_service.build_branch_context(
            session_id, path_id, branch_id
        )
        takeaway = await services.branch_summarizer.summarize(context, kp_ids)
    updated, state = await repo.resolve_branch(
        session_id, branch_id, takeaway, branch.message_count
    )
    return Resolution(branch=updated, kp_state=state)


@router.post("/{session_id}/widget-telemetry")
async def telemetry(
    session_id: str, body: Telemetry, request: Request
) -> dict[str, bool]:
    await request.app.state.branch_repo.record_telemetry(
        session_id, **body.model_dump()
    )
    return {"recorded": True}
