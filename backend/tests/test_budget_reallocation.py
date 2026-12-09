import asyncio
from datetime import date, datetime
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, delete, update
from sqlalchemy.orm import selectinload

from app.main import app
from app.core.security import create_access_token, COOKIE_NAME
from app.models.budget import BudgetMaster, FinancialYear, ProcurementManager, BudgetReallocation
from app.models.user import User, Department, RoleManager
from app.models.administrative_approval import (
    AdministrativeApproval,
    AdministrativeApprovalHistory,
    AdministrativeApprovalNominee,
)
from app.models.purchase_request import (
    PurchaseRequest,
    PurchaseRequestItem,
    PurchaseRequestFlow,
    PurchaseRequestHistory,
    PurchaseRequestAssignment,
    TechnicalEvaluation,
    FinancialEvaluation,
    CommercialEvaluation,
    Document,
    PRReferral,
    PurchaseOrder,
    BillPassing,
    RequestStatus,
)
from app.models.inventory import Delivery, DeliveryItem, DeliveryStatus
from app.models.notification import Notification
from app.services.flow_engine import FlowEngineService
from tests.conftest import TestSessionLocal


async def _get_users_and_masters(session):
    """Fetch seeded NITT actors, departments, FYs, and procurement methods."""
    emails = [
        "dean.budget@nitt.edu",
        "dean.pd@nitt.edu",
        "hod.cse@nitt.edu",
        "faculty.cse@nitt.edu",
        "sp.stores@nitt.edu",
        "da.stores@nitt.edu",
        "admin@nitt.edu",
        "director@nitt.edu",
    ]
    users_res = await session.execute(
        select(User).options(selectinload(User.role), selectinload(User.department)).where(User.email.in_(emails))
    )
    users = {u.email: u for u in users_res.scalars().all()}

    # Ensure dean_budget exists, fallback cleanly if only dean.pd exists
    dean_budget = users.get("dean.budget@nitt.edu") or users.get("dean.pd@nitt.edu")

    # Fetch an internal audit user or general verifier if present
    extra_roles_res = await session.execute(
        select(User)
        .join(RoleManager, User.role_id == RoleManager.id)
        .options(selectinload(User.role))
        .where(RoleManager.group_key.in_(["verifier_general", "internal_audit", "apex_approver"]))
    )
    extra_users = {u.role.group_key: u for u in extra_roles_res.scalars().all()}

    depts_res = await session.execute(select(Department).order_by(Department.id))
    depts = list(depts_res.scalars().all())

    fys_res = await session.execute(select(FinancialYear).order_by(FinancialYear.start_date))
    fys = {fy.label: fy for fy in fys_res.scalars().all()}

    procs_res = await session.execute(select(ProcurementManager).order_by(ProcurementManager.id))
    procs = list(procs_res.scalars().all())

    return {
        "users": users,
        "dean_budget": dean_budget,
        "extra_users": extra_users,
        "depts": depts,
        "fys": fys,
        "procs": procs,
    }


def _auth_cookies(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id)})
    return {COOKIE_NAME: token}


