from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.api.brain import build_brain_answer, has_unresolved_reference
from app.services.answering import GeneratedAnswer


def memory(content: str, is_sensitive: bool = False):
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        id=uuid4(),
        content=content,
        created_at=now,
        updated_at=now,
        is_sensitive=is_sensitive,
    )


def test_search_answer_returns_only_valid_sources_the_model_cited():
    first = memory("My bike key is in the cupboard.")
    unused = memory("My passport is in the locker.")
    result = build_brain_answer(
        GeneratedAnswer(
            status="supported",
            answer="The bike key is in the cupboard.",
            source_ids=[str(first.id), "not-a-retrieved-memory"],
        ),
        [first, unused],
    )

    assert result.status == "supported"
    assert [source.id for source in result.sources] == [first.id]


def test_conflicting_answer_keeps_both_cited_memory_records_and_dates():
    first = memory("My bike keys are with Rahul.")
    second = memory("My bike keys are with Suresh.")
    result = build_brain_answer(
        GeneratedAnswer(
            status="conflict",
            answer="The saved memories name two different people.",
            source_ids=[str(first.id), str(second.id)],
        ),
        [first, second],
    )

    assert result.status == "conflict"
    assert {source.id for source in result.sources} == {first.id, second.id}
    assert all(source.created_at and source.updated_at for source in result.sources)


def test_conflict_without_two_verified_sources_falls_back_to_clarification():
    only_memory = memory("My bike keys are with Rahul.")
    result = build_brain_answer(
        GeneratedAnswer(
            status="conflict",
            answer="The memories conflict.",
            source_ids=[str(only_memory.id)],
        ),
        [only_memory],
    )

    assert result.status == "ambiguous"
    assert result.found is False
    assert result.sources == []


def test_unsupported_answers_without_cited_sources_are_not_returned():
    result = build_brain_answer(
        GeneratedAnswer(
            status="supported",
            answer="An unsupported guess.",
            source_ids=["unknown"],
        ),
        [],
    )

    assert result.status == "not_found"
    assert result.found is False
    assert result.sources == []


def test_sections_only_include_cited_user_visible_sources():
    cited = memory("The bike key is in the cupboard.")
    uncited = memory("The passport is in the bedroom.")
    protected = memory("The medical note is in the desk.", is_sensitive=True)
    result = build_brain_answer(
        GeneratedAnswer(
            status="supported",
            answer="Your bike key is in the cupboard.",
            source_ids=[],
            sections=[
                {
                    "heading": "Bike key",
                    "text": "It is in the cupboard.",
                    "source_ids": [str(cited.id), str(uncited.id), str(protected.id)],
                },
                {
                    "heading": "Unsupported",
                    "text": "Not grounded in a retrieved memory.",
                    "source_ids": ["unknown"],
                },
            ],
        ),
        [cited, uncited, protected],
    )

    assert {source.id for source in result.sources} == {cited.id, uncited.id}
    assert len(result.sections) == 1
    assert {source.id for source in result.sections[0].sources} == {cited.id, uncited.id}


def test_unresolved_pronoun_questions_are_asked_for_clarification():
    assert has_unresolved_reference("Where did I keep it?")
    assert has_unresolved_reference("Where is it stored?")
    assert has_unresolved_reference("Where did I put that thing?")
    assert not has_unresolved_reference("Where did I keep my bike keys?")
