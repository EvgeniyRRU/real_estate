"""
Add advertisement generation run number.

Revision ID: 202606130001
Revises: 202606120001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "202606130001"
down_revision: str | None = "202606120001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "advertisement_generation_jobs",
        sa.Column("run_number", sa.Integer(), server_default="1", nullable=False),
    )
    op.drop_constraint(
        "uq_advertisement_generation_snapshot",
        "advertisement_generation_jobs",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_advertisement_generation_snapshot_run",
        "advertisement_generation_jobs",
        ["real_estate_id", "snapshot_hash", "run_number"],
    )
    op.create_check_constraint(
        "ck_advertisement_generation_jobs_run_number",
        "advertisement_generation_jobs",
        "run_number >= 1",
    )
    op.alter_column("advertisement_generation_jobs", "run_number", server_default=None)


def downgrade() -> None:
    op.execute(
        sa.text(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM advertisement_generation_jobs WHERE run_number > 1) THEN
                    RAISE EXCEPTION 'Cannot downgrade while advertisement generation reruns exist';
                END IF;
            END
            $$;
            """
        )
    )
    op.drop_constraint(
        "ck_advertisement_generation_jobs_run_number",
        "advertisement_generation_jobs",
        type_="check",
    )
    op.drop_constraint(
        "uq_advertisement_generation_snapshot_run",
        "advertisement_generation_jobs",
        type_="unique",
    )
    op.drop_column("advertisement_generation_jobs", "run_number")
    op.create_unique_constraint(
        "uq_advertisement_generation_snapshot",
        "advertisement_generation_jobs",
        ["real_estate_id", "snapshot_hash"],
    )
