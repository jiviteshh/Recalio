from uuid import UUID
from datetime import date, datetime, time, timezone
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.api.dependencies import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.models import Conversation, ConversationMessage, Memory, MemoryVersion, User
from app.schemas.memory import (
    MemoryCreate,
    MemoryDateUpdate,
    MemoryOut,
    MemoryWrite,
    RevealMemory,
)
from app.services.deduplication import (
    DuplicateCategory,
    classify_memory_overlap,
    normalize_memory_text,
)
from app.services.embeddings import EmbeddingUnavailableError
from app.services.memory_dates import extract_memory_date, validate_timezone
from app.services.sensitive_encryption import (
    SensitiveEncryptionError,
    decrypt_json,
    decrypt_text,
    encrypt_json,
    encrypt_text,
)

router = APIRouter(prefix="/memories", tags=["memories"])
_CONTENT_PURPOSE = "sensitive-memory-content"
_METADATA_PURPOSE = "sensitive-memory-date-metadata"
_VERSION_PURPOSE = "memory-version"


def get_embedding_service(request: Request):
    return request.app.state.embedding_service


def _memory_content(memory: Memory) -> str:
    if not memory.is_sensitive:
        return memory.content
    try:
        return decrypt_text(memory.content, purpose=_CONTENT_PURPOSE)
    except SensitiveEncryptionError:
        raise HTTPException(
            status_code=503,
            detail="Sensitive memory could not be decrypted. Verify that SECRET_KEY has not changed.",
        ) from None


def _memory_date_metadata(memory: Memory) -> dict:
    if memory.is_sensitive:
        if memory.sensitive_metadata is None:
            raise HTTPException(
                status_code=503,
                detail="Sensitive memory details are unavailable. Verify the database migration and SECRET_KEY.",
            )
        try:
            return decrypt_json(memory.sensitive_metadata, purpose=_METADATA_PURPOSE)
        except SensitiveEncryptionError:
            raise HTTPException(
                status_code=503,
                detail="Sensitive memory details could not be decrypted. Verify that SECRET_KEY has not changed.",
            ) from None
    return {
        "event_date": memory.event_date.isoformat() if memory.event_date else None,
        "event_time": memory.event_time.isoformat() if memory.event_time else None,
        "event_timezone": memory.event_timezone,
        "event_description": memory.event_description,
        "event_confidence": memory.event_confidence,
        "date_precision": memory.date_precision,
        "event_confirmed": memory.event_confirmed,
    }


def _store_date_metadata(memory: Memory, metadata: dict) -> None:
    if memory.is_sensitive:
        memory.sensitive_metadata = encrypt_json(metadata, purpose=_METADATA_PURPOSE)
        memory.event_date = None
        memory.event_time = None
        memory.event_timezone = "UTC"
        memory.event_description = None
        memory.event_confidence = None
        memory.date_precision = None
        memory.event_confirmed = False
        return

    memory.sensitive_metadata = None
    memory.event_date = date.fromisoformat(metadata["event_date"]) if metadata["event_date"] else None
    memory.event_time = time.fromisoformat(metadata["event_time"]) if metadata["event_time"] else None
    memory.event_timezone = metadata["event_timezone"]
    memory.event_description = metadata["event_description"]
    memory.event_confidence = metadata["event_confidence"]
    memory.date_precision = metadata["date_precision"]
    memory.event_confirmed = metadata["event_confirmed"]


def _extracted_date_metadata(extracted_date) -> dict:
    return {
        "event_date": extracted_date.event_date.isoformat() if extracted_date.event_date else None,
        "event_time": extracted_date.event_time.isoformat() if extracted_date.event_time else None,
        "event_timezone": extracted_date.timezone_name,
        "event_description": extracted_date.description,
        "event_confidence": extracted_date.confidence,
        "date_precision": extracted_date.precision,
        "event_confirmed": extracted_date.confirmed,
    }


def memory_out(memory: Memory, reveal_sensitive: bool = False) -> MemoryOut:
    result = MemoryOut.model_validate(memory)
    if memory.is_sensitive and not reveal_sensitive:
        result.content = "Sensitive memory"
        result.event_date = None
        result.event_time = None
        result.event_timezone = "UTC"
        result.event_description = None
        result.event_confidence = None
        result.date_precision = None
        result.event_confirmed = False
    elif memory.is_sensitive:
        metadata = _memory_date_metadata(memory)
        result.content = _memory_content(memory)
        result.event_date = date.fromisoformat(metadata["event_date"]) if metadata["event_date"] else None
        result.event_time = time.fromisoformat(metadata["event_time"]) if metadata["event_time"] else None
        result.event_timezone = metadata["event_timezone"]
        result.event_description = metadata["event_description"]
        result.event_confidence = metadata["event_confidence"]
        result.date_precision = metadata["date_precision"]
        result.event_confirmed = metadata["event_confirmed"]
    return result


