from dataclasses import dataclass
import math
import uuid
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from fastapi import APIRouter, Depends, HTTPException, Query, File, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse, FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_, desc, update
from sqlalchemy.orm import selectinload
from datetime import datetime, timezone
from typing import Any, Optional

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User, RoleManager, Department
from app.models.budget import BudgetMaster, FinancialYear
from app.models.administrative_approval import (
    AdministrativeApproval,
    AdministrativeApprovalHistory,
    AdministrativeApprovalNominee,
    AdministrativeApprovalOpinion,
)
from app.services.authority_assignment import resolve_authority_user, assigned_user_may_act, _role_matches
from app.services.workflow_engine import (
    ResolvedWorkflowStep,
    WorkflowConfigurationError,
    annotate_aa_steps_apex_and_actions,
    normalize_action_config,
    resolve_aa_workflow_from_db,
    resolve_step_assigned_user,
)
from app.services.institutional_rules import (
    RULE_VERSION,
    UnresolvedPolicyError,
    canonicalize_procurement_mode,
    required_supporting_form_type,
    resolve_aa_rules,
    resolve_fund_authority,
    validate_procurement_eligibility,
)

router = APIRouter(prefix="/api/administrative-approvals", tags=["administrative-approvals"])


def _normalize_draft_items(items: list) -> tuple[list, Decimal, Decimal]:
    normalized = []
    basic_sum = Decimal("0.00")
    gst_sum = Decimal("0.00")
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            qty = Decimal(str(item.get("quantity", item.get("qty", 1)) or 1))
            unit_cost = Decimal(str(item.get("unit_cost", 0) or 0))
            rate = Decimal(str(item.get("gst_rate", 0) or 0))
            if not (qty.is_finite() and unit_cost.is_finite() and rate.is_finite()) or qty <= 0 or unit_cost < 0 or rate < 0 or rate > 100:
                raise InvalidOperation
            basic = (qty * unit_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            tax = (basic * rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            quantity = int(qty) if qty == qty.to_integral_value() else float(qty)
        except (InvalidOperation, TypeError, ValueError):
            quantity, unit_cost, rate = 1, Decimal("0"), Decimal("0")
            basic = tax = Decimal("0.00")
        basic_sum += basic
        gst_sum += tax
        normalized.append({
            **item, "description": str(item.get("description", "")),
            "quantity": quantity, "unit_cost": float(unit_cost), "gst_rate": float(rate),
            "basic_amount": float(basic), "gst_amount": float(tax), "total_cost": float(basic + tax),
        })
    return normalized, basic_sum, gst_sum


def _resolve_pending_with(aa: AdministrativeApproval) -> str:
    """Resolve 'Nominee X' to the actual person's name for display."""
    pending = aa.pending_with or '-'
    if pending.startswith("Nominee "):
        try:
            step_order = int(pending.split(" ", 1)[1])
            nom = next((n for n in (aa.nominees or []) if n.step_order == step_order), None)
            if nom and nom.nominee:
                return nom.nominee.name
        except (ValueError, IndexError):
            pass
    return pending


async def send_notification(db: AsyncSession, user_id: int, title: str, message: str, link: Optional[str] = None):
    from app.models.notification import Notification
    notif = Notification(user_id=user_id, title=title, message=message, link=link)
    db.add(notif)
    await db.flush()


async def get_users_by_group(db: AsyncSession, group_key: str, dept_id: Optional[int] = None) -> list:
    from app.models.user import User as UserModel, RoleManager
    query = select(UserModel).join(RoleManager, UserModel.role_id == RoleManager.id)
    if group_key.lower() == "hod" and dept_id:
        query = query.where(and_(UserModel.department_id == dept_id, RoleManager.group_key == "hod"))
    else:
        query = query.where(or_(
            RoleManager.group_key.ilike(group_key),
            RoleManager.value.ilike(group_key),
            RoleManager.name.ilike(group_key)
        ))
    res = await db.execute(query)
    return list(res.scalars().all())


async def notify_group(db: AsyncSession, group_key: str, dept_id: Optional[int], title: str, message: str, link: Optional[str] = None):
    users = await get_users_by_group(db, group_key, dept_id)
    for u in users:
        await send_notification(db, u.id, title, message, link)


async def resolve_next_step(db: AsyncSession, aa: AdministrativeApproval, steps: list, current_idx: int) -> Optional[dict]:
    for idx in range(current_idx + 1, len(steps)):
        step = steps[idx]
        if step.skip_condition:
            from app.services.evaluator import safe_eval
            context = {"aa": aa}
            try:
                should_skip = safe_eval(step.skip_condition, context)
            except Exception:
                should_skip = False
            if should_skip:
                continue
        return {"step": step, "idx": idx}
    return None


def _step_matches_role(step: Any, role_str: Optional[str]) -> bool:
    if not role_str:
        return False
    r = role_str.strip().lower()
    candidates = {
        (getattr(step, "user_group", None) or "").strip().lower(),
        (getattr(step, "role_value", None) or "").strip().lower(),
        (getattr(step, "role_name", None) or "").strip().lower(),
    } - {""}
    return r in candidates


def _can_user_act_on_aa(user: User, aa: AdministrativeApproval) -> bool:
    if not user.is_active or not user.is_approved:
        return False
    if aa.status in ("Administrative Approval Granted", "Rejected", "Draft"):
        return False
    if aa.status in ("Returned to PI", "Returned for Correction") and (
        (aa.pending_with or "").upper() == "PI" or aa.returned_to_user_id == aa.pi_id
    ):
        return aa.pi_id == user.id
    if aa.status == "Returned for Correction" and aa.returned_to_user_id:
        return aa.returned_to_user_id == user.id
    if not aa.pending_with:
        return False
    if aa.pending_with.startswith("Nominee "):
        try:
            step_order = int(aa.pending_with.split(" ", 1)[1])
            return any(n.step_order == step_order and n.nominee_id == user.id for n in (aa.nominees or []))
        except (ValueError, IndexError):
            return False
    dept_id = (
        aa.budget_file.department_id
        if aa.budget_file and aa.budget_file.department_id
        else (aa.pi.department_id if aa.pi else None)
    )
    return assigned_user_may_act(user, aa.assigned_authority_id, aa.pending_with, dept_id)


def _opinion_to_dict(op: AdministrativeApprovalOpinion) -> dict:
    rec = op.recipient
    req_by = op.requested_by
    return {
        "id": op.id,
        "aa_id": op.aa_id,
        "request_batch_id": op.request_batch_id,
        "requested_by_user_id": op.requested_by_user_id,
        "requested_by_name": req_by.name if req_by else None,
        "requested_at_step_order": op.requested_at_step_order,
        "requested_at_role": op.requested_at_role,
        "recipient_user_id": op.recipient_user_id,
        "recipient_name": rec.name if rec else None,
        "recipient_role": rec.role.name if (rec and rec.role) else None,
        "recipient_designation": rec.designation if rec else None,
        "recipient_department": rec.department.name if (rec and rec.department) else None,
        "recipient_email": rec.email if rec else None,
        "recipient_source": op.recipient_source,
        "subject": op.subject,
        "request_remarks": op.request_remarks,
        "request_attachments": op.request_attachments or [],
        "response_policy": op.response_policy,
        "min_required_responses": op.min_required_responses,
        "status": op.status,
        "response_remarks": op.response_remarks,
        "response_attachments": op.response_attachments or [],
        "responded_at": op.responded_at.isoformat() + "Z" if op.responded_at else None,
        "created_at": op.created_at.isoformat() + "Z" if op.created_at else None,
    }


def _compute_opinion_blocking_state(
    opinions: list[AdministrativeApprovalOpinion],
) -> tuple[bool, list[dict], Optional[str]]:
    if not opinions:
        return False, [], None
    batches: dict[str, list[AdministrativeApprovalOpinion]] = {}
    for op in opinions:
        if op.status == "cancelled":
            continue
        batches.setdefault(op.request_batch_id, []).append(op)

    pending_out = [_opinion_to_dict(op) for op in opinions if op.status == "pending"]
    blocking_reasons: list[str] = []
    for batch_id, items in batches.items():
        pending_items = [x for x in items if x.status == "pending"]
        if not pending_items:
            continue
        policy = (items[0].response_policy or "optional").lower()
        if policy == "all_required":
            blocking_reasons.append(f"{len(pending_items)} mandatory opinion response(s) pending.")
        elif policy == "min_required":
            min_req = max(1, int(items[0].min_required_responses or 1))
            submitted_cnt = sum(1 for x in items if x.status == "submitted")
            if submitted_cnt < min_req:
                blocking_reasons.append(
                    f"At least {min_req} opinion response(s) required ({submitted_cnt} received)."
                )
    return bool(blocking_reasons), pending_out, (blocking_reasons[0] if blocking_reasons else None)


def _compute_eligible_return_members(
    aa: AdministrativeApproval,
    steps: list[ResolvedWorkflowStep],
    current_step_idx: int,
    acting_user_id: int,
    action_cfg: Optional[dict] = None,
) -> list[dict]:
    cfg = normalize_action_config(action_cfg)
    if not cfg.get("return_enabled", True):
        return []

    eligible: list[dict] = []
    seen_ids: set[int] = set()

    pi = getattr(aa, "pi", None)
    if pi and pi.is_active and pi.id != acting_user_id:
        eligible.append({
            "user_id": pi.id,
            "name": pi.name,
            "role": "PI",
            "designation": pi.designation or "Principal Investigator",
            "department": pi.department.name if pi.department else "-",
            "email": pi.email,
            "completed_stage": "Submitted / Initiator",
            "step_order": 0,
        })
        seen_ids.add(pi.id)

    sorted_hist = sorted(aa.history or [], key=lambda x: x.acted_at or datetime.min)
    last_reset = -1
    for i_h, h_item in enumerate(sorted_hist):
        if h_item.status == "Submitted" and (h_item.approver_role or "").lower() == "pi":
            last_reset = i_h
    cycle_hist = sorted_hist[last_reset + 1 :]

    limit_idx = current_step_idx if current_step_idx >= 0 else len(steps)
    for idx, step in enumerate(steps[:limit_idx]):
        if not step.is_enabled or step.is_skipped:
            continue
        step_label = step.display_label() if hasattr(step, "display_label") else (step.user_group or f"Step {step.step_order}")
        matched_h = next(
            (
                h for h in reversed(cycle_hist)
                if h.status in ("Approved", "Recommended & Forwarded")
                and _step_matches_role(step, h.approver_role)
            ),
            None,
        )
        if not matched_h:
            continue
        u = getattr(matched_h, "approver", None)
        uid = u.id if u else getattr(step, "assigned_authority_id", None)
        if not uid or uid == acting_user_id or uid in seen_ids:
            continue
        if u and not u.is_active:
            continue
        eligible.append({
            "user_id": uid,
            "name": u.name if u else (step.assigned_authority_name or step_label),
            "role": step_label,
            "designation": (u.designation if u else None) or step_label,
            "department": u.department.name if (u and u.department) else "-",
            "email": u.email if u else None,
            "completed_stage": step_label,
            "step_order": step.step_order,
        })
        seen_ids.add(uid)

    if cfg.get("return_scope") == "immediate_previous" and eligible:
        return [eligible[-1]]
    return eligible


async def resolve_aa_pending_step(db: AsyncSession, aa: AdministrativeApproval, steps: list, aa_history: list) -> Optional[dict]:
    # Trace history to find approved/recommended indices
    sorted_history = sorted(aa_history, key=lambda x: x.acted_at)
    approved_indices = set()
    for i, h in enumerate(sorted_history):
        status = h.status
        role = (h.approver_role or "").lower()
        if status == "Submitted":
            approved_indices = set()
        elif status in ("Approved", "Recommended & Forwarded"):
            found_idx = -1
            for idx, step in enumerate(steps):
                if idx not in approved_indices and _step_matches_role(step, role):
                    found_idx = idx
                    break
            if found_idx != -1:
                approved_indices.add(found_idx)
        elif status in ("Returned", "Returned to PI", "Returned for Correction", "Send Back"):
            target_role = None
            for prev_h in reversed(sorted_history[:i]):
                if prev_h.status in ("Approved", "Recommended & Forwarded", "Submitted") and (prev_h.approver_role or "").lower() != role:
                    target_role = (prev_h.approver_role or "").lower()
                    break
            if target_role and target_role != "pi":
                target_idx = -1
                for idx in sorted(approved_indices, reverse=True):
                    if _step_matches_role(steps[idx], target_role):
                        target_idx = idx
                        break
                if target_idx != -1:
                    approved_indices = {idx for idx in approved_indices if idx < target_idx}
                else:
                    approved_indices = set()
            else:
                approved_indices = set()

    # Find first unapproved, non-skipped step
    from app.services.evaluator import safe_eval
    for idx, step in enumerate(steps):
        if idx in approved_indices:
            continue
        if getattr(step, "is_skipped", False):
            continue
        if step.skip_condition:
            context = {"aa": aa, "pr": aa, "total_cost": aa.total_cost, "amount": aa.total_cost}
            try:
                should_skip = safe_eval(step.skip_condition, context)
            except Exception:
                should_skip = False
            if should_skip:
                continue
        return {"step": step, "idx": idx}
    return None


@dataclass(frozen=True)
class _ResolvedAAStep:
    user_group: str
    step_order: int
    skip_condition: Optional[str] = None


_INSTITUTIONAL_CANONICAL_MODES = {
    "GeM",
    "CPPP",
    "Direct Purchase",
    "LPC",
    "Proprietary Purchase",
    "Limited Tender",
    "Nomination",
    "Global Tender Enquiry",
}
_LEGACY_WORKFLOW_ROLES = {"ADPD", "Dean", "IA"}


def _is_legacy_inflight_aa(form_details: Optional[dict], aa_history: Optional[list]) -> bool:
    """Preserve in-flight historical AA workflows created before institutional_rules.py."""
    if (form_details or {}).get("rule_version"):
        return False
    if not aa_history:
        return False
    return any((h.approver_role or "") in _LEGACY_WORKFLOW_ROLES for h in aa_history)


async def _resolve_aa_steps_for_request(
    db: AsyncSession,
    total_cost: float,
    mode_of_procurement: str,
    budget_file: Optional[BudgetMaster],
    form_details: Optional[dict] = None,
    dept_name: Optional[str] = None,
    aa_history: Optional[list] = None,
    source_of_fund_id: Optional[int] = None,
    aa_obj: Optional[AdministrativeApproval] = None,
    force_refresh: bool = False,
) -> list:
    """Resolve AA workflow steps from snapshot (if present) or Admin Settings (`AdministrativeApprovalWorkflow`)."""
    fd = form_details or {}
    if not force_refresh and isinstance(fd.get("_workflow_snapshot"), list) and fd["_workflow_snapshot"]:
        return [
            ResolvedWorkflowStep.from_snapshot_dict(item)
            for item in fd["_workflow_snapshot"]
            if not item.get("is_skipped")
        ]

    dept_id = budget_file.department_id if budget_file else (aa_obj.pi.department_id if aa_obj and aa_obj.pi else None)
    steps, _meta = await resolve_aa_workflow_from_db(
        db,
        total_cost=total_cost,
        mode_of_procurement=mode_of_procurement,
        budget_file=budget_file,
        form_details=fd,
        department_id=dept_id,
        department_name=dept_name,
        aa_obj=aa_obj,
    )
    return [s for s in steps if not s.is_skipped]


async def realign_aa_routing(db: AsyncSession, aa: AdministrativeApproval) -> None:
    # Skip finalized stages or if returned to PI
    if not aa.status or aa.status in ("Administrative Approval Granted", "Rejected", "Draft") or aa.status == "Returned to PI":
        return

    # Eager-load all relationships needed below.  db.refresh() with relationship
    # attribute names is not supported in async SQLAlchemy (raises MissingGreenlet).
    # Querying by id ensures the identity map populates these attrs on the *same* aa object.
    await db.execute(
        select(AdministrativeApproval)
        .options(
            selectinload(AdministrativeApproval.pi).selectinload(User.department),
            selectinload(AdministrativeApproval.budget_file).selectinload(BudgetMaster.financial_year),
            selectinload(AdministrativeApproval.budget_file).selectinload(BudgetMaster.department),
        )
        .where(AdministrativeApproval.id == aa.id)
    )

    source_of_fund_id = None
    if aa.budget_file and aa.budget_file.source_of_fund:
        from app.models.budget import SourceOfFund
        sof_res = await db.execute(
            select(SourceOfFund.id).where(SourceOfFund.name == aa.budget_file.source_of_fund)
        )
        source_of_fund_id = sof_res.scalar_one_or_none()

    # Fetch approval history from DB to avoid cached states
    from app.models.administrative_approval import AdministrativeApprovalHistory
    history_res = await db.execute(
        select(AdministrativeApprovalHistory)
        .where(AdministrativeApprovalHistory.approval_id == aa.id)
    )
    aa_history = history_res.scalars().all()

    dept_name = (
        aa.budget_file.department.name
        if aa.budget_file and aa.budget_file.department
        else (aa.pi.department.name if aa.pi and aa.pi.department else None)
    )
    steps = await _resolve_aa_steps_for_request(
        db,
        aa.total_cost,
        aa.mode_of_procurement,
        aa.budget_file,
        form_details=aa.form_details,
        dept_name=dept_name,
        aa_history=aa_history,
        source_of_fund_id=source_of_fund_id,
    )
    if not steps:
        return

    # Resolve expected next step
    next_step_data = await resolve_aa_pending_step(db, aa, steps, aa_history)
    expected_pending_with = None
    expected_status = None
    if next_step_data:
        expected_pending_with = next_step_data["step"].user_group
        # Keep "Returned to {role}" status if it matches the expected pending role
        if aa.status and aa.status.startswith("Returned to ") and aa.status.replace("Returned to ", "").lower() == expected_pending_with.lower():
            expected_status = aa.status
        else:
            expected_status = f"Pending with {expected_pending_with}"
    else:
        expected_pending_with = None
        expected_status = "Administrative Approval Granted"

    # If it is out of sync, heal it!
    if aa.pending_with != expected_pending_with or aa.status != expected_status:
        aa.pending_with = expected_pending_with
        aa.status = expected_status
        if expected_pending_with and not expected_pending_with.startswith("Nominee") and expected_pending_with.upper() != "PI":
            assigned = await resolve_authority_user(db, expected_pending_with, aa.pi.department_id if aa.pi else None)
            aa.assigned_authority_id = assigned.id if assigned else None
        elif expected_status == "Administrative Approval Granted":
            aa.assigned_authority_id = None
            aa.approved_at = datetime.now()
            # Generate AA number
            dept_code = aa.pi.department.short_code if aa.pi and aa.pi.department else "GEN"
            fy_label = aa.budget_file.financial_year.label if aa.budget_file and aa.budget_file.financial_year else "GEN"
            aa.aa_number = f"AA/{fy_label}/{dept_code}/{aa.id:03d}"
            # Add to committed amount
            if aa.budget_file:
                aa.budget_file.committed_amount += aa.total_cost
        await db.commit()



async def _get_aa_workflow_steps(db: AsyncSession, total_cost: float, mode_of_procurement: str, source_of_fund_id: Optional[int] = None) -> list:
    from app.models.administrative_approval import AdministrativeApprovalWorkflow
    from app.models.budget import PurchaseCategory, ProcurementManager
    from sqlalchemy import select, and_
    from sqlalchemy.orm import selectinload
    
    mop_res = await db.execute(select(ProcurementManager))
    mops = mop_res.scalars().all()
    matching_mop = None
    
    # Translate frontend mode_of_procurement to standard names without collapsing distinct modes
    mop_lower = mode_of_procurement.lower() if mode_of_procurement else ""
    if "gfr 154" in mop_lower:
        mop_lower = "direct purchase"
    elif "gfr 155" in mop_lower or "committee purchase" in mop_lower or mop_lower.strip() == "lpc":
        mop_lower = "lpc"
    elif "pac" in mop_lower or "proprietary" in mop_lower:
        mop_lower = "proprietary purchase"
    elif "nomination" in mop_lower:
        mop_lower = "nomination"
    elif "limited tender" in mop_lower:
        mop_lower = "limited tender"
    elif "global tender" in mop_lower or mop_lower.strip() == "gte":
        mop_lower = "global tender enquiry"
        
    for m in mops:
        if m.name.lower() in mop_lower or mop_lower in m.name.lower():
            matching_mop = m
            break
            
    proc_id = matching_mop.id if matching_mop else (mops[0].id if mops else None)
    
    cat = None
    if proc_id:
        # Use ceil to snap float totals to nearest integer, preventing gaps
        # between integer-bounded category tiers (e.g., max=100,000 / min=100,001).
        lookup_cost = math.ceil(total_cost)
        cat_stmt = select(PurchaseCategory).where(
            and_(
                PurchaseCategory.procurement_id == proc_id,
                PurchaseCategory.min_amount <= lookup_cost,
                PurchaseCategory.max_amount >= lookup_cost,
                PurchaseCategory.is_active == True,
            )
        )
        cat_res = await db.execute(cat_stmt)
        cat = cat_res.scalars().first()
        
    from sqlalchemy import or_

    filters = [AdministrativeApprovalWorkflow.is_enabled == True]
    
    # Category filter
    if cat is not None:
        filters.append(or_(
            AdministrativeApprovalWorkflow.category_id == cat.id,
            AdministrativeApprovalWorkflow.category_id == None
        ))
    else:
        filters.append(AdministrativeApprovalWorkflow.category_id == None)
        
    # Procurement filter
    if proc_id is not None:
        filters.append(or_(
            AdministrativeApprovalWorkflow.procurement_id == proc_id,
            AdministrativeApprovalWorkflow.procurement_id == None
        ))
    else:
        filters.append(AdministrativeApprovalWorkflow.procurement_id == None)
        
    # Source of fund filter
    if source_of_fund_id is not None:
        filters.append(or_(
            AdministrativeApprovalWorkflow.source_of_fund_id == source_of_fund_id,
            AdministrativeApprovalWorkflow.source_of_fund_id == None
        ))
    else:
        filters.append(AdministrativeApprovalWorkflow.source_of_fund_id == None)
        
    # Purchase type filter
    filters.append(or_(
        AdministrativeApprovalWorkflow.purchase_type == "research",
        AdministrativeApprovalWorkflow.purchase_type == None
    ))
    
    steps_res = await db.execute(
        select(AdministrativeApprovalWorkflow)
        .options(selectinload(AdministrativeApprovalWorkflow.role))
        .where(and_(*filters))
    )
    candidate_steps = steps_res.scalars().all()
    
    # Specificity Scoring & Merging
    steps_by_key = {}
    for step in candidate_steps:
        key = (step.source_of_fund_id, step.procurement_id, step.category_id, step.purchase_type)
        if key not in steps_by_key:
            steps_by_key[key] = []
        steps_by_key[key].append(step)

    # Check if a key is a refinement of another key (key_a is strictly more specific than key_b)
    def is_refinement(key_a, key_b):
        has_strictly_more_specific = False
        for val_a, val_b in zip(key_a, key_b):
            if val_b is not None:
                if val_a != val_b:
                    return False
            else:
                if val_a is not None:
                    has_strictly_more_specific = True
        return has_strictly_more_specific

    # Discard keys that are overridden by a more specific refinement key
    keys_to_discard = set()
    all_keys = list(steps_by_key.keys())
    for key_a in all_keys:
        for key_b in all_keys:
            if key_a != key_b and is_refinement(key_a, key_b):
                keys_to_discard.add(key_b)

    active_keys = [k for k in all_keys if k not in keys_to_discard]

    # Specificity Scoring & Merging among active keys
    best_steps = {}
    for key in active_keys:
        score = 0
        if source_of_fund_id is not None and key[0] == source_of_fund_id:
            score += 1000
        if cat is not None and key[2] == cat.id:
            score += 100
        if proc_id is not None and key[1] == proc_id:
            score += 10
        if key[3] == "research":
            score += 1

        for step in steps_by_key[key]:
            order = step.step_order
            if order not in best_steps or score > best_steps[order][1]:
                best_steps[order] = (step, score)

    steps = [best_steps[order][0] for order in sorted(best_steps.keys())]

    return steps


_VALID_BASIS_OPTIONS = ("Budgetary Quote", "Previous Purchase", "Market Survey", "Others")


def _normalize_basis_of_estimation(raw_basis) -> tuple[Optional[str], list[str]]:
    """Parse single or comma-separated/list basis_of_estimation into canonical order."""
    if raw_basis is None:
        return None, []
    if isinstance(raw_basis, (list, tuple)):
        tokens = [str(item).strip() for item in raw_basis if str(item).strip()]
    else:
        tokens = [part.strip() for part in str(raw_basis).split(",") if part.strip()]
    if not tokens:
        return None, []
    invalid = [t for t in tokens if t not in _VALID_BASIS_OPTIONS]
    if invalid:
        raise HTTPException(status_code=422, detail="Select a valid basis of estimation.")
    ordered = [opt for opt in _VALID_BASIS_OPTIONS if opt in tokens]
    return ", ".join(ordered), ordered


@router.post("/draft")
async def save_aa_draft(
    body: dict,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    if group_key not in ("faculty", "hod"):
        raise HTTPException(status_code=403, detail="Only PI/Faculty can save Administrative Approval drafts.")
    budget_id = body.get("budget_file_id")
    if not budget_id:
        raise HTTPException(status_code=400, detail="Select a budget allocation before saving the draft.")
    result = await db.execute(select(BudgetMaster).where(BudgetMaster.id == budget_id).with_for_update())
    budget = result.scalar_one_or_none()
    if not budget:
        raise HTTPException(status_code=404, detail="Budget allocation not found.")
    if group_key == "faculty" and budget.allocated_initiator_id != user.id:
        raise HTTPException(status_code=403, detail="You do not have access to this budget allocation.")
    draft_form_details = body.get("form_details") or {}
    if not isinstance(draft_form_details, dict):
        raise HTTPException(status_code=400, detail="form_details must be an object.")
    items = body.get("items") or []
    items, draft_basic_sum, draft_gst_sum = _normalize_draft_items(items)
    item_text = "\n".join(str(i.get("description", "")) for i in items if isinstance(i, dict)) or "Draft item details"
    aa = AdministrativeApproval(
        budget_file_id=budget.id,
        pi_id=user.id,
        quantity=max(1, sum(int(float(i.get("quantity", 1) or 1)) for i in items if isinstance(i, dict))),
        item_description=item_text,
        gst_rate=0,
        mode_of_procurement=body.get("mode_of_procurement") or "GeM",
        justification=body.get("justification") or "Draft",
        gst_amount=float(draft_gst_sum),
        total_cost=float(draft_basic_sum + draft_gst_sum),
        status="Draft",
        pending_with=None,
        item_details=items,
        form_details=draft_form_details,
        laboratory_office=body.get("laboratory_office"),
        nature_of_item=body.get("nature_of_item"),
        item_category=body.get("item_category"),
        stock_availability=body.get("stock_availability"),
        present_stock=body.get("present_stock"),
        prev_file_no=body.get("prev_file_no"),
        justification_procurement=body.get("justification_procurement"),
        basis_of_estimation=_normalize_basis_of_estimation(body.get("basis_of_estimation"))[0],
        estimated_amount=body.get("estimated_amount"),
        bog_resolution_number=body.get("bog_resolution_number"),
        fc_resolution_number=body.get("fc_resolution_number"),
        sub_procurement_method=body.get("sub_procurement_method"),
    )
    db.add(aa)
    await db.commit()
    return {"id": aa.id, "status": aa.status}


@router.put("/{aa_id}/draft")
async def update_aa_draft(
    aa_id: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == aa_id).with_for_update())
    aa = result.scalar_one_or_none()
    await db.refresh(user, ["role"])
    if not aa:
        raise HTTPException(status_code=404, detail="Administrative Approval draft not found.")
    if aa.pi_id != user.id or aa.status != "Draft":
        raise HTTPException(status_code=403, detail="Only the PI can edit this draft.")
    if "budget_file_id" in body:
        budget = await db.get(BudgetMaster, body["budget_file_id"])
        if not budget or (user.role and user.role.group_key == "faculty" and budget.allocated_initiator_id != user.id):
            raise HTTPException(status_code=403, detail="You cannot select this budget allocation.")
        aa.budget_file_id = budget.id
    if "form_details" in body and not isinstance(body["form_details"], dict):
        raise HTTPException(status_code=400, detail="form_details must be an object.")
    for field in ("items", "form_details", "laboratory_office", "nature_of_item", "item_category", "stock_availability", "present_stock", "prev_file_no", "justification_procurement", "basis_of_estimation", "estimated_amount", "bog_resolution_number", "fc_resolution_number", "mode_of_procurement", "sub_procurement_method", "justification"):
        source = "item_details" if field == "items" else field
        if field in body:
            if field == "form_details":
                current = aa.form_details or {}
                aa.form_details = {**current, **(body[field] or {}), "document_metadata": current.get("document_metadata", {})}
            else:
                if field == "items":
                    normalized, draft_basic_sum, draft_gst_sum = _normalize_draft_items(body[field] or [])
                    setattr(aa, source, normalized)
                    aa.gst_amount = float(draft_gst_sum)
                    aa.total_cost = float(draft_basic_sum + draft_gst_sum)
                elif field == "basis_of_estimation":
                    setattr(aa, source, _normalize_basis_of_estimation(body[field])[0])
                else:
                    setattr(aa, source, body[field])
    if body.get("items"):
        aa.item_description = "\n".join(str(i.get("description", "")) for i in aa.item_details if isinstance(i, dict)) or "Draft item details"
        aa.quantity = max(1, sum(int(float(i.get("quantity", 1) or 1)) for i in aa.item_details if isinstance(i, dict)))
    await db.commit()
    return {"id": aa.id, "status": aa.status}


@router.post("")
async def create_aa(
    body: dict,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # Retrieve user role
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    
    # Precondition 3: PI shall have access only to the budget allocations assigned to their project/source of fund.
    if group_key not in ("faculty", "hod"):
        raise HTTPException(status_code=403, detail="Only PI/Faculty can create Administrative Approval requests.")
        
    budget_file_id = body.get("budget_file_id")
    item_description = body.get("item_description")
    gst_rate = body.get("gst_rate")
    mode_of_procurement = body.get("mode_of_procurement")
    justification = body.get("justification")
    quantity = body.get("quantity", 1)
    
    # Compliance fields
    item_category = body.get("item_category")
    stock_availability = body.get("stock_availability")
    present_stock = body.get("present_stock")
    prev_file_no = body.get("prev_file_no")
    justification_procurement = body.get("justification_procurement")
    generic_specification_declaration = body.get("generic_specification_declaration", False)
    sub_procurement_method = body.get("sub_procurement_method")  # 'gem', 'outside_gem', 'cppp', or None
    item_details = body.get("items")
    form_details = body.get("form_details") or {}
    if not isinstance(form_details, dict):
        raise HTTPException(status_code=400, detail="form_details must be an object.")
    
    # Validation Rules
    if not budget_file_id:
        raise HTTPException(status_code=400, detail="Budget File is required.")
    try:
        quantity = int(quantity)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Quantity must be a valid integer.")
    if quantity <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be greater than zero.")
    if not item_description or not item_description.strip():
        raise HTTPException(status_code=400, detail="Item Description is mandatory.")
    if gst_rate is None:
        raise HTTPException(status_code=400, detail="GST (%) is mandatory.")
    try:
        gst_rate = float(gst_rate)
    except ValueError:
        raise HTTPException(status_code=400, detail="GST must be a valid number.")
    if gst_rate < 0:
        raise HTTPException(status_code=400, detail="GST must be greater than or equal to zero.")
    if not mode_of_procurement or not mode_of_procurement.strip():
        raise HTTPException(status_code=400, detail="Mode of Procurement is mandatory.")
    if not justification or not justification.strip():
        raise HTTPException(status_code=400, detail="Justification for Purchase is mandatory.")
        
    # Compliance validation
    if not item_category or item_category.strip() not in ("Assets", "Consumables"):
        raise HTTPException(status_code=400, detail="Item Category (Assets/Consumables) is mandatory.")
    if not stock_availability or stock_availability.strip() not in ("Yes", "No"):
        raise HTTPException(status_code=400, detail="Stock availability (Yes/No) is mandatory.")
    if stock_availability == "Yes":
        if not present_stock or not present_stock.strip():
            raise HTTPException(status_code=400, detail="Present stock is required when stock is available.")
        if not prev_file_no or not prev_file_no.strip():
            raise HTTPException(status_code=400, detail="Reference of previous file number is required when stock is available.")
        if not justification_procurement or not justification_procurement.strip():
            raise HTTPException(status_code=400, detail="Justification for present procurement is required when stock is available.")
    if not generic_specification_declaration:
        raise HTTPException(status_code=400, detail="You must check and confirm the generic specification declaration.")
        
    # Retrieve budget master with lock
    result = await db.execute(
        select(BudgetMaster)
        .options(
            selectinload(BudgetMaster.financial_year),
            selectinload(BudgetMaster.department)
        )
        .where(BudgetMaster.id == budget_file_id)
        .with_for_update()
    )
    budget_file = result.scalar_one_or_none()
    if not budget_file:
        raise HTTPException(status_code=404, detail="Budget allocation not found.")
        
    # Precondition 3 check: PI shall have access only to the budget allocations assigned to their project/source of fund.
    if group_key == "faculty" and budget_file.allocated_initiator_id != user.id:
        raise HTTPException(status_code=403, detail="You do not have access to this budget allocation.")
        
    # Precondition 1 check: Budget Allocation must be completed by Dean Budget.
    if budget_file.file_no.upper().startswith("TEMP"):
        raise HTTPException(status_code=400, detail="Budget allocation is temporary and must be finalized by Dean Budget.")
        
    # Recalculate structured item totals on the server using decimal arithmetic.
    # Legacy clients remain supported; structured requests never trust client totals.
    calculated_items = None
    if item_details is not None:
        if not isinstance(item_details, list) or not item_details:
            raise HTTPException(status_code=400, detail="At least one item is required.")
        calculated_items = []
        base_sum = Decimal("0.00")
        gst_sum = Decimal("0.00")
        for index, item in enumerate(item_details, start=1):
            if not isinstance(item, dict) or not str(item.get("description", "")).strip():
                raise HTTPException(status_code=400, detail=f"Item {index}: description is required.")
            try:
                qty = Decimal(str(item.get("quantity", item.get("qty", ""))))
                unit_cost = Decimal(str(item.get("unit_cost", "")))
                rate = Decimal(str(item.get("gst_rate", "")))
            except (InvalidOperation, TypeError):
                raise HTTPException(status_code=400, detail=f"Item {index}: invalid quantity, unit cost, or GST rate.")
            if not (qty.is_finite() and unit_cost.is_finite() and rate.is_finite()):
                raise HTTPException(status_code=400, detail=f"Item {index}: values must be finite numbers.")
            if qty <= 0 or qty != qty.to_integral_value() or unit_cost < 0 or rate < 0 or rate > 100:
                raise HTTPException(status_code=400, detail=f"Item {index}: quantity, unit cost, or GST rate is out of range.")
            basic = (qty * unit_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            tax = (basic * rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            row_total = basic + tax
            base_sum += basic
            gst_sum += tax
            calculated_items.append({
                "description": str(item["description"]).strip(), "quantity": int(qty),
                "unit_cost": float(unit_cost), "gst_rate": float(rate),
                "basic_amount": float(basic), "gst_amount": float(tax), "total_cost": float(row_total),
            })
        if sum(row["quantity"] for row in calculated_items) > budget_file.quantity:
            raise HTTPException(status_code=422, detail=f"Total requested quantity exceeds the {budget_file.quantity} units in the selected budget allocation.")
        total_cost = float(base_sum + gst_sum)
        gst_amount = float(gst_sum)
        estimated_amount = body.get("estimated_amount")
        try:
            estimated_amount = Decimal(str(estimated_amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except (InvalidOperation, TypeError):
            raise HTTPException(status_code=400, detail="Estimated amount including GST is required.")
        if estimated_amount != Decimal(str(total_cost)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP):
            raise HTTPException(status_code=422, detail="Estimated amount must match the item grand total including GST.")
        if total_cost > 6_000_000 and (not str(body.get("bog_resolution_number") or "").strip() or not str(body.get("fc_resolution_number") or "").strip()):
            raise HTTPException(status_code=422, detail="BoG and FC resolution numbers are required above Rs. 60,00,000.")
        normalized_basis_str, selected_bases = _normalize_basis_of_estimation(body.get("basis_of_estimation"))
        if not selected_bases:
            raise HTTPException(status_code=422, detail="Basis of estimation is required.")
        if not item_category or item_category.strip() not in ("Assets", "Consumables"):
            raise HTTPException(status_code=400, detail="Item Category (Assets/Consumables) is mandatory.")
        if not body.get("nature_of_item") or body.get("nature_of_item") not in ("Goods", "Services"):
            raise HTTPException(status_code=400, detail="Nature of item is mandatory.")
        if form_details.get("nature_of_requirement") not in ("Research", "Teaching & Laboratory", "Academic", "Office"):
            raise HTTPException(status_code=422, detail="Select a valid nature of requirement.")
        basis_required_fields = {
            "Budgetary Quote": [],
            "Previous Purchase": ["previous_file_number_purchase_order_reference", "supplier_name", "previous_purchase_amount", "current_estimated_amount_including_gst"],
            "Market Survey": ["market_survey_reference", "estimated_amount_including_gst"],
            "Others": ["specify_basis_of_estimation", "reference_details", "estimated_amount_including_gst"],
        }
        missing_basis = [
            key
            for basis_kind in selected_bases
            for key in basis_required_fields[basis_kind]
            if not str(form_details.get(f"basis_{key}") or "").strip()
        ]
        if missing_basis:
            raise HTTPException(status_code=422, detail="Complete all required Basis of Estimation details.")
        estimate_field_map = {
            "Previous Purchase": "current_estimated_amount_including_gst",
            "Market Survey": "estimated_amount_including_gst",
            "Others": "estimated_amount_including_gst",
        }
        for basis_kind in selected_bases:
            estimate_field = estimate_field_map.get(basis_kind)
            if estimate_field:
                try:
                    basis_estimate = Decimal(str(form_details.get(f"basis_{estimate_field}"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                except (InvalidOperation, TypeError):
                    raise HTTPException(status_code=422, detail="Basis estimate must be a valid amount.")
                if basis_estimate != estimated_amount:
                    raise HTTPException(status_code=422, detail="Basis of Estimation amount must match the item grand total including GST.")
        if stock_availability == "Yes" and not (form_details.get("stock_entry_details") or "").strip():
            raise HTTPException(status_code=422, detail="Stock entry details are required when stock is available.")
        if not str(form_details.get("laboratory_office") or "").strip():
            raise HTTPException(status_code=422, detail="Laboratory or office name is required.")
    else:
        estimated_amount = None
        normalized_basis_str = None
    if stock_availability == "No":
        present_stock = prev_file_no = justification_procurement = None
        if calculated_items is not None:
            form_details = {**form_details, "stock_entry_details": ""}

    # Legacy requests may supply historical scalar totals; these remain supported.
    if calculated_items is None:
        total_cost = body.get("total_cost")
        gst_amount = body.get("gst_amount")
    if calculated_items is None and total_cost is not None and gst_amount is not None:
        try:
            total_cost = float(total_cost)
            gst_amount = float(gst_amount)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid total_cost or gst_amount.")
    elif calculated_items is None:
        base_cost = quantity * budget_file.unit_cost
        gst_amount = base_cost * (gst_rate / 100.0)
        total_cost = base_cost + gst_amount
    
    # Validation Rule 2: Total Cost shall not exceed the Available Budget Balance.
    if round(total_cost, 2) > round(budget_file.available_balance, 2):
        raise HTTPException(
            status_code=422,
            detail=f"Total Cost ₹{total_cost:,.2f} exceeds Available Budget Balance ₹{budget_file.available_balance:,.2f}."
        )
        
    # Validate procurement eligibility (GFR 154 <= 25,000; GTE blocked until configured)
    try:
        validate_procurement_eligibility(total_cost, mode_of_procurement)
    except (ValueError, UnresolvedPolicyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    # Query workflow steps from institutional_rules.py (or custom DB workflow for non-institutional modes)
    source_of_fund_id = None
    if budget_file.source_of_fund:
        from app.models.budget import SourceOfFund
        sof_res = await db.execute(
            select(SourceOfFund.id).where(SourceOfFund.name == budget_file.source_of_fund)
        )
        source_of_fund_id = sof_res.scalar_one_or_none()

    dept_name = budget_file.department.name if budget_file.department else None
    try:
        all_resolved_steps, wf_meta = await resolve_aa_workflow_from_db(
            db,
            total_cost=total_cost,
            mode_of_procurement=mode_of_procurement,
            budget_file=budget_file,
            form_details=form_details,
            department_id=budget_file.department_id or user.department_id,
            department_name=dept_name,
        )
        steps = [s for s in all_resolved_steps if not s.is_skipped]
    except (UnresolvedPolicyError, WorkflowConfigurationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if not steps:
        raise HTTPException(status_code=422, detail="No Administrative Approval workflow configured. Please configure one in Admin Settings → Workflows.")

    # Gate AA submission when supporting approvals are linked or required
    from app.models.supporting_approval import SupportingApproval
    sa_ids = [int(x) for x in (body.get("supporting_approval_ids") or []) if x is not None]
    linked_sas: list[SupportingApproval] = []
    if sa_ids:
        sa_res = await db.execute(select(SupportingApproval).where(SupportingApproval.id.in_(sa_ids)))
        linked_sas = list(sa_res.scalars().all())
        if len(linked_sas) != len(set(sa_ids)):
            raise HTTPException(status_code=404, detail="One or more linked supporting approvals were not found.")
    if body.get("draft_id"):
        draft_sa_res = await db.execute(
            select(SupportingApproval).where(SupportingApproval.aa_id == int(body["draft_id"]))
        )
        seen_sa_ids = {s.id for s in linked_sas}
        for s in draft_sa_res.scalars().all():
            if s.id not in seen_sa_ids:
                linked_sas.append(s)

    approved_sa_types: set[str] = set()
    for s in linked_sas:
        if s.initiator_id != user.id:
            raise HTTPException(status_code=403, detail="Cannot link a supporting approval belonging to another user.")
        if s.budget_file_id != budget_file.id:
            raise HTTPException(status_code=422, detail="Linked supporting approval must belong to the same budget file.")
        if s.status != "approved" or not s.is_frozen:
            raise HTTPException(
                status_code=422,
                detail=f"Supporting approval #{s.id} ({s.form_type.upper()}) must be approved before submitting Administrative Approval.",
            )
        approved_sa_types.add(s.form_type.lower())

    required_sa = required_supporting_form_type(mode_of_procurement, sub_procurement_method)
    if required_sa is not None and calculated_items is None:
        if required_sa not in approved_sa_types:
            raise HTTPException(
                status_code=422,
                detail=f"Approved {required_sa.upper()} supporting approval is mandatory for {mode_of_procurement} procurement.",
            )

    if calculated_items is not None:
        # Structured submission uploads documents while the record is still a draft.
        if not body.get("draft_id"):
            raise HTTPException(status_code=422, detail="Save as a draft and upload the Basis of Estimation document before submission.")
        existing_draft = await db.get(AdministrativeApproval, body.get("draft_id"))
        if not existing_draft or not existing_draft.basis_of_estimation_path:
            raise HTTPException(status_code=422, detail="Basis of Estimation supporting document is required before submission.")
        canonical_mode = canonicalize_procurement_mode(mode_of_procurement)
        needs_sub_method = canonical_mode in ("Proprietary Purchase", "Limited Tender", "Nomination", "Global Tender Enquiry", "Direct Purchase", "LPC")
        outside_gem_required = body.get("sub_procurement_method") == "outside_gem" if needs_sub_method else canonical_mode != "GeM"
        if outside_gem_required and not existing_draft.gem_non_availability_path:
            raise HTTPException(status_code=422, detail="GeM Non-Availability report is required for this procurement mode.")
        authority_required = (
            body.get("sub_procurement_method") == "cppp"
            or required_sa is not None
            or (canonical_mode == "Direct Purchase" and body.get("sub_procurement_method") != "gem")
        )
        if required_sa is not None:
            has_matching_sa = required_sa in approved_sa_types
            # An unrelated supporting form must never satisfy a mandatory supporting approval.
            if not has_matching_sa and (linked_sas or not existing_draft.authority_approval_path):
                raise HTTPException(
                    status_code=422,
                    detail=f"Approved {required_sa.upper()} supporting approval is mandatory for {mode_of_procurement} procurement.",
                )
        elif authority_required and not existing_draft.authority_approval_path and not (approved_sa_types & {"pac", "nomination", "lpc", "gte"}):
            raise HTTPException(status_code=422, detail="Competent authority approval or CPPP NIT document is required.")
        pac_required = canonical_mode == "Proprietary Purchase" and (not needs_sub_method or body.get("sub_procurement_method") == "outside_gem")
        if pac_required and "pac" not in approved_sa_types and (not existing_draft.pac_dept_cert_path or not existing_draft.pac_vendor_cert_path):
            raise HTTPException(status_code=422, detail="Department and vendor PAC certificates are required.")

    # Persist workflow snapshot & version metadata for auditability and historical preservation
    resolved_rule_meta = {
        "rule_version": RULE_VERSION,
        "canonical_procurement_mode": canonicalize_procurement_mode(mode_of_procurement),
        "approver_sequence": [s.display_label() for s in steps],
        "_workflow_snapshot": [s.to_snapshot_dict() for s in all_resolved_steps],
        "_workflow_meta": wf_meta,
    }

    # Create the AdministrativeApproval request
    draft_id = body.get("draft_id")
    if draft_id:
        draft_result = await db.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == draft_id).with_for_update())
        aa = draft_result.scalar_one_or_none()
        if not aa or aa.pi_id != user.id or aa.status != "Draft":
            raise HTTPException(status_code=403, detail="This draft cannot be submitted by this user.")
        aa.budget_file_id = budget_file.id
        aa.pi_id = user.id
        aa.quantity = quantity
        aa.item_description = item_description
        aa.gst_rate = gst_rate
        aa.mode_of_procurement = mode_of_procurement
        aa.justification = justification
        aa.gst_amount = gst_amount
        aa.total_cost = total_cost
        aa.item_category = item_category
        aa.stock_availability = stock_availability
        aa.present_stock = present_stock
        aa.prev_file_no = prev_file_no
        aa.justification_procurement = justification_procurement
        aa.generic_specification_declaration = generic_specification_declaration
        aa.sub_procurement_method = sub_procurement_method
        aa.item_details = calculated_items
        aa.form_details = {**(aa.form_details or {}), **form_details, **resolved_rule_meta, "document_metadata": (aa.form_details or {}).get("document_metadata", {})} if calculated_items is not None else (resolved_rule_meta or None)
        aa.laboratory_office = form_details.get("laboratory_office") if calculated_items is not None else None
        aa.nature_of_item = body.get("nature_of_item") if calculated_items is not None else None
        aa.bog_resolution_number = body.get("bog_resolution_number") if calculated_items is not None and total_cost > 6_000_000 else None
        aa.fc_resolution_number = body.get("fc_resolution_number") if calculated_items is not None and total_cost > 6_000_000 else None
        aa.basis_of_estimation = normalized_basis_str if calculated_items is not None else None
        aa.estimated_amount = estimated_amount
        aa.workflow_rule_id = wf_meta.get("rule_id") or wf_meta.get("winning_scope")
        aa.workflow_version = int(wf_meta.get("version") or 1)
    else:
        aa = AdministrativeApproval(
        budget_file_id=budget_file.id,
        pi_id=user.id,
        quantity=quantity,
        item_description=item_description,
        gst_rate=gst_rate,
        mode_of_procurement=mode_of_procurement,
        justification=justification,
        gst_amount=gst_amount,
        total_cost=total_cost,
        status="Submitted",
        pending_with=None,
        item_category=item_category,
        stock_availability=stock_availability,
        present_stock=present_stock,
        prev_file_no=prev_file_no,
        justification_procurement=justification_procurement,
        generic_specification_declaration=generic_specification_declaration,
        sub_procurement_method=sub_procurement_method,
        item_details=calculated_items,
        form_details=({**form_details, **resolved_rule_meta, "document_metadata": {}} if calculated_items is not None else (resolved_rule_meta or None)),
        laboratory_office=(form_details.get("laboratory_office") if calculated_items is not None else None),
        nature_of_item=(body.get("nature_of_item") if calculated_items is not None else None),
        bog_resolution_number=(body.get("bog_resolution_number") if calculated_items is not None and total_cost > 6_000_000 else None),
        fc_resolution_number=(body.get("fc_resolution_number") if calculated_items is not None and total_cost > 6_000_000 else None),
        basis_of_estimation=(normalized_basis_str if calculated_items is not None else None),
        estimated_amount=estimated_amount,
        workflow_rule_id=wf_meta.get("rule_id") or wf_meta.get("winning_scope"),
        workflow_version=int(wf_meta.get("version") or 1),
        )
        db.add(aa)
    await db.flush()

    # Pre-populate HOD technical experts from budget allocation (do not pre-populate Director nominee)
    nominee_ids = [
        nid for nid in (budget_file.nominee_ids or [])
        if nid is not None and (budget_file.director_faculty_id is None or int(nid) != int(budget_file.director_faculty_id))
    ]
    if not nominee_ids:
        if budget_file.expert1_id:
            nominee_ids.append(budget_file.expert1_id)
        if budget_file.expert2_id:
            nominee_ids.append(budget_file.expert2_id)

    for order, nid in enumerate(nominee_ids, start=1):
        nom = AdministrativeApprovalNominee(
            approval_id=aa.id,
            nominee_id=nid,
            step_order=order,
            status="Notified"   # Activated to "Pending" when HOD routes the flow to Nominee 1
        )
        db.add(nom)

    # Determine first approver step (skip any misconfigured initiator-only step)
    start_idx = -1
    next_step_data = await resolve_next_step(db, aa, steps, start_idx)
    while next_step_data:
        cand = next_step_data["step"]
        ug_l = (cand.user_group or "").strip().lower()
        rv_l = (cand.role_value or "").strip().lower() if cand.role_value else ""
        if ug_l in ("faculty", "pi", "purchase_initiator") or rv_l == "faculty":
            next_step_data = await resolve_next_step(db, aa, steps, next_step_data["idx"])
        else:
            break
    if next_step_data:
        first_step = next_step_data["step"]
        first_role = first_step.display_label() if hasattr(first_step, "display_label") else first_step.user_group
        aa.status = f"Pending with {first_role}"
        aa.pending_with = first_role
        assigned_id = getattr(first_step, "assigned_authority_id", None)
        if not assigned_id:
            assigned = await resolve_authority_user(db, first_role, user.department_id)
            assigned_id = assigned.id if assigned else None
        if not assigned_id:
            raise HTTPException(status_code=409, detail=f"No active authority is configured for {first_role}.")
        aa.assigned_authority_id = assigned_id
    else:
        # If all steps are skipped (rare, but theoretically possible), auto-grant
        aa.status = "Administrative Approval Granted"
        aa.pending_with = None
        aa.approved_at = datetime.now()
        # Generate AA number
        dept_code = aa.pi.department.short_code if aa.pi.department else "GEN"
        fy_label = budget_file.financial_year.label
        aa.aa_number = f"AA/{fy_label}/{dept_code}/{aa.id:03d}"
        budget_file.committed_amount += aa.total_cost

    # Add history trail
    hist = AdministrativeApprovalHistory(
        approval_id=aa.id,
        approver_role="PI",
        approver_id=user.id,
        status="Submitted",
        remarks="Submitted for Administrative Approval"
    )
    db.add(hist)

    for s in linked_sas:
        if s.aa_id is None:
            s.aa_id = aa.id

    # Notify first approver group if request is active
    if aa.pending_with:
        await notify_group(
            db, 
            aa.pending_with, 
            user.department_id, 
            "New Administrative Approval Request", 
            f"A new Administrative Approval request REQ-{aa.id} has been submitted by {user.name} and is pending your action.",
            f"/administrative-approvals/{aa.id}"
        )
        
    await db.commit()
    
    return {"message": "Administrative Approval request created successfully.", "id": aa.id}


@router.get("")
async def list_aas(
    status: Optional[str] = None,
    source_of_fund: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: Optional[str] = "created_at",
    sort_order: Optional[str] = "desc",
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    
    # Always join User and BudgetMaster to avoid duplicate joins on scoping/search
    query = (
        select(AdministrativeApproval)
        .join(User, AdministrativeApproval.pi_id == User.id)
        .join(BudgetMaster, AdministrativeApproval.budget_file_id == BudgetMaster.id)
        .options(
            selectinload(AdministrativeApproval.pi).selectinload(User.department),
            selectinload(AdministrativeApproval.budget_file).selectinload(BudgetMaster.financial_year),
            selectinload(AdministrativeApproval.nominees).selectinload(AdministrativeApprovalNominee.nominee),
            selectinload(AdministrativeApproval.assigned_authority),
            selectinload(AdministrativeApproval.returned_by_user),
            selectinload(AdministrativeApproval.returned_to_user),
            selectinload(AdministrativeApproval.opinions).selectinload(AdministrativeApprovalOpinion.recipient).selectinload(User.role),
            selectinload(AdministrativeApproval.opinions).selectinload(AdministrativeApprovalOpinion.recipient).selectinload(User.department),
            selectinload(AdministrativeApproval.opinions).selectinload(AdministrativeApprovalOpinion.requested_by),
            selectinload(AdministrativeApproval.history),
        )
    )

    # Scope requests based on role
    if group_key == "faculty":
        from sqlalchemy import exists
        nom_exists = exists().where(
            and_(
                AdministrativeApprovalNominee.approval_id == AdministrativeApproval.id,
                AdministrativeApprovalNominee.nominee_id == user.id
            )
        )
        op_exists = exists().where(
            and_(
                AdministrativeApprovalOpinion.aa_id == AdministrativeApproval.id,
                AdministrativeApprovalOpinion.recipient_user_id == user.id,
            )
        )
        query = query.where(
            or_(
                AdministrativeApproval.pi_id == user.id,
                AdministrativeApproval.returned_to_user_id == user.id,
                nom_exists,
                op_exists,
            )
        )
    elif group_key == "hod":
        from sqlalchemy import exists
        nom_exists = exists().where(
            and_(
                AdministrativeApprovalNominee.approval_id == AdministrativeApproval.id,
                AdministrativeApprovalNominee.nominee_id == user.id
            )
        )
        op_exists = exists().where(
            and_(
                AdministrativeApprovalOpinion.aa_id == AdministrativeApproval.id,
                AdministrativeApprovalOpinion.recipient_user_id == user.id,
            )
        )
        query = query.where(
            or_(
                BudgetMaster.department_id == user.department_id,
                and_(BudgetMaster.department_id.is_(None), User.department_id == user.department_id),
                AdministrativeApproval.returned_to_user_id == user.id,
                nom_exists,
                op_exists,
            )
        )
    # ADPD and Director see all
    
    # Filter
    if status:
        query = query.where(AdministrativeApproval.status == status)
    if source_of_fund:
        query = query.where(BudgetMaster.source_of_fund == source_of_fund)
        
    # Search
    if search:
        search_pattern = f"%{search}%"
        query = query.where(
            or_(
                User.name.ilike(search_pattern),
                BudgetMaster.item_name.ilike(search_pattern),
                BudgetMaster.source_of_fund.ilike(search_pattern),
                AdministrativeApproval.status.ilike(search_pattern),
                AdministrativeApproval.mode_of_procurement.ilike(search_pattern),
            )
        )
        
    # Sort
    if sort_by == "total_cost":
        if sort_order == "asc":
            query = query.order_by(AdministrativeApproval.total_cost.asc())
        else:
            query = query.order_by(AdministrativeApproval.total_cost.desc())
    elif sort_by == "pi_name":
        if sort_order == "asc":
            query = query.order_by(User.name.asc())
        else:
            query = query.order_by(User.name.desc())
    else:
        # Default: created_at
        if sort_order == "asc":
            query = query.order_by(AdministrativeApproval.created_at.asc(), AdministrativeApproval.id.asc())
        else:
            query = query.order_by(AdministrativeApproval.created_at.desc(), AdministrativeApproval.id.desc())
            
    result = await db.execute(query)
    aas = result.scalars().all()
    
    serialized = []
    for aa in aas:
      op_req, pending_ops, _ = _compute_opinion_blocking_state(list(aa.opinions or []))
      my_pending_op = next((o for o in (aa.opinions or []) if o.recipient_user_id == user.id and o.status == "pending"), None)
      my_submitted_op = next((o for o in (aa.opinions or []) if o.recipient_user_id == user.id and o.status == "submitted"), None)
      can_act_val = _can_user_act_on_aa(user, aa)
      fd = aa.form_details or {}
      snap_steps = [ResolvedWorkflowStep.from_snapshot_dict(s) for s in fd.get("_workflow_snapshot", [])] if isinstance(fd.get("_workflow_snapshot"), list) else []
      if snap_steps:
          annotate_aa_steps_apex_and_actions(snap_steps)
      cur_step_snap = next((s for s in snap_steps if (s.display_label() or "").lower() == (aa.pending_with or "").lower() or (s.user_group or "").lower() == (aa.pending_with or "").lower()), None)
      is_apex_val = bool(cur_step_snap.is_apex) if cur_step_snap and aa.status not in ("Draft", "Administrative Approval Granted", "Rejected") else False
      avail_actions: list[str] = []
      if aa.status == "Draft" and aa.pi_id == user.id:
          avail_actions = ["submit"]
      elif aa.status in ("Returned to PI", "Returned for Correction") and ((aa.pending_with or "").upper() == "PI" or aa.returned_to_user_id == aa.pi_id):
          avail_actions = ["resubmit"] if aa.pi_id == user.id else []
      elif can_act_val and cur_step_snap:
          avail_actions = list(cur_step_snap.available_actions or [])
      if my_pending_op and "submit_opinion" not in avail_actions:
          avail_actions.append("submit_opinion")
      wf_meta = fd.get("_workflow_meta") or {}
      serialized.append({
          'id': aa.id,
          'aa_number': aa.aa_number or '-',
          'pi_id': aa.pi_id,
          'pi_name': aa.pi.name,
          'pi_department_id': aa.pi.department_id,
          'budget_department_id': aa.budget_file.department_id if aa.budget_file else aa.pi.department_id,
          'department': aa.pi.department.name if aa.pi.department else '-',
          'source_of_fund': aa.budget_file.source_of_fund,
          'project_code': aa.budget_file.project_code or '-',
          'item_name': aa.budget_file.item_name,
          'total_cost': aa.total_cost,
          'items': aa.item_details or [],
          'form_details': aa.form_details or {},
          'laboratory_office': aa.laboratory_office,
          'nature_of_item': aa.nature_of_item,
          'basis_of_estimation': aa.basis_of_estimation,
          'estimated_amount': aa.estimated_amount,
          'bog_resolution_number': aa.bog_resolution_number,
          'fc_resolution_number': aa.fc_resolution_number,
          'status': aa.status,
          'pending_with': _resolve_pending_with(aa),
          'assigned_authority_id': aa.assigned_authority_id,
          'assigned_user': aa.assigned_authority.name if aa.assigned_authority else None,
          'workflow_rule_id': aa.workflow_rule_id or wf_meta.get("rule_id") or wf_meta.get("winning_scope"),
          'workflow_version': aa.workflow_version or wf_meta.get("version") or 1,
          'is_apex': is_apex_val,
          'can_act': can_act_val,
          'available_actions': avail_actions,
          'pending_opinions': pending_ops,
          'opinion_response_required': op_req,
          'my_pending_opinion_id': my_pending_op.id if my_pending_op else None,
          'my_submitted_opinion': bool(my_submitted_op),
          'returned_by_name': aa.returned_by_user.name if aa.returned_by_user else None,
          'returned_to_name': aa.returned_to_user.name if aa.returned_to_user else None,
          'return_reason': aa.return_reason,
          'submitted_date': (
              aa.created_at.isoformat() + 'Z' if aa.created_at else None
          ),
          'file_no': aa.budget_file.file_no if aa.budget_file else '',
          'pi_department_name': aa.pi.department.name if aa.pi.department else '-',
          'budget_file_id': aa.budget_file_id,
          'mode_of_procurement': aa.mode_of_procurement,
          'sub_procurement_method': aa.sub_procurement_method,
          'item_description': aa.item_description,
          'justification': aa.justification,
          'gst_rate': aa.gst_rate,
          'quantity': aa.quantity,
          'attachment_path': aa.attachment_path,
          'attachment_url': f"/api/administrative-approvals/{aa.id}/attachments/attachment" if aa.attachment_path else None,
          'item_category': aa.item_category or '-',
          'stock_availability': aa.stock_availability or '-',
          'present_stock': aa.present_stock or '-',
          'prev_file_no': aa.prev_file_no or '-',
          'justification_procurement': aa.justification_procurement or '-',
          'basis_of_estimation_path': aa.basis_of_estimation_path,
          'basis_of_estimation_url': f"/api/administrative-approvals/{aa.id}/attachments/basis_of_estimation" if aa.basis_of_estimation_path else None,
          'gem_non_availability_path': aa.gem_non_availability_path,
          'gem_non_availability_url': f"/api/administrative-approvals/{aa.id}/attachments/gem_non_availability" if aa.gem_non_availability_path else None,
          'authority_approval_path': aa.authority_approval_path,
          'authority_approval_url': f"/api/administrative-approvals/{aa.id}/attachments/authority_approval" if aa.authority_approval_path else None,
          'pac_dept_cert_path': aa.pac_dept_cert_path,
          'pac_dept_cert_url': f"/api/administrative-approvals/{aa.id}/attachments/pac_dept_cert" if aa.pac_dept_cert_path else None,
          'pac_vendor_cert_path': aa.pac_vendor_cert_path,
          'pac_vendor_cert_url': f"/api/administrative-approvals/{aa.id}/attachments/pac_vendor_cert" if aa.pac_vendor_cert_path else None,
          'generic_specification_declaration': aa.generic_specification_declaration,
          'nominees': [{
              'id': nom.id,
              'nominee_id': nom.nominee_id,
              'nominee_name': nom.nominee.name if nom.nominee else None,
              'step_order': nom.step_order,
              'status': nom.status
          } for nom in aa.nominees] if aa.nominees else [],
      })
        
    return serialized


@router.get("/{aa_id}")
async def get_aa_detail(
    aa_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # 1. Fetch simple reference and heal routing dynamically
    result = await db.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == aa_id))
    aa = result.scalar_one_or_none()
    if not aa:
        raise HTTPException(status_code=404, detail="Administrative Approval request not found.")
        
    await realign_aa_routing(db, aa)
    
    # 2. Re-fetch with all relationships loaded for response serialization
    from app.models.budget import BudgetMaster as BM
    result = await db.execute(
        select(AdministrativeApproval)
        .options(
            selectinload(AdministrativeApproval.pi).selectinload(User.department),
            selectinload(AdministrativeApproval.budget_file).selectinload(BudgetMaster.financial_year),
            selectinload(AdministrativeApproval.budget_file).selectinload(BudgetMaster.director_faculty),
            selectinload(AdministrativeApproval.history).selectinload(AdministrativeApprovalHistory.approver).selectinload(User.department),
            selectinload(AdministrativeApproval.nominees).selectinload(AdministrativeApprovalNominee.nominee).selectinload(User.department),
            selectinload(AdministrativeApproval.assigned_authority),
            selectinload(AdministrativeApproval.returned_by_user),
            selectinload(AdministrativeApproval.returned_to_user),
            selectinload(AdministrativeApproval.opinions).selectinload(AdministrativeApprovalOpinion.recipient).selectinload(User.role),
            selectinload(AdministrativeApproval.opinions).selectinload(AdministrativeApprovalOpinion.recipient).selectinload(User.department),
            selectinload(AdministrativeApproval.opinions).selectinload(AdministrativeApprovalOpinion.requested_by),
        )
        .where(AdministrativeApproval.id == aa_id)
    )
    aa = result.scalar_one_or_none()

    # Fetch HOD for this department for committee display
    _hod_name = None
    if aa and aa.pi and aa.pi.department_id:
        hod_res = await db.execute(
            select(User)
            .join(RoleManager, User.role_id == RoleManager.id)
            .where(and_(User.department_id == aa.pi.department_id, RoleManager.group_key == "hod"))
            .limit(1)
        )
        hod_user = hod_res.scalars().first()
        _hod_name = hod_user.name if hod_user else None
        
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    
    # Allow active nominees or opinion recipients to view the detail page (read-only for opinion)
    is_active_nominee = any(nom.nominee_id == user.id for nom in aa.nominees)
    is_opinion_recipient = any(op.recipient_user_id == user.id for op in (aa.opinions or []))

    aa_dept_id = (
        aa.budget_file.department_id
        if aa.budget_file and aa.budget_file.department_id
        else (aa.pi.department_id if aa.pi else None)
    )
    if group_key == "faculty" and aa.pi_id != user.id and not is_active_nominee and not is_opinion_recipient:
        raise HTTPException(status_code=403, detail="Access denied.")
    elif group_key == "hod" and aa_dept_id != user.department_id and not is_opinion_recipient:
        raise HTTPException(status_code=403, detail="Access denied.")
        
    history_trail = []
    for h in sorted(aa.history, key=lambda x: x.acted_at):
        history_trail.append({
            "id": h.id,
            "approver_role": h.approver_role,
            "approver_name": h.approver.name,
            "status": h.status,
            "remarks": h.remarks or "-",
            "acted_at": h.acted_at.isoformat() + "Z" if h.acted_at else None,
            "signature_url": f"/static/uploads/{h.approver.signature_path}" if (h.approver and h.approver.signature_path and h.status == "Approved") else None,
            "approver_dept": h.approver.department.short_code if (h.approver and h.approver.department) else "-",
            "designation": h.approver.designation or "-",
        })
        
    nominees_trail = []
    for nom in sorted(aa.nominees, key=lambda x: x.step_order):
        nominees_trail.append({
            "id": nom.id,
            "nominee_id": nom.nominee_id,
            "nominee_name": nom.nominee.name if nom.nominee else "Unknown",
            "nominee_email": nom.nominee.email if nom.nominee else "-",
            "step_order": nom.step_order,
            "status": nom.status,
            "remarks": nom.remarks or "-",
            "acted_at": nom.acted_at.isoformat() + "Z" if nom.acted_at else None,
            "signature_url": f"/static/uploads/{nom.nominee.signature_path}" if (nom.nominee and nom.nominee.signature_path and nom.status == "Approved") else None,
            "nominee_dept": nom.nominee.department.short_code if (nom.nominee and nom.nominee.department) else "-",
        })

    # Build dynamic workflow_steps for frontend timeline & authorization
    workflow_steps_out = []
    try:
        fd = aa.form_details or {}
        if isinstance(fd.get("_workflow_snapshot"), list) and fd["_workflow_snapshot"]:
            raw_steps = [ResolvedWorkflowStep.from_snapshot_dict(item) for item in fd["_workflow_snapshot"]]
        else:
            raw_steps, _ = await resolve_aa_workflow_from_db(
                db,
                total_cost=aa.total_cost,
                mode_of_procurement=aa.mode_of_procurement,
                budget_file=aa.budget_file,
                form_details=fd,
                department_id=aa.budget_file.department_id if aa.budget_file else (aa.pi.department_id if aa.pi else None),
                department_name=aa.pi.department.name if aa.pi and aa.pi.department else None,
                aa_obj=aa,
            )
        active_only = [s for s in raw_steps if not s.is_skipped]
        annotate_aa_steps_apex_and_actions(raw_steps)
        pending_step_data = await resolve_aa_pending_step(db, aa, active_only, list(aa.history or []))
        pending_idx = pending_step_data["idx"] if pending_step_data else None
        sorted_hist = sorted(aa.history or [], key=lambda x: x.acted_at or datetime.min)
        last_reset = -1
        for i_h, h_item in enumerate(sorted_hist):
            if h_item.status in ("Submitted", "Returned", "Returned to PI", "Returned for Correction", "Send Back") and (h_item.approver_role or "").lower() == "pi":
                last_reset = i_h
        valid_approvals = [h_item for h_item in sorted_hist[last_reset + 1 :] if h_item.status in ("Approved", "Recommended & Forwarded")]
        used_hist_ids = set()
        active_pos = 0
        for s in raw_steps:
            if s.is_skipped:
                workflow_steps_out.append({
                    "step_order": s.step_order,
                    "label": s.display_label(),
                    "user_group": s.user_group,
                    "role_value": s.role_value,
                    "assigned_authority_id": s.assigned_authority_id,
                    "assigned_authority_name": s.assigned_authority_name,
                    "is_apex": False,
                    "available_actions": [],
                    "status": "Skipped",
                    "acted_by": None,
                    "acted_at": None,
                })
                continue
            matched_h = next(
                (h_item for h_item in valid_approvals if h_item.id not in used_hist_ids and _step_matches_role(s, h_item.approver_role)),
                None,
            )
            if matched_h:
                used_hist_ids.add(matched_h.id)
                st_label = matched_h.status or "Approved"
            elif aa.status == "Administrative Approval Granted":
                st_label = "Approved"
            elif aa.status == "Rejected":
                st_label = "Rejected" if pending_idx == active_pos else "Upcoming"
            elif pending_idx == active_pos and aa.status not in ("Returned to PI", "Returned for Correction"):
                st_label = "Pending"
            else:
                st_label = "Upcoming"
            workflow_steps_out.append({
                "step_order": s.step_order,
                "label": s.display_label(),
                "user_group": s.user_group,
                "role_value": s.role_value,
                "assigned_authority_id": s.assigned_authority_id,
                "assigned_authority_name": s.assigned_authority_name,
                "is_apex": bool(getattr(s, "is_apex", False)),
                "available_actions": list(getattr(s, "available_actions", []) or []),
                "status": st_label,
                "acted_by": matched_h.approver.name if matched_h and matched_h.approver else None,
                "acted_at": matched_h.acted_at.isoformat() + "Z" if matched_h and matched_h.acted_at else None,
            })
            active_pos += 1
    except Exception:
        workflow_steps_out = []
        raw_steps = []
        pending_step_data = None

    can_act_val = _can_user_act_on_aa(user, aa)
    op_req, pending_ops, op_block_reason = _compute_opinion_blocking_state(list(aa.opinions or []))
    all_opinions_out = [_opinion_to_dict(op) for op in sorted(aa.opinions or [], key=lambda x: x.created_at or datetime.min, reverse=True)]
    my_pending_op = next((o for o in (aa.opinions or []) if o.recipient_user_id == user.id and o.status == "pending"), None)

    cur_step_obj = None
    cur_step_idx = -1
    if raw_steps:
        for idx_s, s_obj in enumerate(raw_steps):
            if not s_obj.is_skipped and (
                (s_obj.display_label() or "").lower() == (aa.pending_with or "").lower()
                or (s_obj.user_group or "").lower() == (aa.pending_with or "").lower()
            ):
                cur_step_obj = s_obj
                cur_step_idx = idx_s
                break
        if cur_step_obj is None and pending_step_data:
            cur_step_obj = pending_step_data.get("step")
            cur_step_idx = next((i for i, s_obj in enumerate(raw_steps) if s_obj is cur_step_obj), -1)

    is_apex_val = bool(cur_step_obj and cur_step_obj.is_apex) if aa.status not in ("Draft", "Administrative Approval Granted", "Rejected", "Returned to PI") else False
    if aa.status == "Returned for Correction" and ((aa.pending_with or "").upper() == "PI" or aa.returned_to_user_id == aa.pi_id):
        is_apex_val = False

    available_actions: list[str] = []
    if aa.status == "Draft" and aa.pi_id == user.id:
        available_actions = ["submit"]
    elif aa.status in ("Returned to PI", "Returned for Correction") and ((aa.pending_with or "").upper() == "PI" or aa.returned_to_user_id == aa.pi_id):
        available_actions = ["resubmit"] if aa.pi_id == user.id else []
    elif can_act_val and cur_step_obj:
        available_actions = list(cur_step_obj.available_actions or [])
    if my_pending_op and "submit_opinion" not in available_actions:
        available_actions.append("submit_opinion")

    eligible_return_members = (
        _compute_eligible_return_members(
            aa,
            raw_steps,
            cur_step_idx,
            user.id,
            cur_step_obj.action_config if cur_step_obj else None,
        )
        if "return" in available_actions
        else []
    )
    wf_meta = (aa.form_details or {}).get("_workflow_meta") or {}

    dir_nom_meta = (aa.form_details or {}).get("_director_nomination")
    if not dir_nom_meta:
        dir_nom_row = next((n for n in (aa.nominees or []) if n.status == "Director Nominated" and n.nominee), None)
        if dir_nom_row:
            dir_nom_meta = {
                "nominee_id": dir_nom_row.nominee_id,
                "nominee_name": dir_nom_row.nominee.name,
                "nominee_email": dir_nom_row.nominee.email,
                "nominee_designation": dir_nom_row.nominee.designation,
                "nominee_dept": dir_nom_row.nominee.department.name if dir_nom_row.nominee.department else None,
                "nominated_at": dir_nom_row.acted_at.isoformat() + "Z" if dir_nom_row.acted_at else None,
            }

    requires_director_nominee = bool(
        aa.total_cost is not None
        and aa.total_cost > 3_000_000
        and aa.status not in ("Administrative Approval Granted", "Rejected", "Draft", "Returned to PI")
        and (aa.pending_with or "").strip().lower() == "director"
    )

    return {
        "id": aa.id,
        "aa_number": aa.aa_number or "-",
        "budget_file_id": aa.budget_file_id,
        "mode_of_procurement": aa.mode_of_procurement,
        "justification": aa.justification,
        "status": aa.status,
        "pending_with": _resolve_pending_with(aa),
        "current_step": {
            "step_order": cur_step_obj.step_order if cur_step_obj else None,
            "label": cur_step_obj.display_label() if cur_step_obj else aa.pending_with,
            "role_value": cur_step_obj.role_value if cur_step_obj else None,
            "is_apex": is_apex_val,
            "action_config": cur_step_obj.action_config if cur_step_obj else normalize_action_config(None),
        } if cur_step_obj or aa.pending_with else None,
        "assigned_authority_id": aa.assigned_authority_id,
        "assigned_user": aa.assigned_authority.name if aa.assigned_authority else None,
        "workflow_rule_id": aa.workflow_rule_id or wf_meta.get("rule_id") or wf_meta.get("winning_scope"),
        "workflow_version": aa.workflow_version or wf_meta.get("version") or 1,
        "is_apex": is_apex_val,
        "can_act": can_act_val,
        "available_actions": available_actions,
        "eligible_return_members": eligible_return_members,
        "opinions": all_opinions_out,
        "pending_opinions": pending_ops,
        "opinion_response_required": op_req,
        "opinion_blocking_reason": op_block_reason,
        "my_pending_opinion_id": my_pending_op.id if my_pending_op else None,
        "returned_by": aa.returned_by_user.name if aa.returned_by_user else None,
        "returned_to": aa.returned_to_user.name if aa.returned_to_user else None,
        "returned_to_user_id": aa.returned_to_user_id,
        "return_reason": aa.return_reason,
        "return_attachments": aa.return_attachments or [],
        "resubmission_policy": aa.resubmission_policy,
        "requires_director_nominee": requires_director_nominee,
        "director_nominee": dir_nom_meta,
        "workflow_steps": workflow_steps_out,
        "pi_id": aa.pi_id,
        "created_at": aa.created_at.isoformat() + "Z" if aa.created_at else None,
        "attachment_path": aa.attachment_path,
        "attachment_url": f"/api/administrative-approvals/{aa.id}/attachments/attachment" if aa.attachment_path else None,
        "pi_signature_url": f"/static/uploads/{aa.pi.signature_path}" if aa.pi.signature_path else None,
        "pi_dept": aa.pi.department.short_code if aa.pi.department else "-",
        "pi_designation": aa.pi.designation or "-",
        
        # Compliance properties
        "item_category": aa.item_category or "-",
        "stock_availability": aa.stock_availability or "-",
        "present_stock": aa.present_stock or "-",
        "prev_file_no": aa.prev_file_no or "-",
        "justification_procurement": aa.justification_procurement or "-",
        "basis_of_estimation_path": aa.basis_of_estimation_path,
        "basis_of_estimation_url": f"/api/administrative-approvals/{aa.id}/attachments/basis_of_estimation" if aa.basis_of_estimation_path else None,
        "gem_non_availability_path": aa.gem_non_availability_path,
        "gem_non_availability_url": f"/api/administrative-approvals/{aa.id}/attachments/gem_non_availability" if aa.gem_non_availability_path else None,
        "authority_approval_path": aa.authority_approval_path,
        "authority_approval_url": f"/api/administrative-approvals/{aa.id}/attachments/authority_approval" if aa.authority_approval_path else None,
        "pac_dept_cert_path": aa.pac_dept_cert_path,
        "pac_dept_cert_url": f"/api/administrative-approvals/{aa.id}/attachments/pac_dept_cert" if aa.pac_dept_cert_path else None,
        "pac_vendor_cert_path": aa.pac_vendor_cert_path,
        "pac_vendor_cert_url": f"/api/administrative-approvals/{aa.id}/attachments/pac_vendor_cert" if aa.pac_vendor_cert_path else None,
        "generic_specification_declaration": aa.generic_specification_declaration,
        "items": aa.item_details or [],
        "form_details": aa.form_details or {},
        "laboratory_office": aa.laboratory_office,
        "nature_of_item": aa.nature_of_item,
        "basis_of_estimation": aa.basis_of_estimation,
        "estimated_amount": aa.estimated_amount,
        "bog_resolution_number": aa.bog_resolution_number,
        "fc_resolution_number": aa.fc_resolution_number,
        
        # Section 1: Budget Information
        "budget_info": {
            "pi_name": aa.pi.name,
            "department": aa.pi.department.name if aa.pi.department else "-",
            "department_id": aa.pi.department_id,
            "source_of_fund": aa.budget_file.source_of_fund,
            "project_code": aa.budget_file.project_code or "-",
            "financial_year": aa.budget_file.financial_year.label,
            "allocated_budget": aa.budget_file.total_allocation,
            "available_budget_balance": aa.budget_file.available_balance,
            "file_no": aa.budget_file.file_no if aa.budget_file else "-",
            "attachment_path": aa.budget_file.attachment_path,
            "attachment_url": f"/static/uploads/{aa.budget_file.attachment_path}" if aa.budget_file.attachment_path else None,
            "hod_name": _hod_name,
            "director_faculty_name": aa.budget_file.director_faculty.name if aa.budget_file.director_faculty else None,
        },
        
        # Section 2: Item Information
        "item_info": {
            "item_name": aa.budget_file.item_name,
            "item_description": aa.item_description,
            "quantity": aa.quantity,
            "unit_cost": aa.budget_file.unit_cost,
            "gst_rate": aa.gst_rate,
            "gst_amount": aa.gst_amount,
            "total_cost": aa.total_cost,
        },
        
        # Section 3: Procurement Information
        "procurement_info": {
            "mode_of_procurement": aa.mode_of_procurement,
            "sub_procurement_method": aa.sub_procurement_method,
            "justification": aa.justification,
        },
        
        # Section 4: Approval History
        "history": history_trail,
        "nominees": nominees_trail,
    }


@router.post("/{aa_id}/action")
async def action_aa(
    aa_id: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    role_value = user.role.value if user.role else None
    
    action = body.get("action")  # "Approve", "Recommend & Forward", "Return", "Send Back", "Reject"
    remarks = body.get("remarks")
    
    if not action or action not in ("Approve", "Recommend & Forward", "Send Back", "Return", "Reject"):
        raise HTTPException(status_code=400, detail="Invalid action. Must be Approve, Recommend & Forward, Return, Send Back, or Reject.")
    if not remarks or not remarks.strip():
        raise HTTPException(status_code=400, detail="Remarks are mandatory.")
        
    # 1. Fetch simple reference and heal routing dynamically
    result = await db.execute(
        select(AdministrativeApproval)
        .where(AdministrativeApproval.id == aa_id)
        .with_for_update()
    )
    aa = result.scalar_one_or_none()
    if not aa:
        raise HTTPException(status_code=404, detail="Administrative Approval request not found.")
    
    # 2. Re-fetch with all relationships loaded for action processing
    result = await db.execute(
        select(AdministrativeApproval)
        .options(
            selectinload(AdministrativeApproval.pi).selectinload(User.department),
            selectinload(AdministrativeApproval.budget_file).selectinload(BudgetMaster.financial_year),
            selectinload(AdministrativeApproval.budget_file).selectinload(BudgetMaster.department),
            selectinload(AdministrativeApproval.history).selectinload(AdministrativeApprovalHistory.approver).selectinload(User.department),
            selectinload(AdministrativeApproval.opinions),
        )
        .where(AdministrativeApproval.id == aa_id)
        .with_for_update()
    )
    aa = result.scalar_one_or_none()
        
    if aa.status in ("Administrative Approval Granted", "Rejected"):
        raise HTTPException(status_code=400, detail="This request has already been finalized and locked.")
        
    history_res = await db.execute(
        select(AdministrativeApprovalHistory)
        .where(AdministrativeApprovalHistory.approval_id == aa.id)
    )
    aa_history = history_res.scalars().all()
        
    # Validate authorization based on status and pending_with using institutional rules (or legacy/custom workflows)
    source_of_fund_id = None
    if aa.budget_file and aa.budget_file.source_of_fund:
        from app.models.budget import SourceOfFund
        sof_res = await db.execute(
            select(SourceOfFund.id).where(SourceOfFund.name == aa.budget_file.source_of_fund)
        )
        source_of_fund_id = sof_res.scalar_one_or_none()

    dept_name = (
        aa.budget_file.department.name
        if aa.budget_file and aa.budget_file.department
        else (aa.pi.department.name if aa.pi and aa.pi.department else None)
    )
    try:
        steps = await _resolve_aa_steps_for_request(
            db,
            aa.total_cost,
            aa.mode_of_procurement,
            aa.budget_file,
            form_details=aa.form_details,
            dept_name=dept_name,
            aa_history=aa_history,
            source_of_fund_id=source_of_fund_id,
            aa_obj=aa,
        )
    except (UnresolvedPolicyError, WorkflowConfigurationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if not steps:
        raise HTTPException(status_code=422, detail="No Administrative Approval workflow configured. Please configure one in Admin Settings → Workflows.")

    annotate_aa_steps_apex_and_actions(steps)
    current_idx = -1

    next_step_data = await resolve_aa_pending_step(db, aa, steps, aa_history)
    resolved_idx = next_step_data["idx"] if next_step_data else -1
    
    def _step_matches_pending(step, pending_val: str) -> bool:
        p = pending_val.lower()
        ug = (step.user_group or "").lower()
        dl = (step.display_label() if hasattr(step, "display_label") else ug).lower()
        return p == ug or p == dl

    if resolved_idx != -1 and aa.pending_with and _step_matches_pending(steps[resolved_idx], aa.pending_with):
        current_idx = resolved_idx
    else:
        # Fallback to string matching
        if aa.pending_with:
            for idx, s in enumerate(steps):
                if _step_matches_pending(s, aa.pending_with):
                    current_idx = idx
                    break

    is_pi_resub = (
        aa.status in ("Returned to PI", "Returned for Correction")
        and ((aa.pending_with or "").upper() == "PI" or aa.returned_to_user_id == aa.pi_id)
    )

    if not is_pi_resub and aa.pending_with and not aa.pending_with.startswith("Nominee"):
        if aa.status == "Returned for Correction" and aa.returned_to_user_id:
            if user.id != aa.returned_to_user_id:
                raise HTTPException(status_code=403, detail="Only the selected return recipient may act on this returned request.")
        elif not assigned_user_may_act(user, aa.assigned_authority_id, aa.pending_with, aa.pi.department_id):
            raise HTTPException(status_code=403, detail="Only the assigned authority for the current workflow step may act.")

    if is_pi_resub:
        if aa.pi_id != user.id:
            raise HTTPException(status_code=403, detail="Only the initiator PI can resubmit this request.")
            
        if action not in ("Approve", "Resubmit"):
            raise HTTPException(status_code=400, detail="Only Resubmit/Approve action is allowed for PI resubmission.")

        prev_total_cost = float(aa.total_cost or 0)
        prev_gst_rate = float(aa.gst_rate or 0)
        prev_mode = aa.mode_of_procurement
        prev_policy = aa.resubmission_policy or "reapprove_workflow"
        prev_returner_id = aa.returned_by_user_id
            
        if "quantity" in body:
            try:
                aa.quantity = int(body["quantity"])
            except (ValueError, TypeError):
                raise HTTPException(status_code=400, detail="Quantity must be an integer.")
            if aa.quantity <= 0:
                raise HTTPException(status_code=400, detail="Quantity must be greater than zero.")
        if "item_description" in body:
            aa.item_description = body["item_description"]
        if "gst_rate" in body:
            aa.gst_rate = float(body["gst_rate"])
        if "mode_of_procurement" in body:
            aa.mode_of_procurement = body["mode_of_procurement"]
        if "sub_procurement_method" in body:
            aa.sub_procurement_method = body["sub_procurement_method"]
        if "justification" in body:
            aa.justification = body["justification"]
            
        total_cost_in = body.get("total_cost")
        gst_amount_in = body.get("gst_amount")
        if total_cost_in is not None and gst_amount_in is not None:
            try:
                aa.total_cost = float(total_cost_in)
                aa.gst_amount = float(gst_amount_in)
            except (ValueError, TypeError):
                raise HTTPException(status_code=400, detail="Invalid total_cost or gst_amount.")
        else:
            aa.total_cost = aa.quantity * aa.budget_file.unit_cost
            aa.gst_amount = aa.total_cost * (aa.gst_rate / 100.0)
            aa.total_cost = aa.total_cost + aa.gst_amount
        
        if aa.total_cost > aa.budget_file.available_balance:
            raise HTTPException(
                status_code=422,
                detail=f"Total Cost ₹{aa.total_cost:,.2f} exceeds Available Budget Balance ₹{aa.budget_file.available_balance:,.2f}."
            )
            
        # Re-resolve workflow from Admin Settings on PI resubmission in case cost/mode changed
        try:
            all_resub_steps, resub_meta = await resolve_aa_workflow_from_db(
                db,
                total_cost=aa.total_cost,
                mode_of_procurement=aa.mode_of_procurement,
                budget_file=aa.budget_file,
                form_details=aa.form_details,
                department_id=aa.budget_file.department_id if aa.budget_file else (aa.pi.department_id if aa.pi else user.department_id),
                department_name=dept_name,
                aa_obj=aa,
            )
            steps = [s for s in all_resub_steps if not s.is_skipped]
            fd_copy = dict(aa.form_details or {})
            fd_copy["_workflow_snapshot"] = [s.to_snapshot_dict() for s in all_resub_steps]
            fd_copy["_workflow_meta"] = resub_meta
            aa.form_details = fd_copy
        except WorkflowConfigurationError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        # Determine next active step: support direct_to_returner if no material change
        material_changed = (
            abs(float(aa.total_cost or 0) - prev_total_cost) > 0.01
            or abs(float(aa.gst_rate or 0) - prev_gst_rate) > 0.01
            or (aa.mode_of_procurement or "") != (prev_mode or "")
        )
        annotate_aa_steps_apex_and_actions(steps)
        direct_step = None
        if prev_policy == "direct_to_returner" and prev_returner_id and not material_changed:
            # Route directly back to the authority who returned the file
            ret_hist = next(
                (h for h in sorted(aa_history, key=lambda x: x.acted_at or datetime.min, reverse=True)
                 if h.status in ("Returned", "Returned to PI", "Returned for Correction") and h.approver_id == prev_returner_id),
                None,
            )
            if ret_hist:
                direct_step = next((s for s in steps if _step_matches_role(s, ret_hist.approver_role)), None)

        if direct_step is not None:
            first_role = direct_step.display_label() if hasattr(direct_step, "display_label") else direct_step.user_group
            aa.status = f"Pending with {first_role}"
            aa.pending_with = first_role
            aa.assigned_authority_id = prev_returner_id
            aa.returned_to_user_id = None
            aa.returned_by_user_id = None
            aa.return_target_step_order = None
            aa.return_reason = None
            aa.return_attachments = None
            await send_notification(
                db,
                prev_returner_id,
                "Administrative Approval Request Resubmitted",
                f"Administrative Approval request REQ-{aa.id} has been corrected and resubmitted directly to you by {user.name}.",
                f"/administrative-approvals/{aa.id}"
            )
            next_step_data = {"step": direct_step, "idx": steps.index(direct_step)}
        else:
            aa.returned_to_user_id = None
            aa.returned_by_user_id = None
            aa.return_target_step_order = None
            aa.return_reason = None
            aa.return_attachments = None
            simulated_history = list(aa_history)
            new_hist_entry = AdministrativeApprovalHistory(
                approval_id=aa.id,
                approver_role="PI",
                approver_id=user.id,
                status="Submitted",
                remarks=body.get("remarks"),
                acted_at=datetime.now()
            )
            simulated_history.append(new_hist_entry)
            next_step_data = await resolve_aa_pending_step(db, aa, steps, simulated_history)
        if next_step_data and direct_step is None:
            first_step = next_step_data["step"]
            first_role = first_step.display_label() if hasattr(first_step, "display_label") else first_step.user_group
            aa.status = f"Submitted to {first_role}"
            aa.pending_with = first_role
            assigned_id = getattr(first_step, "assigned_authority_id", None)
            if not assigned_id:
                assigned = await resolve_authority_user(db, first_role, aa.pi.department_id if aa.pi else user.department_id)
                assigned_id = assigned.id if assigned else None
            if not assigned_id:
                raise HTTPException(status_code=409, detail=f"No active authority is configured for {first_role}.")
            aa.assigned_authority_id = assigned_id
            
            # Notify group
            await notify_group(
                db,
                first_role,
                user.department_id,
                "Administrative Approval Request Resubmitted",
                f"Administrative Approval request REQ-{aa.id} has been resubmitted by {user.name} and is pending your action.",
                f"/administrative-approvals/{aa.id}"
            )
        elif direct_step is None:
            aa.status = "Administrative Approval Granted"
            aa.pending_with = None
            aa.assigned_authority_id = None
            aa.approved_at = datetime.now()
            # Generate AA number
            dept_code = aa.pi.department.short_code if aa.pi.department else "GEN"
            fy_label = aa.budget_file.financial_year.label
            aa.aa_number = f"AA/{fy_label}/{dept_code}/{aa.id:03d}"
            aa.budget_file.committed_amount += aa.total_cost
            
            # Notify PI
            await send_notification(
                db,
                aa.pi_id,
                "Administrative Approval Granted",
                f"Administrative Approval has been GRANTED for request {aa.aa_number}.",
                f"/administrative-approvals/{aa.id}"
            )

        hist_status = "Submitted"
        approver_role = "PI"
        
    elif aa.pending_with and aa.pending_with.startswith("Nominee"):
        # Load nominees ordered by step
        nom_res = await db.execute(
            select(AdministrativeApprovalNominee)
            .options(selectinload(AdministrativeApprovalNominee.nominee))
            .where(AdministrativeApprovalNominee.approval_id == aa.id)
            .order_by(AdministrativeApprovalNominee.step_order)
        )
        nominees = nom_res.scalars().all()
        
        # Find active nominee
        active_nominee = None
        for nom in nominees:
            if nom.status == "Pending":
                active_nominee = nom
                break
                
        if not active_nominee:
            raise HTTPException(status_code=400, detail="No pending nominee step found.")
            
        # Verify user is the active nominee
        if user.id != active_nominee.nominee_id:
            raise HTTPException(status_code=403, detail="Only the currently active nominee can act on this request.")
            
        approver_role = f"Nominee {active_nominee.step_order}"
        
        if action == "Approve":
            active_nominee.status = "Approved"
            active_nominee.acted_at = datetime.now()
            active_nominee.remarks = remarks
            
            # Check next nominee
            next_nom = None
            for nom in nominees:
                if nom.step_order == active_nominee.step_order + 1:
                    next_nom = nom
                    break
                    
            if next_nom:
                # Activate next nominee so the "Pending" sentinel check can find them
                next_nom.status = "Pending"
                aa.status = f"Pending with Nominee {next_nom.step_order}"
                aa.pending_with = f"Nominee {next_nom.step_order}"
                hist_status = "Approved"
                
                # Notify next nominee
                await send_notification(
                    db,
                    next_nom.nominee_id,
                    "Administrative Approval - Nominee Evaluation",
                    f"Administrative Approval request REQ-{aa.id} has been forwarded to you for nominee evaluation.",
                    f"/administrative-approvals/{aa.id}"
                )
            else:
                # All nominees approved. Resolve next standard step
                next_step_data = await resolve_aa_pending_step(db, aa, steps, aa_history)
                if next_step_data:
                    next_step = next_step_data["step"]
                    next_role = next_step.user_group
                    aa.status = f"Pending with {next_role}"
                    aa.pending_with = next_role
                    hist_status = "Approved"
                    
                    # Notify group
                    await notify_group(
                        db,
                        next_role,
                        aa.pi.department_id,
                        "Administrative Approval Request Awaiting Action",
                        f"Administrative Approval request REQ-{aa.id} has passed nominee evaluation and is pending your action.",
                        f"/administrative-approvals/{aa.id}"
                    )
                else:
                    aa.status = "Administrative Approval Granted"
                    aa.pending_with = None
                    aa.approved_at = datetime.now()
                    
                    # Generate unique AA number
                    dept_code = aa.pi.department.short_code if aa.pi.department else "GEN"
                    fy_label = aa.budget_file.financial_year.label
                    aa.aa_number = f"AA/{fy_label}/{dept_code}/{aa.id:03d}"
                    hist_status = "Approved"
                    
                    aa.budget_file.committed_amount += aa.total_cost
                    
                    # Notify PI
                    await send_notification(
                        db,
                        aa.pi_id,
                        "Administrative Approval Granted",
                        f"Administrative Approval has been GRANTED for request {aa.aa_number}.",
                        f"/administrative-approvals/{aa.id}"
                    )
                    
        elif action == "Send Back":
            # Search history in reverse for the last Approved/Submitted action from a different role
            prev_role = None
            sorted_history = sorted(aa_history, key=lambda x: x.acted_at, reverse=True)
            for h in sorted_history:
                if h.status in ("Approved", "Submitted") and h.approver_role != approver_role:
                    prev_role = h.approver_role
                    break
            
            if prev_role:
                if prev_role == "PI":
                    aa.status = "Returned to PI"
                    aa.pending_with = "PI"
                    hist_status = "Returned"
                    await send_notification(
                        db,
                        aa.pi_id,
                        "Administrative Approval Request Returned",
                        f"Your Administrative Approval request REQ-{aa.id} has been returned by {user.name} for correction: {remarks}",
                        f"/administrative-approvals/{aa.id}"
                    )
                elif prev_role.startswith("Nominee"):
                    try:
                        nom_order = int(prev_role.split()[-1])
                    except Exception:
                        nom_order = 1
                    aa.status = f"Pending with Nominee {nom_order}"
                    aa.pending_with = f"Nominee {nom_order}"
                    hist_status = "Returned"
                    
                    await db.execute(
                        update(AdministrativeApprovalNominee)
                        .where(and_(AdministrativeApprovalNominee.approval_id == aa.id, AdministrativeApprovalNominee.step_order >= nom_order))
                        .values(status="Pending", acted_at=None, remarks=None)
                    )
                    
                    nom_res = await db.execute(
                        select(AdministrativeApprovalNominee).where(and_(AdministrativeApprovalNominee.approval_id == aa.id, AdministrativeApprovalNominee.step_order == nom_order))
                    )
                    nom_obj = nom_res.scalar_one_or_none()
                    if nom_obj:
                        await send_notification(
                            db,
                            nom_obj.nominee_id,
                            "Administrative Approval Request Returned",
                            f"Administrative Approval request REQ-{aa.id} has been returned to you by {user.name}: {remarks}",
                            f"/administrative-approvals/{aa.id}"
                        )
                else:
                    aa.status = f"Returned to {prev_role}"
                    aa.pending_with = prev_role
                    hist_status = "Returned"
                    await notify_group(
                        db,
                        prev_role,
                        aa.pi.department_id,
                        "Administrative Approval Request Returned",
                        f"Administrative Approval request REQ-{aa.id} has been returned by {user.name} and is pending your correction/review: {remarks}",
                        f"/administrative-approvals/{aa.id}"
                    )
            else:
                aa.status = "Returned to PI"
                aa.pending_with = "PI"
                hist_status = "Returned"
                await send_notification(
                    db,
                    aa.pi_id,
                    "Administrative Approval Request Returned",
                    f"Your Administrative Approval request REQ-{aa.id} has been returned by {user.name} for correction: {remarks}",
                    f"/administrative-approvals/{aa.id}"
                )
                    
        elif action == "Reject":
            active_nominee.status = "Rejected"
            active_nominee.acted_at = datetime.now()
            active_nominee.remarks = remarks
            
            aa.status = "Rejected"
            aa.pending_with = None
            hist_status = "Rejected"
            
            await send_notification(
                db,
                aa.pi_id,
                "Administrative Approval Request Rejected",
                f"Your Administrative Approval request REQ-{aa.id} has been rejected by {user.name}: {remarks}",
                f"/administrative-approvals/{aa.id}"
            )

    elif current_idx != -1:
        current_step = steps[current_idx]
        req_group = (current_step.display_label() if hasattr(current_step, "display_label") else current_step.user_group).lower()
        
        aa_dept_id = (
            aa.budget_file.department_id
            if aa.budget_file and aa.budget_file.department_id
            else (aa.pi.department_id if aa.pi else None)
        )
        if "hod" in req_group:
            if not _role_matches(user.role, "hod") or aa_dept_id != user.department_id:
                raise HTTPException(status_code=403, detail="Only the HOD of the department can act on this request.")
        elif not assigned_user_may_act(user, aa.assigned_authority_id, aa.pending_with or req_group, aa_dept_id):
            raise HTTPException(status_code=403, detail=f"Only the assigned authority ({req_group.upper()}) can act on this request.")
                
        approver_role = current_step.display_label() if hasattr(current_step, "display_label") else current_step.user_group
        step_cfg = normalize_action_config(getattr(current_step, "action_config", None))

        if action in ("Approve", "Recommend & Forward"):
            op_req, _, op_reason = _compute_opinion_blocking_state(list(aa.opinions or []))
            if op_req:
                raise HTTPException(
                    status_code=409,
                    detail=op_reason or "Mandatory opinion responses are still pending before this file can proceed.",
                )

        if action in ("Approve", "Reject") and not getattr(current_step, "is_apex", False):
            raise HTTPException(
                status_code=403,
                detail="Intermediate workflow authorities cannot Approve or Reject. Use 'Recommend & Forward', 'Seek Opinion', or 'Return'.",
            )
        if action == "Recommend & Forward" and getattr(current_step, "is_apex", False):
            raise HTTPException(
                status_code=400,
                detail="Final Apex authority must Approve or Reject this request.",
            )

        if action in ("Approve", "Recommend & Forward"):
            aa.returned_to_user_id = None
            aa.returned_by_user_id = None
            aa.return_target_step_order = None
            aa.return_reason = None
            aa.return_attachments = None
            step_hist_status = "Recommended & Forwarded" if action == "Recommend & Forward" else "Approved"
            if "hod" in req_group:
                # Optional: HOD can override the budget-propagated nominee_ids
                nominee_ids = body.get("nominee_ids", [])
                if nominee_ids:
                    from app.models.user import User as UserModel
                    from sqlalchemy import delete
                    
                    nom_users_res = await db.execute(
                        select(UserModel).where(UserModel.id.in_(nominee_ids))
                    )
                    nom_users = {u.id: u for u in nom_users_res.scalars().all()}
                    
                    for nid in nominee_ids:
                        if nid not in nom_users:
                            raise HTTPException(status_code=400, detail=f"Invalid nominee user ID: {nid}")
                    
                    # Clear existing nominees
                    await db.execute(
                        delete(AdministrativeApprovalNominee).where(AdministrativeApprovalNominee.approval_id == aa.id)
                    )
                    
                    # Insert nominees
                    for order, nid in enumerate(nominee_ids, start=1):
                        nom = AdministrativeApprovalNominee(
                            approval_id=aa.id,
                            nominee_id=nid,
                            step_order=order,
                            status="Notified"
                        )
                        db.add(nom)
                
                # Retrieve configured nominees
                nom_res = await db.execute(
                    select(AdministrativeApprovalNominee).where(AdministrativeApprovalNominee.approval_id == aa.id).order_by(AdministrativeApprovalNominee.step_order)
                )
                existing_noms = nom_res.scalars().all()
                
                # Update status of existing nominees to Notified if they are not already
                for nom in existing_noms:
                    if nom.status != "Notified":
                        nom.status = "Notified"
                
                # Notify all nominees
                for nom in existing_noms:
                    await send_notification(
                        db,
                        nom.nominee_id,
                        "Administrative Approval - Committee Nomination",
                        f"You have been nominated by the HOD for Administrative Approval request REQ-{aa.id}.",
                        f"/administrative-approvals/{aa.id}"
                    )
                
                # Always advance to the next configured workflow step (HOD → ADPD → Dean → Director…)
                simulated_history = list(aa_history)
                new_hist_entry = AdministrativeApprovalHistory(
                    approval_id=aa.id,
                    approver_role=approver_role,
                    approver_id=user.id,
                    status=step_hist_status,
                    remarks=remarks,
                    acted_at=datetime.now()
                )
                simulated_history.append(new_hist_entry)
                next_step_data = await resolve_aa_pending_step(db, aa, steps, simulated_history)
                if next_step_data:
                    next_step = next_step_data["step"]
                    next_role = next_step.display_label() if hasattr(next_step, "display_label") else next_step.user_group
                    aa.status = f"Pending with {next_role}"
                    aa.pending_with = next_role
                    assigned_id = getattr(next_step, "assigned_authority_id", None)
                    if not assigned_id:
                        assigned = await resolve_authority_user(db, next_role, aa.pi.department_id if aa.pi else None)
                        assigned_id = assigned.id if assigned else None
                    if not assigned_id:
                        raise HTTPException(status_code=409, detail=f"No active authority is configured for {next_role}.")
                    aa.assigned_authority_id = assigned_id
                    hist_status = step_hist_status
                    await notify_group(
                        db,
                        next_role,
                        aa.pi.department_id,
                        "Administrative Approval Request Awaiting Action",
                        f"Administrative Approval request REQ-{aa.id} is pending your action.",
                        f"/administrative-approvals/{aa.id}"
                    )
                else:
                    aa.status = "Administrative Approval Granted"
                    aa.pending_with = None
                    aa.assigned_authority_id = None
                    aa.approved_at = datetime.now()
                    dept_code = aa.pi.department.short_code if aa.pi.department else "GEN"
                    fy_label = aa.budget_file.financial_year.label
                    aa.aa_number = f"AA/{fy_label}/{dept_code}/{aa.id:03d}"
                    hist_status = "Approved"
                    aa.budget_file.committed_amount += aa.total_cost
                    await send_notification(
                        db,
                        aa.pi_id,
                        "Administrative Approval Granted",
                        f"Administrative Approval has been GRANTED for request {aa.aa_number}.",
                        f"/administrative-approvals/{aa.id}"
                    )
            else:
                # Director nominee rule: strictly > Rs. 30,00,000 requires exactly one eligible faculty nominee on Approve
                is_director_step = (
                    getattr(current_step, "role_value", None) == "director"
                    or (approver_role or "").strip().lower() == "director"
                )
                if is_director_step and (aa.total_cost or 0) > 3_000_000:
                    raw_ids = body.get("director_nominee_ids")
                    if isinstance(raw_ids, list):
                        if len(raw_ids) != 1:
                            raise HTTPException(
                                status_code=422,
                                detail="Exactly one Director nominee must be selected for purchases above Rs. 30,00,000.",
                            )
                        director_nominee_id = raw_ids[0]
                    else:
                        director_nominee_id = body.get("director_nominee_id") or body.get("nominee_id")

                    if not director_nominee_id:
                        raise HTTPException(
                            status_code=422,
                            detail="Director nominee is required for purchases above Rs. 30,00,000.",
                        )
                    try:
                        director_nominee_id = int(director_nominee_id)
                    except (TypeError, ValueError):
                        raise HTTPException(status_code=422, detail="Invalid Director nominee ID.")

                    nom_user = (
                        await db.execute(
                            select(User)
                            .options(selectinload(User.role), selectinload(User.department))
                            .where(User.id == director_nominee_id)
                        )
                    ).scalar_one_or_none()
                    if (
                        not nom_user
                        or not nom_user.is_active
                        or not nom_user.is_approved
                        or not nom_user.role
                        or nom_user.role.group_key != "faculty"
                    ):
                        raise HTTPException(
                            status_code=422,
                            detail="Selected Director nominee must be an active, approved faculty member.",
                        )

                    # Reuse AdministrativeApprovalNominee and prevent duplicate records on retry
                    existing_noms = (
                        await db.execute(
                            select(AdministrativeApprovalNominee).where(
                                AdministrativeApprovalNominee.approval_id == aa.id
                            )
                        )
                    ).scalars().all()
                    existing_dir_nom = next((n for n in existing_noms if n.status == "Director Nominated"), None)
                    existing_same_nom = next((n for n in existing_noms if n.nominee_id == nom_user.id), None)
                    now_utc = datetime.now(timezone.utc)
                    nom_remark = f"Nominated by Director ({user.name}) at {now_utc.isoformat()}"
                    if existing_dir_nom:
                        existing_dir_nom.nominee_id = nom_user.id
                        existing_dir_nom.acted_at = datetime.now()
                        existing_dir_nom.remarks = nom_remark
                    elif existing_same_nom:
                        existing_same_nom.status = "Director Nominated"
                        existing_same_nom.acted_at = datetime.now()
                        existing_same_nom.remarks = nom_remark
                    else:
                        max_step_order = max((n.step_order for n in existing_noms), default=0)
                        db.add(
                            AdministrativeApprovalNominee(
                                approval_id=aa.id,
                                nominee_id=nom_user.id,
                                step_order=max_step_order + 1,
                                status="Director Nominated",
                                acted_at=datetime.now(),
                                remarks=nom_remark,
                            )
                        )

                    fd_copy = dict(aa.form_details or {})
                    fd_copy["_director_nomination"] = {
                        "nominee_id": nom_user.id,
                        "nominee_name": nom_user.name,
                        "nominee_email": nom_user.email,
                        "nominee_designation": nom_user.designation,
                        "nominee_dept": nom_user.department.name if nom_user.department else None,
                        "nominated_by_id": user.id,
                        "nominated_by_name": user.name,
                        "nominated_at": now_utc.isoformat(),
                    }
                    aa.form_details = fd_copy
                    remarks = f"{remarks} [Director Nominee: {nom_user.name} ({nom_user.email}) nominated by {user.name}]"

                # Resolve next standard step using resolve_aa_pending_step with simulated history
                simulated_history = list(aa_history)
                new_hist_entry = AdministrativeApprovalHistory(
                    approval_id=aa.id,
                    approver_role=approver_role,
                    approver_id=user.id,
                    status=step_hist_status,
                    remarks=remarks,
                    acted_at=datetime.now()
                )
                simulated_history.append(new_hist_entry)
                next_step_data = await resolve_aa_pending_step(db, aa, steps, simulated_history)
                if next_step_data:
                    next_step = next_step_data["step"]
                    next_role = next_step.display_label() if hasattr(next_step, "display_label") else next_step.user_group
                    aa.status = f"Pending with {next_role}"
                    aa.pending_with = next_role
                    assigned_id = getattr(next_step, "assigned_authority_id", None)
                    if not assigned_id:
                        assigned = await resolve_authority_user(db, next_role, aa.pi.department_id if aa.pi else None)
                        assigned_id = assigned.id if assigned else None
                    if not assigned_id:
                        raise HTTPException(status_code=409, detail=f"No active authority is configured for {next_role}.")
                    aa.assigned_authority_id = assigned_id
                    hist_status = step_hist_status
                    
                    # Notify next role group
                    await notify_group(
                        db,
                        next_role,
                        aa.pi.department_id,
                        "Administrative Approval Request Awaiting Action",
                        f"Administrative Approval request REQ-{aa.id} is pending your action.",
                        f"/administrative-approvals/{aa.id}"
                    )
                else:
                    aa.status = "Administrative Approval Granted"
                    aa.pending_with = None
                    aa.assigned_authority_id = None
                    aa.approved_at = datetime.now()
                    
                    # Generate unique Administrative Approval Number
                    dept_code = aa.pi.department.short_code if aa.pi.department else "GEN"
                    fy_label = aa.budget_file.financial_year.label
                    aa.aa_number = f"AA/{fy_label}/{dept_code}/{aa.id:03d}"
                    hist_status = "Approved"
                    
                    # Commit the budget allocation committed amount
                    aa.budget_file.committed_amount += aa.total_cost
                    
                    # Notify PI
                    await send_notification(
                        db,
                        aa.pi_id,
                        "Administrative Approval Granted",
                        f"Administrative Approval has been GRANTED for request {aa.aa_number}.",
                        f"/administrative-approvals/{aa.id}"
                    )
                
        elif action in ("Return", "Send Back"):
            if not step_cfg.get("return_enabled", True):
                raise HTTPException(status_code=403, detail="Return action is disabled for this workflow step.")

            eligible_members = _compute_eligible_return_members(aa, steps, current_idx, user.id, step_cfg)
            raw_target_uid = body.get("return_to_user_id")
            return_attachments = body.get("attachments") or body.get("return_attachments")
            selected_member = None

            if raw_target_uid is not None:
                try:
                    target_uid = int(raw_target_uid)
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail="Invalid return_to_user_id.")
                if target_uid == user.id:
                    raise HTTPException(status_code=400, detail="Cannot return a file to yourself.")
                selected_member = next((m for m in eligible_members if m["user_id"] == target_uid), None)
                if selected_member is None:
                    raise HTTPException(
                        status_code=403,
                        detail="Selected return recipient is not an eligible previous participant for this file.",
                    )
            elif eligible_members:
                selected_member = eligible_members[-1]

            if selected_member:
                target_uid = selected_member["user_id"]
                target_role = selected_member["role"]
                aa.status = "Returned for Correction"
                aa.pending_with = target_role
                aa.assigned_authority_id = target_uid
                aa.returned_to_user_id = target_uid
                aa.returned_by_user_id = user.id
                aa.return_target_step_order = selected_member.get("step_order")
                aa.return_reason = remarks
                aa.return_attachments = return_attachments
                aa.resubmission_policy = step_cfg.get("resubmission_policy", "reapprove_workflow")
                hist_status = "Returned"
                await send_notification(
                    db,
                    target_uid,
                    "Administrative Approval Request Returned",
                    f"Administrative Approval request REQ-{aa.id} has been returned to you by {user.name} for correction: {remarks}",
                    f"/administrative-approvals/{aa.id}"
                )
            else:
                aa.status = "Returned for Correction"
                aa.pending_with = "PI"
                aa.assigned_authority_id = aa.pi_id
                aa.returned_to_user_id = aa.pi_id
                aa.returned_by_user_id = user.id
                aa.return_target_step_order = 0
                aa.return_reason = remarks
                aa.return_attachments = return_attachments
                aa.resubmission_policy = step_cfg.get("resubmission_policy", "reapprove_workflow")
                hist_status = "Returned"
                await send_notification(
                    db,
                    aa.pi_id,
                    "Administrative Approval Request Returned",
                    f"Your Administrative Approval request REQ-{aa.id} has been returned by {user.name} for correction: {remarks}",
                    f"/administrative-approvals/{aa.id}"
                )
                
        elif action == "Reject":
            aa.status = "Rejected"
            aa.pending_with = None
            aa.assigned_authority_id = None
            hist_status = "Rejected"
            
            await send_notification(
                db,
                aa.pi_id,
                "Administrative Approval Request Rejected",
                f"Your Administrative Approval request REQ-{aa.id} has been rejected by {user.name}: {remarks}",
                f"/administrative-approvals/{aa.id}"
            )
            
    else:
        raise HTTPException(status_code=400, detail="Action not permitted at this stage.")
        
    hist = AdministrativeApprovalHistory(
        approval_id=aa.id,
        approver_role=approver_role,
        approver_id=user.id,
        status=hist_status,
        remarks=remarks
    )
    db.add(hist)

    # Bind the next step before commit. This prevents another user in the same
    # broad role group from claiming a pending approval.
    if aa.pending_with and aa.pending_with != "PI" and not aa.pending_with.startswith("Nominee"):
        assigned = await resolve_authority_user(db, aa.pending_with, aa.pi.department_id)
        if not assigned:
            raise HTTPException(status_code=409, detail=f"No active authority is configured for {aa.pending_with}.")
        aa.assigned_authority_id = assigned.id
    elif aa.pending_with and aa.pending_with.startswith("Nominee"):
        try:
            nominee_order = int(aa.pending_with.split()[-1])
        except (ValueError, IndexError):
            nominee_order = 0
        nominee = next((n for n in (await db.execute(
            select(AdministrativeApprovalNominee).where(
                and_(AdministrativeApprovalNominee.approval_id == aa.id, AdministrativeApprovalNominee.step_order == nominee_order)
            )
        )).scalars().all()), None)
        aa.assigned_authority_id = nominee.nominee_id if nominee else None
    else:
        aa.assigned_authority_id = aa.pi_id if aa.pending_with == "PI" else None
    
    await db.commit()
    return {
        "message": f"Request {hist_status.lower()} successfully.",
        "status": aa.status,
        "pending_with": aa.pending_with,
        "aa_number": aa.aa_number,
    }


@router.get("/{aa_id}/attachments/{doc_type}")
async def download_aa_attachment(
    aa_id: int,
    doc_type: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    import os
    from app.core.config import settings
    allowed_fields = {
        "attachment": "attachment_path",
        "basis_of_estimation": "basis_of_estimation_path",
        "gem_non_availability": "gem_non_availability_path",
        "authority_approval": "authority_approval_path",
        "pac_dept_cert": "pac_dept_cert_path",
        "pac_vendor_cert": "pac_vendor_cert_path",
    }
    if doc_type not in allowed_fields:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    result = await db.execute(
        select(AdministrativeApproval)
        .options(
            selectinload(AdministrativeApproval.pi).selectinload(User.department),
            selectinload(AdministrativeApproval.nominees),
            selectinload(AdministrativeApproval.history),
        )
        .where(AdministrativeApproval.id == aa_id)
    )
    aa = result.scalar_one_or_none()
    if not aa:
        raise HTTPException(status_code=404, detail="Administrative Approval not found.")
    await db.refresh(user, ["role"])
    group = user.role.group_key if user.role else ""
    allowed = aa.pi_id == user.id or any(n.nominee_id == user.id for n in aa.nominees)
    allowed = allowed or (group == "hod" and user.department_id == aa.pi.department_id)
    allowed = allowed or group in ("verifier_general", "internal_audit", "dean_approver", "apex_approver", "admin")
    allowed = allowed or any(h.approver_id == user.id for h in aa.history)
    if not allowed:
        raise HTTPException(status_code=403, detail="Access denied.")
    relative_path = getattr(aa, allowed_fields[doc_type], None)
    if not relative_path:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    root = os.path.abspath(settings.STORAGE_PATH)
    full_path = os.path.abspath(os.path.join(root, relative_path))
    if os.path.commonpath([root, full_path]) != root or not os.path.isfile(full_path):
        raise HTTPException(status_code=404, detail="Attachment not found.")
    metadata = (aa.form_details or {}).get("document_metadata", {}).get(doc_type, {})
    download_name = os.path.basename(metadata.get("filename") or os.path.basename(full_path))
    return FileResponse(full_path, filename=download_name, content_disposition_type="inline")


@router.delete("/{aa_id}/attachments/{doc_type}")
async def remove_aa_attachment(
    aa_id: int,
    doc_type: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    import os
    from app.core.config import settings
    fields = {
        "attachment": "attachment_path", "basis_of_estimation": "basis_of_estimation_path",
        "gem_non_availability": "gem_non_availability_path", "authority_approval": "authority_approval_path",
        "pac_dept_cert": "pac_dept_cert_path", "pac_vendor_cert": "pac_vendor_cert_path",
    }
    if doc_type not in fields:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    result = await db.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == aa_id).with_for_update())
    aa = result.scalar_one_or_none()
    if not aa:
        raise HTTPException(status_code=404, detail="Administrative Approval not found.")
    if aa.pi_id != user.id or aa.status != "Draft":
        raise HTTPException(status_code=403, detail="Only the PI can remove attachments from an unsubmitted draft.")
    relative_path = getattr(aa, fields[doc_type], None)
    if relative_path:
        root = os.path.abspath(settings.STORAGE_PATH)
        full_path = os.path.abspath(os.path.join(root, relative_path))
        if os.path.commonpath([root, full_path]) == root and os.path.isfile(full_path):
            os.remove(full_path)
    setattr(aa, fields[doc_type], None)
    details = dict(aa.form_details or {})
    metadata = dict(details.get("document_metadata") or {})
    metadata.pop(doc_type, None)
    details["document_metadata"] = metadata
    aa.form_details = details
    await db.commit()
    return {"message": "Attachment removed."}


@router.post("/{aa_id}/attachment")
async def upload_aa_attachment(
    aa_id: int,
    file: UploadFile = File(...),
    doc_type: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # FastAPI resolves Query defaults for HTTP requests; direct callers (including
    # service tests) receive the Query object itself, so normalize it explicitly.
    if not isinstance(doc_type, str):
        doc_type = None
    result = await db.execute(
        select(AdministrativeApproval)
        .where(AdministrativeApproval.id == aa_id)
        .with_for_update()
    )
    aa = result.scalar_one_or_none()
    if not aa:
        raise HTTPException(status_code=404, detail="Administrative Approval request not found.")
        
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    
    if group_key == "faculty" and aa.pi_id != user.id:
        raise HTTPException(status_code=403, detail="You do not have permission to upload files for this request.")
    if aa.status in ("Administrative Approval Granted", "Rejected") or aa.approved_at is not None:
        raise HTTPException(status_code=409, detail="Attachments cannot be modified after approval or rejection.")
        
    import os, uuid as _uuid
    from app.core.config import settings as _settings

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in {".pdf", ".png", ".jpg", ".jpeg"}:
        raise HTTPException(status_code=400, detail="Attachment must be PDF, PNG, JPG, or JPEG.")

    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Attachment size must be under 10 MB.")

    header = content[:4]
    if ext == ".pdf" and not header.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Invalid PDF file.")
    elif ext == ".png" and not header.startswith(b"\x89PNG"):
        raise HTTPException(status_code=400, detail="Invalid PNG file.")
    elif ext in (".jpg", ".jpeg") and not header.startswith(b"\xff\xd8\xff"):
        raise HTTPException(status_code=400, detail="Invalid JPEG file.")

    rel_folder = os.path.join("aa_attachments")
    abs_folder = os.path.join(_settings.STORAGE_PATH, rel_folder)
    os.makedirs(abs_folder, exist_ok=True)
    filename = f"{_uuid.uuid4().hex}{ext}"
    rel_path = os.path.join(rel_folder, filename)
    abs_path = os.path.join(_settings.STORAGE_PATH, rel_path)
    
    with open(abs_path, "wb") as fh:
        fh.write(content)
        
    if doc_type == "basis_of_estimation":
        aa.basis_of_estimation_path = rel_path
    elif doc_type == "gem_non_availability":
        aa.gem_non_availability_path = rel_path
    elif doc_type == "authority_approval":
        aa.authority_approval_path = rel_path
    elif doc_type == "pac_dept_cert":
        aa.pac_dept_cert_path = rel_path
    elif doc_type == "pac_vendor_cert":
        aa.pac_vendor_cert_path = rel_path
    else:
        aa.attachment_path = rel_path

    details = dict(aa.form_details or {})
    metadata = dict(details.get("document_metadata") or {})
    metadata[doc_type or "attachment"] = {
        "filename": os.path.basename(file.filename or filename),
        "size_bytes": len(content),
        "status": "uploaded",
    }
    details["document_metadata"] = metadata
    aa.form_details = details

    db.add(aa)
    await db.commit()
    
    return {
        "message": "Attachment uploaded successfully.",
        "attachment_path": rel_path,
        "attachment_url": f"/api/administrative-approvals/{aa.id}/attachments/{doc_type or 'attachment'}",
        "filename": os.path.basename(file.filename or filename),
        "size_bytes": len(content),
        "status": "uploaded",
    }


@router.get("/{aa_id}/print")
async def print_aa(
    aa_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    download: bool = True,
):
    import io
    from app.services.pdf_service import PDFService

    result = await db.execute(
        select(AdministrativeApproval)
        .options(
            selectinload(AdministrativeApproval.pi),
            selectinload(AdministrativeApproval.nominees)
        )
        .where(AdministrativeApproval.id == aa_id)
    )
    aa = result.scalar_one_or_none()
    if not aa:
        raise HTTPException(status_code=404, detail="Administrative Approval not found")

    # Access check: HOD or initiator PI or configured reviewer roles or nominee
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    
    is_initiator = aa.pi_id == user.id
    is_hod = group_key == "hod" and user.department_id == aa.pi.department_id
    is_reviewer = group_key in ("verifier_general", "internal_audit", "dean_approver", "apex_approver", "admin")
    is_nominee = any(nom.nominee_id == user.id for nom in aa.nominees)
    
    if not (is_initiator or is_hod or is_reviewer or is_nominee):
        # Fallback to checking history to see if the user was an actor
        actor_res = await db.execute(
            select(AdministrativeApprovalHistory)
            .where(
                and_(
                    AdministrativeApprovalHistory.approval_id == aa_id,
                    AdministrativeApprovalHistory.approver_id == user.id
                )
            )
        )
        if not actor_res.scalars().first():
            raise HTTPException(status_code=403, detail="You do not have permission to view or print this request.")

    pdf_service = PDFService(db)
    pdf_bytes, filename, is_fallback, html_content = await pdf_service.generate_aa_pdf(aa_id)

    if is_fallback:
        return HTMLResponse(
            content=html_content,
            status_code=200,
            headers={"Content-Disposition": "inline" if not download else "attachment"},
        )

    from urllib.parse import quote
    fallback_filename = filename.encode("ascii", "ignore").decode("ascii").replace('"', "")
    disposition = "attachment" if download else "inline"
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'{disposition}; filename="{fallback_filename}"; '
                f"filename*=UTF-8''{quote(filename, safe='')}"
            ),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# ─────────────────────────────────────────────────────────────────────────────
# Seek Opinion Endpoints (AA)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/opinion/faculty-directory")
async def search_opinion_faculty_directory(
    department_id: Optional[int] = None,
    search: Optional[str] = None,
    designation: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Searchable, paginated directory of active approved faculty/staff for Seek Opinion Option B."""
    from sqlalchemy import func as sql_func

    conditions = [
        User.is_active == True,
        User.is_approved == True,
        User.id != user.id,
    ]
    if department_id is not None:
        conditions.append(User.department_id == department_id)
    if designation and designation.strip():
        conditions.append(User.designation.ilike(f"%{designation.strip()}%"))
    if search and search.strip():
        pat = f"%{search.strip()}%"
        conditions.append(
            or_(
                User.name.ilike(pat),
                User.email.ilike(pat),
                User.designation.ilike(pat),
                User.employee_id.ilike(pat),
            )
        )

    total = await db.scalar(select(sql_func.count(User.id)).where(and_(*conditions))) or 0
    rows = (
        await db.execute(
            select(User)
            .options(selectinload(User.department), selectinload(User.role))
            .where(and_(*conditions))
            .order_by(User.name.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return {
        "items": [
            {
                "user_id": u.id,
                "name": u.name,
                "employee_id": getattr(u, "employee_id", None),
                "designation": u.designation or (u.role.name if u.role else "-"),
                "role": u.role.name if u.role else "-",
                "department_id": u.department_id,
                "department": u.department.name if u.department else "-",
                "email": u.email,
            }
            for u in rows
        ],
        "total": int(total),
        "page": page,
        "page_size": page_size,
    }


@router.get("/{aa_id}/opinion/eligible-recipients")
async def get_aa_opinion_eligible_recipients(
    aa_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return actual previous workflow members for Option A and opinion policy settings."""
    result = await db.execute(
        select(AdministrativeApproval)
        .options(
            selectinload(AdministrativeApproval.pi).selectinload(User.department),
            selectinload(AdministrativeApproval.pi).selectinload(User.role),
            selectinload(AdministrativeApproval.history).selectinload(AdministrativeApprovalHistory.approver).selectinload(User.department),
            selectinload(AdministrativeApproval.history).selectinload(AdministrativeApprovalHistory.approver).selectinload(User.role),
            selectinload(AdministrativeApproval.budget_file),
        )
        .where(AdministrativeApproval.id == aa_id)
    )
    aa = result.scalar_one_or_none()
    if not aa:
        raise HTTPException(status_code=404, detail="Administrative Approval request not found.")
    if not _can_user_act_on_aa(user, aa):
        raise HTTPException(status_code=403, detail="Only the current acting authority can seek an opinion.")

    fd = aa.form_details or {}
    raw_steps = [ResolvedWorkflowStep.from_snapshot_dict(s) for s in fd.get("_workflow_snapshot", [])] if isinstance(fd.get("_workflow_snapshot"), list) else []
    if raw_steps:
        annotate_aa_steps_apex_and_actions(raw_steps)
    cur_step = next(
        (s for s in raw_steps if not s.is_skipped and ((s.display_label() or "").lower() == (aa.pending_with or "").lower() or (s.user_group or "").lower() == (aa.pending_with or "").lower())),
        None,
    )
    cfg = normalize_action_config(cur_step.action_config if cur_step else None)

    previous_members: list[dict] = []
    seen_ids: set[int] = set()
    if aa.pi and aa.pi.is_active and aa.pi_id != user.id:
        previous_members.append({
            "user_id": aa.pi.id,
            "name": aa.pi.name,
            "role": aa.pi.role.name if aa.pi.role else "PI",
            "designation": aa.pi.designation or "Principal Investigator",
            "department": aa.pi.department.name if aa.pi.department else "-",
            "email": aa.pi.email,
            "completed_stage": "Initiator / Submitted",
        })
        seen_ids.add(aa.pi.id)

    for h in sorted(aa.history or [], key=lambda x: x.acted_at or datetime.min):
        if h.status not in ("Submitted", "Approved", "Recommended & Forwarded"):
            continue
        u = h.approver
        if not u or not u.is_active or u.id == user.id or u.id in seen_ids:
            continue
        previous_members.append({
            "user_id": u.id,
            "name": u.name,
            "role": h.approver_role,
            "designation": u.designation or h.approver_role,
            "department": u.department.name if u.department else "-",
            "email": u.email,
            "completed_stage": f"{h.approver_role} ({h.status})",
        })
        seen_ids.add(u.id)

    return {
        "previous_members": previous_members if cfg.get("allow_previous_members", True) else [],
        "action_config": cfg,
    }


@router.post("/{aa_id}/opinion")
async def seek_aa_opinion(
    aa_id: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Request opinion from selected previous workflow members and/or other faculty without transferring ownership."""
    result = await db.execute(
        select(AdministrativeApproval)
        .options(
            selectinload(AdministrativeApproval.pi),
            selectinload(AdministrativeApproval.budget_file),
            selectinload(AdministrativeApproval.opinions),
        )
        .where(AdministrativeApproval.id == aa_id)
        .with_for_update()
    )
    aa = result.scalar_one_or_none()
    if not aa:
        raise HTTPException(status_code=404, detail="Administrative Approval request not found.")
    if aa.status in ("Administrative Approval Granted", "Rejected", "Draft"):
        raise HTTPException(status_code=400, detail="Cannot seek opinion on a finalized or draft request.")
    if not _can_user_act_on_aa(user, aa):
        raise HTTPException(status_code=403, detail="Only the current approval authority may seek an opinion.")

    fd = aa.form_details or {}
    raw_steps = [ResolvedWorkflowStep.from_snapshot_dict(s) for s in fd.get("_workflow_snapshot", [])] if isinstance(fd.get("_workflow_snapshot"), list) else []
    if raw_steps:
        annotate_aa_steps_apex_and_actions(raw_steps)
    cur_step = next(
        (s for s in raw_steps if not s.is_skipped and ((s.display_label() or "").lower() == (aa.pending_with or "").lower() or (s.user_group or "").lower() == (aa.pending_with or "").lower())),
        None,
    )
    cfg = normalize_action_config(cur_step.action_config if cur_step else None)
    if not cfg.get("seek_opinion_enabled", True):
        raise HTTPException(status_code=403, detail="Seek Opinion is disabled for this workflow step.")

    recipient_ids_raw = body.get("recipient_user_ids") or []
    if not isinstance(recipient_ids_raw, list) or not recipient_ids_raw:
        raise HTTPException(status_code=400, detail="At least one recipient must be selected.")
    recipient_ids = list(dict.fromkeys(int(uid) for uid in recipient_ids_raw if uid is not None))
    if cfg.get("opinion_recipient_mode") == "single" and len(recipient_ids) > 1:
        raise HTTPException(status_code=400, detail="Only a single opinion recipient is allowed by Admin policy.")
    if user.id in recipient_ids:
        raise HTTPException(status_code=400, detail="Cannot request an opinion from yourself.")

    remarks = (body.get("remarks") or "").strip()
    if not remarks:
        raise HTTPException(status_code=400, detail="Opinion request remarks are mandatory.")

    recipient_source = (body.get("recipient_source") or "previous_member").strip()
    subject = (body.get("subject") or f"Opinion Requested on REQ-{aa.id}").strip()
    attachments = body.get("attachments") or []
    if attachments and not cfg.get("opinion_attachments_enabled", True):
        raise HTTPException(status_code=400, detail="Attachments are disabled for opinion requests.")

    response_policy = (body.get("response_policy") or cfg.get("opinion_response_policy") or "optional").strip()
    if response_policy not in ("optional", "all_required", "min_required"):
        raise HTTPException(status_code=400, detail="Invalid response_policy.")
    min_req = body.get("min_required_responses")
    if response_policy == "min_required":
        min_req = max(1, min(len(recipient_ids), int(min_req or cfg.get("opinion_min_required") or 1)))
    else:
        min_req = None

    rec_users = (
        await db.execute(
            select(User)
            .options(selectinload(User.department), selectinload(User.role))
            .where(and_(User.id.in_(recipient_ids), User.is_active == True, User.is_approved == True))
        )
    ).scalars().all()
    if len(rec_users) != len(recipient_ids):
        raise HTTPException(status_code=400, detail="One or more selected recipients are invalid or inactive.")

    batch_id = uuid.uuid4().hex
    created_opinions: list[AdministrativeApprovalOpinion] = []
    for rec_u in rec_users:
        op = AdministrativeApprovalOpinion(
            aa_id=aa.id,
            request_batch_id=batch_id,
            requested_by_user_id=user.id,
            requested_at_step_order=cur_step.step_order if cur_step else None,
            requested_at_role=aa.pending_with,
            recipient_user_id=rec_u.id,
            recipient_source=recipient_source,
            subject=subject,
            request_remarks=remarks,
            request_attachments=attachments,
            response_policy=response_policy,
            min_required_responses=min_req,
            status="pending",
        )
        db.add(op)
        created_opinions.append(op)
        await send_notification(
            db,
            rec_u.id,
            "Opinion Requested",
            f"{user.name} requested your opinion on Administrative Approval REQ-{aa.id}: {subject}",
            f"/administrative-approvals/{aa.id}",
        )

    rec_names = ", ".join(u.name for u in rec_users)
    db.add(
        AdministrativeApprovalHistory(
            approval_id=aa.id,
            approver_role=aa.pending_with or (user.role.name if user.role else "Authority"),
            approver_id=user.id,
            status="Opinion Requested",
            remarks=f"Requested opinion from {rec_names} ({response_policy}): {remarks}",
        )
    )
    await db.commit()
    for op in created_opinions:
        await db.refresh(op, ["recipient", "requested_by"])

    return {
        "message": "Opinion request sent successfully.",
        "request_batch_id": batch_id,
        "opinions": [_opinion_to_dict(op) for op in created_opinions],
        "status": aa.status,
        "pending_with": aa.pending_with,
    }


@router.post("/{aa_id}/opinion/respond")
async def submit_aa_opinion_response(
    aa_id: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Submit an opinion response for the logged-in recipient without granting approval/rejection rights."""
    remarks = (body.get("remarks") or "").strip()
    if not remarks:
        raise HTTPException(status_code=400, detail="Opinion response remarks are mandatory.")

    opinion_id = body.get("opinion_id")
    conds = [
        AdministrativeApprovalOpinion.aa_id == aa_id,
        AdministrativeApprovalOpinion.recipient_user_id == user.id,
    ]
    if opinion_id is not None:
        conds.append(AdministrativeApprovalOpinion.id == int(opinion_id))

    ops = (
        await db.execute(
            select(AdministrativeApprovalOpinion)
            .options(
                selectinload(AdministrativeApprovalOpinion.recipient).selectinload(User.department),
                selectinload(AdministrativeApprovalOpinion.recipient).selectinload(User.role),
                selectinload(AdministrativeApprovalOpinion.requested_by),
            )
            .where(and_(*conds))
            .order_by(AdministrativeApprovalOpinion.created_at.desc())
            .with_for_update()
        )
    ).scalars().all()

    if not ops:
        raise HTTPException(status_code=403, detail="You do not have an opinion request on this file.")

    pending_op = next((o for o in ops if o.status == "pending"), None)
    if pending_op is None:
        raise HTTPException(status_code=409, detail="Opinion has already been submitted for this request.")

    pending_op.status = "submitted"
    pending_op.response_remarks = remarks
    pending_op.response_attachments = body.get("attachments") or []
    pending_op.responded_at = datetime.now(timezone.utc).replace(tzinfo=None)

    await db.refresh(user, ["role"])
    db.add(
        AdministrativeApprovalHistory(
            approval_id=aa_id,
            approver_role=user.role.name if user.role else "Opinion Member",
            approver_id=user.id,
            status="Opinion Received",
            remarks=remarks,
        )
    )
    if pending_op.requested_by_user_id:
        await send_notification(
            db,
            pending_op.requested_by_user_id,
            "Opinion Received",
            f"{user.name} submitted an opinion on Administrative Approval REQ-{aa_id}.",
            f"/administrative-approvals/{aa_id}",
        )

    await db.commit()
    return {
        "message": "Opinion submitted successfully.",
        "opinion": _opinion_to_dict(pending_op),
    }
