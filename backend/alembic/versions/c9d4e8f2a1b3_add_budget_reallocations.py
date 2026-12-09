"""add_budget_reallocations

Revision ID: c9d4e8f2a1b3
Revises: b7c3d9e4f1a2
Create Date: 2026-12-09 14:00:00.000000

Adds parent_budget_id on budget_master and creates budget_reallocations
to track previous-FY budget carry-forwards and prevent duplicate reallocation.
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "c9d4e8f2a1b3"
down_revision: Union[str, None] = "b7c3d9e4f1a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "budget_master" in tables:
        bm_cols = {c["name"] for c in inspector.get_columns("budget_master")}
        if "parent_budget_id" not in bm_cols:
            op.add_column(
                "budget_master",
                sa.Column("parent_budget_id", sa.Integer(), sa.ForeignKey("budget_master.id", ondelete="SET NULL"), nullable=True),
            )

    if "budget_reallocations" not in tables:
        op.create_table(
            "budget_reallocations",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("original_budget_id", sa.Integer(), sa.ForeignKey("budget_master.id", ondelete="CASCADE"), nullable=False),
            sa.Column("reallocated_budget_id", sa.Integer(), sa.ForeignKey("budget_master.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("source_financial_year_id", sa.Integer(), sa.ForeignKey("financial_years.id"), nullable=False),
            sa.Column("target_financial_year_id", sa.Integer(), sa.ForeignKey("financial_years.id"), nullable=False),
            sa.Column("original_file_no", sa.String(length=64), nullable=False),
            sa.Column("revised_file_no", sa.String(length=64), nullable=False),
            sa.Column("original_allocation", sa.Float(), nullable=False),
            sa.Column("utilized_amount", sa.Float(), nullable=False, server_default="0.0"),
            sa.Column("committed_amount", sa.Float(), nullable=False, server_default="0.0"),
            sa.Column("eligible_amount", sa.Float(), nullable=False),
            sa.Column("reallocated_amount", sa.Float(), nullable=False),
            sa.Column("carried_aa_ids", sa.JSON(), nullable=True),
            sa.Column("carried_pr_ids", sa.JSON(), nullable=True),
            sa.Column("workflow_stage_snapshot", sa.String(length=255), nullable=True),
            sa.Column("remarks", sa.Text(), nullable=True),
            sa.Column("reallocated_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )

    existing_indexes = {ix["name"] for ix in inspector.get_indexes("budget_reallocations")}
    if "ix_budget_reallocations_original_budget_id" not in existing_indexes:
        op.create_index("ix_budget_reallocations_original_budget_id", "budget_reallocations", ["original_budget_id"], unique=False)
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_budget_reallocations_revised_file_no_upper "
        "ON budget_reallocations (UPPER(revised_file_no))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_budget_reallocations_revised_file_no_upper")
    op.drop_index("ix_budget_reallocations_original_budget_id", table_name="budget_reallocations")
    op.drop_table("budget_reallocations")
    op.drop_column("budget_master", "parent_budget_id")
