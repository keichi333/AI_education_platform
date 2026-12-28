import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.engine.llm_client import OpenAICompatLLMClient
from app.ingestion.parser import parse_document
from app.main import create_app

INGEST = "/api/v1/courses/ingest"
GOAL = "解释核心关系"
PROGRESS = {
    "session",
    "kp_states",
    "path_progress_pct",
    "course_completed",
    "all_remaining_deferred",
}


def draft(name="主题", keys=("a",)):
    return {
        "modules": [
            {
                "id": "m",
                "order": 1,
                "name": name,
                "objective": "目标",
                "knowledge_points": [
                    {
                        "id": key,
                        "name": key,
                        "type": "concept",
                        "summary": "摘要",
                        "mastery_criteria": "能解释",
                        "prerequisite_ids": [],
                        "source_chunk_ids": ["chunk_0001"],
                    }
                    for key in keys
                ],
            }
        ]
    }


class FakeLLMClient(OpenAICompatLLMClient):
    """Replace the transport only. Exercise the production validation and retry code."""

    def __init__(self, path):
        self.model = "offline"
        self.path = path
        self.calls = []
        self.outputs = []
        self._sdk = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=self.respond))
        )

    async def respond(self, *, messages, **kwargs):
        if self.path != ":memory:":
            with closing(sqlite3.connect(self.path, timeout=0)) as db:
                db.execute("BEGIN IMMEDIATE")
                db.rollback()
        self.calls.append((list(messages), kwargs))
        payload = json.loads(messages[1]["content"])
        output = (
            self.outputs.pop(0)
            if self.outputs
            else draft(payload["chunks"][0]["text"][:18])
        )
        choice = SimpleNamespace(
            finish_reason="stop", message=SimpleNamespace(content=json.dumps(output))
        )
        return SimpleNamespace(model=self.model, choices=[choice])


def settings(path):
    return Settings(
        _env_file=None,
        database_path=str(path),
        llm_api_key="",
        deepseek_api_key="",
        llm_dag_thinking=False,
    )


@pytest.fixture
def api():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "tutor.db"
        fake = FakeLLMClient(path)
        with TestClient(create_app(settings(path), llm_client=fake)) as client:
            yield client, fake


def ingest(client):
    return client.post(
        INGEST, json={"learning_goal": GOAL, "raw_text": "斜率描述变化率。"}
    )


def assert_public(data):
    forbidden = {
        "raw_text",
        "chunks",
        "chunks_json",
        "summary_memory",
        "summary_memory_json",
        "learner_profile_json",
        "learner_profile",
        "prior_knowledge",
        "teaching_strategy",
        "expected_answer",
        "accepted_answers_json",
        "rubric",
        "modules_json",
    }
    if isinstance(data, dict):
        assert data.keys().isdisjoint(forbidden)
        for value in data.values():
            assert_public(value)
    elif isinstance(data, list):
        for item in data:
            assert_public(item)


def test_samples_share_dynamic_pipeline(api):
    client, fake = api
    samples = client.get("/api/v1/samples").json()
    names = set()
    for sample in samples:
        response = client.post(
            INGEST, json={"sample_id": sample["sample_id"], "learning_goal": GOAL}
        )
        assert response.status_code == 200
        data = response.json()
        assert set(data) == PROGRESS | {"course", "mastery_path"}
        assert_public(data)
        messages, options = fake.calls[-1]
        payload = json.loads(messages[1]["content"])
        assert payload["learning_goal"] == GOAL
        assert sample["title"] in payload["chunks"][0]["text"]
        assert data["course"]["chunk_count"] == len(payload["chunks"])
        assert options["max_tokens"] == 8192
        assert data["session"]["interaction_state"] == "idle"
        assert data["session"]["learner_level"] == "beginner"
        assert data["mastery_path"]["revision"] == 1
        names.add(data["mastery_path"]["modules"][0]["name"])
    assert len(names) == len(fake.calls) == 2
    summaries = client.get("/api/v1/courses").json()
    assert len(summaries) == 2
    assert_public(summaries)
    assert set(summaries[0]) == {
        "course_id",
        "path_id",
        "session_id",
        "title",
        "learning_goal",
        "status",
        "path_progress_pct",
        "updated_at",
    }


def test_short_text_and_memory_db():
    fake = FakeLLMClient(":memory:")
    with TestClient(create_app(settings(":memory:"), fake)) as client:
        result = ingest(client).json()
        messages, options = fake.calls[0]
        assert "1–2" in messages[0]["content"] and options["max_tokens"] == 4096
        assert options["response_format"] == {"type": "json_object"}
        assert options["extra_body"]["thinking"]["type"] == "disabled"
        assert len(result["kp_states"]) == 1
        assert result["kp_states"][0]["learning_stage"] == "not_started"
        assert client.get("/api/v1/paths/" + result["mastery_path"]["id"]).json() == {
            **result,
            "active_quiz": None,
        }


