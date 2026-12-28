from datetime import datetime
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Response
from jinja2 import Environment, FileSystemLoader
from pydantic import BaseModel
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.budget import BudgetMaster, SourceOfFund
from app.models.notification import Notification
from app.models.supporting_approval import (
    SupportingApproval,
    SupportingApprovalHistory,
    SupportingApprovalReferral,
)
from app.models.user import RoleManager, User
from app.services.pdf_service import _safe_loaded_attr, format_inr, number_to_words_inr
from app.services.authority_assignment import resolve_authority_user, assigned_user_may_act, _role_matches
from app.services.institutional_rules import (
    UnresolvedPolicyError,
    resolve_fund_authority,
    resolve_supporting_approval_rules,
)

router = APIRouter(prefix="/supporting-approvals", tags=["supporting-approvals"])

VALID_FORM_TYPES = {"lpc", "pac", "nomination", "gte", "specifications"}
CENTRAL_VIEW_GROUPS = {"verifier_general", "dean_approver", "apex_approver", "internal_audit", "verifier_sp", "admin"}
_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
_JINJA_ENV = Environment(loader=FileSystemLoader(str(_TEMPLATE_DIR)), autoescape=True)

_FORM_TITLES = {
    "lpc": "APPROVAL FOR LOCAL PURCHASE COMMITTEE (GFR 155)",
    "pac": "APPROVAL FOR PAC PURCHASE (PROPRIETARY ARTICLE CERTIFICATE)",
    "nomination": "APPROVAL FOR SINGLE SOURCE SELECTION BY NOMINATION (GFR 194)",
    "specifications": "TECHNICAL SUB-COMMITTEE SPECIFICATIONS APPROVAL",
    "gte": "APPROVAL FOR GLOBAL TENDER ENQUIRY (GTE)",
}


class SupportingApprovalCreate(BaseModel):
    aa_id: Optional[int] = None
    budget_file_id: int
    financial_year: str = "2026-27"
    procurement_mode: str
    form_type: str  # lpc, pac, nomination, gte, specifications
    form_data: dict = {}


class SupportingApprovalUpdate(BaseModel):
    form_data: dict


class SupportingApprovalAction(BaseModel):
    action: str  # approve_forward, approve, reject, return
    remarks: str = ""


class SupportingOpinionSeek(BaseModel):
    referred_to_id: int
    query: str
    consultation_scope: str = "workflow"  # workflow | all_staff


class SupportingOpinionRespond(BaseModel):
    response: str


def _compute_estimated_amount(sa_data: dict, bf: Optional[BudgetMaster]) -> float:
    items = sa_data.get("items") or []
    if items:
        total = 0.0
        for item in items:
            qty = float(item.get("qty") or 0)
            unit = float(item.get("unit_cost") or 0)
            gst = float(item.get("gst_rate") or 0)
            base = qty * unit
            total += base + (base * gst / 100.0)
        if total > 0:
            return round(total, 2)
    try:
        est = float(sa_data.get("estimated_amount") or 0)
        if est > 0:
            return round(est, 2)
    except (TypeError, ValueError):
        pass
    return float(bf.total_cost) if bf and bf.total_cost else 0.0


def _budget_nominee_ids(bf: Optional[BudgetMaster]) -> list[int]:
    if not bf:
        return []
    ids: list[int] = []
    for nid in (bf.nominee_ids or []):
        if nid and nid not in ids:
            ids.append(int(nid))
    for fallback_id in (bf.expert1_id, bf.expert2_id, bf.director_faculty_id):
        if fallback_id and int(fallback_id) not in ids:
            ids.append(int(fallback_id))
    return ids