async def _cleanup_reallocation_test_records(
    seed_budget_ids: list[int],
    seed_aa_ids: list[int],
    seed_pr_ids: list[int],
    created_fy_labels: list[str],
):
    """Delete all test-created and reallocated descendant records cleanly in FK-safe order."""
    async with TestSessionLocal() as session:
        # 1. Discover any child/reallocated budgets and PRs linked to our seed fixtures
        all_bm_ids = set(seed_budget_ids)
        if all_bm_ids:
            child_bms = (
                await session.execute(
                    select(BudgetMaster.id).where(BudgetMaster.parent_budget_id.in_(all_bm_ids))
                )
            ).scalars().all()
            all_bm_ids.update(child_bms)
            realloc_rows = (
                await session.execute(
                    select(BudgetReallocation).where(
                        (BudgetReallocation.original_budget_id.in_(all_bm_ids))
                        | (BudgetReallocation.reallocated_budget_id.in_(all_bm_ids))
                    )
                )
            ).scalars().all()
            for r in realloc_rows:
                all_bm_ids.add(r.original_budget_id)
                all_bm_ids.add(r.reallocated_budget_id)

        all_pr_ids = set(seed_pr_ids)
        if all_bm_ids:
            pri_pr_ids = (
                await session.execute(
                    select(PurchaseRequestItem.purchase_request_id).where(
                        PurchaseRequestItem.budget_file_id.in_(all_bm_ids)
                    )
                )
            ).scalars().all()
            all_pr_ids.update(pri_pr_ids)
        if all_pr_ids:
            child_prs = (
                await session.execute(
                    select(PurchaseRequest.id).where(PurchaseRequest.parent_pr_id.in_(all_pr_ids))
                )
            ).scalars().all()
            all_pr_ids.update(child_prs)

        all_aa_ids = set(seed_aa_ids)
        if all_bm_ids:
            extra_aas = (
                await session.execute(
                    select(AdministrativeApproval.id).where(AdministrativeApproval.budget_file_id.in_(all_bm_ids))
                )
            ).scalars().all()
            all_aa_ids.update(extra_aas)

        # Remove BudgetReallocation audit links first
        if all_bm_ids:
            await session.execute(
                delete(BudgetReallocation).where(
                    (BudgetReallocation.original_budget_id.in_(all_bm_ids))
                    | (BudgetReallocation.reallocated_budget_id.in_(all_bm_ids))
                )
            )
            await session.execute(
                delete(Notification).where(
                    Notification.title == "Budget File Reallocated",
                )
            )

        if all_pr_ids:
            await session.execute(delete(BillPassing).where(BillPassing.purchase_request_id.in_(all_pr_ids)))
            deliv_ids = (
                await session.execute(select(Delivery.id).where(Delivery.po_id.in_(all_pr_ids)))
            ).scalars().all()
            if deliv_ids:
                await session.execute(delete(DeliveryItem).where(DeliveryItem.delivery_id.in_(deliv_ids)))
                await session.execute(delete(Delivery).where(Delivery.id.in_(deliv_ids)))
            await session.execute(delete(PurchaseOrder).where(PurchaseOrder.purchase_request_id.in_(all_pr_ids)))
            await session.execute(delete(PRReferral).where(PRReferral.purchase_request_id.in_(all_pr_ids)))
            await session.execute(delete(Document).where(Document.purchase_request_id.in_(all_pr_ids)))
            await session.execute(delete(CommercialEvaluation).where(CommercialEvaluation.purchase_request_id.in_(all_pr_ids)))
            await session.execute(delete(FinancialEvaluation).where(FinancialEvaluation.purchase_request_id.in_(all_pr_ids)))
            await session.execute(delete(TechnicalEvaluation).where(TechnicalEvaluation.purchase_request_id.in_(all_pr_ids)))
            await session.execute(delete(PurchaseRequestAssignment).where(PurchaseRequestAssignment.purchase_request_id.in_(all_pr_ids)))
            await session.execute(delete(PurchaseRequestHistory).where(PurchaseRequestHistory.purchase_request_id.in_(all_pr_ids)))
            await session.execute(delete(PurchaseRequestFlow).where(PurchaseRequestFlow.purchase_request_id.in_(all_pr_ids)))
            await session.execute(delete(PurchaseRequestItem).where(PurchaseRequestItem.purchase_request_id.in_(all_pr_ids)))
            await session.execute(
                update(PurchaseRequest)
                .where(PurchaseRequest.id.in_(all_pr_ids))
                .values(parent_pr_id=None, administrative_approval_id=None)
            )
            await session.execute(delete(PurchaseRequest).where(PurchaseRequest.id.in_(all_pr_ids)))

        if all_aa_ids:
            await session.execute(delete(AdministrativeApprovalHistory).where(AdministrativeApprovalHistory.approval_id.in_(all_aa_ids)))
            await session.execute(delete(AdministrativeApprovalNominee).where(AdministrativeApprovalNominee.approval_id.in_(all_aa_ids)))
            await session.execute(delete(AdministrativeApproval).where(AdministrativeApproval.id.in_(all_aa_ids)))

        if all_bm_ids:
            await session.execute(
                update(BudgetMaster)
                .where(BudgetMaster.id.in_(all_bm_ids))
                .values(parent_budget_id=None)
            )
            await session.execute(delete(BudgetMaster).where(BudgetMaster.id.in_(all_bm_ids)))

        if created_fy_labels:
            await session.execute(delete(FinancialYear).where(FinancialYear.label.in_(created_fy_labels)))

        await session.commit()


