import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from openai import OpenAIError
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from app.config import BACKEND
from app.domain.models import (
    CommitPathRequest,
    Course,
    CourseChunksResponse,
    Identifier,
    LearnerLevel,
    LearnerProfile,
    LearningModule,
    Model,
    PreviewPathPublic,
)
from app.engine.llm_client import StructuredOutputError
from app.ingestion.parser import DocumentParseError, parse_document
from app.ingestion.path_builder import build_path, validate_modules
from app.storage.course_repo import CourseSummary, IngestResponse

router = APIRouter(prefix="/courses")
_FORMATS = {".md": "markdown", ".txt": "text", ".pdf": "pdf"}


class IngestRequest(Model):
    title: str | None = None
    learning_goal: Identifier
    raw_text: str | None = None
    sample_id: Identifier | None = None
    learner_level: LearnerLevel | None = None
    prior_knowledge: str | None = None


@dataclass
class CourseDraft:
    course: Course
    profile: LearnerProfile
    expires_at: float
    committing: bool = False


class PathDraftCache:
    """Per-application TTL cache. Lookup and reservation never yield to another request."""

    def __init__(self):
        self.entries: dict[str, CourseDraft] = {}

    def _expire(self):
        now = monotonic()
        for key, draft in list(self.entries.items()):
            if draft.expires_at <= now:
                del self.entries[key]

    def store(self, course: Course, profile: LearnerProfile) -> str:
        self._expire()
        if len(self.entries) >= 20:
            del self.entries[next(iter(self.entries))]
        key = str(uuid4())
        self.entries[key] = CourseDraft(course, profile, monotonic() + 1800)
        return key

    def get(self, key: str) -> CourseDraft:
        self._expire()
        draft = self.entries.get(key)
        if not draft or draft.committing:
            raise HTTPException(404, "大纲草稿不存在或已过期，请重新预览。")
        return draft

    def discard(self, key: str):
        self.entries.pop(key, None)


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
                learner_level=form.get("learner_level"),
                prior_knowledge=form.get("prior_knowledge"),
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


@router.get("/{course_id}/chunks")
async def get_course_chunks(
    course_id: str,
    request: Request,
    ids: str = Query(..., description="逗号分隔的切片 ID，单次最多 10 个"),
) -> CourseChunksResponse:
    # Some clients repeat the parameter. Count all groups, preserving request order.
    groups = request.query_params.getlist("ids") or [ids]
    unique_ids = list(
        dict.fromkeys(
            part.strip()
            for group in groups
            for part in group.split(",")
            if part.strip()
        )
    )
    if not unique_ids:
        raise ValueError("请提供至少一个原文切片 ID")
    if len(unique_ids) > 10:
        raise ValueError("单次最多查询 10 个原文切片")
    return await request.app.state.course_repo.get_course_chunks(course_id, unique_ids)


async def _prepare(
    request: Request, *, preview: bool
) -> tuple[Course, list[LearningModule], LearnerProfile]:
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
        if params.learner_level is None:
            previous = await app.profile_repo.get_profile()
            profile = LearnerProfile(
                learner_level=previous.effective_level,
                ability_theta=previous.ability_theta,
                prior_knowledge=previous.prior_knowledge
                if params.prior_knowledge is None
                else params.prior_knowledge,
            )
        else:
            profile = LearnerProfile(
                learner_level=params.learner_level,
                prior_knowledge=params.prior_knowledge or "",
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
        return course, modules, profile

    course.status = "failed"
    course.updated_at = datetime.now(UTC).isoformat()
    course.error_message = failure.detail
    if not preview:
        await app.course_repo.save_course(course)
    raise failure


@router.post("/ingest")
async def ingest(request: Request) -> IngestResponse:
    course, modules, profile = await _prepare(request, preview=False)
    return await request.app.state.course_repo.save_course(course, modules, profile)


@router.post("/preview-path")
async def preview_path(request: Request) -> PreviewPathPublic:
    course, modules, profile = await _prepare(request, preview=True)
    key = request.app.state.path_drafts.store(course, profile)
    return PreviewPathPublic(
        draft_id=key,
        title=course.title,
        learning_goal=course.learning_goal,
        source_filename=course.source_filename,
        source_format=course.source_format,
        chunk_count=len(course.chunks),
        modules=modules,
        learner_level=profile.learner_level,
        prior_knowledge=profile.prior_knowledge,
    )


@router.post("/commit-path")
async def commit_path(body: CommitPathRequest, request: Request) -> IngestResponse:
    cache = request.app.state.path_drafts
    draft = cache.get(body.draft_id)
    modules = body.modules
    validate_modules(modules, draft.course.chunks)
    profile = draft.profile.model_copy()
    if body.learner_level is not None and body.learner_level != profile.learner_level:
        profile = LearnerProfile(
            learner_level=body.learner_level, prior_knowledge=profile.prior_knowledge
        )
    if body.prior_knowledge is not None:
        profile.prior_knowledge = body.prior_knowledge
    now = datetime.now(UTC).isoformat()
    course = draft.course.model_copy(
        update={
            "title": (body.title or "").strip() or draft.course.title,
            "created_at": now,
            "updated_at": now,
        }
    )
    draft.committing = True
    try:
        result = await request.app.state.course_repo.save_course(
            course, modules, profile, pre_mastered_kp_ids=set(body.pre_mastered_kp_ids)
        )
        cache.discard(body.draft_id)
        return result
    finally:
        draft.committing = False