async def _resolve_sa_workflow_steps(
    db: AsyncSession,
    form_type: str,
    procurement_mode: str,
    estimated_amount: float,
    bf: Optional[BudgetMaster],
    form_data: Optional[dict] = None,
) -> list[dict]:
    """Resolve authority steps from Admin ModuleWorkflowStep first, then institutional_rules fallback."""
    fd = form_data or {}
    dept_name = bf.department.name if bf and bf.department else None

    # 1. Check Admin-configured ModuleWorkflowStep for supporting_approval
    from app.services.workflow_engine import (
        WorkflowConfigurationError,
        resolve_module_workflow_from_db,
        resolve_procurement_mode,
        resolve_purchase_category,
    )
    try:
        mop = await resolve_procurement_mode(db, procurement_mode) if procurement_mode else None
        cat = await resolve_purchase_category(db, mop.id, estimated_amount) if mop else None
        ctx_obj = type("_SAContext", (), {"amount": estimated_amount, "total_cost": estimated_amount, "form_data": fd})()
        db_steps = await resolve_module_workflow_from_db(
            db,
            module_key="supporting_approval",
            sub_type=form_type,
            procurement_id=mop.id if mop else None,
            category_id=cat.id if cat else None,
            source_of_fund_name=bf.source_of_fund if bf else None,
            department_id=bf.department_id if bf else None,
            department_name=dept_name,
            context_obj=ctx_obj,
        )
        active_db_steps = [s for s in db_steps if not s.is_skipped]
        if active_db_steps:
            return [
                {
                    "role": s.display_label(),
                    "nominee_id": s.assigned_authority_id,
                    "role_value": s.role_value,
                    "step_order": s.step_order,
                }
                for s in active_db_steps
            ]
    except WorkflowConfigurationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    # 2. Fallback to institutional_rules.py when no Admin ModuleWorkflowStep is configured for supporting_approval
    try:
        fund_auth = resolve_fund_authority(
            source_of_fund=bf.source_of_fund if bf else None,
            purchase_type=None,
            nature_of_requirement=fd.get("purpose") or fd.get("nature_of_requirement"),
            department_name=dept_name,
            project_code=bf.project_code if bf else None,
        )
    except UnresolvedPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    seq = resolve_supporting_approval_rules(form_type, estimated_amount, procurement_mode, fund_auth)

    if form_type == "specifications":
        nom_ids = _budget_nominee_ids(bf)
        steps: list[dict] = []
        for role in seq:
            if role == "Nominee 1":
                if len(nom_ids) >= 1:
                    steps.append({"role": "Nominee 1", "nominee_id": nom_ids[0]})
            elif role == "Nominee 2":
                if len(nom_ids) >= 2:
                    steps.append({"role": "Nominee 2", "nominee_id": nom_ids[1]})
            elif role == "Director Nominee":
                if bf and bf.director_faculty_id:
                    steps.append({"role": "Director Nominee", "nominee_id": int(bf.director_faculty_id)})
            else:
                steps.append({"role": role, "nominee_id": None})
        return steps

    return [{"role": role, "nominee_id": None} for role in seq]


def _user_matches_step(user: User, pending_with: Optional[str], sa: SupportingApproval, steps: list[dict]) -> bool:
    if not pending_with or not user.role:
        return False
    pw = pending_with.strip().lower()
    init_dept = sa.initiator.department_id if sa.initiator else None

    if pw == "hod":
        return _role_matches(user.role, "HOD") and init_dept is not None and user.department_id == init_dept
    if pw.startswith("nominee") or pw == "director nominee":
        step = next((s for s in steps if (s.get("role") or "").lower() == pw), None)
        return bool(step and step.get("nominee_id") == user.id)
    return _role_matches(user.role, pending_with)


async def _load_sa(sa_id: int, db: AsyncSession) -> SupportingApproval:
    res = await db.execute(
        select(SupportingApproval)
        .options(
            selectinload(SupportingApproval.budget_file).options(
                selectinload(BudgetMaster.department),
                selectinload(BudgetMaster.expert1),
                selectinload(BudgetMaster.expert2),
                selectinload(BudgetMaster.director_faculty),
            ),
            selectinload(SupportingApproval.initiator).selectinload(User.department),
            selectinload(SupportingApproval.history),
            selectinload(SupportingApproval.referrals).options(
                selectinload(SupportingApprovalReferral.referred_by),
                selectinload(SupportingApprovalReferral.referred_to),
            ),
        )
        .where(SupportingApproval.id == sa_id)
    )
    sa = res.scalar_one_or_none()
    if not sa:
        raise HTTPException(status_code=404, detail="Supporting approval not found")
    return sa


async def _check_sa_access(sa: SupportingApproval, user: User, db: AsyncSession) -> None:
    await db.refresh(user, ["role"])
    group_key = (user.role.group_key or "").lower() if user.role else ""
    if sa.initiator_id == user.id:
        return
    if group_key in CENTRAL_VIEW_GROUPS:
        return
    init_dept = sa.initiator.department_id if sa.initiator else None
    if group_key == "hod" and init_dept is not None and user.department_id == init_dept:
        return
    if user.id in _budget_nominee_ids(sa.budget_file):
        return
    if any(r.referred_to_id == user.id or r.referred_by_id == user.id for r in (sa.referrals or [])):
        return
    raise HTTPException(status_code=403, detail="Not authorized to access this supporting approval")


