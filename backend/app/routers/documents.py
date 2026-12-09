from __future__ import annotations

import mimetypes
import os
from pathlib import Path, PurePosixPath
from typing import Optional
from urllib.parse import quote, unquote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.administrative_approval import (
    AdministrativeApproval,
    AdministrativeApprovalHistory,
    AdministrativeApprovalNominee,
)
from app.models.asset import Asset, InstallationRecord
from app.models.budget import BudgetMaster
from app.models.inventory import (
    Delivery,
    DeliveryItem,
    DeptAssetLog,
    DeliveryStatus,
    StoresAssetLog,
)
from app.models.purchase_request import (
    Document,
    PRReferral,
    PurchaseRequest,
    PurchaseRequestAssignment,
    PurchaseRequestHistory,
    PurchaseRequestItem,
)
from app.models.user import User

router = APIRouter(prefix="/api/documents", tags=["documents"])

_AA_PATH_COLUMNS = (
    AdministrativeApproval.attachment_path,
    AdministrativeApproval.basis_of_estimation_path,
    AdministrativeApproval.gem_non_availability_path,
    AdministrativeApproval.authority_approval_path,
    AdministrativeApproval.pac_dept_cert_path,
    AdministrativeApproval.pac_vendor_cert_path,
)
_CROSS_DEPARTMENT_GROUPS = {
    "admin",
    "director",
    "dean",
    "dean_pd",
    "dean_approver",
    "apex_approver",
    "verifier_sp",
    "verifier_da",
    "verifier_general",
}
_CROSS_DEPARTMENT_VALUES = {
    "superintendent",
    "consultant_sp",
    "assistant_registrar",
    "deputy_registrar",
    "dealing_assistant",
    "adpd",
}


def _normalize_path(value: str) -> str:
    value = unquote(value.strip())
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc:
        value = parsed.path
    value = value.replace("\\", "/")
    for prefix in ("/static/uploads/", "static/uploads/", "/storage/", "storage/"):
        if value.startswith(prefix):
            value = value[len(prefix):]
            break
    if value.startswith("/") or "\x00" in value:
        raise HTTPException(status_code=400, detail="Invalid document path.")
    parts = value.split("/")
    if not value or any(part in ("", ".", "..") for part in parts) or ":" in parts[0]:
        raise HTTPException(status_code=400, detail="Invalid document path.")
    return str(PurePosixPath(*parts))


def _stored_path(column):
    normalized = func.replace(column, "\\", "/")
    normalized = func.replace(normalized, "/static/uploads/", "")
    normalized = func.replace(normalized, "static/uploads/", "")
    normalized = func.replace(normalized, "/storage/", "")
    normalized = func.replace(normalized, "storage/", "")
    return func.ltrim(normalized, "/")


def _path_condition(columns, path: str):
    return or_(*(_stored_path(column) == path for column in columns))


def _safe_file_path(relative_path: str) -> str:
    storage_root = os.path.realpath(settings.STORAGE_PATH)
    file_path = os.path.realpath(os.path.join(storage_root, *PurePosixPath(relative_path).parts))
    if os.path.commonpath((storage_root, file_path)) != storage_root:
        raise HTTPException(status_code=400, detail="Invalid document path.")
    if not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="Document is missing or unavailable.")
    return file_path


async def _authorize_pr(pr_id: int, db: AsyncSession, user: User) -> None:
    result = await db.execute(select(PurchaseRequest).where(PurchaseRequest.id == pr_id))
    pr = result.scalar_one_or_none()
    if not pr:
        raise HTTPException(status_code=404, detail="Purchase request not found.")
    from app.routers.purchase_requests import check_pr_access

    await check_pr_access(pr, user, db)


async def _authorize_aa(aa_id: int, db: AsyncSession, user: User) -> None:
    result = await db.execute(
        select(AdministrativeApproval)
        .options(selectinload(AdministrativeApproval.pi))
        .where(AdministrativeApproval.id == aa_id)
    )
    aa = result.scalar_one_or_none()
    if not aa:
        raise HTTPException(status_code=404, detail="Administrative approval not found.")
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    if group_key == "faculty":
        nominee_result = await db.execute(
            select(AdministrativeApprovalNominee.id).where(
                and_(
                    AdministrativeApprovalNominee.approval_id == aa_id,
                    AdministrativeApprovalNominee.nominee_id == user.id,
                )
            )
        )
        if aa.pi_id != user.id and nominee_result.scalar_one_or_none() is None:
            raise HTTPException(status_code=403, detail="Access denied.")
    elif group_key == "hod" and aa.pi.department_id != user.department_id:
        raise HTTPException(status_code=403, detail="Access denied.")


