"""create image processing jobs table

Revision ID: 202605300001
Revises: 202605290001
Create Date: 2026-05-30 00:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "202605300001"
down_revision: str | None = "202605290001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "image_processing_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("upload_id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=255), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("raw_response", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('queued', 'processing', 'succeeded', 'failed')",
            name="ck_image_processing_jobs_state",
        ),
        sa.ForeignKeyConstraint(["upload_id"], ["uploads.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_image_processing_jobs_id"),
        "image_processing_jobs",
        ["id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_image_processing_jobs_upload_id"),
        "image_processing_jobs",
        ["upload_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_image_processing_jobs_upload_id"), table_name="image_processing_jobs")
    op.drop_index(op.f("ix_image_processing_jobs_id"), table_name="image_processing_jobs")
    op.drop_table("image_processing_jobs")
