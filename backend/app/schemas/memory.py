import uuid
from datetime import date, datetime, time
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.core.config import get_settings
from app.services.memory_dates import validate_timezone

SearchStatus = Literal["supported", "partial", "ambiguous", "conflict", "not_found"]
FeedbackReason = Literal[
    "incorrect_information",
    "outdated_information",
    "missing_information",
    "irrelevant_memories",
    "conflicting_information",
    "other",
]


class MemoryWrite(BaseModel):
    content: str = Field(min_length=1, max_length=100000)
    is_sensitive: bool | None = None
    timezone_name: str | None = Field(default=None, max_length=64)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str):
        if not value.strip():
            raise ValueError("Memory cannot be empty or whitespace-only.")
        if len(value) > get_settings().memory_max_length:
            raise ValueError(f"Memory must be {get_settings().memory_max_length} characters or fewer.")
        return value

    @field_validator("timezone_name")
    @classmethod
    def validate_timezone_name(cls, value: str | None):
        return validate_timezone(value) if value is not None else None


class MemoryCreate(MemoryWrite):
    allow_duplicate: bool = False
    is_sensitive: bool = False


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    content: str
    created_at: datetime
    updated_at: datetime
    is_sensitive: bool = False
    event_date: date | None = None
    event_time: time | None = None
    event_timezone: str = "UTC"
    event_description: str | None = None
    event_confidence: float | None = None
    date_precision: str | None = None
    event_confirmed: bool = False


class BrainQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: uuid.UUID | None = None
    timezone_name: str | None = Field(default=None, max_length=64)


class BrainSection(BaseModel):
    heading: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=1000)
    sources: list[MemoryOut] = Field(default_factory=list, max_length=10)


class BrainAnswer(BaseModel):
    answer: str
    sources: list[MemoryOut]
    found: bool
    status: SearchStatus
    conversation_id: uuid.UUID | None = None
    answer_message_id: uuid.UUID | None = None
    sections: list[BrainSection] = Field(default_factory=list)
    sensitive_memory_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


class FeedbackWrite(BaseModel):
    message_id: uuid.UUID
    feedback_type: Literal["up", "down"]
    reason: FeedbackReason | None = None
    explanation: str | None = Field(default=None, max_length=2000)

    @field_validator("explanation")
    @classmethod
    def trim_explanation(cls, value: str | None):
        if value is None:
            return None
        return value.strip() or None


class FeedbackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    message_id: uuid.UUID
    feedback_type: Literal["up", "down"]
    reason: FeedbackReason | None
    explanation: str | None
    created_at: datetime
    updated_at: datetime


class ConversationMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    status: SearchStatus | None
    sources: list[MemoryOut] = Field(default_factory=list)
    sections: list[BrainSection] = Field(default_factory=list)
    feedback: FeedbackOut | None = None
    created_at: datetime


class ConversationOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    messages: list[ConversationMessageOut]


class MemoryDateUpdate(BaseModel):
    event_date: date | None = None
    event_time: time | None = None
    timezone_name: str = Field(default="UTC", max_length=64)
    event_description: str | None = Field(default=None, max_length=1000)

    @field_validator("timezone_name")
    @classmethod
    def validate_timezone_name(cls, value: str):
        return validate_timezone(value)


class RevealMemory(BaseModel):
    confirmed: bool


