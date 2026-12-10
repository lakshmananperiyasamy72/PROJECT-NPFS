from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.post_tender import PostTenderForm, PostTenderFormEvent
from app.models.purchase_request import (
    CommercialEvaluation,
    Document,
    BillPassing,
    FinancialEvaluation,
    PurchaseRequestHistory,
    PurchaseRequest,
    RequestStatus,
    TechnicalEvaluation,
)
from app.models.inventory import Delivery
from app.models.user import User
from app.routers.purchase_requests import check_pr_access, check_pr_fy_closed

router = APIRouter(prefix="/api/post-tender", tags=["post-tender"])

FORM_TYPES = {
    "technical_evaluation_minutes",
    "technical_comparative",
    "techno_commercial_comparative",
    "financial_comparative",
    "financial_approval_single",
    "financial_approval_two",
    "negotiation_approval",
    "tender_cancellation",
    "po_cancellation",
    "ld_waiver",
    "delivery_extension",
}
APPROVER_GROUPS = {
    "admin", "director", "dean", "dean_pd", "dean_approver", "apex_approver",
    "verifier_sp", "verifier_general", "hod",
}
MONEY = Decimal("0.01")


def money(value: Any, field: str = "amount") -> Decimal:
    try:
        result = Decimal(str(value)).quantize(MONEY, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        raise HTTPException(status_code=422, detail=f"{field} must be a valid decimal amount")
    if result < 0:
        raise HTTPException(status_code=422, detail=f"{field} cannot be negative")
    return result


def _source_snapshot(pr: PurchaseRequest) -> dict:
    fd = pr.form_data or {}
    return {
        "purchase_request_id": pr.id,
        "icr_number": pr.icr_number,
        "tender_reference_number": pr.tender_reference_number,
        "department_id": pr.initiator.department_id if pr.initiator else None,
        "amount": str(money(pr.amount)),
        "procurement_mode": pr.procurement.name if pr.procurement else None,
        "bid_system": fd.get("bid_system") or fd.get("tender_bid_system"),
        "financial_year_id": pr.financial_year_id,
        "date_of_tender": pr.date_of_tender.isoformat() if pr.date_of_tender else None,
        "date_of_tech_bid_opening": pr.date_of_tech_bid_opening.isoformat() if pr.date_of_tech_bid_opening else None,
        "date_of_financial_bid_opening": pr.date_of_financial_bid_opening.isoformat() if pr.date_of_financial_bid_opening else None,
    }


async def _get_pr(pr_id: int, db: AsyncSession, user: User) -> PurchaseRequest:
    result = await db.execute(
        select(PurchaseRequest)
        .options(selectinload(PurchaseRequest.initiator), selectinload(PurchaseRequest.procurement))
        .where(PurchaseRequest.id == pr_id)
    )
    pr = result.scalar_one_or_none()
    if not pr:
        raise HTTPException(status_code=404, detail="Purchase request not found")
    await check_pr_access(pr, user, db)
    await check_pr_fy_closed(pr, db)
    return pr


async def _validate(form_type: str, payload: dict, pr: PurchaseRequest, db: AsyncSession) -> dict:
    if form_type not in FORM_TYPES:
        raise HTTPException(status_code=422, detail=f"Unsupported post-tender form: {form_type}")
    cleaned = dict(payload)
    bid_system = (payload.get("bid_system") or (pr.form_data or {}).get("bid_system") or "two_bid").lower()
    if bid_system not in {"single_bid", "two_bid"}:
        raise HTTPException(status_code=422, detail="bid_system must be single_bid or two_bid")
    cleaned["bid_system"] = bid_system

    if form_type == "technical_evaluation_minutes":
        vendors = payload.get("vendors") or []
        if not vendors:
            raise HTTPException(status_code=422, detail="At least one received bidder is required")
        for vendor in vendors:
            if not (vendor.get("name") or "").strip():
                raise HTTPException(status_code=422, detail="Every bidder must have a name")
            if vendor.get("quoted_amount") is not None and bid_system == "two_bid":
                raise HTTPException(status_code=422, detail="Financial prices cannot be submitted in two-bid technical evaluation")
        qualified = [v for v in vendors if v.get("qualified") is True]
        if len(qualified) < 3:
            cleaned["competent_authority_required"] = True

    if form_type in {"financial_comparative", "financial_approval_two"}:
        if bid_system != "two_bid":
            raise HTTPException(status_code=422, detail="This form is only valid for the two-bid system")
        tech = await db.execute(select(TechnicalEvaluation).where(TechnicalEvaluation.purchase_request_id == pr.id))
        qualified = {x.vendor_name for x in tech.scalars().all() if x.is_qualified}
        vendors = payload.get("vendors") or []
        if not vendors:
            raise HTTPException(status_code=422, detail="Financial bidders are required")
        if qualified and any(v.get("name") not in qualified for v in vendors):
            raise HTTPException(status_code=422, detail="Financial ranking is limited to technically qualified bidders")
        for vendor in vendors:
            vendor["quoted_amount"] = str(money(vendor.get("quoted_amount"), "quoted_amount"))
        ordered = sorted(vendors, key=lambda v: Decimal(v["quoted_amount"]))
        for index, vendor in enumerate(ordered, start=1):
            vendor["ranking"] = f"L{index}"
        cleaned["vendors"] = ordered

    if form_type == "financial_approval_single" and bid_system != "single_bid":
        raise HTTPException(status_code=422, detail="This form is only valid for the single-bid system")

    if form_type == "negotiation_approval":
        l1 = (payload.get("l1_vendor") or "").strip()
        if not l1 or payload.get("original_l1_price") is None or not (payload.get("reason") or "").strip():
            raise HTTPException(status_code=422, detail="L1 vendor, original L1 price, and negotiation reason are required")
        cleaned["original_l1_price"] = str(money(payload["original_l1_price"], "original_l1_price"))
        cleaned["negotiated_price"] = str(money(payload["negotiated_price"], "negotiated_price")) if payload.get("negotiated_price") is not None else None
        cleaned["original_bid_immutable"] = True

    if form_type in {"tender_cancellation", "po_cancellation"}:
        if not (payload.get("reason") or "").strip():
            raise HTTPException(status_code=422, detail="Cancellation reason is required")
        if form_type == "tender_cancellation" and payload.get("all_technically_ineligible") and not payload.get("technical_evaluation_form_id"):
            raise HTTPException(status_code=422, detail="Technical Evaluation Minutes are required when all bidders are technically ineligible")
        cleaned["budget_mutation"] = "blocked_until_approval"
        cleaned["reallocation_requested"] = bool(payload.get("reallocation_requested"))

    if form_type in {"ld_waiver", "delivery_extension"}:
        if not (payload.get("reasons") or payload.get("reason") or "").strip():
            raise HTTPException(status_code=422, detail="Exception reasons are required")
        cleaned["original_delivery_terms_preserved"] = True
        cleaned["approved_extension_date"] = None
        cleaned["waiver_approved"] = False

    return cleaned


def _serialize(form: PostTenderForm) -> dict:
    return {
        "id": form.id, "purchase_request_id": form.purchase_request_id, "form_type": form.form_type,
        "status": form.status, "version": form.version, "payload": form.payload,
        "source_snapshot": form.source_snapshot, "created_by_id": form.created_by_id,
        "approved_by_id": form.approved_by_id, "rejection_reason": form.rejection_reason,
        "created_at": form.created_at.isoformat() if form.created_at else None,
        "submitted_at": form.submitted_at.isoformat() if form.submitted_at else None,
        "approved_at": form.approved_at.isoformat() if form.approved_at else None,
    }


@router.get("/pr/{pr_id}/context")
async def post_tender_context(pr_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    pr = await _get_pr(pr_id, db, user)
    forms = (await db.execute(select(PostTenderForm).where(PostTenderForm.purchase_request_id == pr.id).order_by(PostTenderForm.created_at))).scalars().all()
    documents = (await db.execute(select(Document).where(Document.purchase_request_id == pr.id))).scalars().all()
    index = []
    for number, document in enumerate(documents, start=1):
        index.append({"serial_number": number, "title": document.doc_key, "reference": document.doc_value.get("original_name") if document.doc_value else None,
                      "date": document.updated_at.isoformat() if document.updated_at else None, "approval_status": "available",
                      "view": document.doc_value.get("path") if document.doc_value else None, "download": document.doc_value.get("path") if document.doc_value else None})
    for form in forms:
        index.append({"serial_number": len(index) + 1, "title": form.form_type, "reference": f"PT-{form.id:06d}-v{form.version}",
                      "date": form.approved_at.isoformat() if form.approved_at else (form.created_at.isoformat() if form.created_at else None),
                      "approval_status": form.status, "view": f"/api/post-tender/forms/{form.id}", "download": None})
    return {
        "source": _source_snapshot(pr),
        "forms": [_serialize(f) for f in forms],
        "document_index": index,
        "documents": [{"id": d.id, "title": d.doc_key, "reference": d.doc_value.get("original_name") if d.doc_value else None,
                       "date": d.updated_at.isoformat() if d.updated_at else None, "status": "available",
                       "view": d.doc_value.get("path") if d.doc_value else None} for d in documents],
    }


@router.get("/forms/{form_id}")
async def get_post_tender_form(form_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    form = (await db.execute(select(PostTenderForm).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    await _get_pr(form.purchase_request_id, db, user)
    return _serialize(form)


@router.post("/pr/{pr_id}/forms/{form_type}")
async def save_post_tender_form(pr_id: int, form_type: str, body: dict, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    pr = await _get_pr(pr_id, db, user)
    payload = await _validate(form_type, body, pr, db)
    existing = (await db.execute(select(PostTenderForm).where(PostTenderForm.purchase_request_id == pr.id, PostTenderForm.form_type == form_type, PostTenderForm.status.in_(["draft", "rejected"])).order_by(PostTenderForm.version.desc()))).scalars().first()
    if existing:
        form = existing
        form.version += 1
        form.payload = payload
        form.status = "draft"
        form.rejection_reason = None
    else:
        form = PostTenderForm(purchase_request_id=pr.id, form_type=form_type, payload=payload, source_snapshot=_source_snapshot(pr), created_by_id=user.id)
        db.add(form)
    db.add(PostTenderFormEvent(form=form, actor_id=user.id, event="draft_saved", payload=payload))
    await db.commit()
    await db.refresh(form)
    return _serialize(form)


@router.post("/forms/{form_id}/submit")
async def submit_post_tender_form(form_id: int, body: dict | None = None, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    form = (await db.execute(select(PostTenderForm).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    pr = await _get_pr(form.purchase_request_id, db, user)
    if form.status not in {"draft", "rejected"}:
        raise HTTPException(status_code=409, detail="Only a draft or rejected form can be submitted")
    form.status = "pending_approval"
    form.submitted_at = datetime.utcnow()
    db.add(PostTenderFormEvent(form_id=form.id, actor_id=user.id, event="submitted", remarks=(body or {}).get("remarks")))
    await db.commit()
    return _serialize(form)


@router.post("/forms/{form_id}/approve")
async def approve_post_tender_form(form_id: int, body: dict | None = None, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    form = (await db.execute(select(PostTenderForm).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    pr = await _get_pr(form.purchase_request_id, db, user)
    await db.refresh(user, ["role"])
    group = user.role.group_key if user.role else None
    if group not in APPROVER_GROUPS:
        raise HTTPException(status_code=403, detail="Only configured approving authorities may approve post-tender forms")
    if form.status != "pending_approval":
        raise HTTPException(status_code=409, detail="Form is not awaiting approval")
    form.status = "approved"
    form.approved_by_id = user.id
    form.approved_at = datetime.utcnow()
    db.add(PostTenderFormEvent(form_id=form.id, actor_id=user.id, event="approved", remarks=(body or {}).get("remarks")))
    await db.commit()
    return _serialize(form)


@router.post("/forms/{form_id}/reject")
async def reject_post_tender_form(form_id: int, body: dict, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    form = (await db.execute(select(PostTenderForm).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    await _get_pr(form.purchase_request_id, db, user)
    await db.refresh(user, ["role"])
    if (user.role.group_key if user.role else None) not in APPROVER_GROUPS:
        raise HTTPException(status_code=403, detail="Only configured approving authorities may reject post-tender forms")
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail="Rejection reason is required")
    form.status = "rejected"
    form.rejection_reason = reason
    db.add(PostTenderFormEvent(form_id=form.id, actor_id=user.id, event="rejected", remarks=reason))
    await db.commit()
    return _serialize(form)


@router.post("/forms/{form_id}/apply")
async def apply_approved_decision(form_id: int, body: dict | None = None, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Apply only an already-approved decision, with safeguards around assets and bills.

    Drafting and approval are intentionally separate from this mutation. This keeps
    cancellation, waiver, and extension decisions auditable and prevents a form
    submission from changing accounting state by itself.
    """
    form = (await db.execute(select(PostTenderForm).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    pr = await _get_pr(form.purchase_request_id, db, user)
    if form.status != "approved":
        raise HTTPException(status_code=409, detail="Only an approved form can be applied")
    await db.refresh(user, ["role"])
    if (user.role.group_key if user.role else None) not in APPROVER_GROUPS:
        raise HTTPException(status_code=403, detail="Only configured approving authorities may apply decisions")
    if form.payload.get("applied_at"):
        raise HTTPException(status_code=409, detail="This approved decision has already been applied")

    if form.form_type == "tender_cancellation":
        if pr.current_status in {RequestStatus.PO_ISSUED, RequestStatus.COMPLETED}:
            raise HTTPException(status_code=409, detail="A tender cannot be cancelled after PO issue or completion")
        pr.current_status = RequestStatus.CANCELLED
        event = "tender_cancellation_applied"
    elif form.form_type == "po_cancellation":
        delivery = (await db.execute(select(Delivery).where(Delivery.po_id == pr.id).limit(1))).scalar_one_or_none()
        if delivery:
            raise HTTPException(status_code=409, detail="PO cancellation is blocked because delivery records already exist")
        bill = (await db.execute(select(BillPassing.id).where(BillPassing.purchase_request_id == pr.id).limit(1))).scalar_one_or_none()
        if bill is not None:
            raise HTTPException(status_code=409, detail="PO cancellation is blocked because bill-passing has started")
        pr.current_status = RequestStatus.CANCELLED
        event = "po_cancellation_applied"
    elif form.form_type in {"ld_waiver", "delivery_extension"}:
        event = "delivery_exception_applied"
    else:
        raise HTTPException(status_code=400, detail="This form has no direct apply action")

    payload = dict(form.payload or {})
    payload["applied_at"] = datetime.utcnow().isoformat()
    payload["applied_by_id"] = user.id
    form.payload = payload
    db.add(PostTenderFormEvent(form_id=form.id, actor_id=user.id, event=event, remarks=(body or {}).get("remarks")))
    db.add(PurchaseRequestHistory(purchase_request_id=pr.id, current_approver_id=user.id,
                                  status=event.replace("_", " ").title(),
                                  remarks=(body or {}).get("remarks") or f"Applied approved {form.form_type} decision",
                                  acted_at=datetime.utcnow()))
    await db.commit()
    return _serialize(form)
