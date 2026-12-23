"""Preserve memory content before updates."""
from alembic import op
import sqlalchemy as sa

revision = "0002_memory_versions"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_versions",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("memory_id", sa.Uuid(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("memory_created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("memory_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["memory_id"], ["memories.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_memory_versions_memory_id", "memory_versions", ["memory_id"])


def downgrade() -> None:
    op.drop_index("ix_memory_versions_memory_id", table_name="memory_versions")
    op.drop_table("memory_versions")
