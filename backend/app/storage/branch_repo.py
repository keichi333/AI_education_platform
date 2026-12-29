"""Session-scoped side conversations and atomic, non-scoring merge-back."""

import json
from datetime import UTC, datetime
from uuid import uuid4

from app.domain.models import (
    BranchPublic,
    BranchTakeaway,
    EvidenceType,
    MisconceptionItem,
    TextAnchor,
    WidgetAnchor,
)
from app.engine.embeddings import EmbeddingClient, embed_entries
from app.storage.course_repo import load_path
from app.storage.database import Database, fetch_one
from app.storage.memory_repo import (
    Evidence,
    insert_evidence,
    recent_takeaways,
    upsert_memory_entry,
)


class BranchNotFound(LookupError):
    pass


class BranchConflict(RuntimeError):
    pass


_SELECT = """SELECT b.*, (SELECT count(*) FROM messages m WHERE m.session_id=b.session_id
    AND m.thread_id=b.id) AS message_count FROM branches b WHERE b.session_id=?"""


def _public(row):
    fields = dict(row)
    fields["anchor"] = json.loads(fields.pop("anchor_json"))
    takeaway = fields.pop("takeaway_json")
    return BranchPublic(**fields, takeaway=json.loads(takeaway) if takeaway else None)


async def read_branch(conn, session_id, branch_id):
    row = await fetch_one(conn, _SELECT + " AND b.id=?", session_id, branch_id)
    if not row:
        raise BranchNotFound("分支不存在")
    return _public(row)


async def _path_id(conn, session_id, kp_id=None):
    row = await fetch_one(conn, "SELECT path_id FROM sessions WHERE id=?", session_id)
    if not row:
        raise BranchNotFound("会话不存在")
    if kp_id and not await fetch_one(
        conn,
        "SELECT 1 FROM kp_states WHERE path_id=? AND kp_id=?",
        row["path_id"],
        kp_id,
    ):
        raise BranchNotFound("知识点不属于当前路径")
    return row["path_id"]


async def _lineage(conn, session_id, branch_id):
    chain = []
    while branch_id != "main":
        if len(chain) >= 10:
            raise BranchConflict("分支深度不能超过 10 层")
        branch = await read_branch(conn, session_id, branch_id)
        branch_id = branch.parent_thread_id
        parent = await fetch_one(
            conn,
            """SELECT substr(content_md,1,500) AS excerpt FROM messages
            WHERE session_id=? AND thread_id=? AND id=? AND role='assistant' AND status='completed'""",
            session_id,
            branch_id,
            branch.anchor.message_id,
        )
        if not parent:
            raise BranchNotFound("父消息不存在")
        chain.append(
            {
                "anchor": branch.anchor.model_dump(mode="json"),
                "parent_excerpt": parent["excerpt"],
            }
        )
    return chain[::-1]


async def _has_block(
    conn, session_id, thread_id, kp_id, block_id, kind, message_id=None
):
    return await fetch_one(
        conn,
        """SELECT 1 FROM messages m,json_each(m.blocks_json) b
        WHERE m.session_id=? AND m.thread_id=? AND m.kp_id=? AND m.status='completed'
        AND m.role='assistant' AND (? IS NULL OR m.id=?) AND b.type='object'
        AND json_extract(b.value,'$.block_id')=? AND json_extract(b.value,'$.type')
        IN (SELECT value FROM json_each(?)) LIMIT 1""",
        session_id,
        thread_id,
        kp_id,
        message_id,
        message_id,
        block_id,
        json.dumps(kind),
    )


async def _check_idle(conn, session_id, branch_id):
    if await fetch_one(
        conn,
        """SELECT 1 FROM teaching_turns WHERE session_id=? AND thread_id=?
        AND status='running'""",
        session_id,
        branch_id,
    ):
        raise BranchConflict("分支正在生成回答")


async def _merge_misconceptions(conn, data, branch, takeaway, stamp):
    path_id = data.path.id
    state = data.states[branch.kp_id]
    items = state.active_misconceptions
    before = len(items)
    active = {m.tag for m in items if not m.resolved}
    for raw in takeaway.exposed_misconceptions:
        tag = raw.strip()
        if tag and tag not in active:
            active.add(tag)
            items.append(
                MisconceptionItem(
                    id=str(uuid4()),
                    tag=tag,
                    description=tag,
                    evidence_excerpt=takeaway.one_line_summary,
                    detected_at=stamp,
                )
            )
    if len(items) > before:
        state.state_version += 1
        await conn.execute(
            """UPDATE kp_states SET active_misconceptions_json=?,state_version=?,updated_at=?
            WHERE path_id=? AND kp_id=?""",
            (
                json.dumps([m.model_dump() for m in items], ensure_ascii=False),
                state.state_version,
                stamp,
                path_id,
                branch.kp_id,
            ),
        )
    return next(k for k in data.selection().kp_states if k.kp_id == branch.kp_id)


