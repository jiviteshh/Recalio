"""Add conversations, feedback, sensitive memory and date metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0004_memory_intelligence"
down_revision = "0003_memory_request_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("memories", sa.Column("is_sensitive", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("memories", sa.Column("event_date", sa.Date(), nullable=True))
    op.add_column("memories", sa.Column("event_time", sa.Time(), nullable=True))
    op.add_column("memories", sa.Column("event_timezone", sa.String(length=64), nullable=False, server_default="UTC"))
    op.add_column("memories", sa.Column("event_description", sa.Text(), nullable=True))
    op.add_column("memories", sa.Column("event_confidence", sa.Float(), nullable=True))
    op.add_column("memories", sa.Column("date_precision", sa.String(length=20), nullable=True))
    op.add_column("memories", sa.Column("event_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_memories_user_event_date", "memories", ["user_id", "event_date"])
    op.create_table(
        "conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_conversations_user_updated_at", "conversations", ["user_id", "updated_at"])
    op.create_table(
        "conversation_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("source_memory_ids", sa.JSON(), nullable=False),
        sa.Column("sensitive_memory_ids", sa.JSON(), nullable=False),
        sa.Column("sections", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_conversation_messages_conversation_created_at", "conversation_messages", ["conversation_id", "created_at"])
    op.create_table(
        "answer_feedback",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("feedback_type", sa.String(length=8), nullable=False),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["message_id"], ["conversation_messages.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "message_id", name="uq_answer_feedback_user_message"),
    )
    op.create_index("ix_answer_feedback_user_created_at", "answer_feedback", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_answer_feedback_user_created_at", table_name="answer_feedback")
    op.drop_table("answer_feedback")
    op.drop_index("ix_conversation_messages_conversation_created_at", table_name="conversation_messages")
    op.drop_table("conversation_messages")
    op.drop_index("ix_conversations_user_updated_at", table_name="conversations")
    op.drop_table("conversations")
    op.drop_index("ix_memories_user_event_date", table_name="memories")
    for column in (
        "event_confirmed",
        "date_precision",
        "event_confidence",
        "event_description",
        "event_timezone",
        "event_time",
        "event_date",
        "is_sensitive",
    ):
        op.drop_column("memories", column)