async def _authorize_budget(budget_id: int, db: AsyncSession, user: User) -> None:
    result = await db.execute(select(BudgetMaster).where(BudgetMaster.id == budget_id))
    budget = result.scalar_one_or_none()
    if not budget:
        raise HTTPException(status_code=404, detail="Budget allocation not found.")
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    if group_key == "hod":
        if budget.department_id != user.department_id:
            raise HTTPException(status_code=403, detail="Access denied.")
    elif group_key == "faculty":
        if budget.department_id != user.department_id:
            raise HTTPException(status_code=403, detail="Access denied.")
        if budget.allocated_initiator_id != user.id:
            history_exists = (
                select(PurchaseRequestHistory.id)
                .where(
                    and_(
                        PurchaseRequestHistory.purchase_request_id == PurchaseRequest.id,
                        PurchaseRequestHistory.current_approver_id == user.id,
                    )
                )
                .exists()
            )
            result = await db.execute(
                select(PurchaseRequest.id)
                .join(PurchaseRequestItem, PurchaseRequestItem.purchase_request_id == PurchaseRequest.id)
                .where(
                    and_(
                        PurchaseRequestItem.budget_file_id == budget_id,
                        or_(PurchaseRequest.initiator_id == user.id, history_exists),
                    )
                )
                .limit(1)
            )
            if result.scalar_one_or_none() is None:
                raise HTTPException(status_code=403, detail="Access denied.")


async def _authorize_delivery(delivery_id: int, db: AsyncSession, user: User) -> None:
    result = await db.execute(
        select(Delivery)
        .options(selectinload(Delivery.purchase_request))
        .where(Delivery.id == delivery_id)
    )
    delivery = result.scalar_one_or_none()
    if not delivery:
        raise HTTPException(status_code=404, detail="Delivery not found.")
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    role_value = user.role.value if user.role else None
    allowed = _CROSS_DEPARTMENT_GROUPS | {"hod", "faculty"}
    if group_key not in allowed and role_value not in _CROSS_DEPARTMENT_VALUES:
        raise HTTPException(status_code=403, detail="Insufficient permissions.")
    if group_key == "faculty":
        if not delivery.purchase_request or delivery.purchase_request.initiator_id != user.id:
            raise HTTPException(status_code=403, detail="Access denied.")
    elif group_key == "hod":
        if delivery.department_id != user.department_id or delivery.status == DeliveryStatus.PENDING:
            raise HTTPException(status_code=403, detail="Access denied.")
    elif group_key in ("verifier_sp", "verifier_da") and delivery.status == DeliveryStatus.PENDING:
        raise HTTPException(status_code=403, detail="Access denied.")


async def _authorize_asset(asset_id: int, db: AsyncSession, user: User) -> None:
    result = await db.execute(select(Asset).where(Asset.id == asset_id))
    asset = result.scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found.")
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    role_value = user.role.value if user.role else None
    allowed = _CROSS_DEPARTMENT_GROUPS | {"hod", "faculty"}
    if group_key not in allowed and role_value not in _CROSS_DEPARTMENT_VALUES:
        raise HTTPException(status_code=403, detail="Insufficient permissions.")
    if group_key in ("hod", "faculty") and asset.department_id != user.department_id:
        raise HTTPException(status_code=403, detail="Access denied.")


async def _authorize_signature(user_id: int, db: AsyncSession, user: User) -> bool:
    await db.refresh(user, ["role"])
    if user.id == user_id or (user.role and user.role.group_key == "admin"):
        return True

    pr_ids = await db.execute(
        select(PurchaseRequest.id).where(
            or_(
                PurchaseRequest.initiator_id == user_id,
                PurchaseRequest.nominee_id == user_id,
                PurchaseRequest.faculty1_id == user_id,
                PurchaseRequest.faculty2_id == user_id,
                PurchaseRequest.faculty3_id == user_id,
                PurchaseRequest.id.in_(
                    select(PurchaseRequestHistory.purchase_request_id).where(
                        PurchaseRequestHistory.current_approver_id == user_id
                    )
                ),
                PurchaseRequest.id.in_(
                    select(PurchaseRequestAssignment.purchase_request_id).where(
                        or_(
                            PurchaseRequestAssignment.assigned_by_id == user_id,
                            PurchaseRequestAssignment.assigned_da_id == user_id,
                        )
                    )
                ),
            )
        )
    )
    for pr_id in pr_ids.scalars().all():
        try:
            await _authorize_pr(pr_id, db, user)
            return True
        except HTTPException as exc:
            if exc.status_code != 403:
                raise

    aa_ids = await db.execute(
        select(AdministrativeApproval.id).where(
            or_(
                AdministrativeApproval.pi_id == user_id,
                AdministrativeApproval.id.in_(
                    select(AdministrativeApprovalHistory.approval_id).where(
                        AdministrativeApprovalHistory.approver_id == user_id
                    )
                ),
                AdministrativeApproval.id.in_(
                    select(AdministrativeApprovalNominee.approval_id).where(
                        AdministrativeApprovalNominee.nominee_id == user_id
                    )
                ),
            )
        )
    )
    for aa_id in aa_ids.scalars().all():
        try:
            await _authorize_aa(aa_id, db, user)
            return True
        except HTTPException as exc:
            if exc.status_code != 403:
                raise

    delivery_ids = await db.execute(
        select(Delivery.id)
        .join(Delivery.purchase_request)
        .outerjoin(DeliveryItem, DeliveryItem.delivery_id == Delivery.id)
        .outerjoin(DeptAssetLog, DeptAssetLog.delivery_item_id == DeliveryItem.id)
        .outerjoin(StoresAssetLog, StoresAssetLog.delivery_item_id == DeliveryItem.id)
        .where(
            or_(
                PurchaseRequest.initiator_id == user_id,
                DeptAssetLog.logged_by_id == user_id,
                StoresAssetLog.logged_by_id == user_id,
                StoresAssetLog.approved_by_id == user_id,
            )
        )
        .distinct()
    )
    for delivery_id in delivery_ids.scalars().all():
        try:
            await _authorize_delivery(delivery_id, db, user)
            return True
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
    return False