def redact_conversation_answers_for_memory(db: Session, user_id: UUID, memory_id: UUID) -> None:
    conversations = select(Conversation.id).where(Conversation.user_id == user_id)
    messages = db.scalars(
        select(ConversationMessage).where(ConversationMessage.conversation_id.in_(conversations))
    )
    memory_id_text = str(memory_id)
    for message in messages:
        if memory_id_text not in message.source_memory_ids:
            continue
        message.content = "This answer used a memory that is now protected."
        message.source_memory_ids = [source_id for source_id in message.source_memory_ids if source_id != memory_id_text]
        message.sections = [
            section for section in message.sections
            if memory_id_text not in section.get("source_ids", [])
        ]


@router.post("", response_model=MemoryOut, status_code=status.HTTP_201_CREATED)
def create_memory(
    payload: MemoryCreate,
    request: Request,
    idempotency_key: UUID | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    content = payload.content
    if idempotency_key:
        completed_request = db.scalar(
            select(Memory).where(
                Memory.user_id == user.id,
                Memory.client_request_id == idempotency_key,
            )
        )
        if completed_request:
            if _memory_content(completed_request) == content:
                return memory_out(completed_request)
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "idempotency_key_reused",
                    "message": "This request key was already used for a different memory.",
                },
            )
    if not payload.allow_duplicate:
        normalized_content = normalize_memory_text(content)
        exact_match = db.execute(
            select(Memory.id, Memory.content, Memory.created_at, Memory.updated_at)
            .where(Memory.user_id == user.id, Memory.is_sensitive.is_(False))
            .order_by(Memory.created_at.desc())
        ).mappings()
        for existing_memory in exact_match:
            if normalize_memory_text(existing_memory["content"]) == normalized_content:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "exact_duplicate",
                        "category": DuplicateCategory.EXACT.value,
                        "message": "You've already saved this memory. Would you like to keep the existing record or save separately?",
                        "explanation": "The text matches an existing memory after normalizing case and whitespace.",
                        "existing_memory": {
                            **MemoryOut.model_validate(existing_memory).model_dump(mode="json"),
                            "is_sensitive": False,
                        },
                    },
                )

    try:
        embedding = get_embedding_service(request).encode(content)
    except EmbeddingUnavailableError:
        raise HTTPException(status_code=503, detail="Memory embedding is unavailable. Please try again.") from None
    if not payload.allow_duplicate:
        distance = Memory.embedding.cosine_distance(embedding)
        candidates = db.execute(
            select(Memory, (1 - distance).label("similarity"))
            .where(Memory.user_id == user.id, Memory.is_sensitive.is_(False))
            .order_by(distance)
            .limit(10)
        ).all()
        potential_matches = []
        for existing_memory, similarity in candidates:
            category, explanation = classify_memory_overlap(
                existing_memory.content,
                existing_memory.embedding,
                content,
                embedding,
                get_settings().duplicate_similarity_threshold,
            )
            if category not in {DuplicateCategory.UNRELATED, DuplicateCategory.DISTINCT}:
                potential_matches.append(
                    (existing_memory, float(similarity), category, explanation)
                )
        if potential_matches:
            priority = {
                DuplicateCategory.EXACT: 0,
                DuplicateCategory.CONFLICTING: 1,
                DuplicateCategory.ADDS_INFORMATION: 2,
                DuplicateCategory.COVERED: 3,
                DuplicateCategory.UNCERTAIN: 4,
            }
            existing_memory, _, category, explanation = min(
                potential_matches,
                key=lambda match: (priority[match[2]], -match[1]),
            )
            messages = {
                DuplicateCategory.EXACT: "You've already saved this memory. Would you like to keep the existing record or save separately?",
                DuplicateCategory.COVERED: "The existing memory already includes these details. Keep it or save separately?",
                DuplicateCategory.ADDS_INFORMATION: "You've already saved something similar. Would you like to update that memory?",
                DuplicateCategory.CONFLICTING: "These memories may conflict. Would you like to update the existing memory or keep both?",
                DuplicateCategory.UNCERTAIN: "These memories may overlap, but I'm not sure they describe the same fact. Would you like to update it or save separately?",
            }
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "exact_duplicate" if category == DuplicateCategory.EXACT else "memory_overlap",
                    "category": category.value,
                    "message": messages[category],
                    "explanation": explanation,
                    "existing_memory": memory_out(existing_memory).model_dump(mode="json"),
                },
            )

    now = datetime.now(timezone.utc)
    timezone_name = validate_timezone(payload.timezone_name)
    extracted_date = extract_memory_date(content, now, timezone_name)
    memory = Memory(
        user_id=user.id,
        content=encrypt_text(content, purpose=_CONTENT_PURPOSE) if payload.is_sensitive else content,
        embedding=embedding,
        client_request_id=idempotency_key,
        is_sensitive=payload.is_sensitive,
        created_at=now,
        updated_at=now,
    )
    _store_date_metadata(memory, _extracted_date_metadata(extracted_date))
    db.add(memory)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if idempotency_key:
            completed_request = db.scalar(
                select(Memory).where(
                    Memory.user_id == user.id,
                    Memory.client_request_id == idempotency_key,
                )
            )
            if completed_request and _memory_content(completed_request) == content:
                return memory_out(completed_request)
            if completed_request:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "idempotency_key_reused",
                        "message": "This request key was already used for a different memory.",
                    },
                ) from None
        raise
    db.refresh(memory)
    return memory_out(memory)


