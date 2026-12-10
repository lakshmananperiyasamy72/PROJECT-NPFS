from datetime import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.budget import BudgetMaster
from app.models.supporting_approval import SupportingApproval, SupportingApprovalHistory
from app.models.user import User

router = APIRouter(prefix="/supporting-approvals", tags=["supporting-approvals"])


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


def _serialize_sa(sa: SupportingApproval) -> dict:
    return {
        "id": sa.id,
        "aa_id": sa.aa_id,
        "budget_file_id": sa.budget_file_id,
        "budget_file_no": sa.budget_file.file_no if sa.budget_file else None,
        "source_of_fund": sa.budget_file.source_of_fund if sa.budget_file else None,
        "allocated_budget": float(sa.budget_file.total_cost) if sa.budget_file else 0.0,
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
        "current_step_order": sa.current_step_order,
        "is_frozen": sa.is_frozen,
        "form_data": sa.form_data or {},
        "created_at": sa.created_at.isoformat() if sa.created_at else None,
        "updated_at": sa.updated_at.isoformat() if sa.updated_at else None,
        "history": [
            {
                "id": h.id,
                "action": h.action,
                "remarks": h.remarks,
                "actor_name": h.frozen_actor_name,
                "designation": h.frozen_designation,
                "department": h.frozen_department,
                "acted_at": h.acted_at.isoformat() if h.acted_at else None,
            }
            for h in (sa.history or [])
        ],
    }


def _validate_form_submission(form_type: str, form_data: dict) -> None:
    if form_type == "pac":
        if not form_data.get("make_model") or not form_data.get("manufacturer"):
            raise HTTPException(status_code=400, detail="PAC requires Make & Model and Manufacturer details")
        if not form_data.get("clause_6a"):
            raise HTTPException(status_code=400, detail="PAC Clause 6(a) declaration is mandatory")
        c6b = bool(form_data.get("clause_6b"))
        c6c = bool(form_data.get("clause_6c"))
        if c6b == c6c:
            raise HTTPException(status_code=400, detail="Select exactly one of PAC Clause 6(b) or Clause 6(c)")
    elif form_type == "lpc":
        if not form_data.get("reasons"):
            raise HTTPException(status_code=400, detail="LPC requires reasons for Local Purchase Committee procurement")
        if not form_data.get("prospective_vendors"):
            raise HTTPException(status_code=400, detail="LPC requires prospective vendors list")
    elif form_type == "nomination":
        if not form_data.get("supplier_name") or not form_data.get("reasons"):
            raise HTTPException(status_code=400, detail="Nomination (GFR 194) requires supplier name and reasons")
        if not form_data.get("reliability_declaration") or not form_data.get("price_reasonableness_declaration"):
            raise HTTPException(status_code=400, detail="Nomination requires reliability and price reasonableness declarations")


@router.get("")
async def list_supporting_approvals(
    aa_id: Optional[int] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(SupportingApproval)
        .options(
            selectinload(SupportingApproval.budget_file),
            selectinload(SupportingApproval.initiator).selectinload(User.department),
            selectinload(SupportingApproval.history),
        )
        .order_by(SupportingApproval.updated_at.desc())
    )
    if aa_id is not None:
        stmt = stmt.where(SupportingApproval.aa_id == aa_id)
    role_group = user.role.group_key if user.role else ""
    if role_group == "faculty":
        stmt = stmt.where(SupportingApproval.initiator_id == user.id)
    res = await db.execute(stmt)
    return [_serialize_sa(sa) for sa in res.scalars().all()]


@router.get("/{sa_id}")
async def get_supporting_approval(
    sa_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(SupportingApproval)
        .options(
            selectinload(SupportingApproval.budget_file),
            selectinload(SupportingApproval.initiator).selectinload(User.department),
            selectinload(SupportingApproval.history),
        )
        .where(SupportingApproval.id == sa_id)
    )
    sa = res.scalar_one_or_none()
    if not sa:
        raise HTTPException(status_code=404, detail="Supporting approval not found")
    return _serialize_sa(sa)


