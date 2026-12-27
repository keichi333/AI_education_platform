import asyncio
import json
from contextlib import suppress
from typing import Literal

import anyio
from fastapi import APIRouter, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import model_validator

from app.domain.models import (
    Identifier,
    Model,
    RemediationReason,
    SelectKpResponse,
    SessionAnalyticsPublic,
    TeachingAction,
)
from app.engine.orchestrator import OrchestratorEvent
from app.storage.analytics_repo import AnalyticsRepository
from app.storage.remediation_repo import RemediationRepository
from app.storage.turn_repo import SessionMessagesSnapshot, load_session_messages

router = APIRouter(prefix="/sessions")

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}


class PushRemediationRequest(Model):
    prereq_kp_id: Identifier
    reason: Literal["manual_remediation", "branch_prereq_gap"] = "manual_remediation"
    trigger_detail: str = ""


class PopRemediationRequest(Model):
    action: Literal["return", "cancel"] = "return"


@router.post("/{session_id}/remediation/push")
async def push_remediation(
    session_id: str, request: Request, body: PushRemediationRequest
) -> SelectKpResponse:
    repo = RemediationRepository(request.app.state.course_repo.db)
    return await repo.push_remediation(
        session_id,
        body.prereq_kp_id,
        RemediationReason(body.reason),
        body.trigger_detail,
    )


@router.post("/{session_id}/remediation/pop")
async def pop_remediation(
    session_id: str, request: Request, body: PopRemediationRequest | None = None
) -> SelectKpResponse:
    repo = RemediationRepository(request.app.state.course_repo.db)
    return await repo.pop_remediation(session_id, body.action if body else "return")


class TurnRequest(Model):
    request_id: Identifier
    intent: Literal["start", "continue", "message"]
    content: str | None = None
    thread_id: Identifier = "main"
    compact: bool = False
    action_hint: TeachingAction | None = None

    @model_validator(mode="after")
    def validate_message_content(self):
        if self.intent == "message" and not (self.content and self.content.strip()):
            raise ValueError("消息不能为空")
        return self


def _format_sse(event: OrchestratorEvent) -> str:
    payload = json.dumps(event.data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event.event}\ndata: {payload}\n\n"


async def _await_cleanup(coro) -> None:
    """Finish abort/aclose cleanup even under AnyIO CancelScope or Task.cancel()."""
    task = asyncio.create_task(asyncio.wait_for(coro, timeout=5.0))
    with anyio.CancelScope(shield=True):
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                pass
            except TimeoutError:
                break


class _SSEStreamingResponse(StreamingResponse):
    """Guarantee body_iterator.aclose() runs even if cancelled during send()."""

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            aclose = getattr(self.body_iterator, "aclose", None)
            if aclose is not None:
                await _await_cleanup(aclose())


@router.get("/{session_id}/analytics")
async def get_session_analytics(
    session_id: str, request: Request
) -> SessionAnalyticsPublic:
    repo = AnalyticsRepository(request.app.state.course_repo.db)
    return await repo.load_session_analytics(session_id)


@router.get("/{session_id}/export", response_class=Response)
async def export_session(
    session_id: str,
    request: Request,
    fmt: Literal["json", "csv"] = Query(default="json", alias="format"),
) -> Response:
    repo = AnalyticsRepository(request.app.state.course_repo.db)
    content, media_type, filename = await repo.build_session_export(session_id, fmt)
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{session_id}/messages")
async def get_session_messages(
    session_id: str, request: Request, thread_id: str = "main"
) -> SessionMessagesSnapshot:
    return await load_session_messages(
        request.app.state.course_repo.db, session_id, thread_id
    )


@router.post("/{session_id}/turn")
async def run_session_turn(
    session_id: str, body: TurnRequest, request: Request
) -> StreamingResponse:
    stream = request.app.state.orchestrator.run_teaching_turn(
        session_id=session_id,
        request_id=body.request_id,
        intent=body.intent,
        content=body.content,
        thread_id=body.thread_id,
        action_hint=body.action_hint,
        compact=body.compact,
    )
    # Prime the first event before entering StreamingResponse so pre-stream
    # errors (404/409/422) return structured JSON HTTP responses.
    try:
        first_event = await anext(stream)
    except BaseException:
        await _await_cleanup(stream.aclose())
        raise

    async def event_stream():
        next_event: asyncio.Task[OrchestratorEvent] | None = None

        async def _close() -> None:
            nonlocal next_event
            pending = next_event
            next_event = None
            if pending is not None:
                if not pending.done() and not pending.cancelling():
                    pending.cancel()
                with suppress(BaseException):
                    await pending
            await stream.aclose()

        try:
            if await request.is_disconnected():
                return
            yield _format_sse(first_event)
            while True:
                if await request.is_disconnected():
                    break
                next_event = asyncio.create_task(anext(stream))
                try:
                    event = await asyncio.shield(next_event)
                except StopAsyncIteration:
                    next_event = None
                    break
                next_event = None
                yield _format_sse(event)
        finally:
            await _await_cleanup(_close())

    return _SSEStreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )
