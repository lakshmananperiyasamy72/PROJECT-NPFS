"""Bind institutional approval steps to assigned authorities."""
from alembic import op
import sqlalchemy as sa

revision = "f1a2b3c4d5e6"
down_revision = ("c8d9e0f1a2b3", "e2f3a4b5c6d7")
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in ("administrative_approvals", "supporting_approvals"):
        if table not in inspector.get_table_names():
            continue
        columns = {column["name"] for column in inspector.get_columns(table)}
        if "assigned_authority_id" not in columns:
            op.add_column(table, sa.Column("assigned_authority_id", sa.Integer(), nullable=True))
            op.create_index(f"ix_{table}_assigned_authority_id", table, ["assigned_authority_id"])
            op.create_foreign_key(
                f"fk_{table}_assigned_authority_id_users", table, "users",
                ["assigned_authority_id"], ["id"], ondelete="SET NULL"
            )


def downgrade() -> None:
    for table in ("supporting_approvals", "administrative_approvals"):
        op.drop_constraint(f"fk_{table}_assigned_authority_id_users", table, type_="foreignkey")
        op.drop_index(f"ix_{table}_assigned_authority_id", table_name=table)
        op.drop_column(table, "assigned_authority_id")
