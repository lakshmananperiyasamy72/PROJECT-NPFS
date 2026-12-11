from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
import io
import html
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
    PurchaseRequestItem,
    RequestStatus,
    TechnicalEvaluation,
    PRReferral,
)
from app.models.inventory import Delivery, DeliveryItem, Payment
from app.models.asset import Asset
from app.models.administrative_approval import AdministrativeApproval
from app.models.supporting_approval import SupportingApproval
from app.models.budget import PhaseManager
from app.services.budget_service import BudgetService
from app.routers.purchase_requests import (
    check_pr_access, check_pr_fy_closed, get_eligible_opinion_recipients,
    verify_no_active_referral, verify_current_user_group_for_pr,
)
from app.models.user import User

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
MONEY = Decimal("0.01")

FORM_PHASES = {
    "technical_evaluation_minutes": "Technical Evaluation",
    "technical_comparative": "Technical Evaluation",
    "techno_commercial_comparative": "Financial Sanction",
    "financial_comparative": "Financial Sanction",
    "financial_approval_single": "Financial Sanction",
    "financial_approval_two": "Financial Sanction",
    "negotiation_approval": "Financial Sanction",
    "tender_cancellation": "Tendering",
    "po_cancellation": "Financial Sanction",
    "ld_waiver": "Post-Purchase",
    "delivery_extension": "Post-Purchase",
}