@router.get("", response_model=list[MemoryOut])
def list_memories(
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return [
        memory_out(memory)
        for memory in db.scalars(
            select(Memory)
            .where(Memory.user_id == user.id)
            .order_by(Memory.created_at.desc(), Memory.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ]


@router.get("/dates", response_model=list[MemoryOut])
def list_dated_memories(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    memories = db.scalars(
        select(Memory)
        .where(Memory.user_id == user.id, Memory.event_date.is_not(None), Memory.is_sensitive.is_(False))
        .order_by(Memory.event_date, Memory.event_time, Memory.created_at)
    )
    return [memory_out(memory) for memory in memories]


@router.get("/{memory_id}", response_model=MemoryOut)
def get_memory(memory_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    memory = db.scalar(select(Memory).where(Memory.id == memory_id, Memory.user_id == user.id))
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found.")
    return memory_out(memory)


@router.post("/{memory_id}/reveal", response_model=MemoryOut)
def reveal_memory(
    memory_id: UUID,
    payload: RevealMemory,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="Confirm before revealing this sensitive memory.")
    memory = db.scalar(select(Memory).where(Memory.id == memory_id, Memory.user_id == user.id))
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found.")
    return memory_out(memory, reveal_sensitive=True)


@router.put("/{memory_id}/date", response_model=MemoryOut)
def update_memory_date(
    memory_id: UUID,
    payload: MemoryDateUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    memory = db.scalar(select(Memory).where(Memory.id == memory_id, Memory.user_id == user.id))
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found.")
    metadata = _memory_date_metadata(memory)
    metadata.update({
        "event_date": payload.event_date.isoformat() if payload.event_date else None,
        "event_time": payload.event_time.isoformat() if payload.event_time else None,
        "event_timezone": payload.timezone_name,
        "event_description": payload.event_description or _memory_content(memory),
        "event_confidence": 1.0 if payload.event_date else None,
        "date_precision": "datetime" if payload.event_time else ("date" if payload.event_date else None),
        "event_confirmed": payload.event_date is not None,
    })
    _store_date_metadata(memory, metadata)
    memory.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(memory)
    return memory_out(memory)


@router.put("/{memory_id}", response_model=MemoryOut)
def update_memory(memory_id: UUID, payload: MemoryWrite, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    memory = db.scalar(select(Memory).where(Memory.id == memory_id, Memory.user_id == user.id))
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found.")
    content = payload.content
    previous_content = _memory_content(memory)
    previous_metadata = _memory_date_metadata(memory)
    timezone_name = validate_timezone(payload.timezone_name or previous_metadata["event_timezone"])
    content_changed = content != previous_content
    timezone_changed = timezone_name != previous_metadata["event_timezone"]
    sensitivity_changed = payload.is_sensitive is not None and payload.is_sensitive != memory.is_sensitive
    if not content_changed and not sensitivity_changed and not timezone_changed:
        return memory_out(memory)
    now = datetime.now(timezone.utc)
    if content_changed:
        try:
            embedding = get_embedding_service(request).encode(content)
        except EmbeddingUnavailableError:
            raise HTTPException(status_code=503, detail="Memory embedding is unavailable. Please try again.") from None
        db.add(
            MemoryVersion(
                memory_id=memory.id,
                content=encrypt_text(previous_content, purpose=_VERSION_PURPOSE),
                memory_created_at=memory.created_at,
                memory_updated_at=memory.updated_at,
            )
        )
        memory.embedding = embedding
    memory.is_sensitive = payload.is_sensitive if payload.is_sensitive is not None else memory.is_sensitive
    if content_changed or timezone_changed:
        saved_at = now if content_changed else memory.created_at
        extracted_date = extract_memory_date(content, saved_at, timezone_name)
        new_metadata = _extracted_date_metadata(extracted_date)
    else:
        new_metadata = previous_metadata
    if content_changed or sensitivity_changed:
        memory.content = encrypt_text(content, purpose=_CONTENT_PURPOSE) if memory.is_sensitive else content
    _store_date_metadata(memory, new_metadata)
    memory.updated_at = now
    if memory.is_sensitive:
        redact_conversation_answers_for_memory(db, user.id, memory.id)
    db.commit()
    db.refresh(memory)
    return memory_out(memory)


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(memory_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    memory = db.scalar(select(Memory).where(Memory.id == memory_id, Memory.user_id == user.id))
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found.")
    db.delete(memory)
    db.commit()
    return Response(status_code=204)
