"""Add configurable authority fund ownership matrix.

Revision ID: b9d2e4f6a8c1
Revises: f1a2b3c4d5e6
"""
from alembic import op
import sqlalchemy as sa


revision = "b9d2e4f6a8c1"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "fund_ownerships" not in inspector.get_table_names():
        op.create_table(
            "fund_ownerships",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("authority_key", sa.String(length=50), nullable=False),
            sa.Column("source_of_fund_id", sa.Integer(), nullable=False),
            sa.Column("department_id", sa.Integer(), nullable=True),
            sa.Column("can_allocate", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("can_reallocate", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_aa_authority", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.ForeignKeyConstraint(["source_of_fund_id"], ["source_of_funds.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["department_id"], ["departments.id"], ondelete="CASCADE"),
        )
        op.create_index("ix_fund_ownerships_authority_key", "fund_ownerships", ["authority_key"])
        op.create_index("ix_fund_ownerships_source_of_fund_id", "fund_ownerships", ["source_of_fund_id"])
        op.create_index("ix_fund_ownerships_department_id", "fund_ownerships", ["department_id"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "fund_ownerships" in inspector.get_table_names():
        indexes = {idx["name"] for idx in inspector.get_indexes("fund_ownerships")}
        for idx_name in (
            "ix_fund_ownerships_department_id",
            "ix_fund_ownerships_source_of_fund_id",
            "ix_fund_ownerships_authority_key",
        ):
            if idx_name in indexes:
                op.drop_index(idx_name, table_name="fund_ownerships")
        op.drop_table("fund_ownerships")
