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
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in ("supporting_approvals", "administrative_approvals"):
        if table not in inspector.get_table_names():
            continue
        for fk in inspector.get_foreign_keys(table):
            if fk.get("constrained_columns") == ["assigned_authority_id"] and fk.get("name"):
                op.drop_constraint(fk["name"], table, type_="foreignkey")
        indexes = {idx["name"] for idx in inspector.get_indexes(table)}
        idx_name = f"ix_{table}_assigned_authority_id"
        if idx_name in indexes:
            op.drop_index(idx_name, table_name=table)
        columns = {column["name"] for column in inspector.get_columns(table)}
        if "assigned_authority_id" in columns:
            op.drop_column(table, "assigned_authority_id")
