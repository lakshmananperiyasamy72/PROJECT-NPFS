"""Add AA opinions table, return tracking columns, and workflow action_config

Revision ID: g1h2i3j4k5l6
Revises: a9b8c7d6e5f4
Create Date: 2026-12-18 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "g1h2i3j4k5l6"
down_revision: Union[str, None] = "c2d3e4f5a6b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(inspector: sa.Inspector, table_name: str, column_name: str) -> bool:
    return any(col["name"] == column_name for col in inspector.get_columns(table_name))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "administrative_approval_workflows" in tables and not _has_column(
        inspector, "administrative_approval_workflows", "action_config"
    ):
        op.add_column(
            "administrative_approval_workflows",
            sa.Column("action_config", sa.JSON(), nullable=True),
        )

    if "module_workflow_steps" in tables and not _has_column(
        inspector, "module_workflow_steps", "action_config"
    ):
        op.add_column(
            "module_workflow_steps",
            sa.Column("action_config", sa.JSON(), nullable=True),
        )

    if "administrative_approvals" in tables:
        aa_cols = [
            ("workflow_rule_id", sa.Column("workflow_rule_id", sa.String(length=100), nullable=True)),
            ("workflow_version", sa.Column("workflow_version", sa.Integer(), nullable=True)),
            (
                "returned_to_user_id",
                sa.Column(
                    "returned_to_user_id",
                    sa.Integer(),
                    sa.ForeignKey("users.id", ondelete="SET NULL"),
                    nullable=True,
                ),
            ),
            (
                "returned_by_user_id",
                sa.Column(
                    "returned_by_user_id",
                    sa.Integer(),
                    sa.ForeignKey("users.id", ondelete="SET NULL"),
                    nullable=True,
                ),
            ),
            ("return_target_step_order", sa.Column("return_target_step_order", sa.Integer(), nullable=True)),
            ("return_reason", sa.Column("return_reason", sa.Text(), nullable=True)),
            ("return_attachments", sa.Column("return_attachments", sa.JSON(), nullable=True)),
            ("resubmission_policy", sa.Column("resubmission_policy", sa.String(length=50), nullable=True)),
        ]
        for col_name, col_def in aa_cols:
            if not _has_column(inspector, "administrative_approvals", col_name):
                op.add_column("administrative_approvals", col_def)

    if "administrative_approval_opinions" not in tables:
        op.create_table(
            "administrative_approval_opinions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "aa_id",
                sa.Integer(),
                sa.ForeignKey("administrative_approvals.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("request_batch_id", sa.String(length=64), nullable=False),
            sa.Column(
                "requested_by_user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("requested_at_step_order", sa.Integer(), nullable=True),
            sa.Column("requested_at_role", sa.String(length=100), nullable=True),
            sa.Column(
                "recipient_user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("recipient_source", sa.String(length=32), nullable=False, server_default="previous_member"),
            sa.Column("subject", sa.String(length=300), nullable=True),
            sa.Column("request_remarks", sa.Text(), nullable=False),
            sa.Column("request_attachments", sa.JSON(), nullable=True),
            sa.Column("response_policy", sa.String(length=32), nullable=False, server_default="optional"),
            sa.Column("min_required_responses", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
            sa.Column("response_remarks", sa.Text(), nullable=True),
            sa.Column("response_attachments", sa.JSON(), nullable=True),
            sa.Column("responded_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
        op.create_index(
            "ix_aa_opinions_aa_id",
            "administrative_approval_opinions",
            ["aa_id"],
        )
        op.create_index(
            "ix_aa_opinions_batch_id",
            "administrative_approval_opinions",
            ["request_batch_id"],
        )
        op.create_index(
            "ix_aa_opinions_recipient_id",
            "administrative_approval_opinions",
            ["recipient_user_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "administrative_approval_opinions" in tables:
        op.drop_index("ix_aa_opinions_recipient_id", table_name="administrative_approval_opinions")
        op.drop_index("ix_aa_opinions_batch_id", table_name="administrative_approval_opinions")
        op.drop_index("ix_aa_opinions_aa_id", table_name="administrative_approval_opinions")
        op.drop_table("administrative_approval_opinions")

    if "administrative_approvals" in tables:
        for col_name in [
            "resubmission_policy",
            "return_attachments",
            "return_reason",
            "return_target_step_order",
            "returned_by_user_id",
            "returned_to_user_id",
            "workflow_version",
            "workflow_rule_id",
        ]:
            if _has_column(inspector, "administrative_approvals", col_name):
                op.drop_column("administrative_approvals", col_name)

    if "module_workflow_steps" in tables and _has_column(inspector, "module_workflow_steps", "action_config"):
        op.drop_column("module_workflow_steps", "action_config")

    if "administrative_approval_workflows" in tables and _has_column(
        inspector, "administrative_approval_workflows", "action_config"
    ):
        op.drop_column("administrative_approval_workflows", "action_config")
