"""Idempotently backfill institutional fund ownerships and missing Dean accounts.

Revision ID: c2e4f6a8b0d2
Revises: b9d2e4f6a8c1
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

from app.core.security import get_password_hash


revision = "c2e4f6a8b0d2"
down_revision = "a9b8c7d6e5f4"
branch_labels = None
depends_on = None


_ROLES = (
    ("Dean P&D", "dean_pd", "dean_approver"),
    ("Dean R&C", "dean_rc", "dean_approver"),
    ("Dean SW", "dean_sw", "dean_approver"),
    ("Registrar", "registrar", "apex_approver"),
    ("Internal Auditor", "ia", "internal_audit"),
)

_AUTHORITY_ACCOUNTS = (
    ("Prof.", "H. Dean", "dean.pd@nitt.edu", "Dean P&D", "male", "dean_pd"),
    ("Prof.", "R. Dean RC", "dean.rc@nitt.edu", "Dean R&C", "male", "dean_rc"),
    ("Prof.", "S. Dean SW", "dean.sw@nitt.edu", "Dean SW", "male", "dean_sw"),
    ("Mr.", "T. Registrar", "registrar@nitt.edu", "Registrar", "male", "registrar"),
)

_CANONICAL_FUNDS = (
    "CAPEX (OH-35)",
    "REVEX (OH-31)",
    "OPEX",
    "IRG",
    "R&C",
    "STUDENT-WELFARE",
    "ADMINISTRATIVE",
)

_DEFAULT_OWNERSHIP_MATRIX = (
    ("dean_pd", ("CAPEX (OH-35)", "REVEX (OH-31)", "OPEX", "IRG"), True, True, True),
    ("dean_rc", ("R&C",), True, True, True),
    ("dean_sw", ("STUDENT-WELFARE",), True, True, True),
    ("registrar", ("ADMINISTRATIVE",), True, True, True),
    ("dean_budget", ("CAPEX (OH-35)", "REVEX (OH-31)", "OPEX", "IRG"), True, True, False),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    # 1. Ensure distinct institutional roles exist without altering existing rows
    if "role_managers" in tables:
        for name, value, group_key in _ROLES:
            exists = bind.execute(
                sa.text("SELECT id FROM role_managers WHERE value = :value OR name = :name LIMIT 1"),
                {"name": name, "value": value},
            ).scalar()
            if exists is None:
                bind.execute(
                    sa.text(
                        "INSERT INTO role_managers (name, value, group_key) VALUES (:name, :value, :group_key)"
                    ),
                    {"name": name, "value": value, "group_key": group_key},
                )

    # 2. Provision missing approved Dean R&C / Dean SW (and core authority) accounts cleanly
    if "users" in tables and "role_managers" in tables:
        default_hash = None
        for title, name, email, designation, gender, role_val in _AUTHORITY_ACCOUNTS:
            existing_user = bind.execute(
                sa.text("SELECT id FROM users WHERE lower(email) = lower(:email) LIMIT 1"),
                {"email": email},
            ).scalar()
            if existing_user is not None:
                continue

            role_id = bind.execute(
                sa.text("SELECT id FROM role_managers WHERE value = :role_val LIMIT 1"),
                {"role_val": role_val},
            ).scalar()
            if role_id is None:
                continue

            if default_hash is None:
                default_hash = get_password_hash("password")

            bind.execute(
                sa.text(
                    "INSERT INTO users (title, name, email, hashed_password, designation, gender, role_id, department_id, is_active, is_approved, created_at) "
                    "VALUES (:title, :name, :email, :hashed_password, :designation, :gender, :role_id, NULL, true, true, NOW())"
                ),
                {
                    "title": title,
                    "name": name,
                    "email": email,
                    "hashed_password": default_hash,
                    "designation": designation,
                    "gender": gender,
                    "role_id": role_id,
                },
            )

    # 3. Ensure canonical source_of_funds exist
    if "source_of_funds" in tables:
        for fund_name in _CANONICAL_FUNDS:
            existing_sof = bind.execute(
                sa.text("SELECT id FROM source_of_funds WHERE name = :name LIMIT 1"),
                {"name": fund_name},
            ).scalar()
            if existing_sof is None:
                bind.execute(
                    sa.text(
                        "INSERT INTO source_of_funds (name, is_active, created_at) VALUES (:name, true, NOW())"
                    ),
                    {"name": fund_name},
                )

    # 4. Idempotently backfill missing default fund_ownerships without overwriting existing permissions
    if "fund_ownerships" in tables and "source_of_funds" in tables:
        for authority_key, owned_funds, can_allocate, can_reallocate, is_aa_authority in _DEFAULT_OWNERSHIP_MATRIX:
            for fund_name in owned_funds:
                sof_id = bind.execute(
                    sa.text("SELECT id FROM source_of_funds WHERE name = :name LIMIT 1"),
                    {"name": fund_name},
                ).scalar()
                if sof_id is None:
                    continue
                existing_fo = bind.execute(
                    sa.text(
                        "SELECT id FROM fund_ownerships "
                        "WHERE authority_key = :authority_key AND source_of_fund_id = :sof_id AND department_id IS NULL LIMIT 1"
                    ),
                    {"authority_key": authority_key, "sof_id": sof_id},
                ).scalar()
                if existing_fo is None:
                    bind.execute(
                        sa.text(
                            "INSERT INTO fund_ownerships (authority_key, source_of_fund_id, department_id, can_allocate, can_reallocate, is_aa_authority, is_active) "
                            "VALUES (:authority_key, :sof_id, NULL, :can_allocate, :can_reallocate, :is_aa_authority, true)"
                        ),
                        {
                            "authority_key": authority_key,
                            "sof_id": sof_id,
                            "can_allocate": can_allocate,
                            "can_reallocate": can_reallocate,
                            "is_aa_authority": is_aa_authority,
                        },
                    )


def downgrade() -> None:
    # Non-destructive backfill: preserve existing user accounts and fund permissions on downgrade.
    pass
