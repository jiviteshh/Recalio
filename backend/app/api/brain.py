import re
from datetime import datetime, timezone
from uuid import UUID
from collections.abc import Sequence
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.api.dependencies import get_current_user
from app.api.memories import memory_out
from app.core.config import get_settings
from app.core.database import get_db
from app.models import AnswerFeedback, Conversation, ConversationMessage, Memory, User
from app.schemas.memory import (
    BrainAnswer,
    BrainQuestion,
    BrainSection,
    ConversationMessageOut,
    ConversationOut,
    FeedbackOut,
    FeedbackWrite,
    MemoryOut,
    SearchStatus,
)
from app.services.answering import (
    AnsweringService,
    AnsweringServiceError,
    GeneratedAnswer,
    MalformedAnswerError,
)
from app.services.deduplication import deduplicate_search_memories
from app.services.embeddings import EmbeddingUnavailableError

router = APIRouter(prefix="/brain", tags=["brain search"])
_QUESTION_WORDS = {
    "about", "can", "could", "did", "do", "does", "for", "have", "has", "how", "i",
    "is", "it", "keep", "kept", "left", "located", "my", "of", "on", "place", "placed",
    "put", "say", "said", "save", "saved", "something", "stored", "stuff", "tell", "that",
    "the", "them", "thing", "one", "same", "they", "this", "those", "to", "was", "were",
    "what", "when", "where", "which", "who", "with", "would", "should", "are",
}
_REFERENCE_WORDS = {"it", "that", "them", "they", "this", "those"}


def has_unresolved_reference(question: str) -> bool:
    words = re.findall(r"[^\W_]+", question.casefold())
    return bool(_REFERENCE_WORDS.intersection(words)) and not any(
        word not in _QUESTION_WORDS for word in words
    )


def build_brain_answer(
    result: GeneratedAnswer,
    candidates: Sequence[Memory],
    conversation_id: UUID | None = None,
    sensitive_memory_ids: list[UUID] | None = None,
) -> BrainAnswer:
    memory_by_id = {str(memory.id): memory for memory in candidates if not memory.is_sensitive}
    cited_ids = list(dict.fromkeys(
        source_id
        for source_id in (
            *result.source_ids,
            *(source_id for section in result.sections for source_id in section.source_ids),
        )
        if source_id in memory_by_id
    ))
    cited_memories = [memory_by_id[source_id] for source_id in cited_ids]
    answer_status: SearchStatus = result.status
    answer_text = result.answer
    if answer_status == "not_found":
        answer_text = "I couldn't find this information in your saved memories."
        cited_memories = []
    elif answer_status == "conflict" and len(cited_memories) < 2:
        answer_status = "ambiguous"
        answer_text = "I found a possible conflict but couldn't verify both sources. Please clarify what you mean."
        cited_memories = []
    elif answer_status not in {"ambiguous"} and not cited_memories:
        answer_status = "not_found"
        answer_text = "I couldn't safely answer that from your saved memories. Please try a more specific question."

    source_by_id = {str(memory.id): memory for memory in cited_memories}
    sections = []
    if answer_status in {"supported", "partial", "conflict"}:
        for section in result.sections:
            section_sources = list(dict.fromkeys(
                source_id for source_id in section.source_ids if source_id in source_by_id
            ))
            if section_sources:
                sections.append(BrainSection(
                    heading=section.heading,
                    text=section.text,
                    sources=[memory_out(source_by_id[source_id]) for source_id in section_sources],
                ))

    return BrainAnswer(
        answer=answer_text,
        sources=[memory_out(memory) for memory in cited_memories],
        found=bool(cited_memories),
        status=answer_status,
        conversation_id=conversation_id,
        sections=sections,
        sensitive_memory_ids=list(dict.fromkeys(sensitive_memory_ids or []))[:5],
    )