def _serialize_sa(sa: SupportingApproval) -> dict:
    fd = sa.form_data or {}
    return {
        "id": sa.id,
        "aa_id": sa.aa_id,
        "budget_file_id": sa.budget_file_id,
        "budget_file_no": sa.budget_file.file_no if sa.budget_file else None,
        "source_of_fund": sa.budget_file.source_of_fund if sa.budget_file else None,
        "allocated_budget": float(sa.budget_file.total_cost) if sa.budget_file else 0.0,
        "estimated_amount": _compute_estimated_amount(fd, sa.budget_file),
        "initiator_id": sa.initiator_id,
        "initiator_name": sa.initiator.name if sa.initiator else None,
        "initiator_designation": sa.initiator.designation if sa.initiator else None,
        "initiator_email": sa.initiator.email if sa.initiator else None,
        "department": sa.initiator.department.name if (sa.initiator and sa.initiator.department) else "Central Office",
        "financial_year": sa.financial_year,
        "procurement_mode": sa.procurement_mode,
        "form_type": sa.form_type,
        "status": sa.status,
        "pending_with": sa.pending_with,
        "assigned_authority_id": sa.assigned_authority_id,
        "current_step_order": sa.current_step_order,
        "workflow_steps": fd.get("_workflow_steps") or [],
        "is_frozen": sa.is_frozen,
        "form_data": fd,
        "created_at": sa.created_at.isoformat() if sa.created_at else None,
        "updated_at": sa.updated_at.isoformat() if sa.updated_at else None,
        "history": [
            {
                "id": h.id,
                "actor_id": h.actor_id,
                "action": h.action,
                "remarks": h.remarks,
                "actor_name": h.frozen_actor_name,
                "designation": h.frozen_designation,
                "department": h.frozen_department,
                "signature_path": h.frozen_signature_path,
                "acted_at": h.acted_at.isoformat() if h.acted_at else None,
            }
            for h in (sa.history or [])
        ],
        "referrals": [
            {
                "id": r.id,
                "referred_by_id": r.referred_by_id,
                "referred_by_name": r.referred_by.name if r.referred_by else None,
                "referred_to_id": r.referred_to_id,
                "referred_to_name": r.referred_to.name if r.referred_to else None,
                "query": r.query,
                "response": r.response,
                "status": r.status,
                "referral_type": r.referral_type,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "responded_at": r.responded_at.isoformat() if r.responded_at else None,
            }
            for r in (sa.referrals or [])
        ],
        "pending_opinions": [
            {
                "id": r.id,
                "recipient_user_id": r.referred_to_id,
                "recipient_name": r.referred_to.name if r.referred_to else None,
                "status": r.status,
            }
            for r in (sa.referrals or [])
            if (r.status or "").lower() == "pending" and (r.referral_type or "") == "opinion"
        ],
        "opinion_response_required": any(
            (r.status or "").lower() == "pending" and (r.referral_type or "") == "opinion"
            for r in (sa.referrals or [])
        ),
    }


