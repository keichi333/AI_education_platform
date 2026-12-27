import asyncio
import json
import sqlite3
from contextlib import closing

import pytest
from test_closed_loop_api import choice_quiz, create_env, ingest_course, post_turn

from app.domain.models import (
    ContentBlockEnvelope,
    InteractiveWidgetPayload,
    PolicyConstraints,
    StepSvgPayload,
)
from app.domain.models import StudentTurnIntent as I
from app.domain.models import TeachingAction as A
from app.domain.models import VisualMode as V
from app.domain.visuals import (
    validate_step_svg,
    validate_svg_markup,
    validate_widget_payload,
)
from app.engine.planner import align_plan
from app.storage import migrations
from app.storage.database import connect_database

SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 220">'
    '<defs><marker id="arr"><path d="M0 0L5 5"/></marker></defs>'
    '<path data-step="2-2" marker-end="url(#arr)" d="M0 0L20 20"/>'
    '<text data-say="2" fill="var(--ink-primary)">标注</text></svg>'
)
STEP = {
    "title": "图解",
    "alt": "说明",
    "svg": SVG,
    "steps": [{"step": 1, "say": "起点"}, {"step": 2, "say": "终点"}],
}
WIDGET = {
    "title": "实验",
    "summary": "拖动滑块",
    "initial_height": 240,
    "html": '<input type="range" id="a">',
    "css": "input{width:100%}",
    "js_functions": "function draw(){window.renderFormula(document.body,'x')}",
    "js_init": "document.querySelector('#a').addEventListener('input',draw);draw()",
}


async def test_upgrade_existing_database(monkeypatch):
    async with connect_database(":memory:") as db:
        with monkeypatch.context() as patch:
            patch.setattr(migrations, "_MIGRATIONS", ("001_baseline.sql",))
            assert await migrations.run_migrations(db) == 1
        baseline = await db.execute_fetchall("SELECT * FROM schema_migrations")
        for _ in range(2):
            assert await migrations.run_migrations(db) == 3
        assert baseline == await db.execute_fetchall(
            "SELECT * FROM schema_migrations WHERE version=1"
        )
        assert {
            r[0]
            for r in await db.execute_fetchall(
                "SELECT name FROM sqlite_master WHERE tbl_name='branches' AND sql IS NOT NULL"
            )
        } == {"branches", "idx_branches_session_parent", "idx_branches_session_status"}


def test_valid_markers_and_async_widget():
    validate_svg_markup(SVG)
    validate_step_svg(StepSvgPayload(**STEP))
    validate_widget_payload(InteractiveWidgetPayload(**WIDGET))
    validate_widget_payload(
        InteractiveWidgetPayload(
            **(
                WIDGET
                | {
                    "html": '<script src="https://cdn.jsdelivr.net/npm/a"></script><div></div>',
                    "js_functions": "async function setup(){ await import('https://esm.sh/d3'); }",
                }
            )
        )
    )


@pytest.mark.parametrize(
    "tag",
    [
        "script",
        "foreignObject",
        "iframe",
        "object",
        "embed",
        "style",
        "a",
        "image",
        "animate",
        "set",
    ],
)
def test_forbidden_elements(tag):
    with pytest.raises(ValueError):
        validate_svg_markup(SVG.replace("</svg>", f"<{tag}/></svg>"))


@pytest.mark.parametrize(
    "invalid",
    [
        "<svg/>",
        "<svg",
        "<g viewBox='0 0 1 1'/>",
        SVG.replace("220", "0"),
        SVG.replace("标注", "图" * 10000),
        "<!DOCTYPE svg>" + SVG,
        *[
            SVG.replace('data-say="2"', attr)
            for attr in [
                'onload="x()"',
                'ONCLICK="x()"',
                'href="https://other.test"',
                'href="//other.test"',
                'href="javascript:alert(1)"',
                'href="data:text/html,x"',
                'href="&#106;avascript:alert(1)"',
                'style="fill:url(https://other.test)"',
                'xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="https://other.test"',
            ]
        ],
    ],
)
def test_invalid_svg(invalid):
    with pytest.raises(ValueError):
        validate_svg_markup(invalid)


@pytest.mark.parametrize(
    "diff",
    [
        {"steps": STEP["steps"][:1]},
        {"steps": [{"step": i, "say": "s"} for i in range(1, 9)]},
        {"steps": STEP["steps"][::-1]},
        *[
            {"svg": SVG.replace('data-step="2-2"', f'data-step="{s}"')}
            for s in ["0", "3", "2-1", "1-3", "x", "1-"]
        ],
        {"svg": SVG.replace('data-say="2"', 'data-say="3"')},
    ],
)
def test_invalid_steps(diff):
    with pytest.raises(ValueError):
        ContentBlockEnvelope(block_id="b", type="step_svg", payload=STEP | diff)


