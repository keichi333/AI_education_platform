from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.config import BACKEND, Settings
from app.storage.database import connect_database
from app.storage.migrations import run_migrations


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


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with connect_database(config.database_path) as conn:
            app.state.db_version = await run_migrations(conn)
            yield

    app = FastAPI(lifespan=lifespan)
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