@pytest.mark.parametrize(
    "problem", ["cycle", "unknown_source", "unknown_prerequisite", "missing_source"]
)
@pytest.mark.parametrize("recover", [True, False])
def test_one_shared_correction(api, problem, recover):
    client, fake = api
    bad = draft(keys=("a", "b"))
    a, b = bad["modules"][0]["knowledge_points"]
    if problem == "cycle":
        a["prerequisite_ids"] = ["b"]
        b["prerequisite_ids"] = ["a"]
    elif problem == "unknown_prerequisite":
        a["prerequisite_ids"] = ["unknown"]
    else:
        a["source_chunk_ids"] = (
            ["chunk_0001", "bad"] if problem == "unknown_source" else []
        )
    fake.outputs = [bad, draft() if recover else bad]
    response = ingest(client)
    assert len(fake.calls) == 2
    assert problem in fake.calls[1][0][-1]["content"]
    assert response.status_code == (200 if recover else 422)
    (summary,) = client.get("/api/v1/courses").json()
    assert summary["status"] == ("ready" if recover else "failed")
    if not recover:
        assert summary["path_id"] is summary["session_id"] is None
        with closing(sqlite3.connect(fake.path)) as db:
            assert (
                db.execute("SELECT error_message FROM courses").fetchone()[0]
                == response.json()["detail"]
            )
            for table in ("mastery_paths", "sessions", "kp_states"):
                assert not db.execute(f"SELECT * FROM {table}").fetchall()


@pytest.mark.parametrize(
    "filename,content,keyword",
    [
        ("empty.md", b" \n", "空"),
        ("bad.txt", b"\xff\xfe", "编码"),
        ("bad.pdf", b"%PDF-1.4 corrupt", "PDF"),
        ("scan.pdf", None, "文本层"),
    ],
)
def test_parse_failure(api, filename, content, keyword):
    client, fake = api
    if content is None:
        with pymupdf.open() as doc:
            doc.new_page()
            content = doc.tobytes()
    response = client.post(
        INGEST, files={"file": (filename, content)}, data={"learning_goal": GOAL}
    )
    assert response.status_code == 422 and keyword in response.json()["detail"]
    assert not fake.calls
    assert client.get("/api/v1/courses").json()[0]["status"] == "failed"


