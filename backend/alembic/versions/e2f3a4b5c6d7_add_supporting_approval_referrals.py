"""Add supporting_approval_referrals table

Revision ID: e2f3a4b5c6d7
Revises: 8ef7fe75ceab
Create Date: 2026-12-10 16:00:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "e2f3a4b5c6d7"
down_revision: Union[str, Sequence[str], None] = "8ef7fe75ceab"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "supporting_approval_referrals" in inspector.get_table_names():
        return
    op.create_table(
        "supporting_approval_referrals",
        sa.Column("id", sa.Integer(), primary_key=True, index=True),
        sa.Column(
            "supporting_approval_id",
            sa.Integer(),
            sa.ForeignKey("supporting_approvals.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("referred_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("referred_to_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("response", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("referral_type", sa.String(length=30), nullable=False, server_default="consultation"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("responded_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("supporting_approval_referrals")
