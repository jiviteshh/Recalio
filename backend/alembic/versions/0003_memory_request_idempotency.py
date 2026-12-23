"""Support idempotent memory creation requests."""
from alembic import op
import sqlalchemy as sa

revision = "0003_memory_request_idempotency"
down_revision = "0002_memory_versions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("memories", sa.Column("client_request_id", sa.Uuid(), nullable=True))
    op.create_index(
        "uq_memories_user_client_request_id",
        "memories",
        ["user_id", "client_request_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_memories_user_client_request_id", table_name="memories")
    op.drop_column("memories", "client_request_id")