async def _seed_reallocation_scenario_fixtures():
    """Create rich multi-FY incomplete and excluded budget scenarios in isolated test DB."""
    budget_ids: list[int] = []
    aa_ids: list[int] = []
    pr_ids: list[int] = []
    created_fys: list[str] = []

    async with TestSessionLocal() as session:
        ctx = await _get_users_and_masters(session)
        users = ctx["users"]
        depts = ctx["depts"]
        fys = ctx["fys"]
        procs = ctx["procs"]

        cse_dept = next((d for d in depts if d.short_code == "CSE"), depts[0])
        other_dept = next((d for d in depts if d.id != cse_dept.id), cse_dept)
        fac = users["faculty.cse@nitt.edu"]
        hod = users["hod.cse@nitt.edu"]
        sp = users["sp.stores@nitt.edu"]

        fy_25_26 = fys["2025-26"]
        fy_26_27 = fys["2026-27"]
        fy_27_28 = fys.get("2027-28")

        fy_24_25 = fys.get("2024-25")
        if not fy_24_25:
            fy_24_25 = FinancialYear(
                label="2024-25",
                start_date=date(2024, 4, 1),
                end_date=date(2025, 3, 31),
                is_active=False,
                is_closed=True,
            )
            session.add(fy_24_25)
            await session.flush()
            created_fys.append("2024-25")

        # 1. Unused file in 2024-25 (Budget allocated but purchase not initiated)
        bm_unused_24 = BudgetMaster(
            department_id=cse_dept.id,
            financial_year_id=fy_24_25.id,
            source_of_fund="CAPEX",
            item_name="High Density Rack Cabinet",
            category="hardware",
            course_code="CS401",
            unit_cost=250000.0,
            quantity=1,
            total_allocation=250000.0,
            file_no="NITT/F.NO.0091/CAPEX(OH-35)/2024-25/CSE",
            allocated_initiator_id=fac.id,
            expert1_id=fac.id,
            expert2_id=hod.id,
            committed_amount=0.0,
            utilized_amount=0.0,
            remarks="Multi-FY uninitiated equipment budget",
        )
        # 2. Classic convention example in 2025-26 (Purchase Indent / In-Progress PR with signature & docs)
        bm_active_pr_25 = BudgetMaster(
            department_id=cse_dept.id,
            financial_year_id=fy_25_26.id,
            source_of_fund="CAPEX",
            item_name="GPU Compute Node",
            category="computer",
            course_code="CS501",
            unit_cost=600000.0,
            quantity=1,
            total_allocation=600000.0,
            file_no="NITT/F.NO.0001/CAPEX(OH-35)/2025-26/CSE",
            allocated_initiator_id=fac.id,
            expert1_id=fac.id,
            expert2_id=hod.id,
            director_faculty_id=sp.id,
            committed_amount=300000.0,
            utilized_amount=0.0,
            remarks="Active procurement carry forward candidate",
        )
        # 3. AA Pending in 2025-26 (other dept or OPEX for filter coverage)
        bm_aa_pending_25 = BudgetMaster(
            department_id=other_dept.id,
            financial_year_id=fy_25_26.id,
            source_of_fund="OPEX",
            item_name="Oscilloscope Probes",
            category="lab_equipment",
            course_code="EE201",
            unit_cost=120000.0,
            quantity=1,
            total_allocation=120000.0,
            file_no="NITT/F.NO.0092/OPEX/2025-26/REALLOC",
            allocated_initiator_id=fac.id,
            committed_amount=0.0,
            utilized_amount=0.0,
        )
        # 4. Partially utilized with pending requirement in 2024-25
        bm_partial_24 = BudgetMaster(
            department_id=cse_dept.id,
            financial_year_id=fy_24_25.id,
            source_of_fund="IRG",
            item_name="Network Switch Cluster",
            category="software",
            course_code="CS302",
            unit_cost=500000.0,
            quantity=1,
            total_allocation=500000.0,
            file_no="NITT/F.NO.0093/IRG/2024-25/CSE",
            allocated_initiator_id=fac.id,
            committed_amount=0.0,
            utilized_amount=200000.0,
            remarks="Phase 1 completed; Phase 2 pending",
        )
        # 5. PO Issued with GRN verified & Bill Passing pending in 2025-26
        bm_po_bill_pending_25 = BudgetMaster(
            department_id=cse_dept.id,
            financial_year_id=fy_25_26.id,
            source_of_fund="CAPEX",
            item_name="Storage Array Appliance",
            category="computer",
            course_code="CS601",
            unit_cost=400000.0,
            quantity=1,
            total_allocation=400000.0,
            file_no="NITT/F.NO.0094/CAPEX(OH-35)/2025-26/CSE",
            allocated_initiator_id=fac.id,
            committed_amount=0.0,
            utilized_amount=150000.0,
            remarks="PO issued, bill passing pending across FY boundary",
        )
        # 6. Sent back PR in 2025-26 (for concurrent / duplicate / status filter testing)
        bm_sent_back_25 = BudgetMaster(
            department_id=cse_dept.id,
            financial_year_id=fy_25_26.id,
            source_of_fund="CAPEX",
            item_name="UPS Battery Bank",
            category="hardware",
            course_code="CS105",
            unit_cost=180000.0,
            quantity=1,
            total_allocation=180000.0,
            file_no="NITT/F.NO.0095/CAPEX/2025-26/CSE",
            allocated_initiator_id=fac.id,
            committed_amount=100000.0,
            utilized_amount=0.0,
        )
        # 7. EXCLUDED: Completed file in 2025-26
        bm_completed_25 = BudgetMaster(
            department_id=cse_dept.id,
            financial_year_id=fy_25_26.id,
            source_of_fund="CAPEX",
            item_name="Completed Projector",
            category="computer",
            course_code="CS100",
            unit_cost=100000.0,
            quantity=1,
            total_allocation=100000.0,
            file_no="NITT/F.NO.0096/CAPEX/2025-26/DONE",
            committed_amount=0.0,
            utilized_amount=100000.0,
        )
        # 8. EXCLUDED: Cancelled file in 2025-26
        bm_cancelled_25 = BudgetMaster(
            department_id=cse_dept.id,
            financial_year_id=fy_25_26.id,
            source_of_fund="OPEX",
            item_name="Cancelled Printer",
            category="computer",
            course_code="CS102",
            unit_cost=50000.0,
            quantity=1,
            total_allocation=50000.0,
            file_no="NITT/F.NO.0097/OPEX/2025-26/CANC",
            committed_amount=0.0,
            utilized_amount=0.0,
        )
        # 9. EXCLUDED: Future / Active FY budget file (must NOT appear as previous-FY candidate)
        bm_future_27 = BudgetMaster(
            department_id=cse_dept.id,
            financial_year_id=fy_27_28.id if fy_27_28 else fy_26_27.id,
            source_of_fund="CAPEX",
            item_name="Future Year Planned Item",
            category="computer",
            course_code="CS999",
            unit_cost=90000.0,
            quantity=1,
            total_allocation=90000.0,
            file_no="NITT/F.NO.0098/CAPEX/FUTURE/CSE",
            committed_amount=0.0,
            utilized_amount=0.0,
        )

        all_bms = [
            bm_unused_24,
            bm_active_pr_25,
            bm_aa_pending_25,
            bm_partial_24,
            bm_po_bill_pending_25,
            bm_sent_back_25,
            bm_completed_25,
            bm_cancelled_25,
            bm_future_27,
        ]
        session.add_all(all_bms)
        await session.flush()
        budget_ids.extend([b.id for b in all_bms])

        # Linked AA Pending record
        aa_pending = AdministrativeApproval(
            aa_number="AA/2025-26/EE/9001",
            budget_file_id=bm_aa_pending_25.id,
            pi_id=fac.id,
            quantity=2,
            item_description="Oscilloscope Probes High Bandwidth",
            gst_rate=18.0,
            mode_of_procurement="Direct Purchase",
            justification="Lab maintenance",
            gst_amount=18305.08,
            total_cost=120000.0,
            status="Pending with ADPD",
            pending_with="ADPD",
        )
        # Granted AA linked to Active PR
        aa_granted = AdministrativeApproval(
            aa_number="AA/2025-26/CSE/9002",
            budget_file_id=bm_active_pr_25.id,
            pi_id=fac.id,
            quantity=1,
            item_description="GPU Compute Node A100",
            gst_rate=18.0,
            mode_of_procurement="GeM",
            justification="AI Research",
            gst_amount=45762.71,
            total_cost=300000.0,
            status="Granted",
            pending_with=None,
            approved_at=datetime(2025, 11, 10, 10, 0, 0),
        )
        session.add_all([aa_pending, aa_granted])
        await session.flush()
        aa_ids.extend([aa_pending.id, aa_granted.id])

        session.add(
            AdministrativeApprovalHistory(
                approval_id=aa_granted.id,
                approver_role="HOD",
                approver_id=hod.id,
                status="Approved",
                remarks="Approved AA for GPU Compute Node",
                acted_at=datetime(2025, 11, 9, 14, 0, 0),
            )
        )

        # Active PR on bm_active_pr_25 (Step 2 - HOD pending, Step 1 frozen signature preserved)
        proc_direct = procs[0]
        pr_active = PurchaseRequest(
            category_id=1,
            financial_year_id=fy_25_26.id,
            initiator_id=fac.id,
            procurement_id=proc_direct.id,
            purchase_type="research",
            amount=300000.0,
            current_status=RequestStatus.IN_PROGRESS,
            icr_number="ICR/2025-26/CSE/9001",
            administrative_approval_id=aa_granted.id,
            faculty1_id=fac.id,
            faculty2_id=hod.id,
            faculty3_id=sp.id,
            committee_nominee_ids=[fac.id, hod.id, sp.id],
        )
        # Completed PR for bm_partial_24 (spent 200k of 500k)
        pr_partial_done = PurchaseRequest(
            category_id=1,
            financial_year_id=fy_24_25.id,
            initiator_id=fac.id,
            procurement_id=proc_direct.id,
            purchase_type="research",
            amount=200000.0,
            current_status=RequestStatus.COMPLETED,
            icr_number="ICR/2024-25/CSE/9002",
        )
        # PO_ISSUED PR with VERIFIED Delivery awaiting Bill Passing
        pr_po_issued = PurchaseRequest(
            category_id=1,
            financial_year_id=fy_25_26.id,
            initiator_id=fac.id,
            procurement_id=proc_direct.id,
            purchase_type="research",
            amount=150000.0,
            current_status=RequestStatus.PO_ISSUED,
            icr_number="ICR/2025-26/CSE/9003",
            po_approved_at=datetime(2026, 2, 15, 11, 30, 0),
        )
        # Sent Back PR on bm_sent_back_25
        pr_sent_back = PurchaseRequest(
            category_id=1,
            financial_year_id=fy_25_26.id,
            initiator_id=fac.id,
            procurement_id=proc_direct.id,
            purchase_type="research",
            amount=100000.0,
            current_status=RequestStatus.SENT_BACK,
            icr_number="ICR/2025-26/CSE/9004",
        )
        # Completed PR on bm_completed_25
        pr_completed = PurchaseRequest(
            category_id=1,
            financial_year_id=fy_25_26.id,
            initiator_id=fac.id,
            procurement_id=proc_direct.id,
            purchase_type="research",
            amount=100000.0,
            current_status=RequestStatus.COMPLETED,
            icr_number="ICR/2025-26/CSE/9005",
        )
        # Cancelled PR on bm_cancelled_25
        pr_cancelled = PurchaseRequest(
            category_id=1,
            financial_year_id=fy_25_26.id,
            initiator_id=fac.id,
            procurement_id=proc_direct.id,
            purchase_type="research",
            amount=50000.0,
            current_status=RequestStatus.CANCELLED,
            icr_number="ICR/2025-26/CSE/9006",
        )

        prs = [pr_active, pr_partial_done, pr_po_issued, pr_sent_back, pr_completed, pr_cancelled]
        session.add_all(prs)
        await session.flush()
        pr_ids.extend([p.id for p in prs])

        # Link items
        session.add_all(
            [
                PurchaseRequestItem(
                    purchase_request_id=pr_active.id,
                    budget_file_id=bm_active_pr_25.id,
                    item_description="GPU Compute Node (2x A100)",
                    quantity=1,
                    estimated_total=300000.0,
                    requirement_type="permanent",
                    availability="no",
                    site_readiness=True,
                ),
                PurchaseRequestItem(
                    purchase_request_id=pr_partial_done.id,
                    budget_file_id=bm_partial_24.id,
                    item_description="Core Switch Unit Phase 1",
                    quantity=1,
                    estimated_total=200000.0,
                    requirement_type="permanent",
                    availability="no",
                    site_readiness=True,
                ),
                PurchaseRequestItem(
                    purchase_request_id=pr_po_issued.id,
                    budget_file_id=bm_po_bill_pending_25.id,
                    item_description="RAID Storage Unit",
                    quantity=1,
                    estimated_total=150000.0,
                    requirement_type="permanent",
                    availability="no",
                    site_readiness=True,
                ),
                PurchaseRequestItem(
                    purchase_request_id=pr_sent_back.id,
                    budget_file_id=bm_sent_back_25.id,
                    item_description="Online UPS Batteries",
                    quantity=4,
                    estimated_total=100000.0,
                    requirement_type="permanent",
                    availability="no",
                    site_readiness=True,
                ),
                PurchaseRequestItem(
                    purchase_request_id=pr_completed.id,
                    budget_file_id=bm_completed_25.id,
                    item_description="Laser Projector",
                    quantity=1,
                    estimated_total=100000.0,
                    requirement_type="permanent",
                    availability="no",
                    site_readiness=True,
                ),
                PurchaseRequestItem(
                    purchase_request_id=pr_cancelled.id,
                    budget_file_id=bm_cancelled_25.id,
                    item_description="Duplex Printer",
                    quantity=1,
                    estimated_total=50000.0,
                    requirement_type="permanent",
                    availability="no",
                    site_readiness=True,
                ),
            ]
        )

        # Workflow step + frozen signature history on pr_active
        flow_svc = FlowEngineService(session)
        await flow_svc.initialize(pr_active, fac)
        # Ensure frozen signature on initial history entry
        h_res = await session.execute(
            select(PurchaseRequestHistory).where(PurchaseRequestHistory.purchase_request_id == pr_active.id)
        )
        for h_row in h_res.scalars().all():
            h_row.frozen_actor_name = fac.name
            h_row.frozen_designation = fac.designation or "Faculty"
            h_row.frozen_signature_path = "signatures/test_faculty_sig.png"

        session.add(
            Document(
                purchase_request_id=pr_active.id,
                doc_key="technical_specification",
                doc_value={"filename": "gpu_specs.pdf", "url": "/static/uploads/gpu_specs.pdf"},
                uploaded_by_id=fac.id,
            )
        )

        # Flow on sent-back PR
        session.add(
            PurchaseRequestFlow(
                purchase_request_id=pr_sent_back.id,
                phase_id=1,
                step_order=1,
                rejected=False,
            )
        )

        # PO + Verified Delivery on pr_po_issued (awaiting Bill Passing)
        po = PurchaseOrder(
            purchase_request_id=pr_po_issued.id,
            po_number="PO/2025-26/CSE/9003",
            vendor_name="Apex Storage Systems",
            po_amount=150000.0,
            issued_by_id=sp.id,
        )
        session.add(po)
        delivery = Delivery(
            po_id=pr_po_issued.id,
            gin_number="GIN/2025-26/9003",
            challan_number="CH-9003",
            invoice_number="INV-9003",
            department_id=cse_dept.id,
            status=DeliveryStatus.VERIFIED,
        )
        session.add(delivery)
        await session.flush()
        session.add(
            DeliveryItem(
                delivery_id=delivery.id,
                name="RAID Storage Unit",
                category="computer",
                challan_quantity=1,
                unit_price=150000.0,
            )
        )

        await session.commit()

        return {
            "ctx": ctx,
            "fy_24_25_id": fy_24_25.id,
            "fy_25_26_id": fy_25_26.id,
            "fy_26_27_id": fy_26_27.id,
            "bm_unused_24_id": bm_unused_24.id,
            "bm_active_pr_25_id": bm_active_pr_25.id,
            "bm_aa_pending_25_id": bm_aa_pending_25.id,
            "bm_partial_24_id": bm_partial_24.id,
            "bm_po_bill_pending_25_id": bm_po_bill_pending_25.id,
            "bm_sent_back_25_id": bm_sent_back_25.id,
            "bm_completed_25_id": bm_completed_25.id,
            "bm_cancelled_25_id": bm_cancelled_25.id,
            "bm_future_27_id": bm_future_27.id,
            "aa_pending_id": aa_pending.id,
            "aa_granted_id": aa_granted.id,
            "pr_active_id": pr_active.id,
            "pr_po_issued_id": pr_po_issued.id,
            "pr_sent_back_id": pr_sent_back.id,
            "all_budget_ids": budget_ids,
            "all_aa_ids": aa_ids,
            "all_pr_ids": pr_ids,
            "created_fys": created_fys,
        }


