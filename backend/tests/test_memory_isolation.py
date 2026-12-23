import os
import re
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from uuid import UUID, uuid4

from app.api.dependencies import get_db
from app.core.database import Base
from app.main import app
from app.models import AnswerFeedback, Conversation, ConversationMessage, Memory, MemoryVersion
from app.services.sensitive_encryption import decrypt_text


class DeterministicEmbedding:
    def encode(self, _text: str) -> list[float]:
        return [1.0] + [0.0] * 383


@pytest.fixture
def two_account_clients():
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to a disposable PostgreSQL database ending in _test")
    database_name = make_url(database_url).database or ""
    test_schema = os.getenv("TEST_DATABASE_SCHEMA")
    if not database_name.endswith("_test") and not (
        test_schema and re.fullmatch(r"recallio_test_[a-f0-9]{12}_test", test_schema)
    ):
        pytest.fail("Use a disposable database ending in _test or a uniquely named Recallio test schema.")

    connect_args = {"options": f"-c search_path={test_schema},public"} if test_schema else {}
    engine = create_engine(database_url, pool_pre_ping=True, connect_args=connect_args)
    if test_schema:
        engine = engine.execution_options(schema_translate_map={None: test_schema})
    with engine.begin() as connection:
        if test_schema:
            connection.execute(text(f'CREATE SCHEMA "{test_schema}"'))
            current_schema = connection.execute(text("SELECT current_schema()")).scalar_one()
            if current_schema != test_schema:
                engine.dispose()
                cleanup_engine = create_engine(database_url, pool_pre_ping=True)
                try:
                    with cleanup_engine.begin() as cleanup_connection:
                        cleanup_connection.execute(text(f'DROP SCHEMA "{test_schema}" CASCADE'))
                finally:
                    cleanup_engine.dispose()
                pytest.fail("Test database connection did not select the isolated test schema.")
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
    if test_schema:
        with engine.connect() as connection:
            created_tables = set(connection.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema = :schema"),
                {"schema": test_schema},
            ).scalars())
        if not set(Base.metadata.tables).issubset(created_tables):
            raise RuntimeError("Test tables were not created in the isolated test schema.")
    test_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_db():
        session = test_session()
        try:
            yield session
        finally:
            session.close()

    original_embedding_service = getattr(app.state, "embedding_service", None)
    app.dependency_overrides[get_db] = override_get_db
    app.state.embedding_service = DeterministicEmbedding()
    alice = TestClient(app)
    bob = TestClient(app)
    try:
        yield alice, bob, test_session
    finally:
        alice.close()
        bob.close()
        app.dependency_overrides.pop(get_db, None)
        app.state.embedding_service = original_embedding_service
        if test_schema:
            engine.dispose()
            cleanup_engine = create_engine(database_url, pool_pre_ping=True)
            try:
                with cleanup_engine.begin() as connection:
                    connection.execute(text(f'DROP SCHEMA "{test_schema}" CASCADE'))
            finally:
                cleanup_engine.dispose()
        else:
            Base.metadata.drop_all(engine)
            engine.dispose()


def test_accounts_cannot_list_read_update_delete_or_search_each_others_memories(two_account_clients):
    alice, bob, _ = two_account_clients
    run_id = uuid4().hex
    alice_registration = alice.post("/api/auth/register", json={"email": f"alice-{run_id}@example.com", "password": "alice-passphrase-01"})
    bob_registration = bob.post("/api/auth/register", json={"email": f"bob-{run_id}@example.com", "password": "bob-passphrase-02"})
    assert alice_registration.status_code == 201
    assert bob_registration.status_code == 201

    saved = alice.post("/api/memories", json={"content": "The spare key is in the blue ceramic bowl."})
    assert saved.status_code == 201
    memory_id = saved.json()["id"]

    assert bob.get("/api/memories").status_code == 200
    assert bob.get("/api/memories").json() == []
    assert bob.get(f"/api/memories/{memory_id}").status_code == 404
    assert bob.put(f"/api/memories/{memory_id}", json={"content": "Changed by another account"}).status_code == 404
    assert bob.delete(f"/api/memories/{memory_id}").status_code == 404

    search = bob.post("/api/brain/search", json={"question": "Where is the spare key?"})
    assert search.status_code == 200
    search_result = search.json()
    assert search_result["answer"] == "I couldn't find this information in your saved memories."
    assert search_result["sources"] == []
    assert search_result["found"] is False
    assert search_result["status"] == "not_found"
    assert search_result["conversation_id"]
    assert search_result["answer_message_id"]
    assert search_result["sections"] == []

    alice_memories = alice.get("/api/memories").json()
    assert len(alice_memories) == 1
    assert alice_memories[0]["content"] == "The spare key is in the blue ceramic bowl."

    bob_copy = bob.post("/api/memories", json={"content": alice_memories[0]["content"]})
    assert bob_copy.status_code == 201