@router.post("")
async def create_supporting_approval(
    body: SupportingApprovalCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    bf_res = await db.execute(select(BudgetMaster).where(BudgetMaster.id == body.budget_file_id))
    bf = bf_res.scalar_one_or_none()
    if not bf:
        raise HTTPException(status_code=404, detail="Budget file not found")

    sa = SupportingApproval(
        aa_id=body.aa_id,
        budget_file_id=body.budget_file_id,
        initiator_id=user.id,
        financial_year=body.financial_year,
        procurement_mode=body.procurement_mode,
        form_type=body.form_type.lower(),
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
    res = await db.execute(select(SupportingApproval).where(SupportingApproval.id == sa_id))
    sa = res.scalar_one_or_none()
    if not sa:
        raise HTTPException(status_code=404, detail="Supporting approval not found")
    if sa.initiator_id != user.id and (user.role.group_key if user.role else "") != "admin":
        raise HTTPException(status_code=403, detail="Not authorized to edit this draft")
    if sa.is_frozen or sa.status == "approved":
        raise HTTPException(status_code=400, detail="Approved supporting form is frozen and cannot be edited")

    sa.form_data = body.form_data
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
    res = await db.execute(select(SupportingApproval).where(SupportingApproval.id == sa_id))
    sa = res.scalar_one_or_none()
    if not sa:
        raise HTTPException(status_code=404, detail="Supporting approval not found")
    if sa.initiator_id != user.id:
        raise HTTPException(status_code=403, detail="Only the initiator can submit this form")
    if sa.status not in ("draft", "returned"):
        raise HTTPException(status_code=400, detail=f"Cannot submit form in status '{sa.status}'")

    _validate_form_submission(sa.form_type, sa.form_data or {})
    sa.status = "pending_approval"
    sa.pending_with = "HOD"
    sa.current_step_order = 1

    db.add(
        SupportingApprovalHistory(
            supporting_approval_id=sa.id,
            actor_id=user.id,
            action="submitted",
            remarks="Submitted for Competent Authority approval",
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
    res = await db.execute(select(SupportingApproval).where(SupportingApproval.id == sa_id))
    sa = res.scalar_one_or_none()
    if not sa:
        raise HTTPException(status_code=404, detail="Supporting approval not found")
    if sa.status != "pending_approval":
        raise HTTPException(status_code=400, detail="Supporting approval is not pending")

    role_group = user.role.group_key if user.role else ""
    if role_group not in ("hod", "dean_approver", "apex_approver", "admin"):
        raise HTTPException(status_code=403, detail="Not authorized to act on supporting approvals")

    if body.action in ("reject", "return") and not body.remarks.strip():
        raise HTTPException(status_code=400, detail="Remarks are required for Reject or Return")

    if body.action == "approve_forward":
        if sa.pending_with == "HOD":
            sa.pending_with = "Dean"
            sa.current_step_order = 2
        elif sa.pending_with == "Dean":
            sa.pending_with = "Director"
            sa.current_step_order = 3
        else:
            raise HTTPException(status_code=400, detail="Already at final authority; use Approve")
    elif body.action == "approve":
        sa.status = "approved"
        sa.pending_with = None
        sa.is_frozen = True
    elif body.action == "return":
        sa.status = "returned"
        sa.pending_with = "PI"
    elif body.action == "reject":
        sa.status = "rejected"
        sa.pending_with = None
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


@router.get("/{sa_id}/pdf")
async def download_supporting_approval_pdf(
    sa_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    data = await get_supporting_approval(sa_id, user, db)
    from weasyprint import HTML

    rows_html = "".join(
        f"<tr><td style='padding:6px;border:1px solid #cbd5e1;'><b>{k}</b></td>"
        f"<td style='padding:6px;border:1px solid #cbd5e1;'>{v}</td></tr>"
        for k, v in (data.get("form_data") or {}).items()
    )
    html_str = f"""
    <html><body style="font-family: sans-serif; padding: 24px;">
      <h2 style="color:#1a3a6b;">NIT Tiruchirappalli — {data['form_type'].upper()} Supporting Approval (#{data['id']})</h2>
      <p><b>Status:</b> {data['status'].upper()} | <b>Mode:</b> {data['procurement_mode']} | <b>FY:</b> {data['financial_year']}</p>
      <p><b>Budget File:</b> {data['budget_file_no']} | <b>PI:</b> {data['initiator_name']} ({data['department']})</p>
      <table style="width:100%;border-collapse:collapse;margin-top:16px;">{rows_html}</table>
    </body></html>
    """
    pdf_bytes = HTML(string=html_str).write_pdf()
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="supporting_approval_{sa_id}.pdf"'},
    )
