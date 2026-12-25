from typing import Literal

from fastapi import APIRouter, HTTPException, Request

from app.domain.models import Identifier, Model, SelectKpResponse
from app.storage.course_repo import MissingPath, PathSnapshot, SelectionConflict

router = APIRouter(prefix="/paths")


class SelectKpRequest(Model):
    kp_id: Identifier
    action: Literal["focus", "defer", "undefer"]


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
