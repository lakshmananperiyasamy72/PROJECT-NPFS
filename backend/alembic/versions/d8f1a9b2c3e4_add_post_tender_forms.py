"""add approval-controlled post tender forms

Revision ID: d8f1a9b2c3e4
Revises: f4a9d1c2e7b0
"""
from alembic import op
import sqlalchemy as sa

revision = "d8f1a9b2c3e4"
down_revision = "f4a9d1c2e7b0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The development container runs seed.py before Alembic and seed.py uses
    # SQLAlchemy create_all(). Treat already-created model tables as applied so
    # startup remains safe on both fresh and existing databases.
    inspector = sa.inspect(op.get_bind())
    if "post_tender_forms" in inspector.get_table_names():
        # create_all() may have created the tables, but not a migration's
        # later columns. Add the immutable signature snapshot columns below.
        existing = {c["name"] for c in inspector.get_columns("post_tender_form_events")}
        for name in ("frozen_actor_name", "frozen_designation", "frozen_department", "frozen_signature_path"):
            if name not in existing:
                op.add_column("post_tender_form_events", sa.Column(name, sa.String(length=500), nullable=True))
        return
    op.create_table(
        "post_tender_forms",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("purchase_request_id", sa.Integer(), sa.ForeignKey("purchase_requests.id"), nullable=False),
        sa.Column("form_type", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="draft"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("frozen_actor_name", sa.String(length=255)),
        sa.Column("frozen_designation", sa.String(length=255)),
        sa.Column("frozen_department", sa.String(length=255)),
        sa.Column("frozen_signature_path", sa.String(length=500)),
        sa.Column("source_snapshot", sa.JSON(), nullable=False),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("rejection_reason", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("submitted_at", sa.DateTime()),
        sa.Column("approved_at", sa.DateTime()),
    )
    op.create_index("ix_post_tender_forms_purchase_request_id", "post_tender_forms", ["purchase_request_id"])
    op.create_index("ix_post_tender_forms_form_type", "post_tender_forms", ["form_type"])
    op.create_index("ix_post_tender_forms_status", "post_tender_forms", ["status"])
    op.create_table(
        "post_tender_form_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("form_id", sa.Integer(), sa.ForeignKey("post_tender_forms.id"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("event", sa.String(length=40), nullable=False),
        sa.Column("remarks", sa.Text()),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_post_tender_form_events_form_id", "post_tender_form_events", ["form_id"])


def downgrade() -> None:
    op.drop_index("ix_post_tender_form_events_form_id", table_name="post_tender_form_events")
    op.drop_table("post_tender_form_events")
    op.drop_index("ix_post_tender_forms_status", table_name="post_tender_forms")
    op.drop_index("ix_post_tender_forms_form_type", table_name="post_tender_forms")
    op.drop_index("ix_post_tender_forms_purchase_request_id", table_name="post_tender_forms")
    op.drop_table("post_tender_forms")