def test_logout_and_account_deletion_return_successful_no_content_responses(two_account_clients):
    alice, _, _ = two_account_clients
    run_id = uuid4().hex
    credentials = {"email": f"logout-{run_id}@example.com", "password": "logout-passphrase-01"}
    registration = alice.post("/api/auth/register", json=credentials)
    assert registration.status_code == 201

    logout = alice.post("/api/auth/logout")
    assert logout.status_code == 204
    assert logout.content == b""
    assert alice.get("/api/auth/me").status_code == 401

    login = alice.post("/api/auth/login", json=credentials)
    assert login.status_code == 200
    deletion = alice.delete("/api/auth/account")
    assert deletion.status_code == 204
    assert deletion.content == b""
    assert alice.get("/api/auth/me").status_code == 401


def test_search_uses_low_similarity_candidate_for_grounded_partial_answer(two_account_clients, monkeypatch):
    alice, _, test_session = two_account_clients
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"chat-{run_id}@example.com", "password": "chat-passphrase-01"})
    assert registration.status_code == 201

    saved = alice.post("/api/memories", json={"content": "I have meeet job tommorow"})
    assert saved.status_code == 201
    memory_id = saved.json()["id"]
    with test_session() as db:
        saved_memory = db.get(Memory, UUID(memory_id))
        assert saved_memory is not None
        saved_memory.embedding = [0.0, 1.0] + [0.0] * 382
        db.commit()

    monkeypatch.setattr(
        "app.api.brain.get_settings",
        lambda: SimpleNamespace(similarity_threshold=0.35, search_dedupe_similarity_threshold=0.94),
    )
    observed_records = []

    class FakeAnsweringService:
        async def answer(self, question, memories, conversation_history=None):
            observed_records.extend(memories)
            assert question == "Do I have to meet John tomorrow?"
            from app.services.answering import GeneratedAnswer

            return GeneratedAnswer(
                status="partial",
                answer="Your saved note says you have a job meeting tomorrow, but it does not say whether it is with John.",
                source_ids=[memories[0]["id"]],
            )

    monkeypatch.setattr("app.api.brain.AnsweringService", FakeAnsweringService)
    result = alice.post("/api/brain/search", json={"question": "Do I have to meet John tomorrow?"})

    assert result.status_code == 200
    assert result.json()["status"] == "partial"
    assert result.json()["sources"][0]["id"] == memory_id
    assert len(observed_records) == 1
    assert observed_records[0]["content"] == "I have meeet job tommorow"
    assert "john" not in observed_records[0]["content"].casefold()


def test_create_rejects_normalized_duplicates_and_allows_explicit_separate_save(two_account_clients):
    alice, _, _ = two_account_clients
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"dedupe-{run_id}@example.com", "password": "dedupe-passphrase-01"})
    assert registration.status_code == 201

    original = "The spare bike key is in the blue ceramic bowl."
    created = alice.post("/api/memories", json={"content": original})
    assert created.status_code == 201

    exact_duplicate = alice.post("/api/memories", json={"content": "  THE   SPARE BIKE KEY IS IN THE BLUE CERAMIC BOWL. "})
    assert exact_duplicate.status_code == 409
    assert exact_duplicate.json()["detail"]["code"] == "exact_duplicate"
    assert exact_duplicate.json()["detail"]["category"] == "exact_duplicate"
    assert exact_duplicate.json()["detail"]["existing_memory"]["content"] == original
    assert exact_duplicate.json()["detail"]["message"] == (
        "You've already saved this memory. Would you like to keep the existing record or save separately?"
    )

    shorter_duplicate = alice.post("/api/memories", json={"content": "Bike keys in the blue ceramic bowl."})
    assert shorter_duplicate.status_code == 409
    assert shorter_duplicate.json()["detail"]["category"] == "covered_by_existing"
    assert shorter_duplicate.json()["detail"]["existing_memory"]["content"] == original

    exact_separate = alice.post(
        "/api/memories",
        json={"content": "  THE   SPARE BIKE KEY IS IN THE BLUE CERAMIC BOWL. ", "allow_duplicate": True},
    )
    assert exact_separate.status_code == 201
    changed_location = "The spare bike key is in the red desk drawer."
    near_duplicate = alice.post("/api/memories", json={"content": changed_location})
    assert near_duplicate.status_code == 409
    assert near_duplicate.json()["detail"]["code"] == "memory_overlap"
    assert near_duplicate.json()["detail"]["category"] == "potential_conflict"
    assert near_duplicate.json()["detail"]["existing_memory"]["content"] == original
    assert near_duplicate.json()["detail"]["message"] == (
        "These memories may conflict. Would you like to update the existing memory or keep both?"
    )

    saved_separately = alice.post("/api/memories", json={"content": changed_location, "allow_duplicate": True})
    assert saved_separately.status_code == 201
    assert len(alice.get("/api/memories").json()) == 3