@pytest.mark.asyncio
async def test_reallocation_candidates_filters_and_exclusions():
    """Verify Scenarios A, B, E, F, K across multi-FY candidates, all filters, exclusions, empty selection, and RBAC."""
    data = await _seed_reallocation_scenario_fixtures()
    try:
        dean = data["ctx"]["dean_budget"]
        hod = data["ctx"]["users"]["hod.cse@nitt.edu"]
        faculty = data["ctx"]["users"]["faculty.cse@nitt.edu"]
        sp = data["ctx"]["users"]["sp.stores@nitt.edu"]
        da = data["ctx"]["users"]["da.stores@nitt.edu"]
        extra_users = data["ctx"]["extra_users"]

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Scenario K: Unauthorized users rejected with 403
            unauthorized_actors = [hod, faculty, sp, da] + list(extra_users.values())
            for actor in unauthorized_actors:
                c_res = await client.get("/api/budget/reallocation-candidates", cookies=_auth_cookies(actor))
                assert c_res.status_code == 403, f"Expected 403 for {actor.email}, got {c_res.status_code}"
                p_res = await client.post(
                    "/api/budget/reallocate/preview",
                    json={"items": [{"budget_file_id": data["bm_unused_24_id"]}]},
                    cookies=_auth_cookies(actor),
                )
                assert p_res.status_code == 403
                e_res = await client.post(
                    "/api/budget/reallocate",
                    json={"items": [{"budget_file_id": data["bm_unused_24_id"], "remarks": "Unauthorized"}]},
                    cookies=_auth_cookies(actor),
                )
                assert e_res.status_code == 403

            dean_cookies = _auth_cookies(dean)

            # Scenario E: Empty selection must fail and trigger zero reallocations
            empty_preview = await client.post(
                "/api/budget/reallocate/preview",
                json={"items": []},
                cookies=dean_cookies,
            )
            assert empty_preview.status_code in (400, 422)
            empty_exec = await client.post(
                "/api/budget/reallocate",
                json={"items": []},
                cookies=dean_cookies,
            )
            assert empty_exec.status_code in (400, 422)

            # Scenario A & F: Multi-FY incomplete files visible by default; completed/cancelled/future excluded
            res = await client.get("/api/budget/reallocation-candidates", cookies=dean_cookies)
            assert res.status_code == 200
            payload = res.json()
            assert payload["target_financial_year"]["id"] == data["fy_26_27_id"]
            item_ids = {item["id"] for item in payload["items"]}

            assert data["bm_unused_24_id"] in item_ids
            assert data["bm_partial_24_id"] in item_ids
            assert data["bm_active_pr_25_id"] in item_ids
            assert data["bm_aa_pending_25_id"] in item_ids
            assert data["bm_po_bill_pending_25_id"] in item_ids
            assert data["bm_sent_back_25_id"] in item_ids

            assert data["bm_completed_25_id"] not in item_ids
            assert data["bm_cancelled_25_id"] not in item_ids
            assert data["bm_future_27_id"] not in item_ids

            # Scenario B: Filters
            # 1) Financial Year filter (2024-25 only)
            fy24_res = await client.get(
                f"/api/budget/reallocation-candidates?financial_year_id={data['fy_24_25_id']}",
                cookies=dean_cookies,
            )
            fy24_ids = {item["id"] for item in fy24_res.json()["items"]}
            assert data["bm_unused_24_id"] in fy24_ids
            assert data["bm_partial_24_id"] in fy24_ids
            assert data["bm_active_pr_25_id"] not in fy24_ids

            # 2) Source of Fund filter (IRG)
            irg_res = await client.get(
                "/api/budget/reallocation-candidates?source_of_fund=IRG",
                cookies=dean_cookies,
            )
            irg_ids = {item["id"] for item in irg_res.json()["items"]}
            assert data["bm_partial_24_id"] in irg_ids
            assert data["bm_active_pr_25_id"] not in irg_ids

            # 3) File status filter (Bill Passing pending / Sent back)
            bill_res = await client.get(
                "/api/budget/reallocation-candidates?file_status=Bill%20Passing%20pending",
                cookies=dean_cookies,
            )
            assert data["bm_po_bill_pending_25_id"] in {i["id"] for i in bill_res.json()["items"]}

            sb_res = await client.get(
                "/api/budget/reallocation-candidates?file_status=Sent%20back%20for%20correction",
                cookies=dean_cookies,
            )
            assert data["bm_sent_back_25_id"] in {i["id"] for i in sb_res.json()["items"]}

            # 4) Search by AA number, ICR number, File number, Item name
            for q_str, expected_id in [
                ("AA/2025-26/EE/9001", data["bm_aa_pending_25_id"]),
                ("ICR/2025-26/CSE/9001", data["bm_active_pr_25_id"]),
                ("F.NO.0091", data["bm_unused_24_id"]),
                ("Network Switch Cluster", data["bm_partial_24_id"]),
            ]:
                s_res = await client.get(
                    f"/api/budget/reallocation-candidates?search={q_str}",
                    cookies=dean_cookies,
                )
                s_ids = {i["id"] for i in s_res.json()["items"]}
                assert expected_id in s_ids, f"Search '{q_str}' missed budget id {expected_id}"

            # Excluded files appear with is_eligible=False only when include_excluded=true
            incl_res = await client.get(
                "/api/budget/reallocation-candidates?include_excluded=true",
                cookies=dean_cookies,
            )
            by_id = {i["id"]: i for i in incl_res.json()["items"]}
            assert by_id[data["bm_completed_25_id"]]["is_eligible"] is False
            assert by_id[data["bm_cancelled_25_id"]]["is_eligible"] is False

    finally:
        await _cleanup_reallocation_test_records(
            data["all_budget_ids"], data["all_aa_ids"], data["all_pr_ids"], data["created_fys"]
        )


