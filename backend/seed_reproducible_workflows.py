"""Idempotent, sanitized workflow configuration seed for reproducible teammate & CI setups.

Configures the Academic CSE CAPEX GeM Administrative Approval rules:
- GeM Upto Rs. 2,00,000: HOD only
- GeM Rs. 2,00,001 to Rs. 10,00,000 (CAPEX (OH-35) & default): HOD -> ADPD -> Dean P&D -> Director

No credentials, user CSVs, private records, or signed documents are included.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import and_, select  # noqa: E402

from app.core.database import AsyncSessionLocal  # noqa: E402
from app.models.administrative_approval import AdministrativeApprovalWorkflow  # noqa: E402
from app.models.budget import FundOwnership, ProcurementManager, PurchaseCategory, SourceOfFund  # noqa: E402
from app.models.user import RoleManager  # noqa: E402
from app.services.workflow_engine import record_workflow_config_audit  # noqa: E402


async def apply_reproducible_workflows() -> None:
    async with AsyncSessionLocal() as db:
        roles = {
            r.value: r
            for r in (await db.execute(select(RoleManager))).scalars().all()
        }
        gem = (
            await db.execute(select(ProcurementManager).where(ProcurementManager.name == "GeM"))
        ).scalar_one_or_none()
        if not gem:
            print("GeM procurement method not found; skipping workflow seed.")
            return

        # Ensure CAPEX (OH-35) SourceOfFund & FundOwnership exist
        capex_sof = (
            await db.execute(select(SourceOfFund).where(SourceOfFund.name == "CAPEX (OH-35)"))
        ).scalar_one_or_none()
        if not capex_sof:
            capex_sof = SourceOfFund(name="CAPEX (OH-35)", is_active=True)
            db.add(capex_sof)
            await db.flush()

        for auth_key, is_aa in (("dean_pd", True), ("dean_budget", False)):
            fo = (
                await db.execute(
                    select(FundOwnership).where(
                        and_(
                            FundOwnership.authority_key == auth_key,
                            FundOwnership.source_of_fund_id == capex_sof.id,
                            FundOwnership.department_id.is_(None),
                        )
                    )
                )
            ).scalar_one_or_none()
            if not fo:
                db.add(
                    FundOwnership(
                        authority_key=auth_key,
                        source_of_fund_id=capex_sof.id,
                        department_id=None,
                        can_allocate=True,
                        can_reallocate=True,
                        is_aa_authority=is_aa,
                        is_active=True,
                    )
                )

        # Align GeM slab 1 & slab 2 boundaries (Upto Rs. 2,00,000 / 2,00,001 to 10,00,000)
        cats = (
            await db.execute(
                select(PurchaseCategory)
                .where(PurchaseCategory.procurement_id == gem.id)
                .order_by(PurchaseCategory.min_amount)
            )
        ).scalars().all()
        cat1 = cats[0] if len(cats) >= 1 else None
        cat2 = cats[1] if len(cats) >= 2 else None
        if cat1 and cat1.max_amount == 100000:
            cat1.max_amount = 200000
            cat1.title = "GeM: Upto Rs. 2,00,000"
        if cat2 and cat2.min_amount == 100001:
            cat2.min_amount = 200001
            cat2.title = "GeM: Rs. 2,00,001 to Rs. 10,00,000"

        # 1. GeM <= 2L: HOD only
        if cat1 and "hod" in roles:
            for ptype in ("research", "others"):
                rows = (
                    await db.execute(
                        select(AdministrativeApprovalWorkflow).where(
                            and_(
                                AdministrativeApprovalWorkflow.procurement_id == gem.id,
                                AdministrativeApprovalWorkflow.category_id == cat1.id,
                                AdministrativeApprovalWorkflow.purchase_type == ptype,
                                AdministrativeApprovalWorkflow.source_of_fund_id.is_(None),
                            )
                        ).order_by(AdministrativeApprovalWorkflow.step_order)
                    )
                ).scalars().all()
                for row in rows:
                    row.is_enabled = row.step_order == 1 or (row.user_group or "").lower() == "hod"

        # 2. GeM 2L-10L (CAPEX (OH-35) & default others): HOD -> ADPD -> Dean P&D -> Director
        if cat2 and all(k in roles for k in ("hod", "adpd", "dean_pd", "director")):
            desired_steps = [
                (1, roles["hod"].id, "HOD"),
                (2, roles["adpd"].id, "Associate Dean P&D"),
                (3, roles["dean_pd"].id, "Dean P&D"),
                (4, roles["director"].id, "Director"),
            ]
            for sof_id in (None, capex_sof.id):
                existing = (
                    await db.execute(
                        select(AdministrativeApprovalWorkflow).where(
                            and_(
                                AdministrativeApprovalWorkflow.procurement_id == gem.id,
                                AdministrativeApprovalWorkflow.category_id == cat2.id,
                                AdministrativeApprovalWorkflow.purchase_type == "others",
                                AdministrativeApprovalWorkflow.source_of_fund_id == sof_id,
                            )
                        )
                    )
                ).scalars().all()
                for row in existing:
                    await db.delete(row)
                await db.flush()
                for order, rid, label in desired_steps:
                    db.add(
                        AdministrativeApprovalWorkflow(
                            category_id=cat2.id,
                            procurement_id=gem.id,
                            purchase_type="others",
                            source_of_fund_id=sof_id,
                            step_order=order,
                            role_id=rid,
                            user_group=label,
                            is_enabled=True,
                        )
                    )

            await record_workflow_config_audit(
                db,
                workflow_type="aa",
                module_key="administrative_approval",
                action="publish",
                changed_by_id=None,
                details={
                    "source": "seed_reproducible_workflows",
                    "gem_cat1": "HOD",
                    "gem_cat2_capex": [s[2] for s in desired_steps],
                },
            )

        await db.commit()
        from workflow_snapshot_sync import import_published_snapshots
        snap_res = await import_published_snapshots(db, overwrite_existing=False)
        print(f"✓ Reproducible Academic GeM AA workflows applied (snapshot sync: {snap_res['imported_count']} imported, {snap_res['skipped_in_sync']} in sync, {len(snap_res['preserved_conflicts'])} preserved).")


if __name__ == "__main__":
    asyncio.run(apply_reproducible_workflows())