def test_updating_memory_preserves_old_version(two_account_clients):
    alice, _, test_session = two_account_clients
    class TextEmbedding:
        def encode(self, text: str) -> list[float]:
            return ([1.0] + [0.0] * 383) if "blue" in text else ([0.0, 1.0] + [0.0] * 382)

    app.state.embedding_service = TextEmbedding()
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"history-{run_id}@example.com", "password": "history-passphrase-01"})
    assert registration.status_code == 201

    created = alice.post("/api/memories", json={"content": "The spare bike key is in the blue ceramic bowl."})
    original = created.json()
    updated = alice.put(
        f"/api/memories/{original['id']}",
        json={"content": "The spare bike key is in the red desk drawer."},
    )
    assert updated.status_code == 200
    assert updated.json()["content"] == "The spare bike key is in the red desk drawer."
    assert updated.json()["updated_at"] > original["updated_at"]
    memory_id = UUID(original["id"])

    with test_session() as db:
        versions = list(db.scalars(select(MemoryVersion).where(MemoryVersion.memory_id == memory_id)))
        memory = db.get(Memory, memory_id)
        assert len(versions) == 1
        assert decrypt_text(versions[0].content, purpose="memory-version") == "The spare bike key is in the blue ceramic bowl."
        assert memory is not None
        assert list(memory.embedding[:2]) == [0.0, 1.0]


def test_memory_creation_is_idempotent_for_retries(two_account_clients):
    alice, _, _ = two_account_clients
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"retry-{run_id}@example.com", "password": "retry-passphrase-01"})
    assert registration.status_code == 201

    headers = {"Idempotency-Key": str(uuid4())}
    payload = {"content": "Keep both explicit duplicates when requested.", "allow_duplicate": True}
    first = alice.post("/api/memories", json=payload, headers=headers)
    retry = alice.post("/api/memories", json=payload, headers=headers)

    assert first.status_code == 201
    assert retry.status_code == 201
    assert retry.json()["id"] == first.json()["id"]
    assert len(alice.get("/api/memories").json()) == 1

    reused_key = alice.post(
        "/api/memories",
        json={"content": "A different request must not reuse the key.", "allow_duplicate": True},
        headers=headers,
    )
    assert reused_key.status_code == 409
    assert reused_key.json()["detail"]["code"] == "idempotency_key_reused"


def test_create_prompts_for_added_details_but_saves_distinct_key_fact(two_account_clients):
    alice, _, _ = two_account_clients
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"overlap-{run_id}@example.com", "password": "overlap-passphrase-01"})
    assert registration.status_code == 201

    original = "Bike keys are in the second shelf."
    created = alice.post(
        "/api/memories",
        json={"content": original, "allow_duplicate": True},
    )
    assert created.status_code == 201

    more_details = "Bike keys are in the second shelf of the wooden cupboard beside the refrigerator."
    overlap = alice.post("/api/memories", json={"content": more_details})
    assert overlap.status_code == 409
    assert overlap.json()["detail"]["category"] == "adds_information"
    assert overlap.json()["detail"]["existing_memory"]["content"] == original
    assert "update" in overlap.json()["detail"]["message"].lower()

    separate_fact = alice.post("/api/memories", json={"content": "My bike keys are with Rahul."})
    assert separate_fact.status_code == 201
    assert len(alice.get("/api/memories").json()) == 2


