"""add image processing retry fields

Revision ID: 202606070001
Revises: 202605300001
Create Date: 2026-06-07 00:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "202606070001"
down_revision: str | None = "202605300001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "image_processing_jobs",
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "image_processing_jobs",
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
    )
    op.add_column(
        "image_processing_jobs",
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
    )
    op.create_index(
        op.f("ix_image_processing_jobs_next_attempt_at"),
        "image_processing_jobs",
        ["next_attempt_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_image_processing_jobs_next_attempt_at"), table_name="image_processing_jobs")
    op.drop_column("image_processing_jobs", "next_attempt_at")
    op.drop_column("image_processing_jobs", "max_attempts")
    op.drop_column("image_processing_jobs", "attempt_count")
