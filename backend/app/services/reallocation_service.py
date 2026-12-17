"""Budget Re-allocation service: eligibility inspection, preview, and atomic carry-forward."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Optional

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import and_, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.administrative_approval import (
    AdministrativeApproval,
    AdministrativeApprovalHistory,
    AdministrativeApprovalNominee,
)
from app.models.budget import (
    BudgetMaster,
    BudgetReallocation,
    FinancialYear,
    PhaseManager,
    ProcurementManager,
    Settings,
    SourceOfFund,
)
from app.models.inventory import Delivery, DeliveryStatus, Discrepancy, DiscrepancyStatus
from app.models.notification import Notification
from app.models.purchase_request import (
    BillPassing,
    CommercialEvaluation,
    Document,
    FinancialEvaluation,
    PRReferral,
    PurchaseOrder,
    PurchaseRequest,
    PurchaseRequestAssignment,
    PurchaseRequestFlow,
    PurchaseRequestHistory,
    PurchaseRequestItem,
    RequestStatus,
    TechnicalEvaluation,
    WorkFlowHierarchy,
)
from app.models.user import Department, RoleManager, User
from app.services.budget_service import BudgetService
from app.services.fund_ownership import authorized_fund_names, fund_name_matches

FILE_STATUSES: list[str] = [
    "Budget allocated but purchase not initiated",
    "Administrative Approval pending",
    "Purchase Indent pending",
    "Tendering pending",
    "Technical Evaluation pending",
    "Financial Sanction pending",
    "Purchase Order pending",
    "Delivery or GRN pending",
    "Bill Passing pending",
    "Sent back for correction",
    "Partially utilized budget with pending requirements",
]

WORKFLOW_STAGES: list[str] = [
    "Budget Allocated (Not Initiated)",
    "Administrative Approval",
    "Purchase Indent",
    "Tendering",
    "Technical Evaluation",
    "Financial Sanction",
    "Purchase Order",
    "Delivery / GRN",
    "Bill Passing",
]

_AA_TO_PR_METHOD: dict[str, str] = {
    "pac": "proprietary purchase",
    "proprietary purchase": "proprietary purchase",
    "nomination": "proprietary purchase",
    "single tender": "proprietary purchase",
    "limited tender enquiry": "limited tender",
    "limited tender": "limited tender",
    "global tender enquiry": "cppp",
    "global tender": "cppp",
    "open tender": "cppp",
    "gem": "gem",
    "cppp": "cppp",
    "direct purchase (gfr 154)": "direct purchase",
    "direct purchase": "direct purchase",
    "committee purchase (gfr 155)": "direct purchase",
    "committee purchase": "direct purchase",
    "rate contract": "direct purchase",
    "local purchase": "direct purchase",
}

_ACTIVE_PR_STATUSES = {
    RequestStatus.PR_SUBMITTED,
    RequestStatus.IN_PROGRESS,
    RequestStatus.SENT_BACK,
    RequestStatus.BUDGET_FILE_ALLOCATION,
}


async def allocate_next_permanent_budget_serial(
    db: AsyncSession,
    department_id: int,
    source_of_fund: str,
    financial_year_id: int,
    *,
    lock: bool = True,
    extra_existing_upper: Optional[set[str]] = None,
) -> int:
    """Compute the next permanent budget serial within (financial_year_id, department_id, source_of_fund).

    Uses the exact same PostgreSQL transaction advisory lock key as regular budget creation
    (`budget_fno:{fy}:{dept}:{fund}:P`) and counts existing permanent numbers in BOTH
    `NITT/F.NO.{serial}/...` and `NITT/R{serial}/...` formats (excluding `TEMP/`).
    """
    if lock and db.bind and db.bind.dialect.name == "postgresql":
        lock_key = f"budget_fno:{financial_year_id}:{department_id}:{source_of_fund.upper()}:P"
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock_key})

    bm_rows = (
        await db.execute(
            select(BudgetMaster.file_no).where(
                and_(
                    BudgetMaster.department_id == department_id,
                    func.upper(BudgetMaster.source_of_fund) == source_of_fund.upper(),
                    BudgetMaster.financial_year_id == financial_year_id,
                    ~BudgetMaster.file_no.ilike("TEMP/%"),
                )
            )
        )
    ).scalars().all()

    re_rows = (
        await db.execute(
            select(BudgetReallocation.revised_file_no)
            .join(BudgetMaster, BudgetReallocation.original_budget_id == BudgetMaster.id)
            .where(
                and_(
                    BudgetMaster.department_id == department_id,
                    func.upper(BudgetMaster.source_of_fund) == source_of_fund.upper(),
                    BudgetReallocation.target_financial_year_id == financial_year_id,
                    ~BudgetReallocation.revised_file_no.ilike("TEMP/%"),
                )
            )
        )
    ).scalars().all()

    parsed_nums: list[int] = []
    all_candidates = list(bm_rows) + list(re_rows) + list(extra_existing_upper or [])
    for fno in all_candidates:
        if not fno or str(fno).upper().startswith("TEMP/"):
            continue
        m = re.search(r"^NITT/(?:F\.No\.?|R)(\d+)/", str(fno).strip(), re.IGNORECASE)
        if m:
            parsed_nums.append(int(m.group(1)))

    return max(parsed_nums, default=0) + 1


async def next_global_budget_serial(db: AsyncSession, department_id: Optional[int] = None, financial_year_id: Optional[int] = None) -> int:
    """Backward-compatible wrapper; prefers allocate_next_permanent_budget_serial when fund is known."""
    if department_id and financial_year_id:
        seq_name = f"budget_dept_{int(department_id)}_fy_{int(financial_year_id)}_seq"
        await db.execute(text(f"CREATE SEQUENCE IF NOT EXISTS {seq_name} START 1"))
        seq_val = (await db.execute(text(f"SELECT nextval('{seq_name}')"))).scalar_one()
        return int(seq_val)
    await db.execute(text("CREATE SEQUENCE IF NOT EXISTS budget_global_file_seq START 1"))
    seq_val = (await db.execute(text("SELECT nextval('budget_global_file_seq')"))).scalar_one()
    return int(seq_val)


async def next_reallocation_code(
    db: AsyncSession,
    department_id: Optional[int] = None,
    financial_year_id: Optional[int] = None,
    source_of_fund: Optional[str] = None,
    *,
    lock: bool = True,
    extra_existing_upper: Optional[set[str]] = None,
) -> str:
    """Generate the next sequential reallocation number (R0001, R0002, ...) sharing the permanent F.NO. sequence."""
    if department_id and financial_year_id and source_of_fund:
        seq_val = await allocate_next_permanent_budget_serial(
            db,
            department_id=department_id,
            source_of_fund=source_of_fund,
            financial_year_id=financial_year_id,
            lock=lock,
            extra_existing_upper=extra_existing_upper,
        )
        return f"R{seq_val:04d}"
    seq_val = await next_global_budget_serial(db, department_id=department_id, financial_year_id=financial_year_id)
    return f"R{seq_val:04d}"


def derive_revised_file_no(
    old_file_no: str,
    source_fy_label: str,
    target_fy_label: str,
    existing_upper: Optional[set[str]] = None,
    reallocation_code: Optional[str] = None,
) -> str:
    """Derive a revised budget file number matching the institutional NITT/Rxxx/FUND/FY/DEPT convention."""
    code = reallocation_code or "R001"
    base = (old_file_no or "").strip()
    if not base:
        base = f"NITT/{code}/GEN/{target_fy_label}/GEN"
    else:
        # Convert TEMP/ requests into permanent NITT/ allocations upon Dean Budget reallocation
        if base.upper().startswith("TEMP/"):
            base = "NITT/" + base[5:]
        if source_fy_label:
            base = re.sub(re.escape(source_fy_label), target_fy_label, base, flags=re.IGNORECASE)
        if reallocation_code:
            if re.search(r"/(?:F\.No\.?|R)\d+/", base, flags=re.IGNORECASE):
                base = re.sub(r"/(?:F\.No\.?|R)\d+/", f"/{code}/", base, count=1, flags=re.IGNORECASE)
            else:
                base = re.sub(r"F\.No\.?", "R", base, flags=re.IGNORECASE)
        else:
            base = re.sub(r"F\.No\.?", "R", base, flags=re.IGNORECASE)
        if target_fy_label and target_fy_label.upper() not in base.upper():
            base = f"{base}/{target_fy_label}"

    candidate = base[:64]
    if existing_upper is None:
        return candidate

    if candidate.upper() not in existing_upper:
        return candidate

    suffix_idx = 2
    while True:
        suffix = f"-R{suffix_idx}"
        trimmed = base[: 64 - len(suffix)]
        cand = f"{trimmed}{suffix}"
        if cand.upper() not in existing_upper:
            return cand
        suffix_idx += 1


def _resolve_aa_pending_with(aa: AdministrativeApproval) -> str:
    pending = aa.pending_with or "-"
    if pending.startswith("Nominee "):
        try:
            step_order = int(pending.split(" ", 1)[1])
            nom = next((n for n in (aa.nominees or []) if n.step_order == step_order), None)
            if nom and nom.nominee:
                return f"Nominee {step_order} ({nom.nominee.name})"
        except (ValueError, IndexError):
            pass
    return pending


def _match_procurement_from_aa(
    mode_of_procurement: Optional[str],
    procs: list[ProcurementManager],
) -> Optional[ProcurementManager]:
    if not mode_of_procurement or not procs:
        return None
    mop_key = mode_of_procurement.lower().strip()
    canonical = _AA_TO_PR_METHOD.get(mop_key)
    for proc in procs:
        pname = proc.name.lower()
        if canonical:
            if pname == canonical or pname in canonical or canonical in pname:
                return proc
        elif mop_key in pname or pname in mop_key:
            return proc
    return None


async def resolve_target_and_previous_fys(
    db: AsyncSession,
    target_financial_year_id: Optional[int] = None,
) -> tuple[FinancialYear, list[FinancialYear]]:
    """Resolve the active target FY and all strictly previous financial years."""
    fys_res = await db.execute(select(FinancialYear).order_by(FinancialYear.start_date.desc()))
    all_fys = list(fys_res.scalars().all())
    if not all_fys:
        raise HTTPException(status_code=400, detail="No financial years configured in the system.")

    target_fy: Optional[FinancialYear] = None
    if target_financial_year_id is not None:
        target_fy = next((fy for fy in all_fys if fy.id == target_financial_year_id), None)
        if not target_fy:
            raise HTTPException(status_code=404, detail="Target financial year not found.")
        if target_fy.is_closed:
            raise HTTPException(status_code=400, detail="Target financial year is closed and cannot receive reallocations.")
        if not target_fy.is_active:
            raise HTTPException(status_code=400, detail="Target financial year must be the active financial year.")
    else:
        target_fy = next((fy for fy in all_fys if fy.is_active and not fy.is_closed), None)
        if not target_fy:
            raise HTTPException(status_code=400, detail="No active unclosed financial year found for reallocation.")

    previous_fys = [
        fy
        for fy in all_fys
        if fy.id != target_fy.id and (fy.start_date < target_fy.start_date or fy.is_closed)
    ]
    return target_fy, previous_fys


async def _resolve_pr_pending_with(
    db: AsyncSession,
    pr: PurchaseRequest,
    wf_steps_cache: dict[tuple, list[WorkFlowHierarchy]],
    sof_name_to_id: dict[str, int],
    bm_sof: Optional[str],
) -> tuple[str, str]:
    """Return (workflow_stage, pending_with) for an active pre-PO PurchaseRequest."""
    if pr.current_status == RequestStatus.BUDGET_FILE_ALLOCATION:
        return "Purchase Indent", "Dean P&D (Budget)"

    phase_name = pr.flow.phase.phase_name if (pr.flow and pr.flow.phase) else None
    stage_map = {
        "Indent and Detailed Tech Specification": "Purchase Indent",
        "Administrative Approval": "Purchase Indent",
        "Tendering": "Tendering",
        "Technical Evaluation": "Technical Evaluation",
        "Financial Sanction": "Financial Sanction",
        "Purchase Order": "Purchase Order",
    }
    workflow_stage = stage_map.get(phase_name or "", "Purchase Indent")

    if not pr.flow:
        return workflow_stage, pr.initiator.name if pr.initiator else "Department / PI"

    sof_id = None
    if bm_sof:
        candidate_sof_id = sof_name_to_id.get(bm_sof)
        if candidate_sof_id is None:
            for sname, sid in sof_name_to_id.items():
                if sname.lower().startswith(bm_sof.lower() + " "):
                    candidate_sof_id = sid
                    break
        if candidate_sof_id is not None:
            key_sof = (pr.category_id, pr.procurement_id, pr.purchase_type, pr.flow.phase_id, candidate_sof_id)
            if key_sof not in wf_steps_cache:
                res = await db.execute(
                    select(WorkFlowHierarchy)
                    .options(selectinload(WorkFlowHierarchy.role), selectinload(WorkFlowHierarchy.user))
                    .where(
                        and_(
                            WorkFlowHierarchy.category_id == pr.category_id,
                            WorkFlowHierarchy.procurement_id == pr.procurement_id,
                            WorkFlowHierarchy.purchase_type == pr.purchase_type,
                            WorkFlowHierarchy.phase_id == pr.flow.phase_id,
                            WorkFlowHierarchy.is_enabled == True,
                            WorkFlowHierarchy.source_of_fund_id == candidate_sof_id,
                        )
                    )
                    .order_by(WorkFlowHierarchy.step_order)
                )
                wf_steps_cache[key_sof] = list(res.scalars().all())
            if wf_steps_cache[key_sof]:
                sof_id = candidate_sof_id

    key = (pr.category_id, pr.procurement_id, pr.purchase_type, pr.flow.phase_id, sof_id)
    if key not in wf_steps_cache:
        res = await db.execute(
            select(WorkFlowHierarchy)
            .options(selectinload(WorkFlowHierarchy.role), selectinload(WorkFlowHierarchy.user))
            .where(
                and_(
                    WorkFlowHierarchy.category_id == pr.category_id,
                    WorkFlowHierarchy.procurement_id == pr.procurement_id,
                    WorkFlowHierarchy.purchase_type == pr.purchase_type,
                    WorkFlowHierarchy.phase_id == pr.flow.phase_id,
                    WorkFlowHierarchy.is_enabled == True,
                    WorkFlowHierarchy.source_of_fund_id == sof_id,
                )
            )
            .order_by(WorkFlowHierarchy.step_order)
        )
        wf_steps_cache[key] = list(res.scalars().all())

    step = next((s for s in wf_steps_cache[key] if s.step_order == pr.flow.step_order), None)
    if not step:
        return workflow_stage, pr.initiator.name if pr.initiator else "Pending Approval"

    if step.user_type == "da_assigner":
        return workflow_stage, "Superintendent S&P (DA Assigner)"
    if step.user_type == "verifier_da" or step.user_group == "verifier_da":
        if pr.assignments:
            da = pr.assignments[-1].assigned_da
            return workflow_stage, f"Dealing Assistant ({da.name})" if da else "Dealing Assistant"
        return workflow_stage, "Dealing Assistant"
    if step.user_type == "purchase_initiator":
        return workflow_stage, f"PI ({pr.initiator.name})" if pr.initiator else "Purchase Initiator"
    if step.user_type == "tech_evaluation":
        return workflow_stage, "Technical Committee"
    if step.user_type == "user" and step.user:
        return workflow_stage, step.user.name
    if step.role:
        if step.role.value == "hod" and pr.initiator and pr.initiator.department:
            return workflow_stage, f"HOD ({pr.initiator.department.short_code})"
        return workflow_stage, step.role.name
    if step.user_group:
        return workflow_stage, step.user_group.replace("_", " ").title()
    return workflow_stage, "Pending Approval"


def _compute_budget_unit_and_qty(old_bm: BudgetMaster, proposed_amount: float) -> tuple[float, int]:
    """Keep unit_cost * quantity synchronized with total_allocation on reallocated files."""
    if abs(proposed_amount - float(old_bm.total_allocation or 0.0)) < 0.01:
        return float(old_bm.unit_cost), int(old_bm.quantity)
    old_unit = float(old_bm.unit_cost or 0.0)
    if old_unit > 0:
        ratio = proposed_amount / old_unit
        nearest_qty = int(round(ratio))
        if nearest_qty >= 1 and abs(ratio - nearest_qty) < 1e-4:
            return old_unit, nearest_qty
    return round(proposed_amount, 2), 1


async def _analyze_budgets(
    db: AsyncSession,
    budgets: list[BudgetMaster],
    target_fy: FinancialYear,
    existing_file_nos_upper: set[str],
    procs: list[ProcurementManager],
    sof_name_to_id: dict[str, int],
) -> list[dict[str, Any]]:
    """Compute eligibility, workflow state, financial reconciliation, and carry-forward details for budget files."""
    if not budgets:
        return []

    budget_ids = [b.id for b in budgets]

    # Batch load AAs linked to these budgets
    aa_res = await db.execute(
        select(AdministrativeApproval)
        .options(
            selectinload(AdministrativeApproval.pi).selectinload(User.department),
            selectinload(AdministrativeApproval.nominees).selectinload(AdministrativeApprovalNominee.nominee),
            selectinload(AdministrativeApproval.history).selectinload(AdministrativeApprovalHistory.approver),
        )
        .where(AdministrativeApproval.budget_file_id.in_(budget_ids))
        .order_by(AdministrativeApproval.created_at.desc(), AdministrativeApproval.id.desc())
    )
    aas_by_bm: dict[int, list[AdministrativeApproval]] = defaultdict(list)
    for aa in aa_res.scalars().all():
        aas_by_bm[aa.budget_file_id].append(aa)

    # Batch load PR items and PRs linked to these budgets
    pri_res = await db.execute(
        select(PurchaseRequestItem)
        .options(
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.initiator).selectinload(User.department),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.procurement),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.purchase_category),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.flow).selectinload(PurchaseRequestFlow.phase),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.assignments).selectinload(PurchaseRequestAssignment.assigned_da),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.purchase_order),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.deliveries).selectinload(Delivery.items),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.bill_passing),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.items),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.administrative_approval),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.history),
        )
        .where(PurchaseRequestItem.budget_file_id.in_(budget_ids))
    )
    pr_items_by_bm: dict[int, list[PurchaseRequestItem]] = defaultdict(list)
    for item in pri_res.scalars().all():
        pr_items_by_bm[item.budget_file_id].append(item)

    # Batch load open discrepancies for deliveries on PO_ISSUED PRs
    po_pr_ids = {
        it.purchase_request_id
        for items in pr_items_by_bm.values()
        for it in items
        if it.purchase_request and it.purchase_request.current_status == RequestStatus.PO_ISSUED
    }
    open_disc_delivery_ids: set[int] = set()
    if po_pr_ids:
        from app.models.inventory import DeliveryItem as _DI
        disc_res = await db.execute(
            select(Delivery.id)
            .join(_DI, _DI.delivery_id == Delivery.id)
            .join(Discrepancy, Discrepancy.delivery_item_id == _DI.id)
            .where(
                and_(
                    Delivery.po_id.in_(list(po_pr_ids)),
                    Discrepancy.status == DiscrepancyStatus.OPEN,
                )
            )
        )
        open_disc_delivery_ids = {row[0] for row in disc_res.all()}

    # Batch load reallocations out from these budgets
    realloc_res = await db.execute(
        select(BudgetReallocation)
        .options(selectinload(BudgetReallocation.reallocated_budget), selectinload(BudgetReallocation.reallocated_by))
        .where(BudgetReallocation.original_budget_id.in_(budget_ids))
        .order_by(BudgetReallocation.created_at.desc(), BudgetReallocation.id.desc())
    )
    reallocs_by_bm: dict[int, list[BudgetReallocation]] = defaultdict(list)
    for r in realloc_res.scalars().all():
        reallocs_by_bm[r.original_budget_id].append(r)

    # Detect legacy rollover targets in target_fy (or later FYs) where parent_budget_id wasn't set
    later_bm_res = await db.execute(
        select(BudgetMaster)
        .join(FinancialYear, BudgetMaster.financial_year_id == FinancialYear.id)
        .where(
            and_(
                FinancialYear.start_date >= target_fy.start_date,
                BudgetMaster.is_revision == True,
                BudgetMaster.parent_budget_id == None,
            )
        )
    )
    legacy_rev_by_fno_dept: dict[tuple[str, Optional[int]], BudgetMaster] = {}
    for lbm in later_bm_res.scalars().all():
        legacy_rev_by_fno_dept[(lbm.file_no.upper(), lbm.department_id)] = lbm

    wf_steps_cache: dict[tuple, list[WorkFlowHierarchy]] = {}
    analyzed: list[dict[str, Any]] = []

    for bm in budgets:
        fy_label = bm.financial_year.label if bm.financial_year else ""
        bm_aas = aas_by_bm.get(bm.id, [])
        bm_pr_items = pr_items_by_bm.get(bm.id, [])
        reallocs = reallocs_by_bm.get(bm.id, [])

        # Deduplicate PRs for this budget file and track amount per PR on this budget file
        prs_by_id: dict[int, PurchaseRequest] = {}
        pr_bm_amount: dict[int, float] = defaultdict(float)
        for it in bm_pr_items:
            if it.purchase_request:
                prs_by_id[it.purchase_request.id] = it.purchase_request
                pr_bm_amount[it.purchase_request.id] += float(it.estimated_total or 0.0)
        bm_prs = sorted(prs_by_id.values(), key=lambda p: (p.created_at or datetime.min, p.id), reverse=True)

        aa_ids_linked_to_prs = {p.administrative_approval_id for p in bm_prs if p.administrative_approval_id}

        completed_prs = [p for p in bm_prs if p.current_status == RequestStatus.COMPLETED]
        po_issued_prs = [p for p in bm_prs if p.current_status == RequestStatus.PO_ISSUED]
        active_pre_po_prs = [p for p in bm_prs if p.current_status in _ACTIVE_PR_STATUSES]
        rolled_over_prs = [p for p in bm_prs if p.current_status == RequestStatus.ROLLED_OVER]
        rejected_prs = [p for p in bm_prs if p.current_status == RequestStatus.REJECTED]
        cancelled_prs = [p for p in bm_prs if p.current_status == RequestStatus.CANCELLED]

        pending_aas = [
            aa for aa in bm_aas if aa.status not in ("Administrative Approval Granted", "Rejected")
        ]
        granted_unlinked_aas = [
            aa
            for aa in bm_aas
            if aa.status == "Administrative Approval Granted" and aa.id not in aa_ids_linked_to_prs
        ]
        rejected_aas = [aa for aa in bm_aas if aa.status == "Rejected"]

        original_allocation = round(float(bm.total_allocation or 0.0), 2)
        unbilled_po_commitment = round(sum(pr_bm_amount[p.id] for p in po_issued_prs), 2)
        db_utilized = round(float(bm.utilized_amount or 0.0), 2)
        db_committed = round(float(bm.committed_amount or 0.0), 2)

        settled_utilized = round(max(0.0, db_utilized - unbilled_po_commitment), 2)
        pre_po_committed = round(max(0.0, db_committed), 2)
        outstanding_commitments = round(pre_po_committed + unbilled_po_commitment, 2)
        available_balance = round(max(0.0, original_allocation - settled_utilized - outstanding_commitments), 2)

        # Check prior reallocations (new table + legacy rollover check)
        already_reallocated = round(sum(float(r.reallocated_amount or 0.0) for r in reallocs), 2)
        legacy_target_bm = None
        if already_reallocated == 0.0:
            derived_no = derive_revised_file_no(bm.file_no, fy_label, target_fy.label, None).upper()
            legacy_target_bm = legacy_rev_by_fno_dept.get((derived_no, bm.department_id))
            if legacy_target_bm and rolled_over_prs:
                already_reallocated = round(float(legacy_target_bm.total_allocation or 0.0), 2)

        raw_eligible = round(max(0.0, original_allocation - settled_utilized), 2)
        eligible_amount = round(max(0.0, raw_eligible - already_reallocated), 2)

        # Minimum required to cover carried active workflows
        carried_pr_amount = sum(pr_bm_amount[p.id] for p in active_pre_po_prs) + unbilled_po_commitment
        carried_aa_amount = sum(float(aa.total_cost or 0.0) for aa in granted_unlinked_aas)
        carried_commitments_required = round(min(eligible_amount, carried_pr_amount + carried_aa_amount), 2)
        if carried_pr_amount + carried_aa_amount > eligible_amount + 0.01:
            carried_commitments_required = round(carried_pr_amount + carried_aa_amount, 2)

        has_active_workflows = bool(po_issued_prs or active_pre_po_prs or pending_aas or granted_unlinked_aas)
        is_partially_utilized = settled_utilized > 0.01 and eligible_amount > 0.01

        # Determine file_status, workflow_stage, pending_with, procurement method, eligibility
        workflow_stage = "Budget Allocated (Not Initiated)"
        file_status = "Budget allocated but purchase not initiated"
        pending_with = bm.allocated_initiator.name if bm.allocated_initiator else "Department / HOD"
        procurement_id: Optional[int] = None
        procurement_name: Optional[str] = None
        aa_numbers = [aa.aa_number for aa in bm_aas if aa.aa_number]
        icr_numbers = [p.icr_number for p in bm_prs if p.icr_number]
        po_numbers = [p.purchase_order.po_number for p in bm_prs if p.purchase_order and p.purchase_order.po_number]

        is_eligible = True
        exclusion_reason: Optional[str] = None
        reallocation_status = "Eligible (Not Reallocated)"

        if (already_reallocated > 0.01 or legacy_target_bm is not None) and eligible_amount <= 0.01 and not has_active_workflows:
            is_eligible = False
            file_status = "Fully Reallocated"
            workflow_stage = "Reallocated"
            pending_with = "-"
            reallocation_status = "Fully Reallocated"
            exclusion_reason = "Already fully reallocated to target financial year"
        elif po_issued_prs:
            primary_pr = po_issued_prs[0]
            procurement_id = primary_pr.procurement_id
            procurement_name = primary_pr.procurement.name if primary_pr.procurement else None
            if primary_pr.bill_passing:
                bp_status = (primary_pr.bill_passing.extra_info or {}).get("status", "pending_hod")
                file_status = "Bill Passing pending"
                workflow_stage = "Bill Passing"
                if bp_status == "pending_hod":
                    dept_code = (
                        primary_pr.initiator.department.short_code
                        if primary_pr.initiator and primary_pr.initiator.department
                        else ""
                    )
                    pending_with = f"HOD ({dept_code})" if dept_code else "HOD"
                elif bp_status == "pending_superintendent":
                    pending_with = "Superintendent S&P"
                else:
                    pending_with = "Stores & Purchase"
            else:
                deliveries = primary_pr.deliveries or []
                has_verified = any(
                    d.status == DeliveryStatus.VERIFIED and d.id not in open_disc_delivery_ids
                    for d in deliveries
                )
                if has_verified:
                    file_status = "Bill Passing pending"
                    workflow_stage = "Bill Passing"
                    pending_with = f"PI ({primary_pr.initiator.name})" if primary_pr.initiator else "Purchase Initiator"
                elif primary_pr.purchase_order is None:
                    file_status = "Purchase Order pending"
                    workflow_stage = "Purchase Order"
                    pending_with = "Stores (DA / Superintendent) - Issue PO"
                else:
                    file_status = "Delivery or GRN pending"
                    workflow_stage = "Delivery / GRN"
                    d0 = deliveries[0] if deliveries else None
                    if not d0 or d0.status == DeliveryStatus.PENDING:
                        pending_with = f"PI ({primary_pr.initiator.name}) - Confirm Delivery" if primary_pr.initiator else "Purchase Initiator"
                    elif d0.status == DeliveryStatus.INITIATOR_CONFIRMED:
                        pending_with = "HOD & Stores - Receipt Logging"
                    elif d0.status == DeliveryStatus.DEPT_LOGGED:
                        pending_with = "Stores (DA / SP) - GRN Verification"
                    elif d0.status == DeliveryStatus.STORES_LOGGED:
                        pending_with = "Director / Apex - GRN Approval"
                    elif d0.status == DeliveryStatus.DISCREPANCY:
                        pending_with = "Stores / HOD - Resolve Discrepancy"
                    else:
                        pending_with = "Stores & Purchase"
        elif active_pre_po_prs:
            primary_pr = active_pre_po_prs[0]
            procurement_id = primary_pr.procurement_id
            procurement_name = primary_pr.procurement.name if primary_pr.procurement else None
            workflow_stage, pending_with = await _resolve_pr_pending_with(
                db, primary_pr, wf_steps_cache, sof_name_to_id, bm.source_of_fund
            )
            if primary_pr.current_status == RequestStatus.SENT_BACK:
                file_status = "Sent back for correction"
            elif primary_pr.current_status == RequestStatus.BUDGET_FILE_ALLOCATION:
                file_status = "Purchase Indent pending"
            else:
                status_by_stage = {
                    "Purchase Indent": "Purchase Indent pending",
                    "Tendering": "Tendering pending",
                    "Technical Evaluation": "Technical Evaluation pending",
                    "Financial Sanction": "Financial Sanction pending",
                    "Purchase Order": "Purchase Order pending",
                }
                file_status = status_by_stage.get(workflow_stage, "Purchase Indent pending")
        elif pending_aas:
            primary_aa = pending_aas[0]
            matched_proc = _match_procurement_from_aa(primary_aa.mode_of_procurement, procs)
            procurement_id = matched_proc.id if matched_proc else None
            procurement_name = matched_proc.name if matched_proc else primary_aa.mode_of_procurement
            workflow_stage = "Administrative Approval"
            pending_with = _resolve_aa_pending_with(primary_aa)
            if "returned" in (primary_aa.status or "").lower():
                file_status = "Sent back for correction"
            else:
                file_status = "Administrative Approval pending"
        elif granted_unlinked_aas:
            primary_aa = granted_unlinked_aas[0]
            matched_proc = _match_procurement_from_aa(primary_aa.mode_of_procurement, procs)
            procurement_id = matched_proc.id if matched_proc else None
            procurement_name = matched_proc.name if matched_proc else primary_aa.mode_of_procurement
            workflow_stage = "Purchase Indent"
            file_status = "Purchase Indent pending"
            pending_with = f"PI ({primary_aa.pi.name})" if primary_aa.pi else "Purchase Initiator"
        else:
            # No active workflows remain on this budget file
            if is_partially_utilized:
                # Completed partial spend with remaining unallocated balance
                file_status = "Partially utilized budget with pending requirements"
                workflow_stage = "Budget Allocated (Not Initiated)"
                pending_with = bm.allocated_initiator.name if bm.allocated_initiator else "Department / HOD"
            elif completed_prs or (settled_utilized >= original_allocation - 0.01 and original_allocation > 0):
                is_eligible = False
                file_status = "Completed"
                workflow_stage = "Completed"
                pending_with = "-"
                reallocation_status = "Excluded - Completed"
                exclusion_reason = "Purchase cycle is completed"
            elif cancelled_prs:
                is_eligible = False
                file_status = "Cancelled"
                workflow_stage = "Cancelled"
                pending_with = "-"
                reallocation_status = "Excluded - Cancelled"
                exclusion_reason = "Purchase request was cancelled"
            elif rejected_prs or rejected_aas:
                is_eligible = False
                file_status = "Rejected"
                workflow_stage = "Rejected"
                pending_with = "-"
                reallocation_status = "Excluded - Rejected"
                exclusion_reason = "Administrative approval or purchase request was rejected"
            elif eligible_amount > 0.01:
                file_status = "Budget allocated but purchase not initiated"
                workflow_stage = "Budget Allocated (Not Initiated)"
                pending_with = bm.allocated_initiator.name if bm.allocated_initiator else "Department / HOD"
            else:
                is_eligible = False
                file_status = "Zero Balance"
                workflow_stage = "Closed"
                pending_with = "-"
                reallocation_status = "Ineligible (Zero Balance)"
                exclusion_reason = "No remaining eligible balance"

        if is_eligible and eligible_amount <= 0.01 and not has_active_workflows:
            is_eligible = False
            reallocation_status = "Ineligible (Zero Balance)"
            exclusion_reason = "No eligible balance remaining"

        if is_eligible:
            if already_reallocated > 0.01:
                reallocation_status = "Partially Reallocated"
            else:
                reallocation_status = "Eligible (Not Reallocated)"

        proposed_revised_file_no = (
            derive_revised_file_no(bm.file_no, fy_label, target_fy.label, existing_file_nos_upper)
            if is_eligible
            else None
        )

        # Build item summary description
        item_desc = bm.item_name
        if po_issued_prs or active_pre_po_prs:
            lead_pr = (po_issued_prs + active_pre_po_prs)[0]
            matching_items = [it.item_description for it in lead_pr.items if it.budget_file_id == bm.id and it.item_description]
            if matching_items and matching_items[0] != bm.item_name:
                item_desc = f"{bm.item_name} — {matching_items[0]}"
        elif pending_aas or granted_unlinked_aas:
            lead_aa = (pending_aas + granted_unlinked_aas)[0]
            if lead_aa.item_description and lead_aa.item_description != bm.item_name:
                item_desc = f"{bm.item_name} — {lead_aa.item_description}"

        analyzed.append(
            {
                "id": bm.id,
                "original_budget_id": bm.id,
                "original_file_no": bm.file_no,
                "file_no": bm.file_no,
                "is_temporary": bm.file_no.upper().startswith("TEMP/"),
                "is_revision": bool(bm.is_revision),
                "financial_year_id": bm.financial_year_id,
                "financial_year": fy_label,
                "target_financial_year_id": target_fy.id,
                "target_financial_year": target_fy.label,
                "department_id": bm.department_id,
                "department_code": bm.department.short_code if bm.department else str(bm.department_id or "-"),
                "department_name": bm.department.name if bm.department else "-",
                "source_of_fund": bm.source_of_fund,
                "item_category": bm.category,
                "item_name": bm.item_name,
                "item_description": item_desc,
                "unit_cost": bm.unit_cost,
                "quantity": bm.quantity,
                "original_allocated_amount": original_allocation,
                "utilized_amount": settled_utilized,
                "raw_db_utilized_amount": db_utilized,
                "pre_po_committed_amount": pre_po_committed,
                "unbilled_po_commitment": unbilled_po_commitment,
                "committed_amount": outstanding_commitments,
                "available_balance": available_balance,
                "already_reallocated_amount": already_reallocated,
                "eligible_reallocation_amount": eligible_amount,
                "minimum_reallocation_amount": carried_commitments_required,
                "proposed_reallocation_amount": eligible_amount if is_eligible else 0.0,
                "proposed_revised_file_no": proposed_revised_file_no,
                "workflow_stage": workflow_stage,
                "file_status": file_status,
                "is_partially_utilized": is_partially_utilized,
                "pending_with": pending_with,
                "reallocation_status": reallocation_status,
                "is_eligible": is_eligible,
                "exclusion_reason": exclusion_reason,
                "procurement_id": procurement_id,
                "procurement_method": procurement_name,
                "aa_numbers": aa_numbers,
                "icr_numbers": icr_numbers,
                "po_numbers": po_numbers,
                "has_po_commitment": unbilled_po_commitment > 0.01 or bool(po_issued_prs),
                "carried_aa_ids": [aa.id for aa in (pending_aas + granted_unlinked_aas)],
                "carried_pr_ids": [p.id for p in (active_pre_po_prs + po_issued_prs)],
                "remarks": bm.remarks,
                "project_code": bm.project_code,
                "principal_investigator": bm.principal_investigator,
                "created_at": bm.created_at.isoformat() if bm.created_at else None,
            }
        )

    return analyzed


async def _load_filter_master_options(
    db: AsyncSession,
    previous_fys: list[FinancialYear],
) -> dict[str, Any]:
    """Load database master data for all reallocation UI filters."""
    depts_res = await db.execute(select(Department).order_by(Department.short_code))
    depts = [{"id": d.id, "name": d.name, "short_code": d.short_code} for d in depts_res.scalars().all()]

    sof_res = await db.execute(select(SourceOfFund).where(SourceOfFund.is_active == True).order_by(SourceOfFund.name))
    sofs = [s.name for s in sof_res.scalars().all()]
    if not sofs:
        s_exp = (await db.execute(select(Settings).where(Settings.key_name == "budget_source_of_fund_categories"))).scalar_one_or_none()
        if s_exp:
            sofs = [c.strip() for c in s_exp.value.split(",") if c.strip()]

    s_item = (await db.execute(select(Settings).where(Settings.key_name == "budget_item_categories"))).scalar_one_or_none()
    item_categories = (
        [c.strip() for c in s_item.value.split(",") if c.strip()]
        if s_item
        else ["computer", "lab_equipment", "software", "furniture"]
    )

    # Include any distinct categories present on previous-FY budget records so no DB values are hidden
    prev_fy_ids = [fy.id for fy in previous_fys]
    if prev_fy_ids:
        extra_sofs = (
            await db.execute(select(BudgetMaster.source_of_fund).where(BudgetMaster.financial_year_id.in_(prev_fy_ids)).distinct())
        ).scalars().all()
        for val in extra_sofs:
            if val and val not in sofs:
                sofs.append(val)
        extra_cats = (
            await db.execute(select(BudgetMaster.category).where(BudgetMaster.financial_year_id.in_(prev_fy_ids)).distinct())
        ).scalars().all()
        for val in extra_cats:
            if val and val not in item_categories:
                item_categories.append(val)

    procs_res = await db.execute(select(ProcurementManager).order_by(ProcurementManager.name))
    procs = [{"id": p.id, "name": p.name} for p in procs_res.scalars().all()]

    return {
        "financial_years": [
            {"id": fy.id, "label": fy.label, "is_closed": fy.is_closed, "start_date": fy.start_date.isoformat(), "end_date": fy.end_date.isoformat()}
            for fy in previous_fys
        ],
        "departments": depts,
        "source_of_funds": sorted(sofs),
        "item_categories": sorted(item_categories),
        "procurement_methods": procs,
        "workflow_stages": WORKFLOW_STAGES,
        "file_statuses": FILE_STATUSES,
    }


async def list_reallocation_candidates(
    db: AsyncSession,
    *,
    target_financial_year_id: Optional[int] = None,
    financial_year_id: Optional[int] = None,
    department_id: Optional[int] = None,
    source_of_fund: Optional[str] = None,
    item_category: Optional[str] = None,
    procurement_id: Optional[int] = None,
    workflow_stage: Optional[str] = None,
    file_status: Optional[str] = None,
    search: Optional[str] = None,
    include_excluded: bool = False,
    actor: Optional[User] = None,
) -> dict[str, Any]:
    """Fetch and filter incomplete previous-FY budget files eligible for reallocation."""
    target_fy, previous_fys = await resolve_target_and_previous_fys(db, target_financial_year_id)
    filter_options = await _load_filter_master_options(db, previous_fys)

    if not previous_fys:
        return {
            "target_financial_year": {
                "id": target_fy.id,
                "label": target_fy.label,
                "start_date": target_fy.start_date.isoformat(),
                "end_date": target_fy.end_date.isoformat(),
            },
            "items": [],
            "total": 0,
            "summary": {
                "eligible_count": 0,
                "excluded_count": 0,
                "total_original_allocation": 0.0,
                "total_utilized": 0.0,
                "total_committed": 0.0,
                "total_available": 0.0,
                "total_eligible_amount": 0.0,
            },
            "filter_options": filter_options,
        }

    prev_fy_ids = [fy.id for fy in previous_fys]
    if financial_year_id is not None:
        if financial_year_id not in prev_fy_ids:
            raise HTTPException(status_code=400, detail="Selected Financial Year is not a previous financial year.")
        query_fy_ids = [financial_year_id]
    else:
        query_fy_ids = prev_fy_ids

    stmt = (
        select(BudgetMaster)
        .options(
            selectinload(BudgetMaster.department),
            selectinload(BudgetMaster.financial_year),
            selectinload(BudgetMaster.allocated_initiator),
            selectinload(BudgetMaster.expert1),
            selectinload(BudgetMaster.expert2),
            selectinload(BudgetMaster.director_faculty),
        )
        .where(BudgetMaster.financial_year_id.in_(query_fy_ids))
        .order_by(BudgetMaster.financial_year_id.desc(), BudgetMaster.department_id, BudgetMaster.id)
    )
    if department_id is not None:
        stmt = stmt.where(BudgetMaster.department_id == department_id)
    if source_of_fund:
        stmt = stmt.where(func.lower(BudgetMaster.source_of_fund) == source_of_fund.strip().lower())
    if item_category:
        stmt = stmt.where(func.lower(BudgetMaster.category) == item_category.strip().lower())

    budgets = list((await db.execute(stmt)).scalars().all())
    if actor is not None:
        owned_funds = await authorized_fund_names(db, actor, "can_reallocate")
        budgets = [
            b for b in budgets
            if any(fund_name_matches(name, b.source_of_fund) for name in owned_funds)
        ]
    all_fnos = (await db.execute(select(BudgetMaster.file_no))).scalars().all()
    existing_file_nos_upper = {f.upper() for f in all_fnos if f}
    procs = list((await db.execute(select(ProcurementManager))).scalars().all())
    sofs = list((await db.execute(select(SourceOfFund))).scalars().all())
    sof_name_to_id = {s.name: s.id for s in sofs}

    rows = await _analyze_budgets(db, budgets, target_fy, existing_file_nos_upper, procs, sof_name_to_id)

    excluded_count = sum(1 for r in rows if not r["is_eligible"])

    filtered: list[dict[str, Any]] = []
    search_q = (search or "").strip().lower()
    for row in rows:
        if not include_excluded and not row["is_eligible"]:
            continue
        if procurement_id is not None and row["procurement_id"] != procurement_id:
            continue
        if workflow_stage and row["workflow_stage"].lower() != workflow_stage.strip().lower():
            continue
        if file_status:
            fs_target = file_status.strip().lower()
            if fs_target == "partially utilized budget with pending requirements":
                if not (row["is_partially_utilized"] or row["file_status"].lower() == fs_target):
                    continue
            elif row["file_status"].lower() != fs_target:
                continue
        if search_q:
            haystack = " ".join(
                [
                    row["original_file_no"] or "",
                    row["item_name"] or "",
                    row["item_description"] or "",
                    row["project_code"] or "",
                    " ".join(row["aa_numbers"] or []),
                    " ".join(row["icr_numbers"] or []),
                    " ".join(row["po_numbers"] or []),
                ]
            ).lower()
            if search_q not in haystack:
                continue
        filtered.append(row)

    eligible_rows = [r for r in filtered if r["is_eligible"]]
    summary = {
        "eligible_count": len(eligible_rows),
        "excluded_count": excluded_count,
        "total_original_allocation": round(sum(r["original_allocated_amount"] for r in eligible_rows), 2),
        "total_utilized": round(sum(r["utilized_amount"] for r in eligible_rows), 2),
        "total_committed": round(sum(r["committed_amount"] for r in eligible_rows), 2),
        "total_available": round(sum(r["available_balance"] for r in eligible_rows), 2),
        "total_eligible_amount": round(sum(r["eligible_reallocation_amount"] for r in eligible_rows), 2),
    }

    return {
        "target_financial_year": {
            "id": target_fy.id,
            "label": target_fy.label,
            "start_date": target_fy.start_date.isoformat(),
            "end_date": target_fy.end_date.isoformat(),
        },
        "items": filtered,
        "total": len(filtered),
        "summary": summary,
        "filter_options": filter_options,
    }


async def get_reallocation_candidate_detail(
    db: AsyncSession,
    budget_id: int,
    target_financial_year_id: Optional[int] = None,
    actor: Optional[User] = None,
) -> dict[str, Any]:
    """Return comprehensive audit, commitment, AA, PR, PO, GRN, Bill Passing, and signature details."""
    target_fy, _ = await resolve_target_and_previous_fys(db, target_financial_year_id)

    bm_res = await db.execute(
        select(BudgetMaster)
        .options(
            selectinload(BudgetMaster.department),
            selectinload(BudgetMaster.financial_year),
            selectinload(BudgetMaster.allocated_initiator),
            selectinload(BudgetMaster.expert1),
            selectinload(BudgetMaster.expert2),
            selectinload(BudgetMaster.director_faculty),
        )
        .where(BudgetMaster.id == budget_id)
    )
    bm = bm_res.scalar_one_or_none()
    if not bm:
        raise HTTPException(status_code=404, detail="Budget file not found.")
    if actor is not None:
        owned_funds = await authorized_fund_names(db, actor, "can_reallocate")
        if not any(fund_name_matches(name, bm.source_of_fund) for name in owned_funds):
            raise HTTPException(status_code=403, detail="Fund is not authorized for this authority")

    all_fnos = (await db.execute(select(BudgetMaster.file_no))).scalars().all()
    existing_file_nos_upper = {f.upper() for f in all_fnos if f}
    procs = list((await db.execute(select(ProcurementManager))).scalars().all())
    sofs = list((await db.execute(select(SourceOfFund))).scalars().all())
    sof_name_to_id = {s.name: s.id for s in sofs}

    summary_rows = await _analyze_budgets(db, [bm], target_fy, existing_file_nos_upper, procs, sof_name_to_id)
    row_summary = summary_rows[0]

    # Load full AAs
    aa_res = await db.execute(
        select(AdministrativeApproval)
        .options(
            selectinload(AdministrativeApproval.pi),
            selectinload(AdministrativeApproval.history).selectinload(AdministrativeApprovalHistory.approver),
            selectinload(AdministrativeApproval.nominees).selectinload(AdministrativeApprovalNominee.nominee),
        )
        .where(AdministrativeApproval.budget_file_id == bm.id)
        .order_by(AdministrativeApproval.created_at.desc())
    )
    aas = [
        {
            "id": aa.id,
            "aa_number": aa.aa_number,
            "status": aa.status,
            "pending_with": _resolve_aa_pending_with(aa),
            "pi_name": aa.pi.name if aa.pi else None,
            "item_description": aa.item_description,
            "quantity": aa.quantity,
            "gst_rate": aa.gst_rate,
            "gst_amount": aa.gst_amount,
            "total_cost": aa.total_cost,
            "mode_of_procurement": aa.mode_of_procurement,
            "approved_at": aa.approved_at.isoformat() if aa.approved_at else None,
            "created_at": aa.created_at.isoformat() if aa.created_at else None,
            "history": [
                {
                    "id": h.id,
                    "approver_role": h.approver_role,
                    "approver_name": h.approver.name if h.approver else None,
                    "status": h.status,
                    "remarks": h.remarks,
                    "acted_at": h.acted_at.isoformat() if h.acted_at else None,
                }
                for h in sorted(aa.history, key=lambda x: (x.acted_at or datetime.min, x.id))
            ],
        }
        for aa in aa_res.scalars().all()
    ]

    # Load full PRs linked to this budget
    pri_res = await db.execute(
        select(PurchaseRequestItem)
        .options(
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.initiator),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.procurement),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.flow).selectinload(PurchaseRequestFlow.phase),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.purchase_order),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.deliveries).selectinload(Delivery.items),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.bill_passing),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.history),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.documents),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.administrative_approval),
            selectinload(PurchaseRequestItem.purchase_request).selectinload(PurchaseRequest.child_prs),
        )
        .where(PurchaseRequestItem.budget_file_id == bm.id)
    )
    seen_prs: dict[int, PurchaseRequest] = {}
    pr_bm_amounts: dict[int, float] = defaultdict(float)
    for it in pri_res.scalars().all():
        if it.purchase_request:
            seen_prs[it.purchase_request.id] = it.purchase_request
            pr_bm_amounts[it.purchase_request.id] += float(it.estimated_total or 0.0)

    prs = []
    for pr in sorted(seen_prs.values(), key=lambda x: (x.created_at or datetime.min, x.id), reverse=True):
        prs.append(
            {
                "id": pr.id,
                "icr_number": pr.icr_number,
                "current_status": pr.current_status,
                "amount": pr.amount,
                "budget_file_item_amount": round(pr_bm_amounts[pr.id], 2),
                "procurement_method": pr.procurement.name if pr.procurement else None,
                "phase_name": pr.flow.phase.phase_name if (pr.flow and pr.flow.phase) else None,
                "step_order": pr.flow.step_order if pr.flow else None,
                "initiator_name": pr.initiator.name if pr.initiator else None,
                "aa_number": pr.administrative_approval.aa_number if pr.administrative_approval else None,
                "child_prs": [{"id": c.id, "icr_number": c.icr_number} for c in (pr.child_prs or [])],
                "purchase_order": {
                    "po_number": pr.purchase_order.po_number,
                    "vendor_name": pr.purchase_order.vendor_name,
                    "po_amount": pr.purchase_order.po_amount,
                    "issued_at": pr.purchase_order.issued_at.isoformat() if pr.purchase_order.issued_at else None,
                }
                if pr.purchase_order
                else None,
                "deliveries": [
                    {
                        "id": d.id,
                        "gin_number": d.gin_number,
                        "status": d.status,
                        "invoice_number": d.invoice_number,
                        "received_date": d.received_date.isoformat() if d.received_date else None,
                    }
                    for d in (pr.deliveries or [])
                ],
                "bill_passing": {
                    "invoice_number": pr.bill_passing.invoice_number,
                    "bill_amount": pr.bill_passing.bill_amount,
                    "status": (pr.bill_passing.extra_info or {}).get("status"),
                }
                if pr.bill_passing
                else None,
                "documents_count": len(pr.documents or []),
                "history": [
                    {
                        "id": h.id,
                        "status": h.status,
                        "remarks": h.remarks,
                        "actor_name": h.frozen_actor_name,
                        "designation": h.frozen_designation,
                        "acted_at": h.acted_at.isoformat() if h.acted_at else None,
                        "has_signature": bool(h.frozen_signature_path),
                    }
                    for h in sorted(pr.history or [], key=lambda x: (x.acted_at or datetime.min, x.id))
                ],
            }
        )

    realloc_res = await db.execute(
        select(BudgetReallocation)
        .options(
            selectinload(BudgetReallocation.target_financial_year),
            selectinload(BudgetReallocation.reallocated_by),
        )
        .where(BudgetReallocation.original_budget_id == bm.id)
        .order_by(BudgetReallocation.created_at.desc())
    )
    reallocations = [
        {
            "id": r.id,
            "reallocated_budget_id": r.reallocated_budget_id,
            "revised_file_no": r.revised_file_no,
            "target_financial_year": r.target_financial_year.label if r.target_financial_year else None,
            "reallocated_amount": r.reallocated_amount,
            "remarks": r.remarks,
            "reallocated_by": r.reallocated_by.name if r.reallocated_by else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in realloc_res.scalars().all()
    ]

    return {
        "summary": row_summary,
        "committee": {
            "allocated_initiator": bm.allocated_initiator.name if bm.allocated_initiator else None,
            "expert1": bm.expert1.name if bm.expert1 else None,
            "expert2": bm.expert2.name if bm.expert2 else None,
            "director_faculty": bm.director_faculty.name if bm.director_faculty else None,
        },
        "attachment_url": f"/static/uploads/{bm.attachment_path}" if bm.attachment_path else None,
        "administrative_approvals": aas,
        "purchase_requests": prs,
        "reallocations": reallocations,
    }


async def preview_reallocation(
    db: AsyncSession,
    items: list[dict[str, Any]],
    target_financial_year_id: Optional[int] = None,
    actor: Optional[User] = None,
) -> dict[str, Any]:
    """Validate and preview selected budget files prior to reallocation confirmation."""
    if not items:
        raise HTTPException(
            status_code=400,
            detail="At least one budget file must be selected for reallocation preview.",
        )

    target_fy, previous_fys = await resolve_target_and_previous_fys(db, target_financial_year_id)
    prev_fy_ids = {fy.id for fy in previous_fys}

    seen_ids: set[int] = set()
    budget_ids: list[int] = []
    item_overrides: dict[int, dict[str, Any]] = {}
    for entry in items:
        bid = entry.get("budget_file_id")
        if not bid:
            raise HTTPException(status_code=400, detail="budget_file_id is required for each item.")
        bid = int(bid)
        if bid in seen_ids:
            raise HTTPException(status_code=400, detail=f"Duplicate budget file ID {bid} in selection.")
        seen_ids.add(bid)
        budget_ids.append(bid)
        item_overrides[bid] = entry

    bm_res = await db.execute(
        select(BudgetMaster)
        .options(
            selectinload(BudgetMaster.department),
            selectinload(BudgetMaster.financial_year),
            selectinload(BudgetMaster.allocated_initiator),
            selectinload(BudgetMaster.expert1),
            selectinload(BudgetMaster.expert2),
            selectinload(BudgetMaster.director_faculty),
        )
        .where(BudgetMaster.id.in_(budget_ids))
    )
    budgets_by_id = {b.id: b for b in bm_res.scalars().all()}
    if actor is not None:
        owned_funds = await authorized_fund_names(db, actor, "can_reallocate")
    for bid in budget_ids:
        if bid not in budgets_by_id:
            raise HTTPException(status_code=404, detail=f"Budget file {bid} not found.")
        if budgets_by_id[bid].financial_year_id not in prev_fy_ids:
            raise HTTPException(
                status_code=400,
                detail=f"Budget file '{budgets_by_id[bid].file_no}' does not belong to a previous financial year.",
            )
        if actor is not None and not any(
            fund_name_matches(name, budgets_by_id[bid].source_of_fund) for name in owned_funds
        ):
            raise HTTPException(status_code=403, detail="Fund is not authorized for this authority")

    all_fnos = (await db.execute(select(BudgetMaster.file_no))).scalars().all()
    existing_upper = {f.upper() for f in all_fnos if f}
    procs = list((await db.execute(select(ProcurementManager))).scalars().all())
    sofs = list((await db.execute(select(SourceOfFund))).scalars().all())
    sof_name_to_id = {s.name: s.id for s in sofs}

    ordered_budgets = [budgets_by_id[bid] for bid in budget_ids]
    rows = await _analyze_budgets(db, ordered_budgets, target_fy, existing_upper, procs, sof_name_to_id)

    preview_items: list[dict[str, Any]] = []
    batch_revised_upper: set[str] = set()

    for row in rows:
        bid = row["id"]
        override = item_overrides[bid]
        fy_label = row["financial_year"]

        if not row["is_eligible"]:
            raise HTTPException(
                status_code=409 if "reallocated" in (row["exclusion_reason"] or "").lower() else 400,
                detail=f"Budget file '{row['original_file_no']}' is not eligible for reallocation: {row['exclusion_reason']}.",
            )

        proposed_amount_raw = override.get("proposed_amount")
        proposed_amount = (
            round(float(proposed_amount_raw), 2)
            if proposed_amount_raw is not None
            else row["eligible_reallocation_amount"]
        )

        raw_revised = (override.get("revised_file_no") or "").strip().upper()
        if raw_revised:
            revised_file_no = raw_revised
            if revised_file_no.startswith("TEMP/"):
                raise HTTPException(status_code=400, detail="Revised file number cannot use TEMP/ prefix.")
            if revised_file_no in existing_upper or revised_file_no in batch_revised_upper:
                raise HTTPException(status_code=409, detail=f"Revised file number '{revised_file_no}' already exists or is duplicated in selection.")
        else:
            est_r_code = await next_reallocation_code(
                db,
                department_id=row.get("department_id"),
                financial_year_id=target_fy.id,
                source_of_fund=row.get("source_of_fund"),
                lock=False,
                extra_existing_upper=batch_revised_upper,
            )
            revised_file_no = derive_revised_file_no(
                row["original_file_no"],
                fy_label,
                target_fy.label,
                existing_upper | batch_revised_upper,
                reallocation_code=est_r_code,
            )

        batch_revised_upper.add(revised_file_no.upper())

        validation_errors: list[str] = []
        if proposed_amount <= 0:
            validation_errors.append("Proposed re-allocation amount must be greater than zero.")
        if proposed_amount > row["eligible_reallocation_amount"] + 0.01:
            validation_errors.append(
                f"Proposed amount ₹{proposed_amount:,.2f} exceeds eligible amount ₹{row['eligible_reallocation_amount']:,.2f}."
            )
        if proposed_amount < row["minimum_reallocation_amount"] - 0.01:
            validation_errors.append(
                f"Proposed amount ₹{proposed_amount:,.2f} is less than active carried commitments ₹{row['minimum_reallocation_amount']:,.2f}."
            )

        preview_items.append(
            {
                **row,
                "proposed_reallocation_amount": proposed_amount,
                "proposed_revised_file_no": revised_file_no,
                "remarks": (override.get("remarks") or "").strip(),
                "validation_errors": validation_errors,
            }
        )

    return {
        "target_financial_year": {
            "id": target_fy.id,
            "label": target_fy.label,
        },
        "items": preview_items,
        "totals": {
            "selected_count": len(preview_items),
            "total_original_allocation": round(sum(i["original_allocated_amount"] for i in preview_items), 2),
            "total_utilized": round(sum(i["utilized_amount"] for i in preview_items), 2),
            "total_committed": round(sum(i["committed_amount"] for i in preview_items), 2),
            "total_eligible": round(sum(i["eligible_reallocation_amount"] for i in preview_items), 2),
            "total_proposed": round(sum(i["proposed_reallocation_amount"] for i in preview_items), 2),
        },
    }


async def rollover_purchase_request(
    db: AsyncSession,
    old_pr: PurchaseRequest,
    target_fy: FinancialYear,
    old_to_new_bm: dict[int, BudgetMaster],
    dept_seqs: dict[Optional[int], int],
    actor: Optional[User] = None,
    action_label: str = "Budget Reallocated",
    remarks: Optional[str] = None,
) -> PurchaseRequest:
    """Clone/carry forward an active or PO-issued PR to target_fy, preserving history, signatures, docs, and links."""
    budget_svc = BudgetService(db)
    is_po_issued = old_pr.current_status == RequestStatus.PO_ISSUED

    # 1. Release previous FY reservations/deductions before migrating
    if is_po_issued:
        deltas: dict[int, float] = defaultdict(float)
        for item in old_pr.items:
            if item.budget_file_id is not None:
                deltas[item.budget_file_id] += float(item.estimated_total or 0.0)
        for bfid, delta in deltas.items():
            await db.execute(
                update(BudgetMaster)
                .where(BudgetMaster.id == bfid)
                .values(utilized_amount=func.greatest(0.0, BudgetMaster.utilized_amount - delta))
                .execution_options(synchronize_session=False)
            )
        await db.flush()
    else:
        await budget_svc.unlock_amount(old_pr)

    # 2. Generate unique revised ICR/PR reference number per department in target FY
    dept_id = old_pr.initiator.department_id if old_pr.initiator else None
    dept_code = (
        old_pr.initiator.department.short_code
        if (old_pr.initiator and old_pr.initiator.department)
        else "GEN"
    )
    if db.bind and db.bind.dialect.name == "postgresql":
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
            {"k": f"pr_rev_icr:{target_fy.id}:{dept_id or 0}"},
        )

    if dept_id not in dept_seqs:
        q = await db.execute(
            select(func.count(PurchaseRequest.id))
            .join(User, PurchaseRequest.initiator_id == User.id)
            .where(
                PurchaseRequest.financial_year_id == target_fy.id,
                PurchaseRequest.parent_pr_id.isnot(None),
                User.department_id == dept_id,
            )
        )
        dept_seqs[dept_id] = q.scalar() or 0

    while True:
        dept_seqs[dept_id] += 1
        seq_num = dept_seqs[dept_id]
        revised_ref = f"PR/{dept_code}/{target_fy.label}/R-{seq_num:02d}"
        dup_pr = (
            await db.execute(select(PurchaseRequest.id).where(PurchaseRequest.icr_number == revised_ref).limit(1))
        ).scalar_one_or_none()
        if dup_pr is None:
            break

    # Determine status on target PR (resume if paused at BUDGET_FILE_ALLOCATION and all new budgets are permanent)
    target_bms = [old_to_new_bm[it.budget_file_id] for it in old_pr.items if it.budget_file_id in old_to_new_bm]
    target_status = old_pr.current_status
    resumed_from_allocation = False
    if (
        old_pr.current_status == RequestStatus.BUDGET_FILE_ALLOCATION
        and target_bms
        and all(not b.file_no.upper().startswith("TEMP/") for b in target_bms)
    ):
        target_status = RequestStatus.IN_PROGRESS
        resumed_from_allocation = True

    new_pr = PurchaseRequest(
        category_id=old_pr.category_id,
        financial_year_id=target_fy.id,
        initiator_id=old_pr.initiator_id,
        nominee_id=old_pr.nominee_id,
        procurement_id=old_pr.procurement_id,
        purchase_type=old_pr.purchase_type,
        amount=old_pr.amount,
        emd=old_pr.emd,
        performance_security=old_pr.performance_security,
        current_status=target_status,
        vendor_list_link=old_pr.vendor_list_link,
        is_item_split=old_pr.is_item_split,
        item_split_justification=old_pr.item_split_justification,
        is_quantity_split=old_pr.is_quantity_split,
        quantity_split_details=old_pr.quantity_split_details,
        is_service_center_in_south=old_pr.is_service_center_in_south,
        service_center_south_desc=old_pr.service_center_south_desc,
        basis_of_estimate_details=old_pr.basis_of_estimate_details,
        delivery_mode=old_pr.delivery_mode,
        delivery_location=old_pr.delivery_location,
        exemption=old_pr.exemption,
        exemption_remarks=old_pr.exemption_remarks,
        is_training_required=old_pr.is_training_required,
        training_type=old_pr.training_type,
        training_vendor=old_pr.training_vendor,
        training_comments=old_pr.training_comments,
        tender_reference_number=old_pr.tender_reference_number,
        date_of_tender=old_pr.date_of_tender,
        date_of_tech_bid_opening=old_pr.date_of_tech_bid_opening,
        date_of_financial_bid_opening=old_pr.date_of_financial_bid_opening,
        tender_scheduling_done=old_pr.tender_scheduling_done,
        aa_approved_at=old_pr.aa_approved_at,
        te_initiated_at=old_pr.te_initiated_at,
        te_approved_at=old_pr.te_approved_at,
        fs_initiated_at=old_pr.fs_initiated_at,
        fs_approved_at=old_pr.fs_approved_at,
        po_initiated_at=old_pr.po_initiated_at,
        po_approved_at=old_pr.po_approved_at,
        faculty1_id=old_pr.faculty1_id,
        faculty2_id=old_pr.faculty2_id,
        faculty3_id=old_pr.faculty3_id,
        committee_nominee_ids=old_pr.committee_nominee_ids,
        aa_approver_id=old_pr.aa_approver_id,
        form_data=old_pr.form_data,
        parent_pr_id=old_pr.id,
        administrative_approval_id=old_pr.administrative_approval_id,
        lpc_remarks=old_pr.lpc_remarks,
        lpc_committee_members=old_pr.lpc_committee_members,
        lpc_minutes_reference=old_pr.lpc_minutes_reference,
        single_bid_justification=old_pr.single_bid_justification,
        icr_number=revised_ref,
    )
    db.add(new_pr)
    await db.flush()

    # Clone PR items linking to target FY budgets
    for item in old_pr.items:
        target_bm = old_to_new_bm.get(item.budget_file_id)
        if target_bm is None:
            raise HTTPException(
                status_code=400,
                detail=f"Target budget file missing for item '{item.item_description}' on PR {old_pr.icr_number or old_pr.id}.",
            )
        new_item = PurchaseRequestItem(
            purchase_request_id=new_pr.id,
            budget_file_id=target_bm.id,
            item_description=item.item_description,
            quantity=item.quantity,
            estimated_total=item.estimated_total,
            charges=item.charges,
            requirement_type=item.requirement_type,
            availability=item.availability,
            availability_remarks=item.availability_remarks,
            site_readiness=item.site_readiness,
            site_readiness_remarks=item.site_readiness_remarks,
            warranty=item.warranty,
            delivery_period=item.delivery_period,
            present_stock=item.present_stock,
            justification_for_procurement=item.justification_for_procurement,
            previous_file_no_reference=item.previous_file_no_reference,
            installation_required=item.installation_required,
            tech_specs_text=item.tech_specs_text,
            gem_link=item.gem_link,
        )
        db.add(new_item)
    await db.flush()

    # Clone active workflow step pointer
    if old_pr.flow:
        db.add(
            PurchaseRequestFlow(
                purchase_request_id=new_pr.id,
                phase_id=old_pr.flow.phase_id,
                step_order=old_pr.flow.step_order,
                rejected=old_pr.flow.rejected,
            )
        )

    # Clone DA assignments
    for ass in old_pr.assignments:
        db.add(
            PurchaseRequestAssignment(
                purchase_request_id=new_pr.id,
                assigned_by_id=ass.assigned_by_id,
                assigned_da_id=ass.assigned_da_id,
                status=ass.status,
                assigned_at=ass.assigned_at,
            )
        )

    # Clone evaluations
    for te in old_pr.technical_evaluations:
        db.add(
            TechnicalEvaluation(
                purchase_request_id=new_pr.id,
                vendor_name=te.vendor_name,
                is_qualified=te.is_qualified,
                remarks=te.remarks,
                created_at=te.created_at,
                bid_id=te.bid_id,
                committee_venue=te.committee_venue,
                committee_date=te.committee_date,
                committee_time=te.committee_time,
                no_of_bids_received=te.no_of_bids_received,
                member_id=te.member_id,
            )
        )
    for fe in old_pr.financial_evaluations:
        db.add(
            FinancialEvaluation(
                purchase_request_id=new_pr.id,
                vendor_name=fe.vendor_name,
                quoted_amount=fe.quoted_amount,
                ranking=fe.ranking,
                is_awarded=fe.is_awarded,
                remarks=fe.remarks,
                unit_price=fe.unit_price,
                taxes=fe.taxes,
                delivery_period=fe.delivery_period,
                warranty=fe.warranty,
                created_at=fe.created_at,
                representation_notes=fe.representation_notes,
            )
        )
    for ce in old_pr.commercial_evaluations:
        db.add(
            CommercialEvaluation(
                purchase_request_id=new_pr.id,
                vendor_name=ce.vendor_name,
                vendor_email=ce.vendor_email,
                quoted_amount=ce.quoted_amount,
                is_qualified=ce.is_qualified,
                remarks=ce.remarks,
                emd_status=ce.emd_status,
                msme_status=ce.msme_status,
                oem_status=ce.oem_status,
                mii_class=ce.mii_class,
                land_border_status=ce.land_border_status,
                tech_status=ce.tech_status,
            )
        )

    # Clone documents
    for doc in old_pr.documents:
        db.add(
            Document(
                purchase_request_id=new_pr.id,
                doc_key=doc.doc_key,
                doc_value=doc.doc_value,
                uploaded_by_id=doc.uploaded_by_id,
                updated_at=doc.updated_at,
            )
        )

    # Clone referrals & clarifications
    for ref in old_pr.referrals:
        db.add(
            PRReferral(
                purchase_request_id=new_pr.id,
                referred_by_id=ref.referred_by_id,
                referred_to_id=ref.referred_to_id,
                query=ref.query,
                query_document_path=ref.query_document_path,
                response=ref.response,
                response_document_path=ref.response_document_path,
                status=ref.status,
                referral_type=ref.referral_type,
                created_at=ref.created_at,
                responded_at=ref.responded_at,
            )
        )

    # Preserve complete immutable approval & signature history onto the carried PR
    for h in sorted(old_pr.history or [], key=lambda x: (x.acted_at or datetime.min, x.id)):
        db.add(
            PurchaseRequestHistory(
                purchase_request_id=new_pr.id,
                current_approver_id=h.current_approver_id,
                status=h.status,
                remarks=h.remarks,
                acted_at=h.acted_at,
                frozen_actor_name=h.frozen_actor_name,
                frozen_title=h.frozen_title,
                frozen_designation=h.frozen_designation,
                frozen_department=h.frozen_department,
                frozen_signature_path=h.frozen_signature_path,
            )
        )

    # Migrate PO / Delivery / BillPassing if PO was already issued, and reserve/deduct on target budget
    if is_po_issued:
        if old_pr.purchase_order:
            old_pr.purchase_order.purchase_request_id = new_pr.id
        for delivery in old_pr.deliveries or []:
            delivery.po_id = new_pr.id
        if old_pr.bill_passing:
            old_pr.bill_passing.purchase_request_id = new_pr.id
        await budget_svc.lock_amount(new_pr)
        await budget_svc.deduct_amount(new_pr)
    else:
        await budget_svc.lock_amount(new_pr)

    old_pr.current_status = RequestStatus.ROLLED_OVER

    frozen_actor_name = f"{actor.title} {actor.name}".strip() if (actor and actor.title) else (actor.name if actor else "System")
    frozen_designation = actor.designation if actor else None

    old_hist_note = f"Purchase request carried forward to financial year {target_fy.label}. Revised reference: {revised_ref}."
    if remarks:
        old_hist_note += f" Remarks: {remarks}"
    db.add(
        PurchaseRequestHistory(
            purchase_request_id=old_pr.id,
            current_approver_id=None,
            status=action_label,
            remarks=old_hist_note,
            acted_at=datetime.utcnow(),
            frozen_actor_name=frozen_actor_name,
            frozen_designation=frozen_designation,
        )
    )

    new_hist_note = f"Carried forward from previous financial year ({old_pr.icr_number or f'PR #{old_pr.id}'})."
    if resumed_from_allocation:
        new_hist_note += " Permanent budget file allocated; paused workflow resumed."
    if remarks:
        new_hist_note += f" Remarks: {remarks}"
    db.add(
        PurchaseRequestHistory(
            purchase_request_id=new_pr.id,
            current_approver_id=None,
            status=action_label,
            remarks=new_hist_note,
            acted_at=datetime.utcnow(),
            frozen_actor_name=frozen_actor_name,
            frozen_designation=frozen_designation,
        )
    )
    await db.flush()
    return new_pr


async def execute_reallocation(
    db: AsyncSession,
    items: list[dict[str, Any]],
    target_financial_year_id: Optional[int],
    actor: User,
    background_tasks: Optional[BackgroundTasks] = None,
) -> dict[str, Any]:
    """Atomically validate and execute budget reallocation for selected previous-FY budget files."""
    if not items:
        raise HTTPException(
            status_code=400,
            detail="At least one budget file must be selected for reallocation.",
        )

    owned_funds = await authorized_fund_names(db, actor, "can_reallocate")

    target_fy, previous_fys = await resolve_target_and_previous_fys(db, target_financial_year_id)
    prev_fy_ids = {fy.id for fy in previous_fys}

    seen_ids: set[int] = set()
    ordered_ids: list[int] = []
    overrides: dict[int, dict[str, Any]] = {}
    for entry in items:
        bid = entry.get("budget_file_id")
        if not bid:
            raise HTTPException(status_code=400, detail="budget_file_id is required for each reallocation entry.")
        bid = int(bid)
        if bid in seen_ids:
            raise HTTPException(status_code=400, detail=f"Duplicate budget_file_id {bid} in request.")
        remarks_val = (entry.get("remarks") or "").strip()
        if not remarks_val:
            raise HTTPException(status_code=400, detail=f"Remarks / Justification is required for budget file ID {bid}.")
        seen_ids.add(bid)
        ordered_ids.append(bid)
        overrides[bid] = {**entry, "remarks": remarks_val}

    # Acquire deterministic locks in sorted ID order to prevent race conditions and deadlocks
    sorted_ids = sorted(ordered_ids)
    if db.bind and db.bind.dialect.name == "postgresql":
        for bid in sorted_ids:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                {"k": f"reallocate_budget:{bid}"},
            )

    locked_res = await db.execute(
        select(BudgetMaster)
        .options(
            selectinload(BudgetMaster.department),
            selectinload(BudgetMaster.financial_year),
            selectinload(BudgetMaster.allocated_initiator),
            selectinload(BudgetMaster.expert1),
            selectinload(BudgetMaster.expert2),
            selectinload(BudgetMaster.director_faculty),
        )
        .where(BudgetMaster.id.in_(sorted_ids))
        .order_by(BudgetMaster.id)
        .with_for_update()
    )
    budgets_by_id = {b.id: b for b in locked_res.scalars().all()}
    for bid in ordered_ids:
        if bid not in budgets_by_id:
            raise HTTPException(status_code=404, detail=f"Budget file {bid} not found.")
        bm = budgets_by_id[bid]
        if not any(fund_name_matches(name, bm.source_of_fund) for name in owned_funds):
            raise HTTPException(status_code=403, detail="Fund is not authorized for this authority")
        if bm.financial_year_id not in prev_fy_ids:
            raise HTTPException(
                status_code=400,
                detail=f"Budget file '{bm.file_no}' does not belong to an eligible previous financial year.",
            )

    all_fnos = (await db.execute(select(BudgetMaster.file_no))).scalars().all()
    existing_upper = {f.upper() for f in all_fnos if f}
    procs = list((await db.execute(select(ProcurementManager))).scalars().all())
    sofs = list((await db.execute(select(SourceOfFund))).scalars().all())
    sof_name_to_id = {s.name: s.id for s in sofs}

    ordered_budgets = [budgets_by_id[bid] for bid in ordered_ids]
    analyzed_rows = await _analyze_budgets(db, ordered_budgets, target_fy, existing_upper, procs, sof_name_to_id)
    row_by_id = {r["id"]: r for r in analyzed_rows}

    # Validate amounts, file numbers, and multi-budget PR spanning constraints before mutating
    planned: list[dict[str, Any]] = []
    retried_records: list[dict[str, Any]] = []
    batch_revised_upper: set[str] = set()
    existing_target_by_orig: dict[int, BudgetMaster] = {}

    for bid in ordered_ids:
        bm = budgets_by_id[bid]
        row = row_by_id[bid]
        ovr = overrides[bid]

        # Idempotent retry check: if this exact completed reallocation was already executed,
        # return its existing target ID and file number without transferring funds again.
        if not row["is_eligible"] and "reallocated" in (row["exclusion_reason"] or "").lower():
            existing_re = (
                await db.execute(
                    select(BudgetReallocation)
                    .options(selectinload(BudgetReallocation.reallocated_budget))
                    .where(
                        and_(
                            BudgetReallocation.original_budget_id == bid,
                            BudgetReallocation.target_financial_year_id == target_fy.id,
                        )
                    )
                    .order_by(BudgetReallocation.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if existing_re and existing_re.reallocated_budget:
                req_amt = ovr.get("proposed_amount")
                amt_matches = req_amt is None or abs(float(req_amt) - float(existing_re.reallocated_amount)) < 0.01
                if amt_matches and (existing_re.remarks or "").strip() == ovr["remarks"]:
                    target_bm = existing_re.reallocated_budget
                    retried_records.append(
                        {
                            "original_budget_id": bm.id,
                            "reallocated_budget_id": target_bm.id,
                            "original_file_no": bm.file_no,
                            "revised_file_no": target_bm.file_no,
                            "previous_financial_year": row["financial_year"],
                            "target_financial_year": target_fy.label,
                            "original_allocation": row["original_allocated_amount"],
                            "amount_already_utilized": row["utilized_amount"],
                            "outstanding_commitments": row["committed_amount"],
                            "eligible_reallocation_amount": row["eligible_reallocation_amount"],
                            "reallocated_amount": round(float(existing_re.reallocated_amount), 2),
                            "new_committed_amount": round(float(target_bm.committed_amount or 0.0), 2),
                            "new_utilized_amount": round(float(target_bm.utilized_amount or 0.0), 2),
                            "new_available_balance": round(target_bm.available_balance, 2),
                            "workflow_stage": row["workflow_stage"],
                            "file_status": row["file_status"],
                            "carried_aa_ids": [],
                            "carried_prs": [],
                            "remarks": existing_re.remarks,
                            "idempotent_retry": True,
                        }
                    )
                    continue

        if not row["is_eligible"]:
            raise HTTPException(
                status_code=409 if "reallocated" in (row["exclusion_reason"] or "").lower() else 400,
                detail=f"Budget file '{bm.file_no}' cannot be reallocated: {row['exclusion_reason']}.",
            )

        proposed_raw = ovr.get("proposed_amount")
        try:
            proposed_amount = round(float(proposed_raw), 2) if proposed_raw is not None else row["eligible_reallocation_amount"]
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"Invalid proposed_amount for budget file '{bm.file_no}'.")

        if proposed_amount <= 0:
            raise HTTPException(
                status_code=400,
                detail=f"Proposed reallocation amount for '{bm.file_no}' must be greater than zero.",
            )
        if proposed_amount > row["eligible_reallocation_amount"] + 0.01:
            raise HTTPException(
                status_code=400,
                detail=f"Proposed amount ₹{proposed_amount:,.2f} for '{bm.file_no}' exceeds eligible amount ₹{row['eligible_reallocation_amount']:,.2f}.",
            )
        if proposed_amount < row["minimum_reallocation_amount"] - 0.01:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Proposed amount ₹{proposed_amount:,.2f} for '{bm.file_no}' is below active "
                    f"commitments ₹{row['minimum_reallocation_amount']:,.2f}."
                ),
            )

        raw_rev = (ovr.get("revised_file_no") or "").strip().upper()
        if raw_rev:
            revised_file_no = raw_rev
            if revised_file_no.startswith("TEMP/"):
                raise HTTPException(status_code=400, detail="Revised file number must not start with TEMP/.")
            if len(revised_file_no) > 64:
                raise HTTPException(status_code=400, detail=f"Revised file number '{revised_file_no}' exceeds 64 characters.")
        else:
            r_code = await next_reallocation_code(
                db,
                department_id=bm.department_id,
                financial_year_id=target_fy.id,
                source_of_fund=bm.source_of_fund,
                lock=True,
                extra_existing_upper=batch_revised_upper,
            )
            revised_file_no = derive_revised_file_no(
                bm.file_no,
                row["financial_year"],
                target_fy.label,
                existing_upper | batch_revised_upper,
                reallocation_code=r_code,
            )

        rev_upper = revised_file_no.upper()
        if rev_upper in batch_revised_upper:
            raise HTTPException(status_code=409, detail=f"Duplicate revised file number '{revised_file_no}' in selection.")

        if db.bind and db.bind.dialect.name == "postgresql":
            await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"budget_dup:{rev_upper}"})

        dup_bm = (
            await db.execute(select(BudgetMaster.id).where(func.upper(BudgetMaster.file_no) == rev_upper).limit(1))
        ).scalar_one_or_none()
        dup_re = (
            await db.execute(select(BudgetReallocation.id).where(func.upper(BudgetReallocation.revised_file_no) == rev_upper).limit(1))
        ).scalar_one_or_none()
        if dup_bm is not None or dup_re is not None:
            raise HTTPException(status_code=409, detail=f"Revised budget file number '{revised_file_no}' already exists.")

        batch_revised_upper.add(rev_upper)
        planned.append(
            {
                "bm": bm,
                "row": row,
                "proposed_amount": proposed_amount,
                "revised_file_no": revised_file_no,
                "remarks": ovr["remarks"],
            }
        )

    # Check multi-budget PR spanning constraints
    all_carried_pr_ids = sorted({pr_id for p in planned for pr_id in p["row"]["carried_pr_ids"]})
    prs_by_id: dict[int, PurchaseRequest] = {}
    if all_carried_pr_ids:
        pr_res = await db.execute(
            select(PurchaseRequest)
            .options(
                selectinload(PurchaseRequest.items).selectinload(PurchaseRequestItem.budget_file),
                selectinload(PurchaseRequest.flow),
                selectinload(PurchaseRequest.assignments),
                selectinload(PurchaseRequest.technical_evaluations),
                selectinload(PurchaseRequest.financial_evaluations),
                selectinload(PurchaseRequest.commercial_evaluations),
                selectinload(PurchaseRequest.documents),
                selectinload(PurchaseRequest.referrals),
                selectinload(PurchaseRequest.history),
                selectinload(PurchaseRequest.initiator).selectinload(User.department),
                selectinload(PurchaseRequest.purchase_order),
                selectinload(PurchaseRequest.deliveries),
                selectinload(PurchaseRequest.bill_passing),
            )
            .where(PurchaseRequest.id.in_(all_carried_pr_ids))
            .order_by(PurchaseRequest.id)
            .with_for_update()
        )
        for pr in pr_res.scalars().all():
            prs_by_id[pr.id] = pr
            for item in pr.items:
                other_bid = item.budget_file_id
                if other_bid not in seen_ids:
                    # Check if already reallocated into target_fy
                    existing_re_res = await db.execute(
                        select(BudgetReallocation)
                        .options(selectinload(BudgetReallocation.reallocated_budget))
                        .where(
                            and_(
                                BudgetReallocation.original_budget_id == other_bid,
                                BudgetReallocation.target_financial_year_id == target_fy.id,
                            )
                        )
                        .limit(1)
                    )
                    existing_re = existing_re_res.scalar_one_or_none()
                    if existing_re and existing_re.reallocated_budget:
                        existing_target_by_orig[other_bid] = existing_re.reallocated_budget
                    else:
                        other_fno = item.budget_file.file_no if item.budget_file else str(other_bid)
                        raise HTTPException(
                            status_code=400,
                            detail=(
                                f"Purchase Request {pr.icr_number or pr.id} spans multiple budget files including "
                                f"'{other_fno}'. Please select all linked budget files together to reallocate it."
                            ),
                        )

    # Create target BudgetMaster entries first
    old_to_new_bm: dict[int, BudgetMaster] = dict(existing_target_by_orig)
    created_records: list[dict[str, Any]] = []

    for plan in planned:
        old_bm: BudgetMaster = plan["bm"]
        proposed_amount: float = plan["proposed_amount"]
        revised_file_no: str = plan["revised_file_no"]
        item_remarks: str = plan["remarks"]

        new_unit_cost, new_qty = _compute_budget_unit_and_qty(old_bm, proposed_amount)
        old_fy_label = old_bm.financial_year.label if old_bm.financial_year else ""
        combined_remarks = f"[Reallocated from {old_bm.file_no} ({old_fy_label})]: {item_remarks}"

        new_bm = BudgetMaster(
            department_id=old_bm.department_id,
            financial_year_id=target_fy.id,
            source_of_fund=old_bm.source_of_fund,
            item_name=old_bm.item_name,
            category=old_bm.category,
            course_code=old_bm.course_code,
            unit_cost=new_unit_cost,
            quantity=new_qty,
            total_allocation=proposed_amount,
            file_no=revised_file_no,
            is_revision=True,
            parent_budget_id=old_bm.id,
            committed_amount=0.0,
            utilized_amount=0.0,
            remarks=combined_remarks,
            attachment_path=old_bm.attachment_path,
            project_code=old_bm.project_code,
            principal_investigator=old_bm.principal_investigator,
            project_due_date=old_bm.project_due_date,
            expert1_id=old_bm.expert1_id,
            expert2_id=old_bm.expert2_id,
            director_faculty_id=old_bm.director_faculty_id,
            allocated_initiator_id=old_bm.allocated_initiator_id,
            nominee_ids=list(old_bm.nominee_ids) if old_bm.nominee_ids else None,
        )
        db.add(new_bm)
        await db.flush()
        old_to_new_bm[old_bm.id] = new_bm
        plan["new_bm"] = new_bm

    # Carry forward unlinked AAs
    all_carried_aa_ids = sorted({aa_id for p in planned for aa_id in p["row"]["carried_aa_ids"]})
    if all_carried_aa_ids:
        aa_res = await db.execute(
            select(AdministrativeApproval)
            .where(AdministrativeApproval.id.in_(all_carried_aa_ids))
            .order_by(AdministrativeApproval.id)
            .with_for_update()
        )
        aas_to_carry = list(aa_res.scalars().all())
        for aa in aas_to_carry:
            orig_bm_id = aa.budget_file_id
            old_bm = budgets_by_id[orig_bm_id]
            new_bm = old_to_new_bm[orig_bm_id]
            plan_for_bm = next(p for p in planned if p["bm"].id == orig_bm_id)

            if aa.status == "Administrative Approval Granted":
                await db.execute(
                    update(BudgetMaster)
                    .where(BudgetMaster.id == old_bm.id)
                    .values(committed_amount=func.greatest(0.0, BudgetMaster.committed_amount - aa.total_cost))
                    .execution_options(synchronize_session=False)
                )
                await db.execute(
                    update(BudgetMaster)
                    .where(BudgetMaster.id == new_bm.id)
                    .values(committed_amount=BudgetMaster.committed_amount + aa.total_cost)
                    .execution_options(synchronize_session=False)
                )

            aa.budget_file_id = new_bm.id
            db.add(
                AdministrativeApprovalHistory(
                    approval_id=aa.id,
                    approver_role="Dean Budget",
                    approver_id=actor.id,
                    status="Budget Reallocated",
                    remarks=(
                        f"Budget file carried forward from {old_bm.file_no} to {new_bm.file_no} "
                        f"({target_fy.label}). {plan_for_bm['remarks']}"
                    ),
                )
            )
        await db.flush()

    # Carry forward active and PO-issued PRs
    dept_seqs: dict[Optional[int], int] = {}
    rolled_pr_map: dict[int, PurchaseRequest] = {}
    for pr_id in all_carried_pr_ids:
        old_pr = prs_by_id[pr_id]
        if old_pr.current_status == RequestStatus.ROLLED_OVER:
            raise HTTPException(status_code=409, detail=f"Purchase request {old_pr.icr_number or old_pr.id} was already rolled over.")
        first_bm_id = next((it.budget_file_id for it in old_pr.items if it.budget_file_id in overrides), ordered_ids[0])
        pr_remarks = overrides[first_bm_id]["remarks"]
        new_pr = await rollover_purchase_request(
            db,
            old_pr,
            target_fy,
            old_to_new_bm,
            dept_seqs,
            actor=actor,
            action_label="Budget Reallocated",
            remarks=pr_remarks,
        )
        rolled_pr_map[old_pr.id] = new_pr

    # Record BudgetReallocation audit rows & send notifications
    for plan in planned:
        old_bm: BudgetMaster = plan["bm"]
        new_bm: BudgetMaster = plan["new_bm"]
        row: dict[str, Any] = plan["row"]
        proposed_amount: float = plan["proposed_amount"]

        await db.refresh(new_bm)
        realloc_row = BudgetReallocation(
            original_budget_id=old_bm.id,
            reallocated_budget_id=new_bm.id,
            source_financial_year_id=old_bm.financial_year_id,
            target_financial_year_id=target_fy.id,
            original_file_no=old_bm.file_no,
            revised_file_no=new_bm.file_no,
            original_allocation=row["original_allocated_amount"],
            utilized_amount=row["utilized_amount"],
            committed_amount=row["minimum_reallocation_amount"],
            eligible_amount=row["eligible_reallocation_amount"],
            reallocated_amount=proposed_amount,
            carried_aa_ids=row["carried_aa_ids"],
            carried_pr_ids=row["carried_pr_ids"],
            workflow_stage_snapshot=f"{row['workflow_stage']} ({row['file_status']})",
            remarks=plan["remarks"],
            reallocated_by_id=actor.id,
        )
        db.add(realloc_row)

        if old_bm.allocated_initiator_id:
            db.add(
                Notification(
                    user_id=old_bm.allocated_initiator_id,
                    title="Budget File Reallocated",
                    message=(
                        f"Budget file {old_bm.file_no} has been reallocated to FY {target_fy.label} "
                        f"as {new_bm.file_no} (₹{proposed_amount:,.2f})."
                    ),
                    link="/budget",
                )
            )

        carried_prs_summary = [
            {
                "old_pr_id": old_pid,
                "new_pr_id": rolled_pr_map[old_pid].id,
                "old_icr_number": prs_by_id[old_pid].icr_number,
                "new_icr_number": rolled_pr_map[old_pid].icr_number,
                "status": rolled_pr_map[old_pid].current_status,
            }
            for old_pid in row["carried_pr_ids"]
            if old_pid in rolled_pr_map
        ]

        created_records.append(
            {
                "original_budget_id": old_bm.id,
                "reallocated_budget_id": new_bm.id,
                "original_file_no": old_bm.file_no,
                "revised_file_no": new_bm.file_no,
                "previous_financial_year": row["financial_year"],
                "target_financial_year": target_fy.label,
                "original_allocation": row["original_allocated_amount"],
                "amount_already_utilized": row["utilized_amount"],
                "outstanding_commitments": row["committed_amount"],
                "eligible_reallocation_amount": row["eligible_reallocation_amount"],
                "reallocated_amount": proposed_amount,
                "new_committed_amount": round(float(new_bm.committed_amount or 0.0), 2),
                "new_utilized_amount": round(float(new_bm.utilized_amount or 0.0), 2),
                "new_available_balance": round(new_bm.available_balance, 2),
                "workflow_stage": row["workflow_stage"],
                "file_status": row["file_status"],
                "carried_aa_ids": row["carried_aa_ids"],
                "carried_prs": carried_prs_summary,
                "remarks": plan["remarks"],
            }
        )

    all_records = retried_records + created_records
    if created_records:
        await db.commit()

    return {
        "message": f"Successfully reallocated {len(all_records)} budget file(s) to FY {target_fy.label}.",
        "target_financial_year": {
            "id": target_fy.id,
            "label": target_fy.label,
        },
        "reallocated_count": len(all_records),
        "total_reallocated_amount": round(sum(r["reallocated_amount"] for r in all_records), 2),
        "reallocated_files": all_records,
    }
