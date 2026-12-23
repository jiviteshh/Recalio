"""Encrypt sensitive memory text, date metadata, and archived versions."""
from datetime import date, time

from alembic import op
import sqlalchemy as sa

from app.services.sensitive_encryption import decrypt_json, decrypt_text, encrypt_json, encrypt_text

revision = "0005_sensitive_memory_encryption"
down_revision = "0004_memory_intelligence"
branch_labels = None
depends_on = None

_CONTENT_PURPOSE = "sensitive-memory-content"
_METADATA_PURPOSE = "sensitive-memory-date-metadata"
_VERSION_PURPOSE = "memory-version"


def upgrade() -> None:
    op.add_column("memories", sa.Column("sensitive_metadata", sa.Text(), nullable=True))
    connection = op.get_bind()

    sensitive_memories = connection.execute(sa.text(
        """
        SELECT id, content, event_date, event_time, event_timezone,
               event_description, event_confidence, date_precision, event_confirmed
        FROM memories
        WHERE is_sensitive IS TRUE
        FOR UPDATE
        """
    )).mappings().all()
    for memory in sensitive_memories:
        metadata = {
            "event_date": memory["event_date"].isoformat() if memory["event_date"] else None,
            "event_time": memory["event_time"].isoformat() if memory["event_time"] else None,
            "event_timezone": memory["event_timezone"],
            "event_description": memory["event_description"],
            "event_confidence": memory["event_confidence"],
            "date_precision": memory["date_precision"],
            "event_confirmed": memory["event_confirmed"],
        }
        connection.execute(
            sa.text(
                """
                UPDATE memories
                SET content = :content,
                    sensitive_metadata = :metadata,
                    event_date = NULL,
                    event_time = NULL,
                    event_timezone = 'UTC',
                    event_description = NULL,
                    event_confidence = NULL,
                    date_precision = NULL,
                    event_confirmed = FALSE
                WHERE id = :id
                """
            ),
            {
                "id": memory["id"],
                "content": encrypt_text(memory["content"], purpose=_CONTENT_PURPOSE),
                "metadata": encrypt_json(metadata, purpose=_METADATA_PURPOSE),
            },
        )

    versions = connection.execute(sa.text("SELECT id, content FROM memory_versions FOR UPDATE")).mappings().all()
    for version in versions:
        connection.execute(
            sa.text("UPDATE memory_versions SET content = :content WHERE id = :id"),
            {
                "id": version["id"],
                "content": encrypt_text(version["content"], purpose=_VERSION_PURPOSE),
            },
        )


def downgrade() -> None:
    connection = op.get_bind()

    versions = connection.execute(sa.text("SELECT id, content FROM memory_versions FOR UPDATE")).mappings().all()
    for version in versions:
        connection.execute(
            sa.text("UPDATE memory_versions SET content = :content WHERE id = :id"),
            {
                "id": version["id"],
                "content": decrypt_text(version["content"], purpose=_VERSION_PURPOSE),
            },
        )

    sensitive_memories = connection.execute(sa.text(
        """
        SELECT id, content, sensitive_metadata
        FROM memories
        WHERE is_sensitive IS TRUE
        FOR UPDATE
        """
    )).mappings().all()
    for memory in sensitive_memories:
        metadata = decrypt_json(memory["sensitive_metadata"], purpose=_METADATA_PURPOSE)
        connection.execute(
            sa.text(
                """
                UPDATE memories
                SET content = :content,
                    event_date = :event_date,
                    event_time = :event_time,
                    event_timezone = :event_timezone,
                    event_description = :event_description,
                    event_confidence = :event_confidence,
                    date_precision = :date_precision,
                    event_confirmed = :event_confirmed
                WHERE id = :id
                """
            ),
            {
                "id": memory["id"],
                "content": decrypt_text(memory["content"], purpose=_CONTENT_PURPOSE),
                "event_date": date.fromisoformat(metadata["event_date"]) if metadata["event_date"] else None,
                "event_time": time.fromisoformat(metadata["event_time"]) if metadata["event_time"] else None,
                "event_timezone": metadata["event_timezone"],
                "event_description": metadata["event_description"],
                "event_confidence": metadata["event_confidence"],
                "date_precision": metadata["date_precision"],
                "event_confirmed": metadata["event_confirmed"],
            },
        )

    op.drop_column("memories", "sensitive_metadata")
