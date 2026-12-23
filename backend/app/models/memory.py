import uuid
from datetime import date, datetime, time, timezone
from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Index, String, Text, Time
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class Memory(Base):
    __tablename__ = "memories"
    __table_args__ = (
        Index("ix_memories_user_id_created_at", "user_id", "created_at"),
        Index("uq_memories_user_client_request_id", "user_id", "client_request_id", unique=True),
        Index("ix_memories_user_event_date", "user_id", "event_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(384), nullable=False)
    client_request_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    event_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    event_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    event_timezone: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)
    event_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sensitive_metadata: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    date_precision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    event_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)
    user = relationship("User", back_populates="memories")


class MemoryVersion(Base):
    __tablename__ = "memory_versions"
    __table_args__ = (Index("ix_memory_versions_memory_id", "memory_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    memory_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("memories.id", ondelete="CASCADE"), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    memory_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    memory_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    archived_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
