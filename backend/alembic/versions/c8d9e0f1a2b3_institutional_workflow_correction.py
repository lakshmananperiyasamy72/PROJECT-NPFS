"""Institutional workflow correction: roles, procurement modes, source_of_funds, and GeM 2L/30L/60L categories.

Revision ID: c8d9e0f1a2b3
Revises: b7c3d9e4f1a2
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa


revision = "c8d9e0f1a2b3"
down_revision = "b7c3d9e4f1a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0. Ensure assigned_authority_id exists on administrative_approvals
    op.execute(
        sa.text(
            "ALTER TABLE administrative_approvals "
            "ADD COLUMN IF NOT EXISTS assigned_authority_id INTEGER REFERENCES users(id)"
        )
    )

    # 1. Ensure distinct institutional roles exist (with required value and group_key columns)
    for role_name, role_val, group_key in (
        ("Dean R&C", "dean_rc", "dean_approver"),
        ("Dean SW", "dean_sw", "dean_approver"),
        ("Registrar", "registrar", "apex_approver"),
    ):
        op.execute(
            sa.text(
                "INSERT INTO role_managers (name, value, group_key) "
                "SELECT :name, :value, :group_key "
                "WHERE NOT EXISTS (SELECT 1 FROM role_managers WHERE value = :value OR name = :name)"
            ).bindparams(name=role_name, value=role_val, group_key=group_key)
        )

    # 2. Ensure all 8 procurement modes exist independently (matching ProcurementManager ORM columns)
    for proc_name, proc_desc in (
        ("LPC", "Local Purchase Committee (GFR 155)"),
        ("Nomination", "Single Source Selection by Nomination (GFR 194)"),
        ("Global Tender Enquiry", "Global Tender Enquiry (GTE)"),
    ):
        op.execute(
            sa.text(
                "INSERT INTO procurement_managers (name, description) "
                "SELECT :name, :description "
                "WHERE NOT EXISTS (SELECT 1 FROM procurement_managers WHERE name = :name)"
            ).bindparams(name=proc_name, description=proc_desc)
        )

    # 3. Ensure canonical SourceOfFund entries exist
    for sof_name in (
        "CAPEX (OH-35)",
        "REVEX (OH-31)",
        "Student Welfare (SW)",
        "SEED Grant",
        "Hostel Fund",
        "PMRF",
        "R&C Project",
    ):
        op.execute(
            sa.text(
                "INSERT INTO source_of_funds (name, is_active, created_at) "
                "SELECT :name, true, NOW() WHERE NOT EXISTS (SELECT 1 FROM source_of_funds WHERE name = :name)"
            ).bindparams(name=sof_name)
        )

    # 4. Correct GeM Category 1 & 2 boundary to Rs. 2,00,000 (preserving IDs)
    op.execute(
        sa.text(
            "UPDATE purchase_categories SET title = 'GeM: Upto Rs. 2,00,000', max_amount = 200000 "
            "WHERE procurement_id = (SELECT id FROM procurement_managers WHERE name = 'GeM' LIMIT 1) "
            "AND min_amount = 1 AND max_amount = 100000"
        )
    )
    op.execute(
        sa.text(
            "UPDATE purchase_categories SET title = 'GeM: Rs. 2,00,001 to Rs. 10,00,000', min_amount = 200001 "
            "WHERE procurement_id = (SELECT id FROM procurement_managers WHERE name = 'GeM' LIMIT 1) "
            "AND min_amount = 100001 AND max_amount = 1000000"
        )
    )


def downgrade() -> None:
    # Non-destructive downgrade: revert GeM boundary only
    op.execute(
        sa.text(
            "UPDATE purchase_categories SET title = 'GeM: Upto Rs. 1,00,000', max_amount = 100000 "
            "WHERE procurement_id = (SELECT id FROM procurement_managers WHERE name = 'GeM' LIMIT 1) "
            "AND min_amount = 1 AND max_amount = 200000"
        )
    )
    op.execute(
        sa.text(
            "UPDATE purchase_categories SET title = 'GeM: Rs. 1,00,001 to Rs. 10,00,000', min_amount = 100001 "
            "WHERE procurement_id = (SELECT id FROM procurement_managers WHERE name = 'GeM' LIMIT 1) "
            "AND min_amount = 200001 AND max_amount = 1000000"
        )
    )