def _validate_form_submission(form_type: str, form_data: dict, estimated_amount: float) -> None:
    if form_type == "pac":
        if not form_data.get("make_model") or not form_data.get("manufacturer"):
            raise HTTPException(status_code=400, detail="PAC requires Make & Model and Manufacturer details")
        if not form_data.get("clause_6a"):
            raise HTTPException(status_code=400, detail="PAC Clause 6(a) declaration is mandatory")
        c6b = bool(form_data.get("clause_6b"))
        c6c = bool(form_data.get("clause_6c"))
        if c6b == c6c:
            raise HTTPException(status_code=400, detail="Select exactly one of PAC Clause 6(b) or Clause 6(c)")
        if estimated_amount > 6000000.0 and (
            not form_data.get("bog_resolution_number") or not form_data.get("fc_resolution_number")
        ):
            raise HTTPException(status_code=400, detail="PAC above Rs. 60 Lakhs requires BoG and FC resolution numbers")
    elif form_type == "lpc":
        if not (form_data.get("reasons") or "").strip():
            raise HTTPException(status_code=400, detail="LPC requires reasons for Local Purchase Committee procurement")
        vendors = form_data.get("prospective_vendors") or []
        if not isinstance(vendors, list) or len(vendors) == 0:
            raise HTTPException(status_code=400, detail="LPC requires prospective vendors list")
        if not form_data.get("gem_non_availability_confirmed"):
            raise HTTPException(status_code=400, detail="LPC requires confirmation that item is not available on GeM")
    elif form_type == "nomination":
        if not (form_data.get("supplier_name") or "").strip() or not (form_data.get("reasons") or "").strip():
            raise HTTPException(status_code=400, detail="Nomination (GFR 194) requires supplier name and reasons")
        if not form_data.get("reliability_declaration") or not form_data.get("price_reasonableness_declaration"):
            raise HTTPException(status_code=400, detail="Nomination requires reliability and price reasonableness declarations")
    elif form_type == "specifications":
        required_fields = [
            ("meeting_venue", "TSC Meeting Venue"),
            ("meeting_date", "TSC Meeting Date"),
            ("nature_of_item", "Nature of item (Goods/Services)"),
            ("category_of_item", "Category of item (Asset/Consumable)"),
            ("item_name", "Item name"),
            ("specifications_text", "Finalized specifications"),
            ("purpose", "Purpose"),
            ("warranty_months", "Warranty (months)"),
            ("delivery_weeks", "Delivery period (weeks)"),
            ("delivery_location", "Delivery location"),
        ]
        for key, label in required_fields:
            if not str(form_data.get(key) or "").strip():
                raise HTTPException(status_code=400, detail=f"Specifications requires {label}")
        if not form_data.get("generic_declaration"):
            raise HTTPException(status_code=400, detail="Specifications requires GFR 144 generic & non-piecemeal declaration")
        if estimated_amount > 500000.0 and not form_data.get("mii_applicable"):
            raise HTTPException(status_code=400, detail="Specifications above Rs. 5 Lakhs requires MII local content applicability")
        if estimated_amount > 6000000.0 and (
            not form_data.get("bog_resolution_number") or not form_data.get("fc_resolution_number")
        ):
            raise HTTPException(status_code=400, detail="Specifications above Rs. 60 Lakhs requires BoG and FC resolution numbers")
    elif form_type == "gte":
        if not (form_data.get("item_description") or "").strip():
            raise HTTPException(status_code=400, detail="GTE requires item description")
        if not (form_data.get("justification_gte") or "").strip():
            raise HTTPException(status_code=400, detail="GTE requires justification for Global Tender Enquiry")
        if not form_data.get("gem_non_availability_confirmed"):
            raise HTTPException(status_code=400, detail="GTE requires GeM non-availability confirmation")


