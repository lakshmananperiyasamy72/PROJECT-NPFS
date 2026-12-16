"""Idempotent seed script for 12 eligible FY 2025-26 demo budget files for re-allocation to FY 2026-27."""
from __future__ import annotations

import asyncio
from datetime import date, datetime
from typing import Optional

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
from app.models.inventory import Delivery, DeliveryItem, DeliveryStatus
from app.models.purchase_request import (
    PurchaseOrder,
    PurchaseRequest,
    PurchaseRequestFlow,
    PurchaseRequestItem,
    RequestStatus,
)
from app.models.user import Department, RoleManager, User
from app.routers.admin import _next_budget_file_no
from app.services.reallocation_service import list_reallocation_candidates

DEMO_ITEMS = [
    {
        "key": "REALLOC-2526-01",
        "dept_code": "CSE",
        "item_name": "Lab Computers",
        "source_of_fund": "CAPEX",
        "category": "computer",
        "course_code": "CS401",
        "unit_cost": 100000.0,
        "quantity": 5,
        "total_allocation": 500000.0,
        "case": "unused",
    },
    {
        "key": "REALLOC-2526-02",
        "dept_code": "CSE",
        "item_name": "Laser Printers",
        "source_of_fund": "CAPEX",
        "category": "computer",
        "course_code": "CS402",
        "unit_cost": 40000.0,
        "quantity": 3,
        "total_allocation": 120000.0,
        "case": "partially_utilized",
        "utilized_amount": 40000.0,
    },
    {
        "key": "REALLOC-2526-03",
        "dept_code": "CSE",
        "item_name": "Software Licenses",
        "source_of_fund": "REVEX",
        "category": "software",
        "course_code": "CS403",
        "unit_cost": 200000.0,
        "quantity": 1,
        "total_allocation": 200000.0,
        "case": "aa_pending",
    },
    {
        "key": "REALLOC-2526-04",
        "dept_code": "ECE",
        "item_name": "Digital Oscilloscopes",
        "source_of_fund": "CAPEX",
        "category": "equipment",
        "course_code": "EC301",
        "unit_cost": 175000.0,
        "quantity": 2,
        "total_allocation": 350000.0,
        "case": "indent_pending",
    },
    {
        "key": "REALLOC-2526-05",
        "dept_code": "ECE",
        "item_name": "Signal Generators",
        "source_of_fund": "CAPEX",
        "category": "equipment",
        "course_code": "EC302",
        "unit_cost": 125000.0,
        "quantity": 2,
        "total_allocation": 250000.0,
        "case": "tendering_pending",
    },
    {
        "key": "REALLOC-2526-06",
        "dept_code": "EEE",
        "item_name": "Power Analyzers",
        "source_of_fund": "CAPEX",
        "category": "equipment",
        "course_code": "EE301",
        "unit_cost": 200000.0,
        "quantity": 2,
        "total_allocation": 400000.0,
        "case": "tech_eval_pending",
    },
    {
        "key": "REALLOC-2526-07",
        "dept_code": "MECH",
        "item_name": "CNC Components",
        "source_of_fund": "CAPEX",
        "category": "equipment",
        "course_code": "ME401",
        "unit_cost": 400000.0,
        "quantity": 2,
        "total_allocation": 800000.0,
        "case": "fin_sanction_pending",
    },
    {
        "key": "REALLOC-2526-08",
        "dept_code": "CIVIL",
        "item_name": "Survey Equipment",
        "source_of_fund": "CAPEX",
        "category": "equipment",
        "course_code": "CE301",
        "unit_cost": 150000.0,
        "quantity": 2,
        "total_allocation": 300000.0,
        "case": "delivery_pending",
    },
    {
        "key": "REALLOC-2526-09",
        "dept_code": "CHL",
        "item_name": "Laboratory Chemicals",
        "source_of_fund": "REVEX",
        "category": "consumables",
        "course_code": "CL201",
        "unit_cost": 150000.0,
        "quantity": 1,
        "total_allocation": 150000.0,
        "case": "bill_passing_pending",
    },
    {
        "key": "REALLOC-2526-10",
        "dept_code": "ICE",
        "item_name": "Industrial Sensors",
        "source_of_fund": "CAPEX",
        "category": "equipment",
        "course_code": "IC301",
        "unit_cost": 55000.0,
        "quantity": 5,
        "total_allocation": 275000.0,
        "case": "unused",
    },
    {
        "key": "REALLOC-2526-11",
        "dept_code": "ARCH",
        "item_name": "High-End Plotters",
        "source_of_fund": "CAPEX",
        "category": "equipment",
        "course_code": "AR301",
        "unit_cost": 150000.0,
        "quantity": 2,
        "total_allocation": 300000.0,
        "case": "partially_utilized",
        "utilized_amount": 120000.0,
    },
    {
        "key": "REALLOC-2526-12",
        "dept_code": "PROD",
        "item_name": "Workshop Equipment",
        "source_of_fund": "CAPEX",
        "category": "equipment",
        "course_code": "PR301",
        "unit_cost": 225000.0,
        "quantity": 2,
        "total_allocation": 450000.0,
        "case": "indent_pending",
    },
]


