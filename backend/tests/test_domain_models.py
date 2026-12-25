import pytest
from pydantic import ValidationError

from app.domain.models import (
    ChatMessagePublic,
    Course,
    CoursePublic,
    KPState,
    LearningModule,
    MasteryPath,
    PedagogicalDecision,
    SelectKpResponse,
    Session,
    SessionPublic,
    TextChunk,
)


def test_course_metadata():
    course = Course(
        id="c",
        title="t",
        learning_goal="g",
        source_filename="f",
        source_format="text",
        status="ready",
        created_at="t",
        updated_at="t",
        raw_text="private",
        chunks=[
            TextChunk(
                chunk_id="s", page_or_section="1", heading="heading", text="private"
            )
        ],
    )
    public = course.to_public()
    assert public.chunk_count == 1
    assert "private" not in public.model_dump_json()
    with pytest.raises(ValidationError):
        CoursePublic(**public.model_dump(), chunks_json="[]")


def test_path_and_focus_projection():
    module = LearningModule(
        id="m",
        order=1,
        name="n",
        objective="o",
        knowledge_points=[
            {
                "id": "k",
                "name": "n",
                "type": "concept",
                "summary": "s",
                "mastery_criteria": "c",
                "source_chunk_ids": ["s"],
                "prerequisite_ids": [],
            }
        ],
    )
    path = MasteryPath(
        id="p",
        course_id="c",
        title="t",
        modules=[module],
        current_kp_id="k",
        created_at="t",
        updated_at="t",
    ).to_public()
    assert path.modules == [module] and path.revision == 1
    session = Session(
        id="s",
        path_id="p",
        created_at="t",
        updated_at="t",
        active_kp_id="k",
        learner_profile={"learner_level": "advanced", "prior_knowledge": "private"},
        summary_memory={"private": "memory"},
    )
    response = SelectKpResponse(
        path_id=path.id,
        current_kp_id=path.current_kp_id,
        active_kp_id=session.active_kp_id,
        session=session.to_public(),
        kp_states=[KPState(kp_id="k").to_public("in_progress")],
        path_progress_pct=0,
        course_completed=False,
        all_remaining_deferred=False,
    )
    assert "private" not in response.model_dump_json()
    assert response.session.interaction_state == "idle"
    assert response.session.learner_level == "advanced"
    with pytest.raises(ValidationError):
        SessionPublic(**session.to_public().model_dump(), summary_memory_json="{}")


def test_public_message_decision():
    decision = PedagogicalDecision(
        action="EXPLAIN_CONCEPT", scaffolding_level="low", rationale="intro"
    )
    msg = ChatMessagePublic(
        id="m",
        turn_id="t",
        thread_id="main",
        seq_no=1,
        role="assistant",
        kp_id="k",
        status="completed",
        content_md="text",
        blocks=[],
        decision=decision.to_public("t", "k", "guardrail_fastpath", [decision.action]),
        created_at="t",
    )
    assert msg.model_dump(mode="json")["decision"] == {
        "turn_id": "t",
        "kp_id": "k",
        "action": "EXPLAIN_CONCEPT",
        "visual_mode": "none",
        "scaffolding_level": "low",
        "target_difficulty": "easy",
        "rationale": "intro",
        "decision_source": "guardrail_fastpath",
        "allowed_actions": ["EXPLAIN_CONCEPT"],
    }
