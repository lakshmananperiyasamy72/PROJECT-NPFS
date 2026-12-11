"""Standardize institutional file number codes and separate purchase classification from source of fund.

Revision ID: d4e5f6a7b8c9
Revises: c2e4f6a8b0d2
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa


revision = "d4e5f6a7b8c9"
down_revision = "c2e4f6a8b0d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    sof_cols = {c["name"] for c in inspector.get_columns("source_of_funds")}
    if "code" not in sof_cols:
        op.add_column("source_of_funds", sa.Column("code", sa.String(length=32), nullable=True))

    bm_cols = {c["name"] for c in inspector.get_columns("budget_master")}
    if "purchase_classification" not in bm_cols:
        op.add_column("budget_master", sa.Column("purchase_classification", sa.String(length=64), nullable=True))

    aa_cols = {c["name"] for c in inspector.get_columns("administrative_approvals")}
    if "purchase_classification" not in aa_cols:
        op.add_column("administrative_approvals", sa.Column("purchase_classification", sa.String(length=64), nullable=True))

    # 1. Populate canonical file-number codes on SourceOfFund
    code_map = (
        ("CAPEX (OH-35)", "CAPEX"),
        ("CAPEX", "CAPEX"),
        ("REVEX (OH-31)", "REVEX"),
        ("REVEX", "REVEX"),
        ("OPEX", "OPEX"),
        ("IRG", "IRG"),
        ("R&C", "R&C"),
        ("R&C Project", "R&C"),
        ("Student Welfare (SW)", "SW"),
        ("STUDENT-WELFARE", "SW"),
        ("SEED Grant", "SEED"),
        ("Hostel Fund", "HOSTEL"),
        ("PMRF", "PMRF"),
    )
    for fund_name, code in code_map:
        op.execute(
            sa.text(
                "UPDATE source_of_funds SET code = :code "
                "WHERE LOWER(name) = LOWER(:name) AND (code IS NULL OR code = '')"
            ).bindparams(name=fund_name, code=code)
        )

    # 2. Deactivate synthetic 'ADMINISTRATIVE' classification from active new-fund selection
    op.execute(
        sa.text("UPDATE source_of_funds SET is_active = false WHERE LOWER(name) = 'administrative'")
    )

    # 3. Preserve historical file_no values while backfilling purchase_classification metadata
    op.execute(
        sa.text(
            "UPDATE budget_master SET purchase_classification = 'Administrative' "
            "WHERE LOWER(source_of_fund) = 'administrative' AND purchase_classification IS NULL"
        )
    )

    # 4. Grant Registrar classification-scoped access on institutional funds (CAPEX, REVEX, OPEX, IRG)
    for fund_name in ("CAPEX (OH-35)", "REVEX (OH-31)", "OPEX", "IRG"):
        sof_id = bind.execute(
            sa.text("SELECT id FROM source_of_funds WHERE LOWER(name) = LOWER(:name) LIMIT 1"),
            {"name": fund_name},
        ).scalar()
        if sof_id is not None:
            existing_fo = bind.execute(
                sa.text(
                    "SELECT id FROM fund_ownerships "
                    "WHERE authority_key = 'registrar' AND source_of_fund_id = :sof_id AND department_id IS NULL LIMIT 1"
                ),
                {"sof_id": sof_id},
            ).scalar()
            if existing_fo is None:
                bind.execute(
                    sa.text(
                        "INSERT INTO fund_ownerships "
                        "(authority_key, source_of_fund_id, department_id, can_allocate, can_reallocate, is_aa_authority, is_active) "
                        "VALUES ('registrar', :sof_id, NULL, true, false, true, true)"
                    ),
                    {"sof_id": sof_id},
                )

    # 5. Enforce case-insensitive unique index on budget_master.file_no when no historical duplicates exist
    dup_exists = bind.execute(
        sa.text(
            "SELECT 1 FROM budget_master GROUP BY UPPER(file_no) HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).scalar()
    bm_indexes = {idx["name"] for idx in inspector.get_indexes("budget_master")}
    if not dup_exists and "ix_budget_master_file_no_upper" not in bm_indexes:
        op.execute(
            sa.text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_budget_master_file_no_upper "
                "ON budget_master (UPPER(file_no))"
            )
        )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS ix_budget_master_file_no_upper"))
    op.execute(sa.text("UPDATE source_of_funds SET is_active = true WHERE LOWER(name) = 'administrative'"))
    op.drop_column("administrative_approvals", "purchase_classification")
    op.drop_column("budget_master", "purchase_classification")
    op.drop_column("source_of_funds", "code")