def _pick_category_id(cats: list[PurchaseCategory], proc_id: int, amount: float) -> int:
    for c in cats:
        if c.procurement_id == proc_id and c.min_amount <= amount <= c.max_amount:
            return c.id
    for c in cats:
        if c.min_amount <= amount <= c.max_amount:
            return c.id
    return cats[0].id


async def seed_demo_reallocation() -> dict:
    created_files: list[str] = []
    skipped_files: list[str] = []

    async with AsyncSessionLocal() as db:
        fys = {
            fy.label: fy
            for fy in (await db.execute(select(FinancialYear))).scalars().all()
        }
        fy_25_26 = fys.get("2025-26")
        if not fy_25_26:
            fy_25_26 = FinancialYear(
                label="2025-26",
                start_date=date(2025, 4, 1),
                end_date=date(2026, 3, 31),
                is_active=False,
                is_closed=True,
            )
            db.add(fy_25_26)
            await db.flush()

        fy_26_27 = fys.get("2026-27")
        if not fy_26_27:
            raise RuntimeError("Active FY 2026-27 not found.")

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

        users_res = await db.execute(select(User).options(selectinload(User.role)))
        all_users = list(users_res.scalars().all())
        users_by_email = {u.email: u for u in all_users}

        default_initiator = users_by_email.get("faculty.cse@nitt.edu") or next(
            (u for u in all_users if u.role and u.role.value == "purchase_initiator"), all_users[0]
        )
        default_hod = users_by_email.get("hod.cse@nitt.edu") or next(
            (u for u in all_users if u.role and u.role.value == "hod"), default_initiator
        )
        sp_user = users_by_email.get("sp.stores@nitt.edu") or next(
            (u for u in all_users if u.role and "sp" in (u.role.value or "")), default_initiator
        )
        dean_user = (
            users_by_email.get("dean.budget@nitt.edu")
            or users_by_email.get("dean.pd@nitt.edu")
            or users_by_email.get("admin@nitt.edu")
            or default_initiator
        )

        def _dept_initiator(dept_id: int) -> User:
            for u in all_users:
                if u.department_id == dept_id and u.role and u.role.value == "purchase_initiator":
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

        for idx, spec in enumerate(DEMO_ITEMS, start=1):
            dept = depts.get(spec["dept_code"].upper())
            if not dept:
                raise RuntimeError(f"Department {spec['dept_code']} not found")

            existing = (
                await db.execute(
                    select(BudgetMaster).where(
                        BudgetMaster.financial_year_id == fy_25_26.id,
                        BudgetMaster.project_code == spec["key"],
                    )
                )
            ).scalar_one_or_none()
            if existing:
                skipped_files.append(existing.file_no)
                continue

            initiator = _dept_initiator(dept.id)
            hod = _dept_hod(dept.id)

            file_no, _, _ = await _next_budget_file_no(
                db,
                department_id=dept.id,
                source_of_fund=spec["source_of_fund"],
                financial_year_id=fy_25_26.id,
                is_temp=False,
                lock=True,
            )

            case = spec["case"]
            total_alloc = float(spec["total_allocation"])
            committed = 0.0
            utilized = 0.0

            if case == "partially_utilized":
                utilized = float(spec["utilized_amount"])
            elif case in ("indent_pending", "tendering_pending", "tech_eval_pending", "fin_sanction_pending"):
                committed = total_alloc
            elif case in ("delivery_pending", "bill_passing_pending"):
                utilized = total_alloc

            bm = BudgetMaster(
                department_id=dept.id,
                financial_year_id=fy_25_26.id,
                source_of_fund=spec["source_of_fund"],
                item_name=spec["item_name"],
                category=spec["category"],
                course_code=spec["course_code"],
                unit_cost=float(spec["unit_cost"]),
                quantity=int(spec["quantity"]),
                total_allocation=total_alloc,
                file_no=file_no,
                is_revision=False,
                committed_amount=committed,
                utilized_amount=utilized,
                project_code=spec["key"],
                principal_investigator=initiator.name,
                allocated_initiator_id=initiator.id,
                expert1_id=initiator.id,
                expert2_id=hod.id,
                director_faculty_id=sp_user.id,
                remarks=f"[DEMO DATA] FY 2025-26 {case.replace('_', ' ').title()} review scenario",
            )
            db.add(bm)
            await db.flush()

            # Linked workflow records
            if case == "partially_utilized":
                pr_done = PurchaseRequest(
                    category_id=_pick_category_id(cats, proc_gem.id, utilized),
                    financial_year_id=fy_25_26.id,
                    initiator_id=initiator.id,
                    procurement_id=proc_gem.id,
                    purchase_type="others",
                    amount=utilized,
                    current_status=RequestStatus.COMPLETED,
                    icr_number=f"ICR/2025-26/{dept.short_code}/DEMO{idx:02d}",
                )
                db.add(pr_done)
                await db.flush()
                db.add(
                    PurchaseRequestItem(
                        purchase_request_id=pr_done.id,
                        budget_file_id=bm.id,
                        item_description=f"{spec['item_name']} (Phase 1 Completed)",
                        quantity=1,
                        estimated_total=utilized,
                        requirement_type="permanent",
                        availability="no",
                        site_readiness=True,
                    )
                )

            elif case == "aa_pending":
                aa = AdministrativeApproval(
                    aa_number=f"AA/2025-26/{dept.short_code}/DEMO{idx:02d}",
                    budget_file_id=bm.id,
                    pi_id=initiator.id,
                    quantity=int(spec["quantity"]),
                    item_description=f"{spec['item_name']} - Demo AA Pending",
                    gst_rate=18.0,
                    mode_of_procurement="GeM",
                    justification="[DEMO DATA] Annual departmental requirement awaiting AA",
                    gst_amount=round(total_alloc * 18.0 / 118.0, 2),
                    total_cost=total_alloc,
                    status="Pending with ADPD",
                    pending_with="ADPD",
                )
                db.add(aa)

            elif case in ("indent_pending", "tendering_pending", "tech_eval_pending", "fin_sanction_pending"):
                aa = AdministrativeApproval(
                    aa_number=f"AA/2025-26/{dept.short_code}/DEMO{idx:02d}",
                    budget_file_id=bm.id,
                    pi_id=initiator.id,
                    quantity=int(spec["quantity"]),
                    item_description=f"{spec['item_name']} - Demo Granted AA",
                    gst_rate=18.0,
                    mode_of_procurement="GeM",
                    justification="[DEMO DATA] Approved for procurement",
                    gst_amount=round(total_alloc * 18.0 / 118.0, 2),
                    total_cost=total_alloc,
                    status="Administrative Approval Granted",
                    pending_with=None,
                    approved_at=datetime(2025, 11, 15, 10, 0, 0),
                )
                db.add(aa)
                await db.flush()
                db.add(
                    AdministrativeApprovalHistory(
                        approval_id=aa.id,
                        approver_role="HOD",
                        approver_id=hod.id,
                        status="Approved",
                        remarks="[DEMO DATA] AA Approved",
                        acted_at=datetime(2025, 11, 14, 15, 0, 0),
                    )
                )

                phase_map = {
                    "indent_pending": ("Indent and Detailed Tech Specification", 2),
                    "tendering_pending": ("Tendering", 1),
                    "tech_eval_pending": ("Technical Evaluation", 2),
                    "fin_sanction_pending": ("Financial Sanction", 1),
                }
                phase_name, step_order = phase_map[case]
                phase = phases[phase_name]

                pr = PurchaseRequest(
                    category_id=_pick_category_id(cats, proc_gem.id, total_alloc),
                    financial_year_id=fy_25_26.id,
                    initiator_id=initiator.id,
                    procurement_id=proc_gem.id,
                    purchase_type="others",
                    amount=total_alloc,
                    current_status=RequestStatus.IN_PROGRESS,
                    icr_number=f"ICR/2025-26/{dept.short_code}/DEMO{idx:02d}",
                    administrative_approval_id=aa.id,
                    faculty1_id=initiator.id,
                    faculty2_id=hod.id,
                    faculty3_id=sp_user.id,
                )
                db.add(pr)
                await db.flush()
                db.add(
                    PurchaseRequestItem(
                        purchase_request_id=pr.id,
                        budget_file_id=bm.id,
                        item_description=f"{spec['item_name']} (Demo Active PR)",
                        quantity=int(spec["quantity"]),
                        estimated_total=total_alloc,
                        requirement_type="permanent",
                        availability="no",
                        site_readiness=True,
                    )
                )
                db.add(
                    PurchaseRequestFlow(
                        purchase_request_id=pr.id,
                        phase_id=phase.id,
                        step_order=step_order,
                    )
                )

            elif case in ("delivery_pending", "bill_passing_pending"):
                aa = AdministrativeApproval(
                    aa_number=f"AA/2025-26/{dept.short_code}/DEMO{idx:02d}",
                    budget_file_id=bm.id,
                    pi_id=initiator.id,
                    quantity=int(spec["quantity"]),
                    item_description=f"{spec['item_name']} - Demo Granted AA",
                    gst_rate=18.0,
                    mode_of_procurement="GeM",
                    justification="[DEMO DATA] Approved for PO issuance",
                    gst_amount=round(total_alloc * 18.0 / 118.0, 2),
                    total_cost=total_alloc,
                    status="Administrative Approval Granted",
                    pending_with=None,
                    approved_at=datetime(2025, 10, 20, 10, 0, 0),
                )
                db.add(aa)
                await db.flush()

                pr = PurchaseRequest(
                    category_id=_pick_category_id(cats, proc_gem.id, total_alloc),
                    financial_year_id=fy_25_26.id,
                    initiator_id=initiator.id,
                    procurement_id=proc_gem.id,
                    purchase_type="others",
                    amount=total_alloc,
                    current_status=RequestStatus.PO_ISSUED,
                    icr_number=f"ICR/2025-26/{dept.short_code}/DEMO{idx:02d}",
                    administrative_approval_id=aa.id,
                    po_approved_at=datetime(2026, 2, 10, 11, 0, 0),
                )
                db.add(pr)
                await db.flush()
                db.add(
                    PurchaseRequestItem(
                        purchase_request_id=pr.id,
                        budget_file_id=bm.id,
                        item_description=f"{spec['item_name']} (Demo PO Issued)",
                        quantity=int(spec["quantity"]),
                        estimated_total=total_alloc,
                        requirement_type="permanent",
                        availability="no",
                        site_readiness=True,
                    )
                )
                db.add(
                    PurchaseOrder(
                        purchase_request_id=pr.id,
                        po_number=f"PO/2025-26/{dept.short_code}/DEMO{idx:02d}",
                        vendor_name="[DEMO] Precision Tech Suppliers",
                        po_amount=total_alloc,
                        issued_by_id=sp_user.id,
                        issued_at=datetime(2026, 2, 10, 12, 0, 0),
                        remarks="[DEMO DATA] Synthetic PO for carry-forward review",
                    )
                )
                deliv_status = (
                    DeliveryStatus.VERIFIED
                    if case == "bill_passing_pending"
                    else DeliveryStatus.PENDING
                )
                delivery = Delivery(
                    po_id=pr.id,
                    gin_number=f"GIN/2025-26/{dept.short_code}/DEMO{idx:02d}",
                    challan_number=f"CH/DEMO/{idx:02d}",
                    department_id=dept.id,
                    status=deliv_status,
                )
                db.add(delivery)
                await db.flush()
                db.add(
                    DeliveryItem(
                        delivery_id=delivery.id,
                        name=spec["item_name"],
                        category=spec["category"],
                        challan_quantity=int(spec["quantity"]),
                        unit_price=float(spec["unit_cost"]),
                    )
                )

            created_files.append(file_no)

        await db.commit()

        res = await list_reallocation_candidates(
            db,
            include_excluded=False,
        )
        demo_candidates = [
            c for c in res["items"] if (c.get("item_name") or "").startswith("[DEMO]")
        ]
        return {
            "created": created_files,
            "skipped": skipped_files,
            "total_eligible": res["summary"]["eligible_count"],
            "demo_eligible_count": len(demo_candidates),
            "demo_candidates": [
                {
                    "id": c["id"],
                    "file_no": c["file_no"],
                    "dept": c["department_code"],
                    "item": c["item_name"],
                    "fund": c["source_of_fund"],
                    "status": c["file_status"],
                    "original_allocation": c["original_allocated_amount"],
                    "eligible_amount": c["eligible_reallocation_amount"],
                }
                for c in demo_candidates
            ],
        }


if __name__ == "__main__":
    import json
    result = asyncio.run(seed_demo_reallocation())
    print(json.dumps(result, indent=2))
