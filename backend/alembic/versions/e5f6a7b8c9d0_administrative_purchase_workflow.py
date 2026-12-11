"""Add unit_type to departments and seed institutional administrative sections.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa


revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


_ADMIN_SECTIONS = (
    ("Administrative Section", "ADMINISTRATIVE"),
    ("Registrar Office", "REGISTRAR"),
    ("Establishment Section", "ESTABLISHMENT"),
    ("Accounts Section", "ACCOUNTS"),
    ("Stores and Purchase", "SP"),
    ("Academic Office", "ACADEMIC"),
    ("Estate Maintenance Department", "EMD"),
    ("Training and Placement", "TP"),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "departments" not in tables:
        return

    cols = {c["name"] for c in inspector.get_columns("departments")}
    if "unit_type" not in cols:
        op.add_column(
            "departments",
            sa.Column("unit_type", sa.String(length=32), nullable=False, server_default="academic"),
        )

    for name, code in _ADMIN_SECTIONS:
        existing_id = bind.execute(
            sa.text("SELECT id FROM departments WHERE upper(short_code) = :code LIMIT 1"),
            {"code": code},
        ).scalar()
        if existing_id is None:
            bind.execute(
                sa.text(
                    "INSERT INTO departments (name, short_code, unit_type) "
                    "VALUES (:name, :code, 'administrative')"
                ),
                {"name": name, "code": code},
            )
        else:
            bind.execute(
                sa.text("UPDATE departments SET unit_type = 'administrative' WHERE id = :id"),
                {"id": existing_id},
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "departments" in tables:
        cols = {c["name"] for c in inspector.get_columns("departments")}
        if "unit_type" in cols:
            op.drop_column("departments", "unit_type")
