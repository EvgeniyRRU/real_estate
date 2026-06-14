"""create advertisement generation jobs

Revision ID: 202606120001
Revises: 202606090001
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "202606120001"
down_revision: str | None = "202606090001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "advertisement_generation_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("real_estate_id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("normalization_job_ids", sa.JSON(), nullable=False),
        sa.Column("snapshot_hash", sa.String(length=64), nullable=False),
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
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('queued', 'processing', 'succeeded', 'failed')",
            name="ck_advertisement_generation_jobs_state",
        ),
        sa.ForeignKeyConstraint(["real_estate_id"], ["real_estates.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("real_estate_id", "snapshot_hash", name="uq_advertisement_generation_snapshot"),
    )
    op.create_index(op.f("ix_advertisement_generation_jobs_id"), "advertisement_generation_jobs", ["id"])
    op.create_index(op.f("ix_advertisement_generation_jobs_real_estate_id"), "advertisement_generation_jobs", ["real_estate_id"])
    op.create_index(op.f("ix_advertisement_generation_jobs_next_attempt_at"), "advertisement_generation_jobs", ["next_attempt_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_advertisement_generation_jobs_next_attempt_at"), table_name="advertisement_generation_jobs")
    op.drop_index(op.f("ix_advertisement_generation_jobs_real_estate_id"), table_name="advertisement_generation_jobs")
    op.drop_index(op.f("ix_advertisement_generation_jobs_id"), table_name="advertisement_generation_jobs")
    op.drop_table("advertisement_generation_jobs")
