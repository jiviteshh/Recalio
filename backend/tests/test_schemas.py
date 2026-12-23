import pytest
from types import SimpleNamespace
from pydantic import ValidationError
from app.schemas.memory import BrainQuestion, MemoryWrite


def test_memory_text_is_trimmed_at_service_boundary_but_schema_rejects_empty():
    with pytest.raises(ValidationError):
        MemoryWrite(content="")
    assert MemoryWrite(content="A memory").content == "A memory"


def test_brain_question_requires_non_empty_text():
    with pytest.raises(ValidationError):
        BrainQuestion(question="")
    assert BrainQuestion(question="Where did I leave my keys?").question


def test_memory_input_preserves_original_text_and_rejects_whitespace():
    original = "  Notes with the user's original spacing.\n"
    assert MemoryWrite(content=original).content == original
    with pytest.raises(ValidationError, match="whitespace-only"):
        MemoryWrite(content=" \t\n ")


def test_memory_input_limit_is_configurable(monkeypatch):
    monkeypatch.setattr(
        "app.schemas.memory.get_settings",
        lambda: SimpleNamespace(memory_max_length=8),
    )
    with pytest.raises(ValidationError, match="8 characters or fewer"):
        MemoryWrite(content="123456789")