def test_memory_list_is_paginated(two_account_clients):
    alice, _, _ = two_account_clients
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"pages-{run_id}@example.com", "password": "pages-passphrase-01"})
    assert registration.status_code == 201

    for index in range(3):
        created = alice.post(
            "/api/memories",
            json={"content": f"Memory page item {index}", "allow_duplicate": True},
        )
        assert created.status_code == 201

    first_page = alice.get("/api/memories", params={"limit": 2, "offset": 0})
    second_page = alice.get("/api/memories", params={"limit": 2, "offset": 2})

    assert first_page.status_code == 200
    assert len(first_page.json()) == 2
    assert len(second_page.json()) == 1


def test_sensitive_memories_are_redacted_until_explicit_reveal_and_not_searched(two_account_clients):
    alice, _, test_session = two_account_clients
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"sensitive-{run_id}@example.com", "password": "sensitive-passphrase-01"})
    assert registration.status_code == 201

    original = "My private recovery phrase is stored in the locked desk before my appointment on 2027-01-10."
    saved = alice.post(
        "/api/memories",
        json={
            "content": original,
            "is_sensitive": True,
            "allow_duplicate": True,
            "timezone_name": "Asia/Kolkata",
        },
    )
    assert saved.status_code == 201
    memory_id = saved.json()["id"]
    assert saved.json()["content"] == "Sensitive memory"
    assert saved.json()["is_sensitive"] is True
    assert saved.json()["event_date"] is None
    assert saved.json()["event_description"] is None
    assert memory_id not in [memory["id"] for memory in alice.get("/api/memories/dates").json()]
    assert alice.get(f"/api/memories/{memory_id}").json()["content"] == "Sensitive memory"
    assert alice.post(f"/api/memories/{memory_id}/reveal", json={"confirmed": False}).status_code == 400

    revealed = alice.post(f"/api/memories/{memory_id}/reveal", json={"confirmed": True})
    assert revealed.status_code == 200
    assert revealed.json()["content"] == original
    assert revealed.json()["event_timezone"] == "Asia/Kolkata"
    assert revealed.json()["event_date"] == "2027-01-10"

    search = alice.post("/api/brain/search", json={"question": "Where is my private recovery phrase?"})
    assert search.status_code == 200
    assert original not in search.text
    assert search.json()["sensitive_memory_ids"] == [memory_id]

    with test_session() as db:
        stored = db.get(Memory, UUID(memory_id))
        assert stored is not None
        assert stored.content.startswith("enc:v1:")
        assert original not in stored.content
        assert stored.sensitive_metadata is not None
        assert original not in stored.sensitive_metadata
        assert stored.event_date is None
        assert stored.event_description is None
        assert decrypt_text(stored.content, purpose="sensitive-memory-content") == original
        assert db.scalar(select(ConversationMessage).where(
            ConversationMessage.role == "assistant",
            ConversationMessage.content.contains(original),
        )) is None


def test_sensitive_memory_edits_and_idempotent_retries_stay_encrypted(two_account_clients):
    alice, _, test_session = two_account_clients
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"sensitive-edit-{run_id}@example.com", "password": "sensitive-edit-passphrase-01"})
    assert registration.status_code == 201

    original = "Protected test value 314."
    updated_content = "Protected test value 926 on 2030-04-11."
    headers = {"Idempotency-Key": str(uuid4())}
    payload = {"content": original, "is_sensitive": True, "allow_duplicate": True}
    saved = alice.post("/api/memories", json=payload, headers=headers)
    retried = alice.post("/api/memories", json=payload, headers=headers)
    assert saved.status_code == 201
    assert retried.status_code == 201
    assert retried.json()["id"] == saved.json()["id"]

    memory_id = UUID(saved.json()["id"])
    updated = alice.put(f"/api/memories/{memory_id}", json={"content": updated_content})
    assert updated.status_code == 200
    assert updated.json()["content"] == "Sensitive memory"

    with test_session() as db:
        memory = db.get(Memory, memory_id)
        versions = list(db.scalars(select(MemoryVersion).where(MemoryVersion.memory_id == memory_id)))
        assert memory is not None
        assert memory.content.startswith("enc:v1:")
        assert updated_content not in memory.content
        assert memory.event_date is None
        assert memory.sensitive_metadata is not None
        assert len(versions) == 1
        assert versions[0].content.startswith("enc:v1:")
        assert decrypt_text(versions[0].content, purpose="memory-version") == original

    revealed = alice.post(f"/api/memories/{memory_id}/reveal", json={"confirmed": True})
    assert revealed.status_code == 200
    assert revealed.json()["content"] == updated_content
    assert revealed.json()["event_date"] == "2030-04-11"

    unprotected = alice.put(
        f"/api/memories/{memory_id}",
        json={"content": updated_content, "is_sensitive": False},
    )
    assert unprotected.status_code == 200
    assert unprotected.json()["content"] == updated_content
    with test_session() as db:
        memory = db.get(Memory, memory_id)
        assert memory is not None
        assert memory.content == updated_content
        assert memory.sensitive_metadata is None
        assert memory.event_date == date(2030, 4, 11)


