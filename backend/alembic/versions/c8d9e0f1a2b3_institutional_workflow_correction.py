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
    # 1. Ensure distinct institutional roles exist
    for role_name in ("Dean R&C", "Dean SW", "Registrar"):
        op.execute(
            sa.text(
                "INSERT INTO role_managers (name) "
                "SELECT :name WHERE NOT EXISTS (SELECT 1 FROM role_managers WHERE name = :name)"
            ).bindparams(name=role_name)
        )

    # 2. Ensure all 8 procurement modes exist independently
    for proc_name in ("LPC", "Nomination", "Global Tender Enquiry"):
        op.execute(
            sa.text(
                "INSERT INTO procurement_managers (name, is_active, created_at) "
                "SELECT :name, true, NOW() WHERE NOT EXISTS (SELECT 1 FROM procurement_managers WHERE name = :name)"
            ).bindparams(name=proc_name)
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
