"""Add supporting_approvals and supporting_approval_history tables

Revision ID: d1e2f3a4b5c6
Revises: f4a9d1c2e7b0
Create Date: 2026-12-10 15:26:30.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "d1e2f3a4b5c6"
down_revision: Union[str, Sequence[str], None] = "f4a9d1c2e7b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "supporting_approvals" in inspector.get_table_names():
        return
    op.create_table(
        "supporting_approvals",
        sa.Column("id", sa.Integer(), primary_key=True, index=True),
        sa.Column("aa_id", sa.Integer(), sa.ForeignKey("administrative_approvals.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("budget_file_id", sa.Integer(), sa.ForeignKey("budget_master.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("initiator_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True),
        sa.Column("financial_year", sa.String(length=20), nullable=False, server_default="2026-27"),
        sa.Column("procurement_mode", sa.String(length=100), nullable=False),
        sa.Column("form_type", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="draft", index=True),
        sa.Column("pending_with", sa.String(length=50), nullable=True),
        sa.Column("current_step_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_frozen", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("form_data", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "supporting_approval_history",
        sa.Column("id", sa.Integer(), primary_key=True, index=True),
        sa.Column("supporting_approval_id", sa.Integer(), sa.ForeignKey("supporting_approvals.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("frozen_actor_name", sa.String(length=150), nullable=True),
        sa.Column("frozen_designation", sa.String(length=150), nullable=True),
        sa.Column("frozen_department", sa.String(length=150), nullable=True),
        sa.Column("frozen_signature_path", sa.String(length=255), nullable=True),
        sa.Column("acted_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("supporting_approval_history")
    op.drop_table("supporting_approvals")