def test_date_metadata_can_be_corrected_and_listed(two_account_clients):
    alice, _, _ = two_account_clients
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"dates-{run_id}@example.com", "password": "dates-passphrase-01"})
    assert registration.status_code == 201

    saved = alice.post(
        "/api/memories",
        json={
            "content": "My dentist appointment is on 2027-01-10 at 2:30 pm.",
            "timezone_name": "Asia/Kolkata",
        },
    )
    assert saved.status_code == 201
    memory_id = saved.json()["id"]
    assert saved.json()["event_date"] == "2027-01-10"
    assert saved.json()["event_time"] == "14:30:00"
    assert saved.json()["event_timezone"] == "Asia/Kolkata"
    assert saved.json()["event_confirmed"] is True

    corrected = alice.put(
        f"/api/memories/{memory_id}/date",
        json={
            "event_date": "2027-01-11",
            "event_time": "15:00:00",
            "timezone_name": "America/Los_Angeles",
            "event_description": "Rescheduled dentist appointment",
        },
    )
    assert corrected.status_code == 200
    assert corrected.json()["event_date"] == "2027-01-11"
    assert corrected.json()["event_time"] == "15:00:00"
    assert corrected.json()["event_timezone"] == "America/Los_Angeles"
    assert corrected.json()["event_description"] == "Rescheduled dentist appointment"
    assert corrected.json()["event_confirmed"] is True

    dated_memories = alice.get("/api/memories/dates")
    assert dated_memories.status_code == 200
    assert [memory["id"] for memory in dated_memories.json()] == [memory_id]


def test_conversations_feedback_and_clear_are_user_scoped_and_retry_safe(two_account_clients):
    alice, bob, test_session = two_account_clients
    run_id = uuid4().hex
    assert alice.post("/api/auth/register", json={"email": f"conversation-{run_id}@example.com", "password": "conversation-passphrase-01"}).status_code == 201
    assert bob.post("/api/auth/register", json={"email": f"other-{run_id}@example.com", "password": "other-passphrase-01"}).status_code == 201

    created = alice.post("/api/brain/conversations")
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    assert created.json()["messages"] == []

    answer = alice.post(
        "/api/brain/search",
        json={"question": "What did I save about an appointment?", "conversation_id": conversation_id},
    )
    assert answer.status_code == 200
    answer_message_id = answer.json()["answer_message_id"]
    assert answer.json()["conversation_id"] == conversation_id

    first_feedback = alice.put(
        "/api/brain/feedback",
        json={
            "message_id": answer_message_id,
            "feedback_type": "down",
            "reason": "missing_information",
            "explanation": "Please include the date.",
        },
    )
    assert first_feedback.status_code == 200
    feedback_id = first_feedback.json()["id"]
    retried_feedback = alice.put(
        "/api/brain/feedback",
        json={"message_id": answer_message_id, "feedback_type": "up"},
    )
    assert retried_feedback.status_code == 200
    assert retried_feedback.json()["id"] == feedback_id
    assert retried_feedback.json()["feedback_type"] == "up"
    assert retried_feedback.json()["reason"] is None

    history = alice.get(f"/api/brain/conversations/{conversation_id}")
    assert history.status_code == 200
    assert [message["role"] for message in history.json()["messages"]] == ["user", "assistant"]
    assert history.json()["messages"][1]["feedback"]["id"] == feedback_id
    assert bob.get(f"/api/brain/conversations/{conversation_id}").status_code == 404
    assert bob.put(
        "/api/brain/feedback",
        json={"message_id": answer_message_id, "feedback_type": "up"},
    ).status_code == 404

    with test_session() as db:
        assert db.scalar(select(Conversation).where(Conversation.id == UUID(conversation_id))) is not None
        assert db.scalar(select(AnswerFeedback).where(AnswerFeedback.id == UUID(feedback_id))) is not None

    assert alice.delete(f"/api/brain/conversations/{conversation_id}").status_code == 204
    assert alice.get(f"/api/brain/conversations/{conversation_id}").status_code == 404
    with test_session() as db:
        assert db.scalar(select(Conversation).where(Conversation.id == UUID(conversation_id))) is None
        assert db.scalar(select(AnswerFeedback).where(AnswerFeedback.id == UUID(feedback_id))) is None


