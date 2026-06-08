"""create real estates

Revision ID: 202606080001
Revises: 202606070001
Create Date: 2026-06-08 00:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "202606080001"
down_revision: str | None = "202606070001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "real_estates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_real_estates_id"), "real_estates", ["id"], unique=False)
    op.add_column("uploads", sa.Column("real_estate_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_uploads_real_estate_id_real_estates"),
        "uploads",
        "real_estates",
        ["real_estate_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_uploads_real_estate_id"), "uploads", ["real_estate_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_uploads_real_estate_id"), table_name="uploads")
    op.drop_constraint(op.f("fk_uploads_real_estate_id_real_estates"), "uploads", type_="foreignkey")
    op.drop_column("uploads", "real_estate_id")
    op.drop_index(op.f("ix_real_estates_id"), table_name="real_estates")
    op.drop_table("real_estates")
