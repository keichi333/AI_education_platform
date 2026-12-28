from typing import Literal

from fastapi import APIRouter, HTTPException, Request

from app.domain.models import (
    DesiredRetention,
    Identifier,
    Model,
    ReviewQueueResponse,
    ReviewStrategyId,
    SelectKpResponse,
)
from app.storage.course_repo import MissingPath, PathSnapshot, SelectionConflict

router = APIRouter(prefix="/paths")


class SelectKpRequest(Model):
    kp_id: Identifier
    action: Literal["focus", "defer", "undefer"]


class ReviewSettingsRequest(Model):
    desired_retention: DesiredRetention | None = None
    strategy_id: ReviewStrategyId | None = None


@router.get("/{path_id}/review-queue")
async def get_review_queue(path_id: str, request: Request) -> ReviewQueueResponse:
    return await request.app.state.course_repo.get_review_queue(path_id)


@router.post("/{path_id}/review-settings")
async def update_review_settings(
    path_id: str, body: ReviewSettingsRequest, request: Request
) -> ReviewQueueResponse:
    if body.desired_retention is None and body.strategy_id is None:
        raise HTTPException(422, "请指定复习策略或目标保持率")
    return await request.app.state.course_repo.update_review_settings(
        path_id, body.desired_retention, strategy_id=body.strategy_id
    )


@router.get("/{path_id}")
async def get_path(path_id: str, request: Request) -> PathSnapshot:
    try:
        return await request.app.state.course_repo.get_path(path_id)
    except MissingPath as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/{path_id}/select-kp")
async def select_kp(
    path_id: str, body: SelectKpRequest, request: Request
) -> SelectKpResponse:
    try:
        return await request.app.state.course_repo.select_kp(
            path_id, body.kp_id, body.action
        )
    except MissingPath as exc:
        raise HTTPException(404, str(exc)) from exc
    except SelectionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
