from contextlib import AsyncExitStack, asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api import branches, courses, paths, profiles, quizzes, sessions
from app.api.quizzes import ServiceUnavailableError
from app.config import BACKEND, Settings
from app.engine.branch_summarizer import BranchSummarizer
from app.engine.embeddings import EmbeddingClient
from app.engine.evaluator import Evaluator
from app.engine.llm_client import LLMClient, OpenAICompatLLMClient
from app.engine.orchestrator import TeachingOrchestrator
from app.memory.service import MemoryService
from app.storage.branch_repo import BranchConflict, BranchNotFound, BranchRepository
from app.storage.course_repo import CourseRepository, MissingPath, SelectionConflict
from app.storage.database import connect_database
from app.storage.memory_repo import MemoryRepository
from app.storage.migrations import run_migrations
from app.storage.profile_repo import ProfileRepository
from app.storage.quiz_repo import QuizConflict, QuizNotFound, QuizRepository
from app.storage.turn_repo import SessionNotFound, TurnConflict


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    llm_configured: bool
    model: str
    db_version: int


class Sample(BaseModel):
    sample_id: str
    title: str
    description: str
    filename: str
    recommended_goal: str


def list_samples() -> list[Sample]:
    samples = []
    for path in sorted((BACKEND / "data/samples").glob("*.md")):
        # Each sample opens with its title, abstract and suggested learning goal.
        with path.open(encoding="utf-8") as source:
            heading, summary, goal = (next(source).strip() for _ in range(3))
        samples.append(
            Sample(
                sample_id=path.stem,
                filename=path.name,
                title=heading.removeprefix("# "),
                description=summary,
                recommended_goal=goal.removeprefix("> 学习目标："),
            )
        )
    return samples


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content={"code": code, "message": message}
    )


def _validation_message(exc: RequestValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "请求参数无效"
    return str(errors[0].get("msg", "请求参数无效")).removeprefix("Value error, ")


def _register_exception_handlers(app: FastAPI) -> None:
    mappings: list[tuple[type[Exception], int, str]] = [
        (BranchNotFound, 404, "branch_not_found"),
        (BranchConflict, 409, "branch_conflict"),
        (SessionNotFound, 404, "session_not_found"),
        (QuizNotFound, 404, "quiz_not_found"),
        (MissingPath, 404, "path_not_found"),
        (TurnConflict, 409, "turn_conflict"),
        (QuizConflict, 409, "quiz_conflict"),
        (SelectionConflict, 409, "selection_conflict"),
        (ValueError, 422, "validation_error"),
        (ServiceUnavailableError, 503, "service_unavailable"),
    ]
    for exc_type, status_code, code in mappings:

        async def _handler(
            _request: Request,
            exc: Exception,
            *,
            _status: int = status_code,
            _code: str = code,
        ) -> JSONResponse:
            return _error_response(_status, _code, str(exc))

        app.add_exception_handler(exc_type, _handler)

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _error_response(422, "validation_error", _validation_message(exc))


def create_app(
    settings: Settings | None = None, llm_client: LLMClient | None = None
) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with AsyncExitStack() as stack:
            conn = await stack.enter_async_context(
                connect_database(config.database_path)
            )
            app.state.db_version = await run_migrations(conn)
            memory = config.database_path == ":memory:"
            if not memory:
                await stack.aclose()
            app.state.course_repo = CourseRepository(
                config.database_path, conn if memory else None
            )
            app.state.settings = config
            app.state.llm_client = llm_client
            if llm_client is None and config.llm_api_key:
                client = OpenAICompatLLMClient(config)
                app.state.llm_client = client
                stack.push_async_callback(client.close)
            db = app.state.course_repo.db
            app.state.profile_repo = ProfileRepository(db)
            app.state.path_drafts = courses.PathDraftCache()
            embedder = EmbeddingClient.from_settings(config)
            stack.push_async_callback(embedder.close)
            app.state.branch_repo = BranchRepository(db, embedder)
            app.state.branch_summarizer = BranchSummarizer(app.state.llm_client)
            app.state.memory_service = MemoryService(
                MemoryRepository(db, embedder), app.state.branch_repo
            )
            app.state.quiz_repo = QuizRepository(db)
            app.state.evaluator = Evaluator(
                app.state.quiz_repo, app.state.llm_client, embedder=embedder
            )
            planner_client = None
            if llm_client is None and config.llm_api_key and config.llm_planner_model:
                planner_client = OpenAICompatLLMClient(
                    config, model=config.llm_planner_model
                )
                stack.push_async_callback(planner_client.close)
            app.state.orchestrator = TeachingOrchestrator(
                db,
                app.state.memory_service,
                app.state.quiz_repo,
                app.state.llm_client,
                planner_client,
            )
            stack.push_async_callback(app.state.orchestrator.close)
            yield

    app = FastAPI(lifespan=lifespan)
    _register_exception_handlers(app)
    app.include_router(courses.router, prefix="/api/v1")
    app.include_router(profiles.router, prefix="/api/v1")
    app.include_router(paths.router, prefix="/api/v1")
    app.include_router(sessions.router, prefix="/api/v1")
    app.include_router(branches.router, prefix="/api/v1")
    app.include_router(quizzes.router, prefix="/api/v1")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[s.strip() for s in config.cors_origins.split(",") if s.strip()],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        expose_headers=["Content-Disposition"],
    )

    @app.get("/api/v1/health")
    async def health() -> Health:
        return Health(
            llm_configured=bool(config.llm_api_key),
            model=config.llm_model,
            db_version=app.state.db_version,
        )

    app.get("/api/v1/samples")(list_samples)
    return app


app = create_app()