@router.get("")
async def list_supporting_approvals(
    aa_id: Optional[int] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await db.refresh(user, ["role"])
    stmt = (
        select(SupportingApproval)
        .options(
            selectinload(SupportingApproval.budget_file).options(
                selectinload(BudgetMaster.department),
                selectinload(BudgetMaster.expert1),
                selectinload(BudgetMaster.expert2),
                selectinload(BudgetMaster.director_faculty),
            ),
            selectinload(SupportingApproval.initiator).selectinload(User.department),
            selectinload(SupportingApproval.history),
            selectinload(SupportingApproval.referrals).options(
                selectinload(SupportingApprovalReferral.referred_by),
                selectinload(SupportingApprovalReferral.referred_to),
            ),
        )
        .order_by(SupportingApproval.updated_at.desc())
    )
    if aa_id is not None:
        stmt = stmt.where(SupportingApproval.aa_id == aa_id)

    res = await db.execute(stmt)
    items = res.scalars().all()
    role_group = (user.role.group_key or "").lower() if user.role else ""
    if role_group in CENTRAL_VIEW_GROUPS:
        return [_serialize_sa(sa) for sa in items]

    visible: list[dict] = []
    for sa in items:
        init_dept = sa.initiator.department_id if sa.initiator else None
        is_referred = any(r.referred_to_id == user.id or r.referred_by_id == user.id for r in (sa.referrals or []))
        is_nominee = user.id in _budget_nominee_ids(sa.budget_file)
        if sa.initiator_id == user.id or is_referred or is_nominee:
            visible.append(_serialize_sa(sa))
        elif role_group == "hod" and init_dept is not None and user.department_id == init_dept:
            visible.append(_serialize_sa(sa))
    return visible


@router.get("/{sa_id}")
async def get_supporting_approval(
    sa_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sa = await _load_sa(sa_id, db)
    await _check_sa_access(sa, user, db)
    return _serialize_sa(sa)


@router.post("")
async def create_supporting_approval(
    body: SupportingApprovalCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    form_type = body.form_type.lower().strip()
    if form_type not in VALID_FORM_TYPES:
        raise HTTPException(status_code=422, detail=f"Unsupported supporting form type: {body.form_type}")
    bf_res = await db.execute(select(BudgetMaster).where(BudgetMaster.id == body.budget_file_id))
    bf = bf_res.scalar_one_or_none()
    if not bf:
        raise HTTPException(status_code=404, detail="Budget file not found")

    await db.refresh(user, ["department"])
    sa = SupportingApproval(
        aa_id=body.aa_id,
        budget_file_id=body.budget_file_id,
        initiator_id=user.id,
        financial_year=body.financial_year,
        procurement_mode=body.procurement_mode,
        form_type=form_type,
        status="draft",
        form_data=body.form_data or {},
    )
    db.add(sa)
    await db.flush()

    db.add(
        SupportingApprovalHistory(
            supporting_approval_id=sa.id,
            actor_id=user.id,
            action="created",
            remarks="Draft created",
            frozen_actor_name=user.name,
            frozen_designation=user.designation,
            frozen_department=user.department.name if user.department else "Central Office",
            frozen_signature_path=user.signature_path,
            acted_at=datetime.utcnow(),
        )
    )
    await db.commit()
    return await get_supporting_approval(sa.id, user, db)


@router.put("/{sa_id}")
async def update_supporting_approval(
    sa_id: int,
    body: SupportingApprovalUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sa = await _load_sa(sa_id, db)
    if sa.initiator_id != user.id:
        raise HTTPException(status_code=403, detail="Only the initiator can edit this draft")
    if sa.is_frozen or sa.status not in ("draft", "returned"):
        raise HTTPException(status_code=400, detail="Only draft or returned supporting forms can be edited")

    cleaned_data = dict(body.form_data or {})
    cleaned_data.pop("_workflow_steps", None)
    sa.form_data = cleaned_data
    db.add(
        SupportingApprovalHistory(
            supporting_approval_id=sa.id,
            actor_id=user.id,
            action="saved_draft",
            remarks="Draft updated",
            frozen_actor_name=user.name,
            frozen_designation=user.designation,
            frozen_department=user.department.name if user.department else "Central Office",
            acted_at=datetime.utcnow(),
        )
    )
    await db.commit()
    return await get_supporting_approval(sa.id, user, db)


@router.post("/{sa_id}/submit")
async def submit_supporting_approval(
    sa_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sa = await _load_sa(sa_id, db)
    if sa.initiator_id != user.id:
        raise HTTPException(status_code=403, detail="Only the initiator can submit this form")
    if sa.is_frozen or sa.status not in ("draft", "returned"):
        raise HTTPException(status_code=400, detail=f"Cannot submit form in status '{sa.status}'")
    if any(r.status == "pending" for r in (sa.referrals or [])):
        raise HTTPException(status_code=400, detail="Cannot submit while a consultation opinion is pending")

    fd = dict(sa.form_data or {})
    est = _compute_estimated_amount(fd, sa.budget_file)
    _validate_form_submission(sa.form_type, fd, est)

    steps = await _resolve_sa_workflow_steps(db, sa.form_type, sa.procurement_mode, est, sa.budget_file, fd)
    fd["_workflow_steps"] = steps
    sa.form_data = fd
    sa.status = "pending_approval"
    sa.pending_with = steps[0]["role"]
    sa.current_step_order = 1
    first = steps[0]
    assigned = await resolve_authority_user(
        db, first["role"], sa.initiator.department_id if sa.initiator else None, first.get("nominee_id")
    )
    if not assigned:
        raise HTTPException(status_code=409, detail=f"No active authority is configured for {first['role']}.")
    sa.assigned_authority_id = assigned.id

    db.add(
        SupportingApprovalHistory(
            supporting_approval_id=sa.id,
            actor_id=user.id,
            action="submitted",
            remarks=f"Submitted to {sa.pending_with}",
            frozen_actor_name=user.name,
            frozen_designation=user.designation,
            frozen_department=user.department.name if user.department else "Central Office",
            frozen_signature_path=user.signature_path,
            acted_at=datetime.utcnow(),
        )
    )
    await db.commit()
    return await get_supporting_approval(sa.id, user, db)


@router.post("/{sa_id}/act")
async def act_on_supporting_approval(
    sa_id: int,
    body: SupportingApprovalAction,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sa = await _load_sa(sa_id, db)
    await db.refresh(user, ["role", "department"])
    if sa.status != "pending_approval" or sa.is_frozen:
        raise HTTPException(status_code=400, detail="Supporting approval is not awaiting action")
    if any(r.status == "pending" for r in (sa.referrals or [])):
        raise HTTPException(status_code=400, detail="Cannot act while a consultation opinion is pending")

    fd = dict(sa.form_data or {})
    steps = fd.get("_workflow_steps") or [{"role": sa.pending_with or "HOD", "nominee_id": None}]
    if not assigned_user_may_act(
        user, sa.assigned_authority_id, sa.pending_with or "", sa.initiator.department_id if sa.initiator else None
    ) or not _user_matches_step(user, sa.pending_with, sa, steps):
        raise HTTPException(
            status_code=403,
            detail=f"Not authorized: currently pending with '{sa.pending_with}'",
        )

    if body.action in ("reject", "return") and not body.remarks.strip():
        raise HTTPException(status_code=400, detail="Remarks are required for Reject or Return")

    idx = max(0, (sa.current_step_order or 1) - 1)
    if body.action == "approve_forward":
        if idx + 1 >= len(steps):
            raise HTTPException(status_code=400, detail="Already at final authority; use Approve")
        sa.current_step_order = idx + 2
        sa.pending_with = steps[idx + 1]["role"]
        next_step = steps[idx + 1]
        assigned = await resolve_authority_user(
            db, next_step["role"], sa.initiator.department_id if sa.initiator else None, next_step.get("nominee_id")
        )
        if not assigned:
            raise HTTPException(status_code=409, detail=f"No active authority is configured for {next_step['role']}.")
        sa.assigned_authority_id = assigned.id
    elif body.action == "approve":
        if idx + 1 < len(steps):
            raise HTTPException(status_code=400, detail="Intermediate authority must use Approve & Forward")
        sa.status = "approved"
        sa.pending_with = None
        sa.assigned_authority_id = None
        sa.is_frozen = True
    elif body.action == "return":
        sa.status = "returned"
        sa.pending_with = "PI"
        sa.current_step_order = 0
        sa.assigned_authority_id = sa.initiator_id
    elif body.action == "reject":
        sa.status = "rejected"
        sa.pending_with = None
        sa.assigned_authority_id = None
        sa.is_frozen = True
    else:
        raise HTTPException(status_code=400, detail="Invalid action")

    db.add(
        SupportingApprovalHistory(
            supporting_approval_id=sa.id,
            actor_id=user.id,
            action=body.action,
            remarks=body.remarks.strip() or None,
            frozen_actor_name=user.name,
            frozen_designation=user.designation,
            frozen_department=user.department.name if user.department else "Central Office",
            frozen_signature_path=user.signature_path,
            acted_at=datetime.utcnow(),
        )
    )
    await db.commit()
    return await get_supporting_approval(sa.id, user, db)


@router.get("/{sa_id}/eligible-opinion-recipients")
async def get_supporting_eligible_opinion_recipients(
    sa_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sa = await _load_sa(sa_id, db)
    await _check_sa_access(sa, user, db)
    candidate_ids: list[int] = [sa.initiator_id]
    for h in sa.history or []:
        if h.actor_id and h.actor_id not in candidate_ids:
            candidate_ids.append(h.actor_id)
    candidate_ids = [cid for cid in candidate_ids if cid != user.id]
    if not candidate_ids:
        return []
    res = await db.execute(
        select(User).options(selectinload(User.role), selectinload(User.department)).where(User.id.in_(candidate_ids))
    )
    users = res.scalars().all()
    return [
        {
            "user_id": u.id,
            "name": u.name,
            "designation": u.designation,
            "role": u.role.name if u.role else "",
            "department": u.department.name if u.department else "",
        }
        for u in users
    ]


@router.post("/{sa_id}/seek-opinion")
async def seek_supporting_opinion(
    sa_id: int,
    body: SupportingOpinionSeek,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sa = await _load_sa(sa_id, db)
    await db.refresh(user, ["role", "department"])
    role_group = (user.role.group_key or "").lower() if user.role else ""
    if role_group in {"faculty", "verifier_da", "verifier_sp", "superintendent"}:
        raise HTTPException(status_code=403, detail="Not authorized to initiate consultation")
    if sa.status != "pending_approval" or sa.is_frozen:
        raise HTTPException(status_code=400, detail="Seek Opinion is only available while pending approval")
    fd = sa.form_data or {}
    steps = fd.get("_workflow_steps") or [{"role": sa.pending_with or "HOD", "nominee_id": None}]
    if not assigned_user_may_act(
        user, sa.assigned_authority_id, sa.pending_with or "", sa.initiator.department_id if sa.initiator else None
    ) or not _user_matches_step(user, sa.pending_with, sa, steps):
        raise HTTPException(status_code=403, detail=f"Only the current authority ({sa.pending_with}) may seek opinion")
    if any(r.status == "pending" for r in (sa.referrals or [])):
        raise HTTPException(status_code=400, detail="An active consultation is already pending")
    if body.referred_to_id == user.id:
        raise HTTPException(status_code=400, detail="Cannot seek opinion from yourself")
    if not body.query.strip():
        raise HTTPException(status_code=400, detail="Consultation query is required")

    if body.consultation_scope != "all_staff":
        eligible = await get_supporting_eligible_opinion_recipients(sa_id, user, db)
        eligible_ids = {r["user_id"] for r in eligible}
        if body.referred_to_id not in eligible_ids:
            raise HTTPException(status_code=400, detail="Selected user is not an eligible previous workflow participant")

    target = await db.get(User, body.referred_to_id)
    if not target:
        raise HTTPException(status_code=404, detail="Selected recipient user not found")

    ref = SupportingApprovalReferral(
        supporting_approval_id=sa.id,
        referred_by_id=user.id,
        referred_to_id=target.id,
        query=body.query.strip(),
        status="pending",
    )
    db.add(ref)
    db.add(
        SupportingApprovalHistory(
            supporting_approval_id=sa.id,
            actor_id=user.id,
            action="seek_opinion",
            remarks=f"Sought opinion from {target.name}: {body.query.strip()}",
            frozen_actor_name=user.name,
            frozen_designation=user.designation,
            frozen_department=user.department.name if user.department else "Central Office",
            acted_at=datetime.utcnow(),
        )
    )
    db.add(
        Notification(
            user_id=target.id,
            title="Opinion Requested (Supporting Approval)",
            message=f"{user.name} sought your opinion on {sa.form_type.upper()} #SA-{sa.id}.",
            link="/supporting-approvals",
        )
    )
    await db.commit()
    return await get_supporting_approval(sa.id, user, db)


@router.post("/{sa_id}/respond-opinion")
async def respond_supporting_opinion(
    sa_id: int,
    body: SupportingOpinionRespond,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sa = await _load_sa(sa_id, db)
    await db.refresh(user, ["department"])
    pending_ref = next(
        (r for r in (sa.referrals or []) if r.status == "pending" and r.referred_to_id == user.id),
        None,
    )
    if not pending_ref:
        raise HTTPException(status_code=403, detail="No pending opinion request assigned to you")
    if not body.response.strip():
        raise HTTPException(status_code=400, detail="Opinion response cannot be empty")

    pending_ref.response = body.response.strip()
    pending_ref.status = "responded"
    pending_ref.responded_at = datetime.utcnow()

    db.add(
        SupportingApprovalHistory(
            supporting_approval_id=sa.id,
            actor_id=user.id,
            action="opinion_responded",
            remarks=body.response.strip(),
            frozen_actor_name=user.name,
            frozen_designation=user.designation,
            frozen_department=user.department.name if user.department else "Central Office",
            acted_at=datetime.utcnow(),
        )
    )
    db.add(
        Notification(
            user_id=pending_ref.referred_by_id,
            title="Opinion Received (Supporting Approval)",
            message=f"{user.name} responded to your opinion request on {sa.form_type.upper()} #SA-{sa.id}.",
            link="/supporting-approvals",
        )
    )
    await db.commit()
    return await get_supporting_approval(sa.id, user, db)


def _resolve_signature_uri(sig_path: Optional[str]) -> Optional[str]:
    if not sig_path:
        return None
    p = Path(sig_path)
    if not p.is_absolute():
        p = Path(settings.STORAGE_PATH) / sig_path
    return p.as_uri() if p.exists() else None


def _build_committee_rows(sa: SupportingApproval, est: float) -> list[dict]:
    bf = sa.budget_file
    dept = sa.initiator.department if sa.initiator else None
    hod_name = "HoD (Department Chairperson)"
    bf_e1 = _safe_loaded_attr(bf, "expert1")
    bf_e2 = _safe_loaded_attr(bf, "expert2")
    bf_df = _safe_loaded_attr(bf, "director_faculty")
    dept_e1 = _safe_loaded_attr(dept, "expert1")
    dept_e2 = _safe_loaded_attr(dept, "expert2")
    e1 = bf_e1.name if bf_e1 else (dept_e1.name if dept_e1 else "Dept. Technical Expert 1")
    e2 = bf_e2.name if bf_e2 else (dept_e2.name if dept_e2 else "Dept. Technical Expert 2")
    df = bf_df.name if bf_df else "Director Nominee (Faculty)"

    if sa.form_type == "lpc":
        return [
            {"slot": "1) HoD, Chairperson", "name": hod_name},
            {"slot": "2) Purchase Indentor", "name": sa.initiator.name if sa.initiator else "—"},
            {"slot": "3) Dept. Faculty / Technical Expert", "name": e1},
            {"slot": "4) AR (S&P) or Nominee", "name": "(Institutional Roster)"},
            {"slot": "5) DR (F&A) or Nominee", "name": "(Institutional Roster)"},
        ]
    if sa.form_type == "specifications":
        is_gem = "gem" in (sa.procurement_mode or "").lower() and "non-gem" not in (sa.procurement_mode or "").lower()
        cutoff = 200000.0 if is_gem else 100000.0
        sof_name = (bf.source_of_fund or "").upper() if bf else ""
        second_cutoff = 500000.0 if any(k in sof_name for k in ("SW", "STUDENT", "HOSTEL")) else 1000000.0
        rows = [
            {"slot": "1) HoD, Chairperson", "name": hod_name},
            {"slot": "2) Purchase Indentor, Convener", "name": sa.initiator.name if sa.initiator else "—"},
        ]
        if est > cutoff:
            rows.append({"slot": "3) Dept. Faculty 1 / Technical Expert", "name": e1})
        if est > second_cutoff:
            rows.append({"slot": "4) Dept. Faculty 2 / Technical Expert", "name": e2})
        if est > 3000000.0:
            rows.append({"slot": "5) Faculty Nominated by Director", "name": df})
        return rows
    return []


@router.get("/{sa_id}/pdf")
async def download_supporting_approval_pdf(
    sa_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sa = await _load_sa(sa_id, db)
    await _check_sa_access(sa, user, db)
    data = _serialize_sa(sa)
    fd = data["form_data"]
    est = data["estimated_amount"]

    items_out = []
    grand_total = 0.0
    for item in fd.get("items") or []:
        qty = float(item.get("qty") or 0)
        unit = float(item.get("unit_cost") or 0)
        gst_rate = float(item.get("gst_rate") or 0)
        base = qty * unit
        gst_amt = base * gst_rate / 100.0
        tot = base + gst_amt
        grand_total += tot
        items_out.append({
            "description": item.get("description") or item.get("name") or "Item",
            "make_model": item.get("make_model") or "",
            "qty": qty,
            "unit_cost_fmt": format_inr(unit),
            "gst_rate": gst_rate,
            "gst_amount_fmt": format_inr(gst_amt),
            "total_cost_fmt": format_inr(tot),
        })

    for h in data["history"]:
        h["signature_uri"] = _resolve_signature_uri(h.get("signature_path"))

    watermark_path = Path(settings.STORAGE_PATH) / "NITLOGO_watermark.png"
    template = _JINJA_ENV.get_template("supporting_approval.html")
    html_str = template.render(
        sa=data,
        fd=fd,
        form_title=_FORM_TITLES.get(sa.form_type, sa.form_type.upper()),
        allocated_budget_fmt=format_inr(data["allocated_budget"]),
        estimated_amount=est,
        estimated_amount_fmt=format_inr(est),
        items=items_out,
        grand_total_fmt=format_inr(grand_total or est),
        grand_total_words=number_to_words_inr(grand_total or est),
        committee_members=_build_committee_rows(sa, est),
        watermark_uri=watermark_path.as_uri() if watermark_path.exists() else None,
    )

    from weasyprint import HTML
    pdf_bytes = HTML(string=html_str).write_pdf()
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="supporting_approval_{sa_id}.pdf"'},
    )