class BranchRepository:
    def __init__(self, db: Database, embedder: EmbeddingClient | None = None):
        self.embedder = embedder
        self.db = db

    async def create_branch(
        self,
        session_id,
        parent_thread_id,
        kp_id,
        anchor_type,
        anchor: TextAnchor | WidgetAnchor,
        title="",
    ):
        async with self.db.write() as conn:
            await _path_id(conn, session_id, kp_id)
            if parent_thread_id != "main":
                parent = await read_branch(conn, session_id, parent_thread_id)
                if parent.status != "open":
                    raise BranchConflict("父分支已结案")
                if len(await _lineage(conn, session_id, parent_thread_id)) >= 10:
                    raise BranchConflict("分支深度不能超过 10 层")
            if anchor_type not in ("text", "widget") or (
                anchor_type == "text"
            ) != isinstance(anchor, TextAnchor):
                raise ValueError("锚点类型不匹配")
            if isinstance(anchor, TextAnchor) and anchor.block_id == "body":
                valid = await fetch_one(
                    conn,
                    """SELECT 1 FROM messages WHERE id=? AND session_id=? AND thread_id=?
                    AND kp_id=? AND role='assistant' AND status='completed' AND content_md!=''""",
                    anchor.message_id,
                    session_id,
                    parent_thread_id,
                    kp_id,
                )
            else:
                valid = await _has_block(
                    conn,
                    session_id,
                    parent_thread_id,
                    kp_id,
                    anchor.block_id,
                    "interactive_widget"
                    if anchor_type == "widget"
                    else ("step_svg", "feynman_diff"),
                    anchor.message_id,
                )
            if not valid:
                raise BranchNotFound("锚点不属于指定父消息或知识点")
            branch_id = str(uuid4())
            stamp = datetime.now(UTC).isoformat()
            label = (
                anchor.text if isinstance(anchor, TextAnchor) else anchor.widget_title
            )
            await conn.execute(
                """INSERT INTO branches(id,session_id,parent_thread_id,kp_id,anchor_type,
                anchor_json,title,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    branch_id,
                    session_id,
                    parent_thread_id,
                    kp_id,
                    anchor_type,
                    anchor.model_dump_json(),
                    title.strip() or label.strip()[:36],
                    stamp,
                    stamp,
                ),
            )
            return await read_branch(conn, session_id, branch_id)

    async def list_branches(self, session_id):
        async with self.db.read() as conn:
            await _path_id(conn, session_id)
            rows = await conn.execute_fetchall(
                _SELECT + " ORDER BY b.created_at,b.rowid", (session_id,)
            )
            return [_public(row) for row in rows]

    async def get_branch(self, session_id, branch_id):
        async with self.db.read() as conn:
            return await read_branch(conn, session_id, branch_id)

    async def get_branch_lineage(self, session_id, branch_id):
        async with self.db.read() as conn:
            return await _lineage(conn, session_id, branch_id)

    async def list_recent_takeaways(self, session_id, kp_id=None, limit=3):
        async with self.db.read() as conn:
            return await recent_takeaways(conn, session_id, kp_id, limit)

    async def context(self, session_id, path_id, branch_id):
        async with self.db.read() as conn:
            branch = await read_branch(conn, session_id, branch_id)
            # Project only the bound point. Do not load learner states, grading
            # criteria, or any other points' source text into the branch service.
            source = await fetch_one(
                conn,
                """SELECT p.course_id,json_remove(k.value,'$.mastery_criteria') AS point
                FROM sessions s JOIN mastery_paths p ON s.path_id=p.id,
                json_each(p.modules_json) m,json_each(m.value,'$.knowledge_points') k
                WHERE s.id=? AND p.id=? AND json_extract(k.value,'$.id')=?""",
                session_id,
                path_id,
                branch.kp_id,
            )
            if not source:
                raise BranchNotFound("分支不属于该学习路径")
            kp = json.loads(source["point"])
            chunks = await conn.execute_fetchall(
                """SELECT c.value FROM courses book,json_each(book.chunks_json) c
                WHERE book.id=? AND json_extract(c.value,'$.chunk_id') IN (SELECT value FROM json_each(?))""",
                (source["course_id"], json.dumps(kp["source_chunk_ids"])),
            )
            by_id = {
                chunk["chunk_id"]: chunk
                for chunk in (json.loads(row[0]) for row in chunks)
            }
            rows = await conn.execute_fetchall(
                """WITH recent AS (
                SELECT role,content_md,seq_no,dense_rank() OVER (ORDER BY last_seq DESC) AS n
                FROM (SELECT role,content_md,seq_no,MAX(seq_no) OVER (PARTITION BY COALESCE(turn_id,id)) AS last_seq
                FROM messages WHERE session_id=? AND thread_id=? AND status='completed'
                AND role IN ('user','assistant') AND content_md!=''))
                SELECT role,content_md FROM recent WHERE n<=6 ORDER BY seq_no""",
                (session_id, branch_id),
            )
            return {
                "knowledge_point": kp,
                "source_chunks": [by_id[key] for key in kp["source_chunk_ids"]],
                "lineage": await _lineage(conn, session_id, branch_id),
                "messages": [dict(r) for r in rows],
            }

    async def resolution_input(self, session_id, branch_id):
        async with self.db.read() as conn:
            branch = await read_branch(conn, session_id, branch_id)
            await _check_idle(conn, session_id, branch_id)
            path_id = await _path_id(conn, session_id)
            ids = await conn.execute_fetchall(
                "SELECT kp_id FROM kp_states WHERE path_id=?", (path_id,)
            )
            return branch, path_id, {row[0] for row in ids}

    async def resolve_branch(
        self,
        session_id,
        branch_id,
        takeaway: BranchTakeaway | None,
        expected_count: int,
    ):
        if takeaway:
            tags = list(
                dict.fromkeys(
                    " ".join(t.split()) for t in takeaway.exposed_misconceptions
                )
            )
            vectors = await embed_entries(
                self.embedder, [takeaway.one_line_summary, *tags]
            )
        async with self.db.write() as conn:
            branch = await read_branch(conn, session_id, branch_id)
            if branch.status != "open":
                return branch, None
            await _check_idle(conn, session_id, branch_id)
            if branch.message_count != expected_count:
                raise BranchConflict("分支对话已更新，请重新结案")
            stamp = datetime.now(UTC).isoformat()
            await conn.execute(
                """UPDATE branches SET status=?,takeaway_json=?,updated_at=?,resolved_at=?
                WHERE id=? AND session_id=?""",
                (
                    "resolved_merged" if takeaway else "closed",
                    takeaway.model_dump_json() if takeaway else None,
                    stamp,
                    stamp,
                    branch_id,
                    session_id,
                ),
            )
            state = None
            if takeaway:
                path_id = await _path_id(conn, session_id)
                await insert_evidence(
                    conn,
                    Evidence(
                        session_id=session_id,
                        path_id=path_id,
                        kp_id=branch.kp_id,
                        thread_id=branch_id,
                        evidence_type=EvidenceType.DIALOGUE_SIGNAL,
                        payload=takeaway.model_dump(mode="json"),
                    ),
                )
                data = await load_path(conn, path_id, session_id)
                kp = next(
                    k
                    for m in data.path.modules
                    for k in m.knowledge_points
                    if k.id == branch.kp_id
                )
                origin = {
                    "session_id": session_id,
                    "path_id": path_id,
                    "course_id": data.path.course_id,
                    "kp_id": kp.id,
                    "kp_name": kp.name,
                    "now": stamp,
                }
                await upsert_memory_entry(
                    conn,
                    **origin,
                    entry_type="branch_takeaway",
                    content=takeaway.one_line_summary,
                    embedding=vectors.get(takeaway.one_line_summary),
                )
                if takeaway.exposed_misconceptions:
                    for tag in tags:
                        await upsert_memory_entry(
                            conn,
                            **origin,
                            entry_type="misconception",
                            tag=tag,
                            content=tag,
                            embedding=vectors.get(tag),
                        )
                    state = await _merge_misconceptions(
                        conn, data, branch, takeaway, stamp
                    )
            return await read_branch(conn, session_id, branch_id), state

    async def record_telemetry(self, session_id, thread_id, kp_id, block_id, **payload):
        async with self.db.write() as conn:
            path_id = await _path_id(conn, session_id, kp_id)
            if thread_id != "main":
                await read_branch(conn, session_id, thread_id)
            if not await _has_block(
                conn, session_id, thread_id, kp_id, block_id, "interactive_widget"
            ):
                raise BranchNotFound("交互实验不存在")
            await insert_evidence(
                conn,
                Evidence(
                    session_id=session_id,
                    path_id=path_id,
                    kp_id=kp_id,
                    thread_id=thread_id,
                    evidence_type=EvidenceType.BEHAVIOR_SIGNAL,
                    payload={"block_id": block_id, **payload},
                ),
            )
