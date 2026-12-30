from fastapi import APIRouter, Request
from openai import OpenAIError
from pydantic import Field, field_validator

from app.domain.models import Identifier, Model
from app.engine.evaluator import QuizHint, QuizResult, RetellPeek
from app.engine.llm_client import StructuredOutputError
from app.storage.quiz_repo import QuizConflict

router = APIRouter(prefix="/quizzes")


class ServiceUnavailableError(RuntimeError):
    """Map transient upstream or unconfigured LLM errors to HTTP 503."""


class QuizSubmissionRequest(Model):
    request_id: Identifier
    answer: str

    @field_validator("answer")
    @classmethod
    def check_answer_non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("作答不能为空")
        return value


@router.post("/{quiz_id}/peek")
async def peek_retell(quiz_id: str, request: Request) -> RetellPeek:
    return await request.app.state.evaluator.peek_retell(quiz_id)


class QuizHintRequest(Model):
    level: int | None = Field(default=None, ge=1, le=3, strict=True)


@router.post("/{quiz_id}/hint")
async def request_quiz_hint(
    quiz_id: str, request: Request, body: QuizHintRequest | None = None
) -> QuizHint:
    try:
        return await request.app.state.evaluator.provide_quiz_hint(
            quiz_id, level=body.level if body else None
        )
    except QuizConflict:
        raise
    except (OpenAIError, TimeoutError, StructuredOutputError) as exc:
        raise ServiceUnavailableError("提示服务暂时不可用，请稍后重试。") from exc
    except RuntimeError as exc:
        raise ServiceUnavailableError(
            str(exc) or "提示服务暂时不可用，请稍后重试。"
        ) from exc


@router.post("/{quiz_id}/submit")
async def submit_quiz_answer(
    quiz_id: str, body: QuizSubmissionRequest, request: Request
) -> QuizResult:
    return await request.app.state.evaluator.evaluate_quiz_submission(
        quiz_id, body.request_id, body.answer
    )
