"""Tests for portable workflow snapshot export, diff, idempotent import, and Above-30L boundary."""
import json
from pathlib import Path

import pytest
from sqlalchemy import and_, select

from app.models.administrative_approval import AdministrativeApprovalWorkflow
from app.models.budget import ProcurementManager, PurchaseCategory, SourceOfFund
from app.models.user import RoleManager
from app.services.workflow_engine import resolve_aa_workflow_from_db, resolve_purchase_category
from tests.conftest import TestSessionLocal, ensure_test_schema
from workflow_snapshot_sync import compute_snapshot_diff, export_aa_rule_to_snapshot, import_published_snapshots


@pytest.mark.asyncio
async def test_snapshot_export_import_idempotency_and_above_30l_boundary(tmp_path: Path):
    await ensure_test_schema()
    snap_file = tmp_path / "published_workflows.json"

    async with TestSessionLocal() as db:
        roles = {r.value: r for r in (await db.execute(select(RoleManager))).scalars().all()}
        gem = (await db.execute(select(ProcurementManager).where(ProcurementManager.name == "GeM"))).scalar_one_or_none()
        if not gem:
            gem = ProcurementManager(name="GeM", description="GeM")
            db.add(gem)
            await db.flush()

        capex = (await db.execute(select(SourceOfFund).where(SourceOfFund.name == "CAPEX (OH-35)"))).scalar_one_or_none()
        if not capex:
            capex = SourceOfFund(name="CAPEX (OH-35)", is_active=True)
            db.add(capex)
            await db.flush()

        # Ensure strict Above Rs. 30,00,000 category (3000001..999999999)
        above_30 = (
            await db.execute(
                select(PurchaseCategory).where(
                    and_(
                        PurchaseCategory.procurement_id == gem.id,
                        PurchaseCategory.min_amount == 3000001,
                        PurchaseCategory.max_amount == 999999999,
                    )
                )
            )
        ).scalar_one_or_none()
        if not above_30:
            above_30 = PurchaseCategory(
                title="GeM: Above Rs. 30,00,000",
                procurement_id=gem.id,
                min_amount=3000001,
                max_amount=999999999,
                is_active=True,
            )
            db.add(above_30)
            await db.flush()

        # Seed rule on source DB: HOD -> ADPD -> Dean P&D -> Director
        existing = (
            await db.execute(
                select(AdministrativeApprovalWorkflow).where(
                    and_(
                        AdministrativeApprovalWorkflow.procurement_id == gem.id,
                        AdministrativeApprovalWorkflow.category_id == above_30.id,
                        AdministrativeApprovalWorkflow.purchase_type == "others",
                        AdministrativeApprovalWorkflow.source_of_fund_id == capex.id,
                    )
                )
            )
        ).scalars().all()
        for row in existing:
            await db.delete(row)
        await db.flush()

        for order, rv, label in [
            (1, "hod", "HOD"),
            (2, "adpd", "Associate Dean P&D"),
            (3, "dean_pd", "Dean P&D"),
            (4, "director", "Director"),
        ]:
            db.add(
                AdministrativeApprovalWorkflow(
                    category_id=above_30.id,
                    procurement_id=gem.id,
                    purchase_type="others",
                    source_of_fund_id=capex.id,
                    step_order=order,
                    role_id=roles[rv].id,
                    user_group=label,
                    is_enabled=True,
                )
            )
        await db.commit()

        # Export snapshot
        exported = await export_aa_rule_to_snapshot(
            db,
            category_id=above_30.id,
            procurement_id=gem.id,
            purchase_type="others",
            source_of_fund_id=capex.id,
            version=1,
            published_by_label="admin",
            snapshot_path=snap_file,
        )
        assert exported.exists()
        payload = json.loads(exported.read_text(encoding="utf-8"))
        assert len(payload["aa_rules"]) == 1
        assert [s["role_value"] for s in payload["aa_rules"][0]["steps"]] == ["hod", "adpd", "dean_pd", "director"]

        # Boundary checks: 30,00,000 must NOT match Above 30L; 30,00,001 MUST match Above 30L
        cat_at_30l = await resolve_purchase_category(db, gem.id, 3000000.0)
        cat_above_30l = await resolve_purchase_category(db, gem.id, 3000001.0)
        assert cat_at_30l is None or cat_at_30l.id != above_30.id
        assert cat_above_30l is not None and cat_above_30l.id == above_30.id

        # Simulate clean teammate DB by deleting this scope's rows, then importing
        for row in (
            await db.execute(
                select(AdministrativeApprovalWorkflow).where(
                    and_(
                        AdministrativeApprovalWorkflow.procurement_id == gem.id,
                        AdministrativeApprovalWorkflow.category_id == above_30.id,
                        AdministrativeApprovalWorkflow.purchase_type == "others",
                        AdministrativeApprovalWorkflow.source_of_fund_id == capex.id,
                    )
                )
            )
        ).scalars().all():
            await db.delete(row)
        await db.commit()

        diff_before = await compute_snapshot_diff(db, snapshot_path=snap_file)
        assert diff_before[0]["status"] == "missing_in_db"

        res1 = await import_published_snapshots(db, snapshot_path=snap_file, overwrite_existing=False)
        assert res1["imported_count"] == 1

        # Re-run setup -> idempotent, zero duplicates
        res2 = await import_published_snapshots(db, snapshot_path=snap_file, overwrite_existing=False)
        assert res2["imported_count"] == 0 and res2["skipped_in_sync"] == 1

        # Local client-admin edit survives re-import with overwrite_existing=False
        local_rows = (
            await db.execute(
                select(AdministrativeApprovalWorkflow).where(
                    and_(
                        AdministrativeApprovalWorkflow.procurement_id == gem.id,
                        AdministrativeApprovalWorkflow.category_id == above_30.id,
                        AdministrativeApprovalWorkflow.purchase_type == "others",
                        AdministrativeApprovalWorkflow.source_of_fund_id == capex.id,
                    )
                ).order_by(AdministrativeApprovalWorkflow.step_order)
            )
        ).scalars().all()
        local_rows[1].is_enabled = False
        await db.commit()

        res3 = await import_published_snapshots(db, snapshot_path=snap_file, overwrite_existing=False)
        assert res3["imported_count"] == 0 and len(res3["preserved_conflicts"]) == 1
        diff_after = await compute_snapshot_diff(db, snapshot_path=snap_file)
        assert diff_after[0]["status"] == "local_differs"
