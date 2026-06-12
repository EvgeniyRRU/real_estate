"""create normalization jobs

Revision ID: 202606090001
Revises: 202606080001
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "202606090001"
down_revision: str | None = "202606080001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "normalization_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("image_processing_job_id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=255), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("attributes", sa.JSON(), nullable=True),
        sa.Column("raw_response", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("state IN ('queued', 'processing', 'succeeded', 'failed')", name="ck_normalization_jobs_state"),
        sa.ForeignKeyConstraint(["image_processing_job_id"], ["image_processing_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("image_processing_job_id", name="uq_normalization_jobs_image_processing_job_id"),
    )
    op.create_index(op.f("ix_normalization_jobs_id"), "normalization_jobs", ["id"], unique=False)
    op.create_index(op.f("ix_normalization_jobs_image_processing_job_id"), "normalization_jobs", ["image_processing_job_id"], unique=False)
    op.create_index(op.f("ix_normalization_jobs_next_attempt_at"), "normalization_jobs", ["next_attempt_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_normalization_jobs_next_attempt_at"), table_name="normalization_jobs")
    op.drop_index(op.f("ix_normalization_jobs_image_processing_job_id"), table_name="normalization_jobs")
    op.drop_index(op.f("ix_normalization_jobs_id"), table_name="normalization_jobs")
    op.drop_table("normalization_jobs")