@pytest.mark.parametrize(
    "diff",
    [
        {"html": "  "},
        {"css": "大" * 13000},
        {"initial_height": 179},
        {"initial_height": 761},
        {"html": '<script src="https://esm.sh.evil.test/a.js"></script>'},
        {"html": '<script src="#local"></script>'},
        {"html": '<script src="https://cdn.jsdelivr.net@evil.test/a"></script>'},
        {"html": "<button onclick='x()'>click</button>"},
        *[
            {"js_init": js}
            for js in [
                "fetch ('x')",
                "XMLHttpRequest()",
                "new WebSocket(url)",
                "localStorage.x",
                "document . cookie",
                "window.top",
                "window['parent']",
                "await draw()",
                "window?.['parent']",
                "document.createElement('script')",
                "{ await draw() }",
                "import x from 'x'",
                "import 'x'",
                "import('https://evil.test/a')",
                "window/**/.parent",
                "document['cookie']",
                "eval(code)",
                "</script><script>",
            ]
        ],
    ],
)
def test_invalid_widgets(diff):
    with pytest.raises(ValueError):
        ContentBlockEnvelope(
            block_id="b", type="interactive_widget", payload=WIDGET | diff
        )


def test_both_diff_diagrams_checked():
    payload = {
        "title": "对照",
        "verdict": "partial",
        "summary": "缺失",
        "covered_points": [],
        "missing_points": ["点"],
        "misconceptions": [],
        "learner_model_svg": SVG,
        "standard_model_svg": SVG,
    }
    ContentBlockEnvelope(block_id="b", type="feynman_diff", payload=payload)
    for key in ("learner_model_svg", "standard_model_svg"):
        with pytest.raises(ValueError):
            ContentBlockEnvelope(
                block_id="b", type="feynman_diff", payload=payload | {key: "<script/>"}
            )


@pytest.mark.parametrize("action", list(A))
def test_hard_visual_rules(action):
    rules = PolicyConstraints(allowed_actions=[action], recommended_action=action)
    for mode in ("clarify", "deferred", "completed"):
        assert (
            align_plan(
                rules, I.REQUEST_WIDGET, action, V.INTERACTIVE_WIDGET, mode=mode
            ).visual_mode
            == V.NONE
        )
    for visual in (V.STEP_SVG, V.INTERACTIVE_WIDGET):
        expected = (
            visual if action in (A.EXPLAIN_CONCEPT, A.REMEDIATE_PREREQ) else V.NONE
        )
        assert (
            align_plan(rules, I.CONTINUE_LESSON, action, visual).visual_mode == expected
        )


def plan(mode):
    return {
        "action": "EXPLAIN_CONCEPT",
        "rationale": "概念理解",
        "visual_mode": mode,
        "scaffolding_level": "high",
    }


@pytest.mark.parametrize(
    ("kind", "payload", "budget"),
    [("step_svg", STEP, 3072), ("interactive_widget", WIDGET, 4096)],
)
async def test_visual_sse_storage_restore_replay(kind, payload, budget):
    async with create_env() as env:
        sid = (await ingest_course(env.client))["session"]["id"]
        env.fake.json_outputs = [plan(kind), {}, payload]
        _, events = await post_turn(env.client, sid, request_id="r", intent="start")
        assert [e[0] for e in events] == [
            "turn_started",
            "planning",
            "token",
            "token",
            "block_start",
            "content_block",
            "state_update",
            "done",
        ]
        start = events[4][1]
        block = events[5][1]["block"]
        assert start == {
            "turn_id": events[0][1]["turn_id"],
            "message_id": events[0][1]["message_id"],
            "block_id": block["block_id"],
            "block_type": kind,
        }
        assert (
            block["payload"] == payload
            and block["type"] == kind
            and block["schema_version"] == 1
        )
        call = env.fake.json_calls[-2]
        assert (
            call["max_tokens"] == budget
            and call["extra_body"]["thinking"]["type"] == "disabled"
        )
        material = json.loads(call["messages"][-1]["content"])
        assert material["source_chunks"] and material["explanation"] == "".join(
            env.fake.default_chunks
        )
        with closing(sqlite3.connect(env.db_path)) as db:
            assert json.loads(
                db.execute("SELECT blocks_json FROM messages").fetchone()[0]
            ) == [block]
            assert db.execute(
                "SELECT llm_call_count,retry_count,prompt_version FROM teaching_turns"
            ).fetchone() == (4, 1, "v2.0")
        snapshot = (await env.client.get(f"/api/v1/sessions/{sid}/messages")).json()
        assert snapshot["messages"][0]["blocks"] == [block]
        count = len(env.fake.json_calls)
        _, replay = await post_turn(env.client, sid, request_id="r", intent="start")
        assert ("content_block", events[5][1]) in replay
        assert len(env.fake.json_calls) == count and len(env.fake.stream_calls) == 1


