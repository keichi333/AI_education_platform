import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from openai import OpenAIError
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from app.config import BACKEND
from app.domain.models import Course, Identifier, LearnerLevel, LearnerProfile, Model
from app.engine.llm_client import StructuredOutputError
from app.ingestion.parser import DocumentParseError, parse_document
from app.ingestion.path_builder import build_path
from app.storage.course_repo import CourseSummary, IngestResponse

router = APIRouter(prefix="/courses")
_FORMATS = {".md": "markdown", ".txt": "text", ".pdf": "pdf"}


class IngestRequest(Model):
    title: str | None = None
    learning_goal: Identifier
    raw_text: str | None = None
    sample_id: Identifier | None = None
    learner_level: LearnerLevel = LearnerLevel.BEGINNER
    prior_knowledge: str = ""


async def _source(request: Request) -> tuple[IngestRequest, str, bytes]:
    media = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media == "multipart/form-data":
        async with request.form(max_files=1) as form:
            upload = form.get("file")
            if not isinstance(upload, UploadFile) or not upload.filename:
                raise HTTPException(422, "请选择教材文件。")
            filename = Path(upload.filename.replace("\\", "/")).name
            params = IngestRequest(
                learning_goal=form.get("learning_goal"),
                title=form.get("title"),
                learner_level=form.get("learner_level", "beginner"),
                prior_knowledge=form.get("prior_knowledge", ""),
            )
            return params, filename, await upload.read()
    if media != "application/json":
        raise HTTPException(415, "请提交 JSON 或 multipart/form-data。")
    params = IngestRequest.model_validate_json(await request.body())
    if (params.raw_text is None) == (params.sample_id is None):
        raise HTTPException(422, "请仅提供 raw_text 或 sample_id 其中一项。")
    if params.sample_id is not None:
        # Match a catalog entry; never interpret the supplied identifier as a path.
        directory = BACKEND / "data/samples"
        source = next(
            (
                p
                for p in directory.glob("*.md")
                if p.stem == params.sample_id and not p.is_symlink()
            ),
            None,
        )
        if source is None:
            raise HTTPException(404, "示例教材不存在。")
        return params, source.name, await asyncio.to_thread(source.read_bytes)
    return params, "input.txt", params.raw_text.encode("utf-8")


@router.get("")
async def list_courses(request: Request) -> list[CourseSummary]:
    return await request.app.state.course_repo.list_courses()


@router.post("/ingest")
async def ingest(request: Request) -> IngestResponse:
    try:
        params, filename, content = await _source(request)
    except ValidationError:
        raise HTTPException(422, "请检查请求格式，学习目标不能为空。") from None

    fmt = _FORMATS.get(Path(filename).suffix.lower())
    if fmt is None:
        raise HTTPException(422, "仅支持 .md、.txt 和 .pdf 教材。")
    app = request.app.state
    now = datetime.now(UTC).isoformat()
    title = (params.title or "").strip()
    course = Course(
        id=str(uuid4()),
        title=title
        or (
            Path(filename).stem
            if params.raw_text is None
            else params.learning_goal[:60]
        ),
        learning_goal=params.learning_goal,
        source_filename=filename,
        source_format=fmt,
        created_at=now,
        updated_at=now,
        status="parsing",
        raw_text="",
        chunks=[],
    )

    try:
        document = await asyncio.to_thread(parse_document, content, fmt)
        course.raw_text, course.chunks = document.raw_text, document.chunks
        if not title and course.chunks[0].heading:
            course.title = course.chunks[0].heading
        if app.llm_client is None:
            raise HTTPException(503, "尚未配置教学模型密钥。")
        profile = LearnerProfile(
            learner_level=params.learner_level, prior_knowledge=params.prior_knowledge
        )
        modules = await build_path(
            app.llm_client,
            course.chunks,
            course.learning_goal,
            profile=profile,
            thinking=app.settings.llm_dag_thinking,
        )
    except DocumentParseError as exc:
        failure = HTTPException(422, str(exc))
    except StructuredOutputError:
        failure = HTTPException(422, "知识路径校验失败，请检查教材或学习目标后重试。")
    except OpenAIError:
        failure = HTTPException(502, "模型服务暂时不可用，请稍后重试。")
    except HTTPException as exc:
        failure = exc
    else:
        course.status = "ready"
        course.updated_at = datetime.now(UTC).isoformat()
        return await app.course_repo.save_course(course, modules, profile)

    course.status = "failed"
    course.updated_at = datetime.now(UTC).isoformat()
    course.error_message = failure.detail
    await app.course_repo.save_course(course)
    raise failure
