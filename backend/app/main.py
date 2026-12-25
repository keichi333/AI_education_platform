from contextlib import AsyncExitStack, asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.api import courses, paths
from app.config import BACKEND, Settings
from app.engine.evaluator import Evaluator
from app.engine.llm_client import LLMClient, OpenAICompatLLMClient
from app.engine.orchestrator import TeachingOrchestrator
from app.memory.service import MemoryService
from app.storage.course_repo import CourseRepository
from app.storage.database import connect_database
from app.storage.memory_repo import MemoryRepository
from app.storage.migrations import run_migrations
from app.storage.quiz_repo import QuizRepository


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
            app.state.memory_service = MemoryService(MemoryRepository(db))
            app.state.quiz_repo = QuizRepository(db)
            app.state.evaluator = Evaluator(app.state.quiz_repo, app.state.llm_client)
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
            yield

    app = FastAPI(lifespan=lifespan)
    app.include_router(courses.router, prefix="/api/v1")
    app.include_router(paths.router, prefix="/api/v1")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[s.strip() for s in config.cors_origins.split(",") if s.strip()],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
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