@pytest.mark.asyncio
async def test_single_multi_partial_po_workflow_and_concurrency_reallocation(monkeypatch):
    """Verify Scenarios C, D, G, H, I, J end-to-end including workflow progression and concurrent locks."""
    monkeypatch.setattr("app.services.email_service.SessionLocal", TestSessionLocal)
    data = await _seed_reallocation_scenario_fixtures()
    try:
        dean = data["ctx"]["dean_budget"]
        hod = data["ctx"]["users"]["hod.cse@nitt.edu"]
        faculty = data["ctx"]["users"]["faculty.cse@nitt.edu"]
        sp = data["ctx"]["users"]["sp.stores@nitt.edu"]
        da = data["ctx"]["users"]["da.stores@nitt.edu"]
        admin = data["ctx"]["users"]["admin@nitt.edu"]

        dean_cookies = _auth_cookies(dean)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Scenario C: Single file reallocation ONLY reallocates that file (unused_24)
            single_prev = await client.post(
                "/api/budget/reallocate/preview",
                json={"items": [{"budget_file_id": data["bm_unused_24_id"], "remarks": "Carry forward unused rack"}]},
                cookies=dean_cookies,
            )
            assert single_prev.status_code == 200
            prev_row = single_prev.json()["items"][0]
            assert prev_row["proposed_revised_file_no"] == "NITT/R0091/CAPEX(OH-35)/2026-27/CSE"

            single_exec = await client.post(
                "/api/budget/reallocate",
                json={
                    "items": [
                        {
                            "budget_file_id": data["bm_unused_24_id"],
                            "proposed_amount": 250000.0,
                            "revised_file_no": prev_row["proposed_revised_file_no"],
                            "remarks": "Carry forward single file only",
                        }
                    ]
                },
                cookies=dean_cookies,
            )
            assert single_exec.status_code == 200
            assert single_exec.json()["reallocated_count"] == 1

            # Verify unused_24 is now excluded and active_pr_25 is STILL eligible & untouched
            after_single = await client.get("/api/budget/reallocation-candidates", cookies=dean_cookies)
            remaining_ids = {i["id"] for i in after_single.json()["items"]}
            assert data["bm_unused_24_id"] not in remaining_ids
            assert data["bm_active_pr_25_id"] in remaining_ids

            # Scenario G boundary checks: reject amount > eligible and amount < minimum_commitment
            over_exec = await client.post(
                "/api/budget/reallocate",
                json={
                    "items": [
                        {
                            "budget_file_id": data["bm_partial_24_id"],
                            "proposed_amount": 350000.0,  # Only 300k eligible (500k - 200k completed)
                            "remarks": "Over-allocation attempt",
                        }
                    ]
                },
                cookies=dean_cookies,
            )
            assert over_exec.status_code == 400

            under_po_exec = await client.post(
                "/api/budget/reallocate",
                json={
                    "items": [
                        {
                            "budget_file_id": data["bm_po_bill_pending_25_id"],
                            "proposed_amount": 100000.0,  # Below 150k active PO commitment
                            "remarks": "Under-commitment attempt",
                        }
                    ]
                },
                cookies=dean_cookies,
            )
            assert under_po_exec.status_code == 400

            # Scenario D + G + H + I: Multiple files reallocated simultaneously:
            # 1) bm_active_pr_25: 600k alloc, 300k pre-PO locked PR (exact example NITT/R0001/CAPEX(OH-35)/2026-27/CSE)
            # 2) bm_po_bill_pending_25: 400k alloc, 150k unbilled PO commitment
            # 3) bm_aa_pending_25: 120k alloc, pending AA carried forward
            # 4) bm_partial_24: 500k alloc, 200k settled -> partial transfer 180k of 300k eligible
            multi_prev = await client.post(
                "/api/budget/reallocate/preview",
                json={
                    "items": [
                        {"budget_file_id": data["bm_active_pr_25_id"]},
                        {"budget_file_id": data["bm_po_bill_pending_25_id"]},
                        {"budget_file_id": data["bm_aa_pending_25_id"]},
                        {"budget_file_id": data["bm_partial_24_id"], "proposed_amount": 180000.0},
                    ]
                },
                cookies=dean_cookies,
            )
            assert multi_prev.status_code == 200
            prev_by_id = {i["id"]: i for i in multi_prev.json()["items"]}
            assert prev_by_id[data["bm_active_pr_25_id"]]["proposed_revised_file_no"] == "NITT/R0001/CAPEX(OH-35)/2026-27/CSE"

            multi_exec = await client.post(
                "/api/budget/reallocate",
                json={
                    "items": [
                        {
                            "budget_file_id": data["bm_active_pr_25_id"],
                            "proposed_amount": 600000.0,
                            "revised_file_no": "NITT/R0001/CAPEX(OH-35)/2026-27/CSE",
                            "remarks": "Continue GPU procurement in FY 2026-27",
                        },
                        {
                            "budget_file_id": data["bm_po_bill_pending_25_id"],
                            "proposed_amount": 400000.0,
                            "remarks": "Carry forward PO & settle bill in FY 2026-27",
                        },
                        {
                            "budget_file_id": data["bm_aa_pending_25_id"],
                            "proposed_amount": 120000.0,
                            "remarks": "Carry forward pending AA",
                        },
                        {
                            "budget_file_id": data["bm_partial_24_id"],
                            "proposed_amount": 180000.0,
                            "remarks": "Partial carry-forward of remaining phase 2 balance",
                        },
                    ]
                },
                cookies=dean_cookies,
            )
            assert multi_exec.status_code == 200
            multi_data = multi_exec.json()
            assert multi_data["reallocated_count"] == 4
            assert multi_data["total_reallocated_amount"] == 1300000.0
            res_by_orig = {r["original_budget_id"]: r for r in multi_data["reallocated_files"]}

            # Verify partial balance accounting: 300k eligible - 180k transferred = 120k remaining ("Partially Reallocated")
            after_partial = await client.get(
                f"/api/budget/reallocation-candidates/{data['bm_partial_24_id']}",
                cookies=dean_cookies,
            )
            assert after_partial.status_code == 200
            p_sum = after_partial.json()["summary"]
            assert p_sum["utilized_amount"] == 200000.0
            assert p_sum["already_reallocated_amount"] == 180000.0
            assert p_sum["eligible_reallocation_amount"] == 120000.0
            assert p_sum["reallocation_status"] == "Partially Reallocated"

            # Verify active PR accounting & migrated commitments
            active_rec = res_by_orig[data["bm_active_pr_25_id"]]
            assert active_rec["new_committed_amount"] == 300000.0
            assert active_rec["new_utilized_amount"] == 0.0
            assert active_rec["new_available_balance"] == 300000.0
            new_active_pr_id = active_rec["carried_prs"][0]["new_pr_id"]

            # Verify PO-issued PR accounting: 400k alloc -> 150k unbilled PO utilized, 250k available
            po_rec = res_by_orig[data["bm_po_bill_pending_25_id"]]
            assert po_rec["amount_already_utilized"] == 0.0
            assert po_rec["new_utilized_amount"] == 150000.0
            assert po_rec["new_available_balance"] == 250000.0
            new_po_pr_id = po_rec["carried_prs"][0]["new_pr_id"]

            # Scenario H: Traceability & preserved frozen signature history, docs, committee nominees
            pr_detail_res = await client.get(
                f"/api/pr/{new_active_pr_id}",
                cookies=_auth_cookies(hod),
            )
            assert pr_detail_res.status_code == 200
            pr_detail = pr_detail_res.json()
            assert pr_detail["parent_pr_id"] == data["pr_active_id"]
            assert pr_detail["financial_year"]["id"] == data["fy_26_27_id"]
            assert len(pr_detail["documents"]) >= 1
            assert any(h.get("status") == "PR Submitted" and h.get("frozen_signature_path") for h in pr_detail["history"])
            assert pr_detail["current_status"] == "in_progress"

            # Verify raw frozen signature snapshot & committee preserved in DB on reallocated PR
            async with TestSessionLocal() as verify_sess:
                copied_hist = (
                    await verify_sess.execute(
                        select(PurchaseRequestHistory).where(PurchaseRequestHistory.purchase_request_id == new_active_pr_id)
                    )
                ).scalars().all()
                assert any(h.frozen_signature_path == "signatures/test_faculty_sig.png" for h in copied_hist)

            # Verify carried AA now points to new budget in 2026-27 and retains number
            aa_list_res = await client.get("/api/administrative-approvals", cookies=_auth_cookies(dean))
            assert aa_list_res.status_code == 200
            aa_payload = aa_list_res.json()
            aa_rows = aa_payload["items"] if isinstance(aa_payload, dict) and "items" in aa_payload else aa_payload
            carried_aa = next((a for a in aa_rows if a["id"] == data["aa_pending_id"]), None)
            assert carried_aa is not None
            assert carried_aa["budget_file_id"] == res_by_orig[data["bm_aa_pending_25_id"]]["reallocated_budget_id"]

            # Scenario I (Part 1): Active PR continues from its exact pending step (HOD advance) in 2026-27
            adv_res = await client.post(
                f"/api/pr/{new_active_pr_id}/advance",
                json={"remarks": "Approved HOD step after FY budget reallocation"},
                cookies=_auth_cookies(hod),
            )
            assert adv_res.status_code == 200, f"PR advance failed: {adv_res.text}"

            # Scenario I (Part 2): Carried PO_ISSUED PR settles Bill Passing in 2026-27 without closed-FY block
            bp_step1 = await client.post(
                f"/api/pr/{new_po_pr_id}/bill-passing",
                json={
                    "invoice_number": "INV-2026-9003",
                    "invoice_date": "2026-04-10",
                    "bill_amount": 150000.0,
                    "gst_amount": 0.0,
                    "remarks": "PI submitting carried PO bill in active FY",
                },
                cookies=_auth_cookies(faculty),
            )
            assert bp_step1.status_code == 200, f"Bill passing PI draft failed: {bp_step1.text}"

            bp_step2 = await client.post(
                f"/api/pr/{new_po_pr_id}/bill-passing",
                json={"remarks": "HOD verifying carried PO bill in active FY"},
                cookies=_auth_cookies(hod),
            )
            assert bp_step2.status_code == 200, f"Bill passing HOD approval failed: {bp_step2.text}"

            bp_step3 = await client.post(
                f"/api/pr/{new_po_pr_id}/bill-passing",
                json={"remarks": "Superintendent completing carried PO bill passing"},
                cookies=_auth_cookies(sp),
            )
            assert bp_step3.status_code == 200, f"Bill passing Superintendent approval failed: {bp_step3.text}"

            # Verify Audit Log endpoint GET /api/budget/reallocations
            audit_res = await client.get("/api/budget/reallocations", cookies=dean_cookies)
            assert audit_res.status_code == 200
            audit_orig_ids = {r["original_budget_id"] for r in audit_res.json()}
            assert data["bm_active_pr_25_id"] in audit_orig_ids
            assert data["bm_unused_24_id"] in audit_orig_ids

            # Scenario J: Duplicate reallocation blocked (409)
            dup_realloc = await client.post(
                "/api/budget/reallocate",
                json={
                    "items": [
                        {
                            "budget_file_id": data["bm_active_pr_25_id"],
                            "proposed_amount": 100000.0,
                            "remarks": "Duplicate attempt",
                        }
                    ]
                },
                cookies=dean_cookies,
            )
            assert dup_realloc.status_code == 409

            # Duplicate revised file number blocked (409)
            dup_fno = await client.post(
                "/api/budget/reallocate",
                json={
                    "items": [
                        {
                            "budget_file_id": data["bm_sent_back_25_id"],
                            "proposed_amount": 180000.0,
                            "revised_file_no": "NITT/R0001/CAPEX(OH-35)/2026-27/CSE",
                            "remarks": "Duplicate file number collision check",
                        }
                    ]
                },
                cookies=dean_cookies,
            )
            assert dup_fno.status_code == 409

        # Scenario J (Concurrency): Two simultaneous reallocation requests for the exact same file (bm_sent_back_25)
        async def _concurrent_attempt(tag: str):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
                return await c.post(
                    "/api/budget/reallocate",
                    json={
                        "items": [
                            {
                                "budget_file_id": data["bm_sent_back_25_id"],
                                "proposed_amount": 180000.0,
                                "remarks": f"Concurrent attempt {tag}",
                            }
                        ]
                    },
                    cookies=dean_cookies,
                )

        r1, r2 = await asyncio.gather(_concurrent_attempt("A"), _concurrent_attempt("B"))
        statuses = sorted([r1.status_code, r2.status_code])
        assert statuses == [200, 409], f"Expected [200, 409] for concurrent requests, got {statuses}"

    finally:
        await _cleanup_reallocation_test_records(
            data["all_budget_ids"], data["all_aa_ids"], data["all_pr_ids"], data["created_fys"]
        )
