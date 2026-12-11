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
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("fund_ownerships"):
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
    existing_indexes = {idx["name"] for idx in inspector.get_indexes("fund_ownerships")}
    if "ix_fund_ownerships_authority_key" not in existing_indexes:
        op.create_index("ix_fund_ownerships_authority_key", "fund_ownerships", ["authority_key"])
    if "ix_fund_ownerships_source_of_fund_id" not in existing_indexes:
        op.create_index("ix_fund_ownerships_source_of_fund_id", "fund_ownerships", ["source_of_fund_id"])
    if "ix_fund_ownerships_department_id" not in existing_indexes:
        op.create_index("ix_fund_ownerships_department_id", "fund_ownerships", ["department_id"])


def downgrade() -> None:
    op.drop_index("ix_fund_ownerships_department_id", table_name="fund_ownerships")
    op.drop_index("ix_fund_ownerships_source_of_fund_id", table_name="fund_ownerships")
    op.drop_index("ix_fund_ownerships_authority_key", table_name="fund_ownerships")
    op.drop_table("fund_ownerships")