def money(value: Any, field: str = "amount") -> Decimal:
    try:
        result = Decimal(str(value)).quantize(MONEY, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        raise HTTPException(status_code=422, detail=f"{field} must be a valid decimal amount")
    if result < 0:
        raise HTTPException(status_code=422, detail=f"{field} cannot be negative")
    return result


def _pr_file_nos(pr: PurchaseRequest) -> list[str]:
    file_nos: list[str] = []
    if "items" in pr.__dict__ and pr.items:
        for item in pr.items:
            if "budget_file" in item.__dict__ and item.budget_file and item.budget_file.file_no:
                if item.budget_file.file_no not in file_nos:
                    file_nos.append(item.budget_file.file_no)
    return file_nos


def _source_snapshot(pr: PurchaseRequest) -> dict:
    fd = pr.form_data or {}
    file_nos = _pr_file_nos(pr)
    aa = pr.__dict__.get("administrative_approval")
    return {
        "purchase_request_id": pr.id,
        "icr_number": pr.icr_number,
        "aa_number": aa.aa_number if aa else None,
        "file_no": file_nos[0] if file_nos else None,
        "budget_file_nos": file_nos,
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


def _actor_snapshot(user: User) -> dict:
    return {
        "frozen_actor_name": user.name,
        "frozen_designation": user.designation,
        "frozen_department": user.department.name if user.department else "Central Office",
        "frozen_signature_path": user.signature_path,
    }


async def _authorize_workflow_actor(pr: PurchaseRequest, user: User, db: AsyncSession, form_type: str, allow_submit: bool = False) -> None:
    """Use the configured PR workflow, never a global approver allow-list."""
    await db.refresh(user, ["role", "department"])
    if pr.flow:
        phase_res = await db.execute(select(PhaseManager).where(PhaseManager.id == pr.flow.phase_id))
        phase = phase_res.scalar_one_or_none()
        expected_phase = FORM_PHASES.get(form_type)
        if expected_phase and phase and phase.phase_name != expected_phase:
            raise HTTPException(status_code=403, detail=f"{form_type} is not available during {phase.phase_name}")
        await verify_current_user_group_for_pr(pr, user, db)
        if user.role and user.role.group_key == "hod":
            await db.refresh(pr, ["initiator"])
            if not pr.initiator or pr.initiator.department_id != user.department_id:
                raise HTTPException(status_code=403, detail="HOD approval is limited to the purchase indent department")
        return
    # Legacy records without a flow may be reviewed only by their own HOD.
    await db.refresh(pr, ["initiator"])
    if allow_submit and pr.initiator and user.id == pr.initiator_id:
        return
    if not user.role or user.role.group_key != "hod" or not pr.initiator or user.department_id != pr.initiator.department_id:
        raise HTTPException(status_code=403, detail="No configured workflow step exists for this post-tender action")


def _event(form: PostTenderForm, user: User, event: str, remarks: str | None = None, payload: dict | None = None) -> PostTenderFormEvent:
    return PostTenderFormEvent(form=form, actor_id=user.id, event=event, remarks=remarks,
                               payload=payload or {}, **_actor_snapshot(user))


async def _get_pr(pr_id: int, db: AsyncSession, user: User) -> PurchaseRequest:
    result = await db.execute(
        select(PurchaseRequest)
        .options(
            selectinload(PurchaseRequest.initiator),
            selectinload(PurchaseRequest.procurement),
            selectinload(PurchaseRequest.flow),
            selectinload(PurchaseRequest.items).selectinload(PurchaseRequestItem.budget_file),
            selectinload(PurchaseRequest.administrative_approval),
        )
        .where(PurchaseRequest.id == pr_id)
    )
    pr = result.scalar_one_or_none()
    if not pr:
        raise HTTPException(status_code=404, detail="Purchase request not found")
    await check_pr_access(pr, user, db)
    await check_pr_fy_closed(pr, db)
    return pr


async def _validate(form_type: str, payload: dict, pr: PurchaseRequest, db: AsyncSession, strict: bool = False) -> dict:
    if form_type not in FORM_TYPES:
        raise HTTPException(status_code=422, detail=f"Unsupported post-tender form: {form_type}")
    cleaned = dict(payload)
    bid_system = (payload.get("bid_system") or (pr.form_data or {}).get("bid_system") or "two_bid").lower()
    if bid_system not in {"single_bid", "two_bid"}:
        raise HTTPException(status_code=422, detail="bid_system must be single_bid or two_bid")
    cleaned["bid_system"] = bid_system

    def required(*keys: str) -> None:
        missing = [key for key in keys if payload.get(key) in (None, "", [], {})]
        if missing:
            raise HTTPException(status_code=422, detail=f"Mandatory field(s) missing: {', '.join(missing)}")

    committee = payload.get("committee") or {}
    if strict and form_type in {"technical_evaluation_minutes", "technical_comparative", "techno_commercial_comparative",
                                "financial_approval_single", "financial_approval_two"}:
        for key in ("venue", "date", "time"):
            if not committee.get(key):
                raise HTTPException(status_code=422, detail=f"Committee {key} is mandatory")
        if not committee.get("members"):
            raise HTTPException(status_code=422, detail="At least one committee member is mandatory")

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
        for vendor in vendors:
            if strict and vendor.get("qualified") is False and not (vendor.get("rejection_reason") or "").strip():
                raise HTTPException(status_code=422, detail="A rejection reason is mandatory for each disqualified bidder")
        if strict and not payload.get("conflict_declaration"):
            raise HTTPException(status_code=422, detail="Conflict-of-interest declaration is mandatory")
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
            vendor["gst_amount"] = str(money(vendor.get("gst_amount") or 0, "gst_amount"))
            vendor["total_quoted_amount"] = str((Decimal(vendor["quoted_amount"]) + Decimal(vendor["gst_amount"])).quantize(MONEY, rounding=ROUND_HALF_UP))
        ordered = sorted(vendors, key=lambda v: Decimal(v["quoted_amount"]))
        for index, vendor in enumerate(ordered, start=1):
            vendor["ranking"] = f"L{index}"
        cleaned["vendors"] = ordered

    if form_type == "techno_commercial_comparative":
        if bid_system != "single_bid":
            raise HTTPException(status_code=422, detail="Techno-commercial comparison is only valid for single-bid procurement")
        vendors = payload.get("vendors") or []
        if not vendors:
            raise HTTPException(status_code=422, detail="At least one bidder is required")
        eligible = [v for v in vendors if v.get("qualified") is True]
        if not eligible:
            raise HTTPException(status_code=422, detail="At least one technically eligible bidder is required")
        for vendor in eligible:
            vendor["quoted_amount"] = str(money(vendor.get("quoted_amount"), "quoted_amount"))
            vendor["gst_amount"] = str(money(vendor.get("gst_amount") or 0, "gst_amount"))
            vendor["total_quoted_amount"] = str((Decimal(vendor["quoted_amount"]) + Decimal(vendor["gst_amount"])).quantize(MONEY, rounding=ROUND_HALF_UP))
        eligible.sort(key=lambda v: Decimal(v["total_quoted_amount"]))
        for index, vendor in enumerate(eligible, start=1):
            vendor["ranking"] = f"L{index}"
        cleaned["vendors"] = vendors

    if strict and form_type in {"financial_approval_single", "financial_approval_two"}:
        required("recommended_vendor", "accepted_terms")
        if not isinstance(payload.get("items"), list) or not payload.get("items"):
            raise HTTPException(status_code=422, detail="At least one approved item is mandatory")
        total = Decimal("0")
        normalized_items = []
        for item in payload["items"]:
            if not item.get("name") or not item.get("quantity") or item.get("unit_price") is None:
                raise HTTPException(status_code=422, detail="Each approved item requires name, quantity, and unit price")
            quantity = int(item["quantity"])
            if quantity <= 0:
                raise HTTPException(status_code=422, detail="Item quantity must be positive")
            basic = (money(item["unit_price"], "unit_price") * quantity).quantize(MONEY, rounding=ROUND_HALF_UP)
            gst = money(item.get("gst_amount") or 0, "gst_amount")
            line_total = (basic + gst).quantize(MONEY, rounding=ROUND_HALF_UP)
            total += line_total
            normalized_items.append({**item, "quantity": quantity, "basic_cost": str(basic), "gst_amount": str(gst), "total_amount": str(line_total)})
        cleaned["items"] = normalized_items
        cleaned["final_amount"] = str(total.quantize(MONEY, rounding=ROUND_HALF_UP))

    if form_type == "financial_approval_single" and bid_system != "single_bid":
        raise HTTPException(status_code=422, detail="This form is only valid for the single-bid system")

    if form_type == "negotiation_approval":
        l1 = (payload.get("l1_vendor") or "").strip()
        if not l1 or payload.get("original_l1_price") is None or not (payload.get("reason") or "").strip():
            raise HTTPException(status_code=422, detail="L1 vendor, original L1 price, and negotiation reason are required")
        cleaned["original_l1_price"] = str(money(payload["original_l1_price"], "original_l1_price"))
        cleaned["negotiated_price"] = str(money(payload["negotiated_price"], "negotiated_price")) if payload.get("negotiated_price") is not None else None
        if cleaned["negotiated_price"] is not None and Decimal(cleaned["negotiated_price"]) > Decimal(cleaned["original_l1_price"]):
            raise HTTPException(status_code=422, detail="Negotiated price cannot exceed original L1 price")
        cleaned["original_bid_immutable"] = True

    if form_type in {"tender_cancellation", "po_cancellation"}:
        if not (payload.get("reason") or "").strip():
            raise HTTPException(status_code=422, detail="Cancellation reason is required")
        if form_type == "tender_cancellation" and payload.get("all_technically_ineligible") and not payload.get("technical_evaluation_form_id"):
            raise HTTPException(status_code=422, detail="Technical Evaluation Minutes are required when all bidders are technically ineligible")
        cleaned["budget_mutation"] = "blocked_until_approval"
        cleaned["reallocation_requested"] = bool(payload.get("reallocation_requested"))
        if strict and not payload.get("committee_recommendation"):
            raise HTTPException(status_code=422, detail="Committee recommendation is mandatory")

    if form_type in {"ld_waiver", "delivery_extension"}:
        if not (payload.get("reasons") or payload.get("reason") or "").strip():
            raise HTTPException(status_code=422, detail="Exception reasons are required")
        cleaned["original_delivery_terms_preserved"] = True
        cleaned["approved_extension_date"] = None
        cleaned["waiver_approved"] = False
        if strict:
            required("po_number", "supplier_name", "due_date")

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
        "approval_history": [
            {"id": event.id, "event": event.event, "remarks": event.remarks,
             "actor_name": event.frozen_actor_name, "designation": event.frozen_designation,
             "department": event.frozen_department, "signature_path": event.frozen_signature_path,
             "created_at": event.created_at.isoformat() if event.created_at else None}
            for event in (form.events or [])
        ],
    }


@router.get("/pr/{pr_id}/context")
async def post_tender_context(pr_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    pr = await _get_pr(pr_id, db, user)
    forms = (await db.execute(select(PostTenderForm).options(selectinload(PostTenderForm.events)).where(PostTenderForm.purchase_request_id == pr.id).order_by(PostTenderForm.created_at))).scalars().all()
    documents = (await db.execute(select(Document).where(Document.purchase_request_id == pr.id))).scalars().all()
    aa_documents = []
    if pr.administrative_approval_id:
        aa = (await db.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == pr.administrative_approval_id))).scalar_one_or_none()
        if aa:
            aa_documents.append({"title": "Administrative Approval", "reference": aa.aa_number or f"AA-{aa.id}", "date": aa.approved_at.isoformat() if aa.approved_at else None, "approval_status": aa.status, "view": f"/api/administrative-approvals/{aa.id}/pdf", "download": f"/api/administrative-approvals/{aa.id}/pdf"})
        supporting = (await db.execute(select(SupportingApproval).where(SupportingApproval.aa_id == pr.administrative_approval_id))).scalars().all()
        aa_documents.extend({"title": f"Supporting Approval: {item.form_type}", "reference": f"SA-{item.id}", "date": item.updated_at.isoformat() if item.updated_at else None, "approval_status": item.status, "view": f"/supporting-approvals/{item.id}/pdf", "download": f"/supporting-approvals/{item.id}/pdf"} for item in supporting)
    index = []
    for number, document in enumerate(documents, start=1):
        index.append({"serial_number": number, "title": document.doc_key, "reference": document.doc_value.get("original_name") if document.doc_value else None,
                      "date": document.updated_at.isoformat() if document.updated_at else None, "approval_status": "available",
                      "view": document.doc_value.get("path") if document.doc_value else None, "download": document.doc_value.get("path") if document.doc_value else None})
    for form in forms:
        index.append({"serial_number": len(index) + 1, "title": form.form_type, "reference": f"PT-{form.id:06d}-v{form.version}",
                      "date": form.approved_at.isoformat() if form.approved_at else (form.created_at.isoformat() if form.created_at else None),
                      "approval_status": form.status, "view": f"/api/post-tender/forms/{form.id}", "download": None})
    for item in aa_documents:
        item["serial_number"] = len(index) + 1
        index.append(item)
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
    form = (await db.execute(select(PostTenderForm).options(selectinload(PostTenderForm.events)).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    await _get_pr(form.purchase_request_id, db, user)
    return _serialize(form)


def _form_html(form: PostTenderForm) -> str:
    title = form.form_type.replace("_", " ").title()
    rows = []
    for key, value in (form.payload or {}).items():
        rendered = html.escape(str(value))
        rows.append(f"<tr><th>{html.escape(key.replace('_', ' ').title())}</th><td>{rendered}</td></tr>")
    history = "".join(f"<tr><td>{html.escape(e.frozen_actor_name or '')}</td><td>{html.escape(e.event)}</td><td>{html.escape(e.remarks or '')}</td><td>{e.created_at or ''}</td></tr>" for e in (form.events or []))
    return f"""<!doctype html><html><head><meta charset='utf-8'><style>
    body{{font-family:Arial,sans-serif;color:#172033;margin:32px}}h1{{color:#1a3a6b;font-size:20px}}table{{border-collapse:collapse;width:100%;margin:12px 0}}th,td{{border:1px solid #cbd5e1;padding:7px;text-align:left;vertical-align:top}}th{{width:28%;background:#eff6ff}}.small{{font-size:11px;color:#475569}}
    </style></head><body><h1>NIT Tiruchirappalli — {html.escape(title)}</h1>
    <p class='small'>Form PT-{form.id:06d}, version {form.version}, status {html.escape(form.status)}</p>
    <h2>Institutional Form Data</h2><table>{''.join(rows)}</table>
    <h2>Approval History</h2><table><tr><th>Actor</th><th>Event</th><th>Remarks</th><th>Date</th></tr>{history}</table>
    </body></html>"""


@router.get("/forms/{form_id}/preview", response_class=HTMLResponse)
async def preview_post_tender_form(form_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    form = (await db.execute(select(PostTenderForm).options(selectinload(PostTenderForm.events)).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    await _get_pr(form.purchase_request_id, db, user)
    return HTMLResponse(_form_html(form))


@router.get("/forms/{form_id}/pdf")
async def download_post_tender_form_pdf(form_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    form = (await db.execute(select(PostTenderForm).options(selectinload(PostTenderForm.events)).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    await _get_pr(form.purchase_request_id, db, user)
    try:
        from weasyprint import HTML
        pdf = HTML(string=_form_html(form)).write_pdf()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"PDF generation unavailable: {exc}")
    return StreamingResponse(io.BytesIO(pdf), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="post_tender_{form.id}_v{form.version}.pdf"'})


@router.post("/forms/{form_id}/seek-opinion")
async def seek_opinion(form_id: int, body: dict, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Create a consultation using the existing PR referral eligibility rules."""
    form = (await db.execute(select(PostTenderForm).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    pr = await _get_pr(form.purchase_request_id, db, user)
    await _authorize_workflow_actor(pr, user, db, form.form_type, allow_submit=True)
    query = (body.get("query") or "").strip()
    referred_to_id = body.get("referred_to_id")
    if not query or not referred_to_id:
        raise HTTPException(status_code=422, detail="Opinion recipient and query are mandatory")
    if int(referred_to_id) == user.id:
        raise HTTPException(status_code=422, detail="You cannot seek an opinion from yourself")
    await verify_no_active_referral(pr.id, db)
    eligible = await get_eligible_opinion_recipients(pr.id, user.id, db)
    if int(referred_to_id) not in {row["user_id"] for row in eligible}:
        raise HTTPException(status_code=403, detail="Selected recipient is not eligible under the existing referral rules")
    target = (await db.execute(select(User).where(User.id == int(referred_to_id)))).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Opinion recipient not found")
    referral = PRReferral(purchase_request_id=pr.id, referred_by_id=user.id, referred_to_id=target.id, query=query, status="pending")
    db.add(referral)
    db.add(_event(form, user, "opinion_requested", remarks=f"Opinion requested from {target.name}: {query}"))
    await db.commit()
    return {"message": "Opinion requested", "referral_id": referral.id}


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
    db.add(_event(form, user, "draft_saved", payload=payload))
    await db.commit()
    await db.refresh(form)
    await db.refresh(form, ["events"])
    return _serialize(form)


@router.post("/forms/{form_id}/submit")
async def submit_post_tender_form(form_id: int, body: dict | None = None, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    form = (await db.execute(select(PostTenderForm).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    pr = await _get_pr(form.purchase_request_id, db, user)
    if form.status not in {"draft", "rejected"}:
        raise HTTPException(status_code=409, detail="Only a draft or rejected form can be submitted")
    await _authorize_workflow_actor(pr, user, db, form.form_type, allow_submit=True)
    form.payload = await _validate(form.form_type, form.payload or {}, pr, db, strict=True)
    form.status = "pending_approval"
    form.submitted_at = datetime.utcnow()
    db.add(_event(form, user, "submitted", remarks=(body or {}).get("remarks")))
    await db.commit()
    await db.refresh(form, ["events"])
    return _serialize(form)


@router.post("/forms/{form_id}/approve")
async def approve_post_tender_form(form_id: int, body: dict | None = None, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    form = (await db.execute(select(PostTenderForm).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    pr = await _get_pr(form.purchase_request_id, db, user)
    if form.status != "pending_approval":
        raise HTTPException(status_code=409, detail="Form is not awaiting approval")
    await _authorize_workflow_actor(pr, user, db, form.form_type)
    form.status = "approved"
    form.approved_by_id = user.id
    form.approved_at = datetime.utcnow()
    db.add(_event(form, user, "approved", remarks=(body or {}).get("remarks")))
    await db.commit()
    await db.refresh(form, ["events"])
    return _serialize(form)


@router.post("/forms/{form_id}/reject")
async def reject_post_tender_form(form_id: int, body: dict, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    form = (await db.execute(select(PostTenderForm).where(PostTenderForm.id == form_id))).scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Post-tender form not found")
    pr = await _get_pr(form.purchase_request_id, db, user)
    await _authorize_workflow_actor(pr, user, db, form.form_type)
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail="Rejection reason is required")
    form.status = "rejected"
    form.rejection_reason = reason
    db.add(_event(form, user, "rejected", remarks=reason))
    await db.commit()
    await db.refresh(form, ["events"])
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
    await _authorize_workflow_actor(pr, user, db, form.form_type)
    if form.payload.get("applied_at"):
        raise HTTPException(status_code=409, detail="This approved decision has already been applied")

    budget_event = None
    if form.form_type == "tender_cancellation":
        if pr.current_status in {RequestStatus.PO_ISSUED, RequestStatus.COMPLETED}:
            raise HTTPException(status_code=409, detail="A tender cannot be cancelled after PO issue or completion")
        pr.current_status = RequestStatus.CANCELLED
        event = "tender_cancellation_applied"
        budget_event = "budget_unlocked"
    elif form.form_type == "po_cancellation":
        delivery = (await db.execute(select(Delivery).where(Delivery.po_id == pr.id).limit(1))).scalar_one_or_none()
        if delivery:
            raise HTTPException(status_code=409, detail="PO cancellation is blocked because partial or complete delivery records exist")
        bill = (await db.execute(select(BillPassing.id).where(BillPassing.purchase_request_id == pr.id).limit(1))).scalar_one_or_none()
        if bill is not None:
            raise HTTPException(status_code=409, detail="PO cancellation is blocked because bill-passing has started")
        asset = (await db.execute(select(Asset.id).join(DeliveryItem, Asset.delivery_item_id == DeliveryItem.id).join(Delivery, DeliveryItem.delivery_id == Delivery.id).where(Delivery.po_id == pr.id).limit(1))).scalar_one_or_none()
        if asset is not None:
            raise HTTPException(status_code=409, detail="PO cancellation is blocked because an asset is already registered")
        paid = (await db.execute(select(Payment.id).join(Delivery, Payment.delivery_id == Delivery.id).where(Delivery.po_id == pr.id, Payment.status == "paid").limit(1))).scalar_one_or_none()
        if paid is not None:
            raise HTTPException(status_code=409, detail="PO cancellation is blocked because a payment is settled")
        pr.current_status = RequestStatus.CANCELLED
        event = "po_cancellation_applied"
        budget_event = "budget_deduction_reversed"
    elif form.form_type in {"ld_waiver", "delivery_extension"}:
        event = "delivery_exception_applied"
    else:
        raise HTTPException(status_code=400, detail="This form has no direct apply action")

    existing_budget_event = None
    if budget_event:
        existing_budget_event = (await db.execute(select(PostTenderFormEvent.id).where(PostTenderFormEvent.form_id == form.id, PostTenderFormEvent.event == budget_event).limit(1))).scalar_one_or_none()
    if budget_event and not existing_budget_event:
        budget = BudgetService(db)
        if form.form_type == "tender_cancellation":
            await budget.unlock_amount(pr)
        else:
            await budget.reverse_deducted_amount(pr)
        db.add(_event(form, user, budget_event, remarks="Budget accounting mutation completed once"))

    payload = dict(form.payload or {})
    payload["applied_at"] = datetime.utcnow().isoformat()
    payload["applied_by_id"] = user.id
    form.payload = payload
    db.add(_event(form, user, event, remarks=(body or {}).get("remarks")))
    db.add(PurchaseRequestHistory(purchase_request_id=pr.id, current_approver_id=user.id,
                                  status=event.replace("_", " ").title(),
                                  remarks=(body or {}).get("remarks") or f"Applied approved {form.form_type} decision",
                                  acted_at=datetime.utcnow()))
    await db.commit()
    await db.refresh(form, ["events"])
    return _serialize(form)