async def _authorize_reference(kind: str, record_id: int, db: AsyncSession, user: User) -> bool:
    try:
        if kind == "pr":
            await _authorize_pr(record_id, db, user)
        elif kind == "aa":
            await _authorize_aa(record_id, db, user)
        elif kind == "budget":
            await _authorize_budget(record_id, db, user)
        elif kind == "delivery":
            await _authorize_delivery(record_id, db, user)
        elif kind == "asset":
            await _authorize_asset(record_id, db, user)
        elif kind == "signature":
            return await _authorize_signature(record_id, db, user)
        return True
    except HTTPException as exc:
        if exc.status_code == 403:
            return False
        raise


@router.get("/file")
async def get_document_file(
    path: str = Query(..., min_length=1, max_length=1024),
    disposition: str = Query("inline"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if disposition not in ("inline", "attachment"):
        raise HTTPException(status_code=400, detail="Invalid document disposition.")
    relative_path = _normalize_path(path)
    references: list[tuple[str, int, Optional[str]]] = []

    doc_path = Document.doc_value["path"].as_string()
    result = await db.execute(
        select(Document).where(_stored_path(doc_path) == relative_path)
    )
    for doc in result.scalars().all():
        references.append(
            ("pr", doc.purchase_request_id, doc.doc_value.get("original_name"))
        )

    for row in (await db.execute(
        select(AdministrativeApproval.id).where(_path_condition(_AA_PATH_COLUMNS, relative_path))
    )).scalars().all():
        references.append(("aa", row, None))

    result = await db.execute(
        select(BudgetMaster.id).where(
            _stored_path(BudgetMaster.attachment_path) == relative_path
        )
    )
    references.extend(("budget", row, None) for row in result.scalars().all())

    result = await db.execute(
        select(PurchaseRequestHistory.purchase_request_id).where(
            _stored_path(PurchaseRequestHistory.frozen_signature_path) == relative_path
        )
    )
    references.extend(("pr", row, None) for row in result.scalars().all())

    result = await db.execute(
        select(PRReferral.purchase_request_id).where(
            _path_condition(
                (PRReferral.query_document_path, PRReferral.response_document_path),
                relative_path,
            )
        )
    )
    references.extend(("pr", row, None) for row in result.scalars().all())

    result = await db.execute(
        select(Delivery.id).where(
            _path_condition((Delivery.invoice_pdf_path, Delivery.challan_pdf_path), relative_path)
        )
    )
    references.extend(("delivery", row, None) for row in result.scalars().all())

    result = await db.execute(
        select(InstallationRecord.asset_id).where(
            _stored_path(InstallationRecord.certificate_path) == relative_path
        )
    )
    references.extend(("asset", row, None) for row in result.scalars().all())

    result = await db.execute(
        select(Asset.id).where(_stored_path(Asset.qr_code_url) == relative_path)
    )
    references.extend(("asset", row, None) for row in result.scalars().all())

    result = await db.execute(
        select(User.id).where(_stored_path(User.signature_path) == relative_path)
    )
    references.extend(("signature", row, None) for row in result.scalars().all())

    filename = Path(relative_path).name
    is_authorized = False
    found_reference = bool(references)
    for kind, record_id, original_name in references:
        if await _authorize_reference(kind, record_id, db, user):
            is_authorized = True
            if original_name:
                filename = original_name
            break
    if not found_reference:
        raise HTTPException(status_code=404, detail="Document is not associated with an accessible record.")
    if not is_authorized:
        raise HTTPException(status_code=403, detail="You are not authorized to access this document.")

    file_path = _safe_file_path(relative_path)
    media_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    if media_type not in ("application/pdf", "image/png", "image/jpeg"):
        disposition = "attachment"
    encoded_filename = quote(filename, safe="")
    fallback_filename = filename.encode("ascii", "ignore").decode("ascii").replace('"', "")
    return FileResponse(
        file_path,
        media_type=media_type,
        headers={
            "Content-Disposition": f'{disposition}; filename="{fallback_filename}"; filename*=UTF-8\'\'{encoded_filename}',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
