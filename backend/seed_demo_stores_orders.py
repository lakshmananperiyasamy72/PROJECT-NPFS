"""Idempotent seed script for 15 synthetic FY 2026-27 PRs for the Stores Received Orders demo."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.database import AsyncSessionLocal
from app.models.administrative_approval import AdministrativeApproval, AdministrativeApprovalHistory
from app.models.budget import (
    BudgetMaster,
    FinancialYear,
    PhaseManager,
    ProcurementManager,
    PurchaseCategory,
)
from app.models.purchase_request import (
    AssignmentStatus,
    PurchaseRequest,
    PurchaseRequestAssignment,
    PurchaseRequestFlow,
    PurchaseRequestHistory,
    PurchaseRequestItem,
    RequestStatus,
)
from app.models.user import Department, User
from app.routers.admin import _next_budget_file_no

STORES_DEMO_ITEMS = [
    # 5 files awaiting Dean P&D approval (Phase 1, Step 3)
    {"key": "DEMO-STORES-2627-01", "dept_code": "CSE", "item_name": "Lab Computers", "fund": "CAPEX", "cat": "computer", "course": "CS401", "qty": 5, "unit_cost": 100000.0, "amount": 500000.0, "stage": "dean_pending"},
    {"key": "DEMO-STORES-2627-02", "dept_code": "CSE", "item_name": "Laser Printers", "fund": "CAPEX", "cat": "computer", "course": "CS402", "qty": 3, "unit_cost": 50000.0, "amount": 150000.0, "stage": "dean_pending"},
    {"key": "DEMO-STORES-2627-03", "dept_code": "CSE", "item_name": "Network Servers", "fund": "CAPEX", "cat": "computer", "course": "CS501", "qty": 2, "unit_cost": 400000.0, "amount": 800000.0, "stage": "dean_pending"},
    {"key": "DEMO-STORES-2627-04", "dept_code": "ECE", "item_name": "Digital Oscilloscopes", "fund": "CAPEX", "cat": "equipment", "course": "EC301", "qty": 2, "unit_cost": 175000.0, "amount": 350000.0, "stage": "dean_pending"},
    {"key": "DEMO-STORES-2627-05", "dept_code": "ECE", "item_name": "Signal Generators", "fund": "CAPEX", "cat": "equipment", "course": "EC302", "qty": 2, "unit_cost": 125000.0, "amount": 250000.0, "stage": "dean_pending"},
    # 4 files awaiting Superintendent DA assignment at Tendering Step 1
    {"key": "DEMO-STORES-2627-06", "dept_code": "EEE", "item_name": "Power Analyzers", "fund": "CAPEX", "cat": "equipment", "course": "EE301", "qty": 2, "unit_cost": 200000.0, "amount": 400000.0, "stage": "tendering_step1"},
    {"key": "DEMO-STORES-2627-07", "dept_code": "MECH", "item_name": "CNC Components", "fund": "CAPEX", "cat": "equipment", "course": "ME401", "qty": 2, "unit_cost": 400000.0, "amount": 800000.0, "stage": "tendering_step1"},
    {"key": "DEMO-STORES-2627-08", "dept_code": "CIVIL", "item_name": "Survey Equipment", "fund": "CAPEX", "cat": "equipment", "course": "CE301", "qty": 2, "unit_cost": 150000.0, "amount": 300000.0, "stage": "tendering_step1"},
    {"key": "DEMO-STORES-2627-09", "dept_code": "CHL", "item_name": "Laboratory Chemicals", "fund": "REVEX", "cat": "consumables", "course": "CL201", "qty": 1, "unit_cost": 150000.0, "amount": 150000.0, "stage": "tendering_step1"},
    # 3 files assigned to Dealing Assistants at Tendering Step 2
    {"key": "DEMO-STORES-2627-10", "dept_code": "ICE", "item_name": "Industrial Sensors", "fund": "CAPEX", "cat": "equipment", "course": "IC301", "qty": 5, "unit_cost": 55000.0, "amount": 275000.0, "stage": "tendering_step2"},
    {"key": "DEMO-STORES-2627-11", "dept_code": "ARCH", "item_name": "Plotters", "fund": "CAPEX", "cat": "equipment", "course": "AR301", "qty": 2, "unit_cost": 150000.0, "amount": 300000.0, "stage": "tendering_step2"},
    {"key": "DEMO-STORES-2627-12", "dept_code": "PROD", "item_name": "Workshop Equipment", "fund": "CAPEX", "cat": "equipment", "course": "PR301", "qty": 2, "unit_cost": 225000.0, "amount": 450000.0, "stage": "tendering_step2"},
    # 3 files awaiting Superintendent tender verification at Tendering Step 3
    {"key": "DEMO-STORES-2627-13", "dept_code": "CSE", "item_name": "Network Switches", "fund": "CAPEX", "cat": "computer", "course": "CS502", "qty": 4, "unit_cost": 50000.0, "amount": 200000.0, "stage": "tendering_step3"},
    {"key": "DEMO-STORES-2627-14", "dept_code": "ECE", "item_name": "FPGA Development Kits", "fund": "CAPEX", "cat": "equipment", "course": "EC401", "qty": 3, "unit_cost": 100000.0, "amount": 300000.0, "stage": "tendering_step3"},
    {"key": "DEMO-STORES-2627-15", "dept_code": "MECH", "item_name": "Testing Equipment", "fund": "CAPEX", "cat": "equipment", "course": "ME402", "qty": 2, "unit_cost": 300000.0, "amount": 600000.0, "stage": "tendering_step3"},
]


def _pick_category_id(cats: list[PurchaseCategory], proc_id: int, amount: float) -> int:
    for c in cats:
        if c.procurement_id == proc_id and c.min_amount <= amount <= c.max_amount:
            return c.id
    for c in cats:
        if c.min_amount <= amount <= c.max_amount:
            return c.id
    return cats[0].id


async def seed_demo_stores_orders() -> dict:
    created: list[dict] = []
    skipped: list[str] = []

    async with AsyncSessionLocal() as db:
        fy_26_27 = (
            await db.execute(select(FinancialYear).where(FinancialYear.label == "2026-27"))
        ).scalar_one_or_none()
        if not fy_26_27:
            fy_26_27 = (
                await db.execute(select(FinancialYear).where(FinancialYear.is_active == True))
            ).scalar_one()

        depts = {
            d.short_code.upper(): d
            for d in (await db.execute(select(Department))).scalars().all()
            if d.short_code
        }
        procs = {
            p.name.lower(): p
            for p in (await db.execute(select(ProcurementManager).order_by(ProcurementManager.id))).scalars().all()
        }
        proc_gem = procs.get("gem") or next(iter(procs.values()))
        cats = list((await db.execute(select(PurchaseCategory).order_by(PurchaseCategory.id))).scalars().all())
        phases = {
            p.phase_name: p
            for p in (await db.execute(select(PhaseManager).order_by(PhaseManager.id))).scalars().all()
        }
        phase_indent = phases["Indent and Detailed Tech Specification"]
        phase_tendering = phases["Tendering"]

        users_res = await db.execute(select(User).options(selectinload(User.role)))
        all_users = list(users_res.scalars().all())
        by_email = {u.email: u for u in all_users}

        default_initiator = by_email.get("faculty.cse@nitt.edu") or next(
            (u for u in all_users if u.role and u.role.value == "purchase_initiator"), all_users[0]
        )
        default_hod = by_email.get("hod.cse@nitt.edu") or next(
            (u for u in all_users if u.role and u.role.value == "hod"), default_initiator
        )
        sp_user = by_email.get("sp.stores@nitt.edu") or next(
            (u for u in all_users if u.role and u.role.value == "superintendent"), default_initiator
        )
        da_user = by_email.get("da.stores@nitt.edu") or next(
            (u for u in all_users if u.role and u.role.value == "dealing_assistant"), default_initiator
        )
        dean_user = by_email.get("dean.pd@nitt.edu") or by_email.get("dean.budget@nitt.edu") or next(
            (u for u in all_users if u.role and u.role.value == "dean_pd"), default_initiator
        )

        def _dept_initiator(dept_id: int) -> User:
            for u in all_users:
                if u.department_id == dept_id and u.role and u.role.value in ("faculty", "purchase_initiator"):
                    return u
            for u in all_users:
                if u.department_id == dept_id:
                    return u
            return default_initiator

        def _dept_hod(dept_id: int) -> User:
            for u in all_users:
                if u.department_id == dept_id and u.role and u.role.value == "hod":
                    return u
            return default_hod

        base_ts = datetime(2026, 6, 1, 10, 0, 0)

        for idx, spec in enumerate(STORES_DEMO_ITEMS, start=1):
            dept = depts.get(spec["dept_code"].upper())
            if not dept:
                raise RuntimeError(f"Department {spec['dept_code']} not found")

            existing_bm = (
                await db.execute(
                    select(BudgetMaster).where(
                        BudgetMaster.financial_year_id == fy_26_27.id,
                        BudgetMaster.project_code == spec["key"],
                    )
                )
            ).scalar_one_or_none()
            if existing_bm:
                skipped.append(existing_bm.file_no)
                continue

            initiator = _dept_initiator(dept.id)
            hod = _dept_hod(dept.id)
            amount = float(spec["amount"])
            stage = spec["stage"]

            file_no, _, _ = await _next_budget_file_no(
                db,
                department_id=dept.id,
                source_of_fund=spec["fund"],
                financial_year_id=fy_26_27.id,
                is_temp=False,
                lock=True,
            )

            bm = BudgetMaster(
                department_id=dept.id,
                financial_year_id=fy_26_27.id,
                source_of_fund=spec["fund"],
                item_name=spec["item_name"],
                category=spec["cat"],
                course_code=spec["course"],
                unit_cost=float(spec["unit_cost"]),
                quantity=int(spec["qty"]),
                total_allocation=amount,
                file_no=file_no,
                is_revision=False,
                committed_amount=amount,
                utilized_amount=0.0,
                project_code=spec["key"],
                principal_investigator=initiator.name,
                allocated_initiator_id=initiator.id,
                expert1_id=initiator.id,
                expert2_id=hod.id,
                director_faculty_id=sp_user.id,
                remarks=f"[DEMO DATA] Stores Received Orders ({stage})",
            )
            db.add(bm)
            await db.flush()

            aa = AdministrativeApproval(
                aa_number=f"AA/{fy_26_27.label}/{dept.short_code}/TMP-{bm.id}",
                budget_file_id=bm.id,
                pi_id=initiator.id,
                quantity=int(spec["qty"]),
                item_description=spec["item_name"],
                gst_rate=18.0,
                mode_of_procurement="GeM",
                justification="[DEMO DATA] Departmental procurement for Stores Received Orders review",
                gst_amount=round(amount * 18.0 / 118.0, 2),
                total_cost=amount,
                status="Administrative Approval Granted",
                pending_with=None,
                approved_at=base_ts + timedelta(days=idx),
            )
            db.add(aa)
            await db.flush()
            aa.aa_number = f"AA/{fy_26_27.label}/{dept.short_code}/{aa.id:03d}"

            db.add(
                AdministrativeApprovalHistory(
                    approval_id=aa.id,
                    approver_role="HOD",
                    approver_id=hod.id,
                    status="Approved",
                    remarks="[DEMO DATA] Administrative approval granted",
                    acted_at=base_ts + timedelta(days=idx, hours=1),
                )
            )

            pr = PurchaseRequest(
                category_id=_pick_category_id(cats, proc_gem.id, amount),
                financial_year_id=fy_26_27.id,
                initiator_id=initiator.id,
                procurement_id=proc_gem.id,
                purchase_type="others",
                amount=amount,
                current_status=RequestStatus.IN_PROGRESS,
                icr_number=f"ICR/S&P/{fy_26_27.label}/{dept.short_code}/TMP-{bm.id}",
                administrative_approval_id=aa.id,
                faculty1_id=initiator.id,
                faculty2_id=hod.id,
                faculty3_id=sp_user.id,
                tender_scheduling_done=(stage == "tendering_step3"),
            )
            db.add(pr)
            await db.flush()
            pr.icr_number = f"ICR/S&P/{fy_26_27.label}/{dept.short_code}/{pr.id}"

            db.add(
                PurchaseRequestItem(
                    purchase_request_id=pr.id,
                    budget_file_id=bm.id,
                    item_description=spec["item_name"],
                    quantity=int(spec["qty"]),
                    estimated_total=amount,
                    requirement_type="permanent",
                    availability="no",
                    site_readiness=True,
                )
            )

            t0 = base_ts + timedelta(days=idx, hours=2)
            # Step 1 & 2 history (all 15 files have passed PI submit and HOD verify)
            db.add(
                PurchaseRequestHistory(
                    purchase_request_id=pr.id,
                    current_approver_id=initiator.id,
                    status="Submitted",
                    remarks="[DEMO DATA] Purchase indent submitted",
                    acted_at=t0,
                )
            )
            db.add(
                PurchaseRequestHistory(
                    purchase_request_id=pr.id,
                    current_approver_id=hod.id,
                    status="Verified",
                    remarks="[DEMO DATA] HOD verified purchase indent",
                    acted_at=t0 + timedelta(hours=2),
                )
            )

            if stage == "dean_pending":
                db.add(
                    PurchaseRequestFlow(
                        purchase_request_id=pr.id,
                        phase_id=phase_indent.id,
                        step_order=3,
                    )
                )
            else:
                db.add(
                    PurchaseRequestHistory(
                        purchase_request_id=pr.id,
                        current_approver_id=dean_user.id,
                        status="Approved",
                        remarks="[DEMO DATA] Dean P&D approved purchase indent",
                        acted_at=t0 + timedelta(hours=4),
                    )
                )

                if stage == "tendering_step1":
                    db.add(
                        PurchaseRequestFlow(
                            purchase_request_id=pr.id,
                            phase_id=phase_tendering.id,
                            step_order=1,
                        )
                    )
                else:
                    db.add(
                        PurchaseRequestAssignment(
                            purchase_request_id=pr.id,
                            assigned_by_id=sp_user.id,
                            assigned_da_id=da_user.id,
                            status=AssignmentStatus.PENDING,
                        )
                    )
                    db.add(
                        PurchaseRequestHistory(
                            purchase_request_id=pr.id,
                            current_approver_id=sp_user.id,
                            status=f"Assigned to {da_user.name}",
                            remarks=f"[DEMO DATA] Assigned Dealing Assistant: {da_user.name}",
                            acted_at=t0 + timedelta(hours=6),
                        )
                    )

                    if stage == "tendering_step2":
                        db.add(
                            PurchaseRequestFlow(
                                purchase_request_id=pr.id,
                                phase_id=phase_tendering.id,
                                step_order=2,
                            )
                        )
                    elif stage == "tendering_step3":
                        db.add(
                            PurchaseRequestHistory(
                                purchase_request_id=pr.id,
                                current_approver_id=da_user.id,
                                status="Tender Scheduled",
                                remarks="[DEMO DATA] Tender scheduled — Awaiting SP Review.",
                                acted_at=t0 + timedelta(hours=8),
                            )
                        )
                        db.add(
                            PurchaseRequestHistory(
                                purchase_request_id=pr.id,
                                current_approver_id=da_user.id,
                                status="Forwarded",
                                remarks="[DEMO DATA] Forwarded to Superintendent for verification",
                                acted_at=t0 + timedelta(hours=9),
                            )
                        )
                        db.add(
                            PurchaseRequestFlow(
                                purchase_request_id=pr.id,
                                phase_id=phase_tendering.id,
                                step_order=3,
                            )
                        )

            created.append(
                {
                    "pr_id": pr.id,
                    "icr_number": pr.icr_number,
                    "aa_number": aa.aa_number,
                    "file_no": file_no,
                    "dept": dept.short_code,
                    "item": spec["item_name"],
                    "amount": amount,
                    "stage": stage,
                }
            )

        await db.commit()

    return {
        "created_count": len(created),
        "skipped_count": len(skipped),
        "created": created,
        "skipped": skipped,
    }


if __name__ == "__main__":
    import json
    res = asyncio.run(seed_demo_stores_orders())
    print(json.dumps(res, indent=2))