def _conversation_response(db: Session, conversation: Conversation, user_id: UUID) -> ConversationOut:
    messages = list(db.scalars(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation.id)
        .order_by(ConversationMessage.created_at, ConversationMessage.id)
    ))
    source_ids = {
        UUID(source_id)
        for message in messages
        for source_id in message.source_memory_ids
        if re.fullmatch(r"[0-9a-fA-F-]{36}", source_id)
    }
    memories = db.scalars(
        select(Memory).where(
            Memory.user_id == user_id,
            Memory.id.in_(source_ids) if source_ids else Memory.id.is_(None),
            Memory.is_sensitive.is_(False),
        )
    )
    memory_by_id = {str(memory.id): memory for memory in memories}
    feedback_by_message = {
        feedback.message_id: FeedbackOut.model_validate(feedback)
        for feedback in db.scalars(
            select(AnswerFeedback).where(
                AnswerFeedback.user_id == user_id,
                AnswerFeedback.conversation_id == conversation.id,
            )
        )
    }
    output_messages = []
    for message in messages:
        message_sources = [
            memory_by_id[source_id]
            for source_id in message.source_memory_ids
            if source_id in memory_by_id
        ]
        sources_by_id = {str(memory.id): memory for memory in message_sources}
        sections = []
        for section in message.sections:
            section_source_ids = [
                source_id for source_id in section.get("source_ids", [])
                if source_id in sources_by_id
            ]
            if section_source_ids:
                sections.append(BrainSection(
                    heading=section["heading"],
                    text=section["text"],
                    sources=[memory_out(sources_by_id[source_id]) for source_id in section_source_ids],
                ))
        output_messages.append(ConversationMessageOut(
            id=message.id,
            role=message.role,
            content=message.content,
            status=message.status,
            sources=[memory_out(memory) for memory in message_sources],
            sections=sections,
            feedback=feedback_by_message.get(message.id),
            created_at=message.created_at,
        ))
    return ConversationOut(
        id=conversation.id,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=output_messages,
    )