@pytest.mark.parametrize(
    "failure", [[STEP | {"svg": "<script/>"}] * 2, [TimeoutError()]]
)
async def test_visual_failure_keeps_text(failure):
    async with create_env() as env:
        sid = (await ingest_course(env.client))["session"]["id"]
        env.fake.json_outputs = [plan("step_svg"), *failure]
        count = len(env.fake.json_calls)
        _, events = await post_turn(env.client, sid, request_id="r")
        assert [k for k, _ in events][-3:] == ["block_start", "state_update", "done"]
        assert len(env.fake.json_calls) == count + 1 + len(failure)
        snapshot = (await env.client.get(f"/api/v1/sessions/{sid}/messages")).json()
        msg = snapshot["messages"][0]
        assert msg["status"] == "completed" and msg["blocks"] == []
        assert msg["content_md"] == "".join(env.fake.default_chunks)
        assert snapshot["session"]["interaction_state"] == "idle"


@pytest.mark.parametrize("explicit", [True, False])
async def test_widget_cooldown_and_explicit_override(explicit):
    async with create_env() as env:
        sid = (await ingest_course(env.client))["session"]["id"]
        env.fake.json_outputs = [
            plan("interactive_widget"),
            WIDGET,
            plan("interactive_widget")
            | {"student_intent": "request_widget" if explicit else "ask_explain"},
            WIDGET,
        ]
        await post_turn(env.client, sid, request_id="one")
        _, events = await post_turn(
            env.client,
            sid,
            request_id="two",
            intent="message",
            content="请再做交互实验" if explicit else "还是不理解",
        )
        assert ("content_block" in [name for name, _ in events]) == explicit
        assert events[1][1]["decision"]["visual_mode"] == (
            "interactive_widget" if explicit else "none"
        )


async def test_quiz_keeps_action_but_drops_visual():
    async with create_env() as env:
        sid = (await ingest_course(env.client))["session"]["id"]
        await post_turn(
            env.client, sid, request_id="intro", action_hint="EXPLAIN_CONCEPT"
        )
        env.fake.json_outputs = [
            plan("interactive_widget") | {"action": "POP_QUIZ"},
            choice_quiz(),
        ]
        _, events = await post_turn(env.client, sid, request_id="quiz")
        assert [k for k, _ in events] == [
            "turn_started",
            "planning",
            "quiz_card",
            "state_update",
            "done",
        ]
        d = events[1][1]["decision"]
        assert d["action"] == "POP_QUIZ" and d["visual_mode"] == "none"
        assert d["decision_source"] == "llm_planner"


async def test_cancel_while_visual_is_generating():
    async with create_env() as env:
        sid = (await ingest_course(env.client))["session"]["id"]
        env.fake.json_outputs = [plan("none") | {"student_intent": "request_visual"}]
        stream = env.app.state.orchestrator.run_teaching_turn(
            sid, "draw", "message", "请画图"
        )
        for name in ("turn_started", "planning", "token", "token", "block_start"):
            assert (await anext(stream)).event == name
        entered = asyncio.Event()

        async def pause(**kwargs):
            env.fake._assert_no_write_lock()
            entered.set()
            await asyncio.Future()

        env.fake._sdk.chat.completions.create = pause
        pending = asyncio.create_task(anext(stream))
        await asyncio.wait_for(entered.wait(), 2)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        snapshot = (await env.client.get(f"/api/v1/sessions/{sid}/messages")).json()
        assert snapshot["session"]["interaction_state"] == "idle"
        msg = snapshot["messages"][-1]
        assert msg["status"] == "aborted" and msg["blocks"] == []
        assert msg["content_md"] == "".join(env.fake.default_chunks)


async def test_takeaways_and_excerpts():
    async with create_env() as env:
        sid = (await ingest_course(env.client))["session"]["id"]
        with closing(sqlite3.connect(env.db_path)) as db:
            for i in range(5):
                db.execute(
                    """INSERT INTO branches(id,session_id,kp_id,anchor_type,anchor_json,status,
                    takeaway_json,created_at,updated_at,resolved_at) VALUES(?,?,'kp_1','text','{}',?,?,'t','t',?)""",
                    (
                        str(i),
                        sid,
                        "resolved_merged" if i < 4 else "closed",
                        json.dumps({"one_line_summary": str(i)}),
                        str(i),
                    ),
                )
            db.commit()
        await post_turn(
            env.client,
            sid,
            request_id="one",
            intent="message",
            content="早" * 500,
            action_hint="EXPLAIN_CONCEPT",
        )
        env.fake.json_outputs = [plan("none")]
        await post_turn(
            env.client, sid, request_id="two", intent="message", content="新" * 500
        )
        summary = json.loads(env.fake.json_calls[-1]["messages"][-1]["content"])[
            "planner_summary"
        ]
        assert summary["recent_branch_takeaways"] == ["3", "2", "1"]
        assert [
            len(m["excerpt"]) for m in summary["recent_dialogue"] if m["role"] == "user"
        ] == [160, 480]