def test_conversation_search_uses_prior_turns_and_redacts_newly_sensitive_sources(two_account_clients, monkeypatch):
    alice, _, _ = two_account_clients
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"followup-{run_id}@example.com", "password": "followup-passphrase-01"})
    assert registration.status_code == 201
    original = "My bike keys are in the blue ceramic bowl."
    saved = alice.post("/api/memories", json={"content": original, "allow_duplicate": True})
    assert saved.status_code == 201
    memory_id = saved.json()["id"]
    observed_history = []

    class FakeAnsweringService:
        async def answer(self, question, sources, conversation_history=None):
            assert sources
            observed_history.append(conversation_history or [])
            from app.services.answering import GeneratedAnswer

            return GeneratedAnswer(
                status="supported",
                answer="The bike keys are in the blue ceramic bowl.",
                source_ids=[sources[0]["id"]],
                sections=[
                    {
                        "heading": "Bike keys",
                        "text": "They are in the blue ceramic bowl.",
                        "source_ids": [sources[0]["id"]],
                    },
                ],
            )

    monkeypatch.setattr("app.api.brain.AnsweringService", FakeAnsweringService)
    first = alice.post("/api/brain/search", json={"question": "Where did I leave my bike keys?"})
    assert first.status_code == 200
    conversation_id = first.json()["conversation_id"]
    assert first.json()["sections"][0]["sources"][0]["id"] == memory_id

    followup = alice.post(
        "/api/brain/search",
        json={"question": "What about it?", "conversation_id": conversation_id},
    )
    assert followup.status_code == 200
    assert len(observed_history) == 2
    assert [turn["role"] for turn in observed_history[1]] == ["user", "assistant"]

    marked_sensitive = alice.put(
        f"/api/memories/{memory_id}",
        json={"content": original, "is_sensitive": True},
    )
    assert marked_sensitive.status_code == 200
    assert marked_sensitive.json()["content"] == "Sensitive memory"
    history = alice.get(f"/api/brain/conversations/{conversation_id}")
    assert history.status_code == 200
    assistant_messages = [message for message in history.json()["messages"] if message["role"] == "assistant"]
    assert assistant_messages
    assert all(message["content"] == "This answer used a memory that is now protected." for message in assistant_messages)
    assert all(message["sources"] == [] for message in assistant_messages)
    assert all(message["sections"] == [] for message in assistant_messages)


def test_search_deduplicates_sources_without_hiding_different_locations(two_account_clients, monkeypatch):
    alice, _, _ = two_account_clients
    run_id = uuid4().hex
    registration = alice.post("/api/auth/register", json={"email": f"search-dedupe-{run_id}@example.com", "password": "search-passphrase-01"})
    assert registration.status_code == 201

    memories = [
        "The spare bike key is in the blue ceramic bowl.",
        "THE   SPARE BIKE KEY IS IN THE BLUE CERAMIC BOWL.",
        "The spare bike key is in the red desk drawer.",
    ]
    for content in memories:
        saved = alice.post("/api/memories", json={"content": content, "allow_duplicate": True})
        assert saved.status_code == 201

    class FakeAnsweringService:
        async def answer(self, _question, sources, conversation_history=None):
            assert len(sources) == 2
            from app.services.answering import GeneratedAnswer

            return GeneratedAnswer(
                status="conflict",
                answer="The memories give two different locations.",
                source_ids=[source["id"] for source in sources],
            )

    monkeypatch.setattr("app.api.brain.AnsweringService", FakeAnsweringService)
    result = alice.post("/api/brain/search", json={"question": "Where is the spare bike key?"})

    assert result.status_code == 200
    assert result.json()["status"] == "conflict"
    source_contents = [source["content"] for source in result.json()["sources"]]
    assert len(source_contents) == 2
    assert {" ".join(content.casefold().split()) for content in source_contents} == {
        " ".join(content.casefold().split()) for content in (memories[0], memories[2])
    }