@router.post("/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
def create_conversation(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    conversation = Conversation(user_id=user.id)
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return _conversation_response(db, conversation, user.id)


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
def get_conversation(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conversation = db.scalar(select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.user_id == user.id,
    ))
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return _conversation_response(db, conversation, user.id)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def clear_conversation(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conversation = db.scalar(select(Conversation).where(
        Conversation.id == conversation_id,
        Conversation.user_id == user.id,
    ))
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    db.delete(conversation)
    db.commit()
    return None


@router.put("/feedback", response_model=FeedbackOut)
def save_answer_feedback(
    payload: FeedbackWrite,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    message = db.scalar(
        select(ConversationMessage)
        .join(Conversation, Conversation.id == ConversationMessage.conversation_id)
        .where(
            ConversationMessage.id == payload.message_id,
            ConversationMessage.role == "assistant",
            Conversation.user_id == user.id,
        )
    )
    if not message:
        raise HTTPException(status_code=404, detail="Answer not found.")
    feedback = db.scalar(select(AnswerFeedback).where(
        AnswerFeedback.user_id == user.id,
        AnswerFeedback.message_id == message.id,
    ))
    if feedback is None:
        feedback = AnswerFeedback(
            user_id=user.id,
            conversation_id=message.conversation_id,
            message_id=message.id,
            feedback_type=payload.feedback_type,
            reason=payload.reason if payload.feedback_type == "down" else None,
            explanation=payload.explanation if payload.feedback_type == "down" else None,
        )
        db.add(feedback)
    else:
        feedback.feedback_type = payload.feedback_type
        feedback.reason = payload.reason if payload.feedback_type == "down" else None
        feedback.explanation = payload.explanation if payload.feedback_type == "down" else None
        feedback.updated_at = datetime.now(timezone.utc)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Feedback could not be saved. Please try again.") from None
    db.refresh(feedback)
    return feedback


@router.post("/search", response_model=BrainAnswer)
async def search_brain(
    payload: BrainQuestion,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Enter a question to search your memories.")

    if payload.conversation_id:
        conversation = db.scalar(select(Conversation).where(
            Conversation.id == payload.conversation_id,
            Conversation.user_id == user.id,
        ))
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found.")
    else:
        conversation = Conversation(user_id=user.id)
        db.add(conversation)
        db.flush()

    prior_messages = list(db.scalars(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation.id)
        .order_by(ConversationMessage.created_at.desc(), ConversationMessage.id.desc())
        .limit(8)
    ))
    prior_messages.reverse()
    history = [{"role": message.role, "content": message.content} for message in prior_messages]

    sensitive_ids: list[UUID] = []
    relevant: list[tuple[Memory, float]] = []
    if has_unresolved_reference(question) and not history:
        result = GeneratedAnswer(status="ambiguous", answer="What are you referring to?", source_ids=[])
    else:
        context_query = "\n".join(
            [f"Earlier user question: {message.content}" for message in prior_messages if message.role == "user"][-4:]
            + [f"Current user question: {question}"]
        )
        try:
            query_vector = request.app.state.embedding_service.encode(context_query)
        except EmbeddingUnavailableError:
            raise HTTPException(status_code=503, detail="Search embeddings are unavailable. Please try again.") from None
        distance = Memory.embedding.cosine_distance(query_vector)
        rows = db.execute(
            select(Memory, (1 - distance).label("similarity"))
            .where(Memory.user_id == user.id)
            .order_by(distance, Memory.created_at.desc())
            .limit(50)
        ).all()
        similarity_threshold = get_settings().similarity_threshold
        sensitive_ids = [
            memory.id for memory, similarity in rows
            if memory.is_sensitive and float(similarity) >= similarity_threshold
        ][:5]
        visible_matches = [
            (memory, float(similarity))
            for memory, similarity in rows
            if not memory.is_sensitive and float(similarity) >= similarity_threshold
        ]
        candidate_matches = visible_matches or [
            (memory, float(similarity))
            for memory, similarity in rows
            if not memory.is_sensitive
        ][:5]
        unique_ids = {
            memory.id
            for memory in deduplicate_search_memories(
                [memory for memory, _ in candidate_matches],
                get_settings().search_dedupe_similarity_threshold,
            )
        }
        relevant = [(memory, score) for memory, score in candidate_matches if memory.id in unique_ids][:12]

        if not relevant:
            answer_text = (
                "Sensitive memory found. Confirm before revealing its contents."
                if sensitive_ids else "I couldn't find this information in your saved memories."
            )
            result = GeneratedAnswer(
                status="not_found",
                answer=answer_text,
                source_ids=[],
            )
        else:
            context = [
                {
                    "id": str(memory.id),
                    "content": memory.content,
                    "created_at": memory.created_at.isoformat(),
                    "updated_at": memory.updated_at.isoformat(),
                    "event_date": memory.event_date.isoformat() if memory.event_date else None,
                    "event_time": memory.event_time.isoformat() if memory.event_time else None,
                    "event_timezone": memory.event_timezone,
                }
                for memory, _ in relevant
            ]
            try:
                result = await AnsweringService().answer(
                    question,
                    context,
                    conversation_history=history,
                )
            except AnsweringServiceError as exc:
                raise HTTPException(status_code=503, detail={"code": exc.code, "message": exc.message}) from None
            except MalformedAnswerError:
                result = GeneratedAnswer(
                    status="not_found",
                    answer="I couldn't safely answer that from your saved memories. Please try again.",
                    source_ids=[],
                )

    answer = build_brain_answer(
        result,
        [memory for memory, _ in relevant],
        conversation_id=conversation.id,
        sensitive_memory_ids=sensitive_ids,
    )
    now = datetime.now(timezone.utc)
    user_message = ConversationMessage(
        conversation_id=conversation.id,
        role="user",
        content=question,
        source_memory_ids=[],
        sensitive_memory_ids=[],
        sections=[],
    )
    assistant_message = ConversationMessage(
        conversation_id=conversation.id,
        role="assistant",
        content=answer.answer,
        status=answer.status,
        source_memory_ids=[str(memory.id) for memory in answer.sources],
        sensitive_memory_ids=[str(memory_id) for memory_id in answer.sensitive_memory_ids],
        sections=[
            {
                "heading": section.heading,
                "text": section.text,
                "source_ids": [str(memory.id) for memory in section.sources],
            }
            for section in answer.sections
        ],
    )
    conversation.updated_at = now
    db.add_all([user_message, assistant_message])
    db.commit()
    db.refresh(assistant_message)
    answer.answer_message_id = assistant_message.id
    return answer