@pytest.mark.parametrize("extension", ["md", "txt", "pdf"])
def test_upload(api, extension):
    client, fake = api
    content = b"# Introduction\nRates of change"
    if extension == "pdf":
        with pymupdf.open() as doc:
            for text in ("Rates of change", "Applications of slope"):
                doc.new_page().insert_text((72, 120), text)
            content = doc.tobytes()
    response = client.post(
        INGEST,
        files={"file": ("file." + extension, content)},
        data={"learning_goal": GOAL, "title": "指定标题"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["course"]["title"] == "指定标题"
    chunks = json.loads(fake.calls[0][0][1]["content"])["chunks"]
    assert "Rates of change" in chunks[0]["text"]
    if extension == "pdf":
        assert chunks[-1]["page_or_section"] == "第 2 页"


@pytest.mark.parametrize("mode", ["text", "sample", "upload"])
@pytest.mark.parametrize(
    "level,strategy,phrase",
    [
        ("beginner", "teach_first", "前置铺垫"),
        ("intermediate", "teach_first", "均衡"),
        ("advanced", "probe_first", "变式迁移"),
    ],
)
def test_learner_profile(api, mode, level, strategy, phrase):
    client, fake = api
    fields = {
        "learning_goal": GOAL,
        "learner_level": level,
        "prior_knowledge": "private background",
    }
    if mode == "upload":
        response = client.post(
            INGEST, files={"file": ("book.md", b"Some material")}, data=fields
        )
    else:
        source = (
            {"raw_text": "Some material"}
            if mode == "text"
            else {"sample_id": "linear_equation_intro"}
        )
        response = client.post(INGEST, json=fields | source)
    assert response.status_code == 200
    messages, _ = fake.calls[0]
    payload = json.loads(messages[1]["content"])
    assert phrase in messages[0]["content"]
    assert (
        payload["learner_level"] == level
        and payload["prior_knowledge"] == fields["prior_knowledge"]
    )
    with closing(sqlite3.connect(fake.path)) as db:
        profile = json.loads(
            db.execute("SELECT learner_profile_json FROM sessions").fetchone()[0]
        )
        assert profile == {
            "learner_level": level,
            "effective_level": level,
            "ability_theta": {"beginner": -0.6, "intermediate": 0.0, "advanced": 0.6}[
                level
            ],
            "independent_eval_count": 0,
            "level_transitions": [],
            "review_strategy_id": "daily_long_term",
            "teaching_strategy": strategy,
            "prior_knowledge": fields["prior_knowledge"],
        }
    data = response.json()
    url = "/api/v1/paths/" + data["mastery_path"]["id"]
    for result in (
        data,
        client.get(url).json(),
        client.post(url + "/select-kp", json={"kp_id": "a", "action": "focus"}).json(),
    ):
        assert result["session"]["learner_level"] == level
        assert_public(result)
        assert "private background" not in json.dumps(result)


def test_no_key_and_invalid_profile():
    with TestClient(create_app(settings(":memory:"))) as client:
        response = client.post(
            INGEST,
            json={
                "learner_level": "unknown",
                "learning_goal": GOAL,
                "raw_text": "text",
            },
        )
        assert response.status_code == 422
        assert ingest(client).status_code == 503
        assert client.get("/api/v1/courses").json()[0]["status"] == "failed"


def test_long_section_preserves_math():
    math = r"$$\frac{1}{2} + \sqrt{3}$$"
    doc = parse_document(
        ("# 一级\n## 二级\n" + "甲" * 1180 + math + "乙" * 1600).encode(), "markdown"
    )
    assert len(doc.chunks) > 2
    assert any(math in chunk.text for chunk in doc.chunks)
    assert doc.chunks[-1].heading == "一级 / 二级"
    assert "".join(c.text for c in doc.chunks[1:]) == doc.raw_text.split("\n", 1)[1]


def test_selection_and_snapshot(api):
    client, fake = api
    graph = draft(keys=("c", "a", "b"))
    graph["modules"][0]["knowledge_points"][0]["prerequisite_ids"] = ["a"]
    fake.outputs = [graph]
    data = ingest(client).json()
    assert (
        data["mastery_path"]["current_kp_id"] == data["session"]["active_kp_id"] == "a"
    )
    url = "/api/v1/paths/" + data["mastery_path"]["id"]

    def select(key, action):
        return client.post(url + "/select-kp", json={"kp_id": key, "action": action})

    assert select("c", "focus").status_code == 409
    assert select("unknown", "focus").status_code == 404
    assert select("a", "skip").status_code == 422
    focused = select("b", "focus").json()
    assert set(focused) == PROGRESS | {"path_id", "active_kp_id", "current_kp_id"}
    assert focused["current_kp_id"] == "a" and focused["active_kp_id"] == "b"
    assert select("a", "defer").json()["current_kp_id"] == "b"
    select("b", "defer")
    result = select("c", "defer").json()
    assert result["all_remaining_deferred"] and not result["course_completed"]
    assert result["path_progress_pct"] == 0 and result["current_kp_id"] is None
    result = select("b", "undefer").json()
    assert result["active_kp_id"] == result["current_kp_id"] == "b"
    assert not result["all_remaining_deferred"]
    with closing(sqlite3.connect(fake.path)) as db:
        db.execute(
            """INSERT INTO quiz_interactions(id,session_id,path_id,kp_id,assessment_kind,
            question_type,prompt_md,expected_answer,rubric,explanation,created_at)
            VALUES('quiz',?,?,'b','application','numeric','prompt','secret','secret','secret','t')""",
            (data["session"]["id"], data["mastery_path"]["id"]),
        )
        db.execute("UPDATE sessions SET interaction_state='grading'")
        db.commit()
    snapshot = client.get(url).json()
    assert_public(snapshot)
    assert "secret" not in json.dumps(snapshot)
    assert snapshot["active_quiz"]["quiz_id"] == "quiz"
    assert snapshot["active_quiz"]["explanation"] is None
    assert snapshot["kp_states"] == result["kp_states"]
    assert select("a", "undefer").status_code == 409


def test_invalid_requests(api):
    client, fake = api
    assert client.get("/api/v1/paths/bad").status_code == 404
    assert (
        client.post(
            INGEST, json={"sample_id": "../../.env", "learning_goal": GOAL}
        ).status_code
        == 404
    )
    for body in ({}, {"raw_text": "x", "sample_id": "a"}, {"raw_text": "  "}):
        assert (
            client.post(INGEST, json={"learning_goal": GOAL, **body}).status_code == 422
        )
    assert not fake.calls


def test_atomic_rollback_on_session_insert_failure(api):
    client, fake = api
    with closing(sqlite3.connect(fake.path)) as db:
        db.execute("""CREATE TRIGGER fail_session BEFORE INSERT ON sessions
            BEGIN SELECT RAISE(ABORT,'forced failure'); END""")
        db.commit()
        with pytest.raises(sqlite3.IntegrityError, match="forced failure"):
            ingest(client)
        for table in ("courses", "mastery_paths", "sessions", "kp_states"):
            assert not db.execute(f"SELECT * FROM {table}").fetchall()
