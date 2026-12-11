from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from sqlalchemy.orm import selectinload
from typing import Optional

from app.core.database import get_db
from app.core.deps import get_current_user, require_own_department
from app.models.user import User, RoleManager, Department
from app.models.budget import BudgetMaster, BudgetReallocation, FinancialYear, ProcurementManager
from app.services.demo_filter import synthetic_budget_exclusion_clause
from app.services.file_number_service import normalize_fund_token
from app.services.fund_ownership import (
    authority_key,
    authorized_fund_names,
    fund_name_matches,
    registrar_can_access_budget,
)

router = APIRouter(prefix="/api/budget", tags=["budget"])


async def require_dean_budget(user: User = Depends(get_current_user)) -> User:
    """Restrict reallocation to the distinct Dean Budget authority."""
    if not user.is_active or not user.is_approved:
        raise HTTPException(status_code=403, detail="Your account is not active or approved.")
    if authority_key(user) != "dean_budget":
        raise HTTPException(status_code=403, detail="Only authorized Dean Budget users can perform budget re-allocation.")
    return user


class ReallocationItemInput(BaseModel):
    budget_file_id: int
    proposed_amount: Optional[float] = None
    revised_file_no: Optional[str] = None
    remarks: Optional[str] = None


class ReallocationRequest(BaseModel):
    target_financial_year_id: Optional[int] = None
    items: list[ReallocationItemInput] = []


@router.get("/financial-years")
async def get_financial_years(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    result = await db.execute(select(FinancialYear).order_by(FinancialYear.start_date.desc()))
    return [{"id": fy.id, "label": fy.label, "is_active": fy.is_active} for fy in result.scalars()]


@router.get("/procurement-methods")
async def get_procurement_methods(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    result = await db.execute(select(ProcurementManager))
    return [{"id": p.id, "name": p.name, "description": p.description, "form_schema": p.form_schema, "max_amount": p.max_amount} for p in result.scalars()]


@router.get("/files")
async def get_budget_files(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Budget files selectable for PR creation. Scoped to user's department."""
    fy_result = await db.execute(
        select(FinancialYear).where(FinancialYear.is_active == True)
    )
    fy = fy_result.scalar_one_or_none()
    if not fy:
        return []

    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    role_val = (user.role.value or "").strip().lower() if user.role else ""

    from sqlalchemy import not_

    filters = [
        BudgetMaster.financial_year_id == fy.id,
        not_(BudgetMaster.file_no.ilike("TEMP%"))
    ]
    demo_clause = synthetic_budget_exclusion_clause()
    if demo_clause is not None:
        filters.append(demo_clause)
    
    if group_key in ("hod", "faculty") and user.department_id:
        filters.append(BudgetMaster.department_id == user.department_id)

    if role_val == "superintendent":
        filters.append(
            BudgetMaster.department.has(Department.unit_type == "administrative")
        )
    elif role_val == "dealing_assistant" or group_key == "verifier_da":
        filters.append(BudgetMaster.allocated_initiator_id == user.id)

    if group_key == "faculty":
        from sqlalchemy import exists, or_
        from app.models.purchase_request import PurchaseRequestItem, PurchaseRequest, PurchaseRequestHistory
        
        pr_budget_exists = exists().where(
            and_(
                PurchaseRequestItem.budget_file_id == BudgetMaster.id,
                PurchaseRequestItem.purchase_request_id == PurchaseRequest.id,
                or_(
                    PurchaseRequest.initiator_id == user.id,
                    exists().where(
                        and_(
                            PurchaseRequestHistory.purchase_request_id == PurchaseRequest.id,
                            PurchaseRequestHistory.current_approver_id == user.id
                        )
                    )
                )
            )
        )
        filters.append(
            or_(
                BudgetMaster.allocated_initiator_id == user.id,
                pr_budget_exists
            )
        )

    query = (
        select(BudgetMaster)
        .options(
            selectinload(BudgetMaster.allocated_initiator),
            selectinload(BudgetMaster.department).selectinload(Department.expert1),
            selectinload(BudgetMaster.department).selectinload(Department.expert2),
            selectinload(BudgetMaster.department).selectinload(Department.director_faculty),
            selectinload(BudgetMaster.expert1),
            selectinload(BudgetMaster.expert2),
            selectinload(BudgetMaster.director_faculty),
            selectinload(BudgetMaster.financial_year)
        )
        .where(and_(*filters))
    )
    result = await db.execute(query)
    entries = result.scalars().all()

    key = authority_key(user)
    if key:
        owned_funds = await authorized_fund_names(db, user, "can_allocate")
        entries = [
            b for b in entries
            if any(fund_name_matches(name, b.source_of_fund) for name in owned_funds)
            and (key != "registrar" or registrar_can_access_budget(b))
        ]

    # Fetch one HOD per department for committee display
    dept_ids = list({b.department_id for b in entries if b.department_id})
    hod_map: dict = {}
    if dept_ids:
        hod_res = await db.execute(
            select(User)
            .join(RoleManager, User.role_id == RoleManager.id)
            .where(and_(User.department_id.in_(dept_ids), RoleManager.group_key == "hod"))
        )
        for hod_user in hod_res.scalars().all():
            if hod_user.department_id not in hod_map:
                hod_map[hod_user.department_id] = hod_user.name

    return [
        {
            "id": b.id, "item_name": b.item_name, "category": b.category,
            "file_no": b.file_no,
            "total_cost": b.total_allocation,
            "total_allocation": b.total_allocation,
            "committed_amount": b.committed_amount if b.committed_amount is not None else 0.0,
            "utilized_amount": b.utilized_amount if b.utilized_amount is not None else 0.0,
            "available_amount": b.total_allocation - (b.committed_amount or 0.0) - (b.utilized_amount or 0.0),
            "available_balance": b.total_allocation - (b.committed_amount or 0.0) - (b.utilized_amount or 0.0),
            "unit_cost": b.unit_cost, "quantity": b.quantity,
            "remarks": b.remarks,
            "allocated_initiator_id": b.allocated_initiator_id,
            "allocated_initiator": {
                "id": b.allocated_initiator.id,
                "name": b.allocated_initiator.name,
                "email": b.allocated_initiator.email
            } if b.allocated_initiator else None,
            "project_code": b.project_code,
            "principal_investigator": b.principal_investigator,
            "project_due_date": b.project_due_date.isoformat() if b.project_due_date else None,
            "source_of_fund": b.source_of_fund,
            "fund_code": normalize_fund_token(b.source_of_fund),
            "purchase_classification": b.purchase_classification,
            "hod_name": hod_map.get(b.department_id),
            "expert1_id": b.expert1_id or (b.department.expert1_id if b.department else None),
            "expert1_name": b.expert1.name if b.expert1 else (b.department.expert1.name if b.department and b.department.expert1 else None),
            "expert2_id": b.expert2_id or (b.department.expert2_id if b.department else None),
            "expert2_name": b.expert2.name if b.expert2 else (b.department.expert2.name if b.department and b.department.expert2 else None),
            "director_faculty_id": b.director_faculty_id or (b.department.director_faculty_id if b.department else None),
            "director_faculty_name": b.director_faculty.name if b.director_faculty else (b.department.director_faculty.name if b.department and b.department.director_faculty else None),
            "department": b.department.name if b.department else None,
            "department_short_code": b.department.short_code if b.department else None,
            "department_unit_type": getattr(b.department, "unit_type", "academic") if b.department else "academic",
            "financial_year": b.financial_year.label if b.financial_year else None,
            "attachment_path": b.attachment_path,
            "attachment_url": f"/static/uploads/{b.attachment_path}" if b.attachment_path else None,
        }
        for b in entries
    ]


@router.get("/department-faculty")
async def department_faculty(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Faculty in the same department (for PR nominee selection)."""
    if not user.department_id:
        return []
    result = await db.execute(
        select(User)
        .join(RoleManager, User.role_id == RoleManager.id)
        .where(
            and_(User.department_id == user.department_id, RoleManager.group_key == "faculty", User.id != user.id)
        )
        .order_by(User.name)
    )
    return [{"id": u.id, "name": u.name, "email": u.email} for u in result.scalars().all()]


@router.get("/overview")
async def budget_overview(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Department budget overview: total, locked, deducted, available."""
    fy_result = await db.execute(
        select(FinancialYear).where(FinancialYear.is_active == True)
    )
    fy = fy_result.scalar_one_or_none()
    if not fy:
        return {
            "total": 0, "locked": 0, "deducted": 0, "available": 0,
            "total_allocation": 0, "committed_amount": 0, "utilized_amount": 0, "available_balance": 0
        }

    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None

    filters = [
        BudgetMaster.financial_year_id == fy.id
    ]
    demo_clause = synthetic_budget_exclusion_clause()
    if demo_clause is not None:
        filters.append(demo_clause)
    
    if group_key in ("hod", "faculty") and user.department_id:
        filters.append(BudgetMaster.department_id == user.department_id)

    if group_key == "faculty":
        from sqlalchemy import exists, or_
        from app.models.purchase_request import PurchaseRequestItem, PurchaseRequest, PurchaseRequestHistory
        
        pr_budget_exists = exists().where(
            and_(
                PurchaseRequestItem.budget_file_id == BudgetMaster.id,
                PurchaseRequestItem.purchase_request_id == PurchaseRequest.id,
                or_(
                    PurchaseRequest.initiator_id == user.id,
                    exists().where(
                        and_(
                            PurchaseRequestHistory.purchase_request_id == PurchaseRequest.id,
                            PurchaseRequestHistory.current_approver_id == user.id
                        )
                    )
                )
            )
        )
        filters.append(
            or_(
                BudgetMaster.allocated_initiator_id == user.id,
                pr_budget_exists
            )
        )

    query = select(BudgetMaster).where(and_(*filters))
    result = await db.execute(query)
    entries = result.scalars().all()
    key = authority_key(user)
    if key:
        owned_funds = await authorized_fund_names(db, user, "can_allocate")
        entries = [
            b for b in entries
            if any(fund_name_matches(name, b.source_of_fund) for name in owned_funds)
            and (key != "registrar" or registrar_can_access_budget(b))
        ]
    total = sum(b.total_allocation for b in entries)
    locked = sum((b.committed_amount or 0.0) for b in entries)
    deducted = sum((b.utilized_amount or 0.0) for b in entries)
    return {
        "total": total, "locked": locked, "deducted": deducted, "available": total - locked - deducted,
        "total_allocation": total, "committed_amount": locked, "utilized_amount": deducted, "available_balance": total - locked - deducted
    }


@router.get("/department-committee")
async def get_department_committee(db: AsyncSession = Depends(get_db), user: User = Depends(require_own_department())):
    from app.models.user import Department
    if not user.department_id:
        return {}
    await db.refresh(user, ["department"])
    dept = user.department
    if not dept:
        return {}
    
    expert1 = None
    expert2 = None
    director_faculty = None
    if dept.expert1_id:
        expert1_res = await db.execute(select(User).where(User.id == dept.expert1_id))
        expert1 = expert1_res.scalar_one_or_none()
    if dept.expert2_id:
        expert2_res = await db.execute(select(User).where(User.id == dept.expert2_id))
        expert2 = expert2_res.scalar_one_or_none()
    if dept.director_faculty_id:
        director_faculty_res = await db.execute(select(User).where(User.id == dept.director_faculty_id))
        director_faculty = director_faculty_res.scalar_one_or_none()

    return {
        "department_id": dept.id,
        "department_name": dept.name,
        "expert1_id": dept.expert1_id,
        "expert2_id": dept.expert2_id,
        "director_faculty_id": dept.director_faculty_id,
        "expert1": {"id": expert1.id, "name": expert1.name, "email": expert1.email} if expert1 else None,
        "expert2": {"id": expert2.id, "name": expert2.name, "email": expert2.email} if expert2 else None,
        "director_faculty": {"id": director_faculty.id, "name": director_faculty.name, "email": director_faculty.email} if director_faculty else None,
    }


@router.post("/department-committee")
async def update_department_committee(body: dict, db: AsyncSession = Depends(get_db), user: User = Depends(require_own_department())):
    from fastapi import HTTPException
    await db.refresh(user, ["role"])
    if not user.role or user.role.group_key != "hod":
        raise HTTPException(status_code=403, detail="Only HOD can update department committee experts")
    if not user.department_id:
        raise HTTPException(status_code=400, detail="User has no department assigned")
    
    await db.refresh(user, ["department"])
    dept = user.department
    if not dept:
        raise HTTPException(status_code=404, detail="Department not found")
    
    expert1_id = body.get("expert1_id")
    expert2_id = body.get("expert2_id")
    
    if expert1_id:
        u1_res = await db.execute(select(User).where(and_(User.id == expert1_id, User.department_id == user.department_id)))
        if not u1_res.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="Expert 1 must be a faculty member in your department")
    if expert2_id:
        u2_res = await db.execute(select(User).where(and_(User.id == expert2_id, User.department_id == user.department_id)))
        if not u2_res.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="Expert 2 must be a faculty member in your department")
            
    if expert1_id and expert2_id and expert1_id == expert2_id:
        raise HTTPException(status_code=400, detail="Expert 1 and Expert 2 must be different faculty members")

    dept.expert1_id = expert1_id
    dept.expert2_id = expert2_id
    await db.commit()
    return {"message": "Department committee experts updated successfully"}


@router.get("/director/committees")
async def director_get_committees(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    from fastapi import HTTPException
    from app.models.user import Department
    await db.refresh(user, ["role"])
    if not user.role or (user.role.value != "director" and user.role.group_key != "admin"):
        raise HTTPException(status_code=403, detail="Access denied")
    
    result = await db.execute(select(Department).order_by(Department.short_code))
    depts = result.scalars().all()
    
    users_res = await db.execute(select(User))
    users_map = {u.id: u for u in users_res.scalars()}
    
    serialized = []
    for d in depts:
        expert1 = users_map.get(d.expert1_id) if d.expert1_id else None
        expert2 = users_map.get(d.expert2_id) if d.expert2_id else None
        director_faculty = users_map.get(d.director_faculty_id) if d.director_faculty_id else None
        
        serialized.append({
            "department_id": d.id,
            "department_name": d.name,
            "department_code": d.short_code,
            "expert1_id": d.expert1_id,
            "expert2_id": d.expert2_id,
            "director_faculty_id": d.director_faculty_id,
            "expert1": {"id": expert1.id, "name": expert1.name, "email": expert1.email} if expert1 else None,
            "expert2": {"id": expert2.id, "name": expert2.name, "email": expert2.email} if expert2 else None,
            "director_faculty": {"id": director_faculty.id, "name": director_faculty.name, "email": director_faculty.email} if director_faculty else None,
        })
    return serialized


@router.post("/director/committees")
async def director_update_committee(body: dict, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    from fastapi import HTTPException
    from app.models.user import Department
    await db.refresh(user, ["role"])
    if not user.role or (user.role.value != "director" and user.role.group_key != "admin"):
        raise HTTPException(status_code=403, detail="Access denied")
    
    dept_id = body.get("department_id")
    director_faculty_id = body.get("director_faculty_id")
    
    dept_res = await db.execute(select(Department).where(Department.id == dept_id))
    dept = dept_res.scalar_one_or_none()
    if not dept:
        raise HTTPException(status_code=404, detail="Department not found")
        
    if director_faculty_id:
        u_res = await db.execute(select(User).where(User.id == director_faculty_id))
        u = u_res.scalar_one_or_none()
        if not u:
            raise HTTPException(status_code=400, detail="Selected user not found")
        
    dept.director_faculty_id = director_faculty_id
    await db.commit()
    return {"message": "Director nominee updated successfully"}


@router.get("/all-faculties")
async def get_all_faculties(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    result = await db.execute(
        select(User)
        .join(RoleManager, User.role_id == RoleManager.id)
        .options(selectinload(User.department))
        .where(and_(RoleManager.group_key == "faculty", User.is_approved == True))
        .order_by(User.name)
    )
    return [
        {
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "department_id": u.department_id,
            "department_name": u.department.name if u.department else "-",
            "department_code": u.department.short_code if u.department else "-"
        }
        for u in result.scalars().all()
    ]


@router.get("/dealing-assistants")
async def get_dealing_assistants(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """List active, approved Dealing Assistants eligible for administrative budget file assignment."""
    await db.refresh(user, ["role"])
    role_val = (user.role.value or "").strip().lower() if user.role else ""
    group_key = user.role.group_key if user.role else ""
    if role_val not in ("superintendent", "registrar", "director") and group_key not in ("admin", "verifier_sp"):
        raise HTTPException(status_code=403, detail="Insufficient permissions to view Dealing Assistants")
    result = await db.execute(
        select(User)
        .options(selectinload(User.role), selectinload(User.department))
        .join(RoleManager, User.role_id == RoleManager.id)
        .where(
            and_(
                User.is_active.is_(True),
                User.is_approved.is_(True),
                (RoleManager.value == "dealing_assistant") | (RoleManager.group_key == "verifier_da"),
            )
        )
        .order_by(User.name)
    )
    return [
        {
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "designation": u.designation,
            "role": u.role.name if u.role else "Dealing Assistant",
        }
        for u in result.scalars().all()
    ]


@router.post("/files/{budget_id}/assign-da")
@router.post("/files/{budget_id}/committee")
async def assign_budget_committee(budget_id: int, body: dict, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    from fastapi import HTTPException
    await db.refresh(user, ["role"])
    group_key = user.role.group_key if user.role else None
    role_val = (user.role.value or "").strip().lower() if user.role else ""

    result = await db.execute(
        select(BudgetMaster)
        .options(selectinload(BudgetMaster.department))
        .where(BudgetMaster.id == budget_id)
    )
    b = result.scalar_one_or_none()
    if not b:
        raise HTTPException(status_code=404, detail="Budget file not found")

    is_admin_section = getattr(b.department, "unit_type", "academic") == "administrative"
    if is_admin_section:
        if role_val != "superintendent":
            raise HTTPException(status_code=403, detail="Only Superintendent Stores can assign a Dealing Assistant for administrative section budget files")
    else:
        if group_key != "hod":
            raise HTTPException(status_code=403, detail="Only HOD can nominate experts")
        if user.department_id is None or b.department_id != user.department_id:
            raise HTTPException(status_code=403, detail="You can only configure committees for your own department's budget files")

    fy_res = await db.execute(select(FinancialYear).where(FinancialYear.id == b.financial_year_id))
    fy = fy_res.scalar_one_or_none()
    if fy and fy.is_closed:
        raise HTTPException(status_code=400, detail="The financial year for this budget is closed. Budgets in closed financial years cannot be modified.")

    allocated_initiator_id = body.get("allocated_initiator_id") or body.get("assigned_da_id")
    nominee_ids = body.get("nominee_ids")
    if nominee_ids is None or len(nominee_ids) == 0:
        nominee_ids = []
        if body.get("expert1_id"):
            nominee_ids.append(body.get("expert1_id"))
        if body.get("expert2_id"):
            nominee_ids.append(body.get("expert2_id"))

    if is_admin_section:
        if not allocated_initiator_id:
            raise HTTPException(status_code=400, detail="Please select an eligible Dealing Assistant")
        da_res = await db.execute(
            select(User)
            .join(RoleManager, User.role_id == RoleManager.id)
            .where(
                and_(
                    User.id == allocated_initiator_id,
                    User.is_active.is_(True),
                    User.is_approved.is_(True),
                    (RoleManager.value == "dealing_assistant") | (RoleManager.group_key == "verifier_da"),
                )
            )
        )
        if not da_res.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="Assigned initiator for administrative section must be an active, approved Dealing Assistant")
    elif allocated_initiator_id:
        u3_res = await db.execute(select(User).where(and_(User.id == allocated_initiator_id, User.department_id == user.department_id)))
        if not u3_res.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="Allocated purchase initiator must be a faculty member in your department")

    if nominee_ids:
        nom_users_res = await db.execute(
            select(User).where(and_(User.id.in_(nominee_ids), User.is_approved == True))
        )
        nom_users = {u.id: u for u in nom_users_res.scalars().all()}
        for nid in nominee_ids:
            if nid not in nom_users:
                raise HTTPException(status_code=400, detail=f"Invalid nominee user ID: {nid}")
        if len(set(nominee_ids)) != len(nominee_ids):
            raise HTTPException(status_code=400, detail="Nominees must be unique")

    # Sync back to expert1_id / expert2_id for compatibility
    expert1_id = nominee_ids[0] if len(nominee_ids) >= 1 else None
    expert2_id = nominee_ids[1] if len(nominee_ids) >= 2 else None

    b.expert1_id = expert1_id
    b.expert2_id = expert2_id
    b.allocated_initiator_id = allocated_initiator_id
    b.nominee_ids = nominee_ids

    # Trigger notifications for assigned roles
    from app.models.notification import Notification
    
    if allocated_initiator_id:
        notif_init = Notification(
            user_id=allocated_initiator_id,
            title="Assigned as Purchase Initiator",
            message=f"You have been assigned as the Purchase Initiator for budget file {b.file_no} ({b.item_name}). Click here to initiate your Administrative Approval request.",
            link=f"/administrative-approvals/create?budget_id={b.id}"
        )
        db.add(notif_init)
        
    if nominee_ids:
        for nid in nominee_ids:
            notif_nom = Notification(
                user_id=nid,
                title="Nominated to Technical Committee",
                message=f"You have been nominated as a Technical Committee member for budget file {b.file_no} ({b.item_name}).",
                link="/budget"
            )
            db.add(notif_nom)

    # Sync committee to active PRs still in AA, Tendering, or TE step 1
    from app.models.purchase_request import PurchaseRequest, PurchaseRequestItem, PurchaseRequestFlow
    from app.models.budget import PhaseManager
    from sqlalchemy import or_
    active_prs_res = await db.execute(
        select(PurchaseRequest)
        .join(PurchaseRequestItem, PurchaseRequest.id == PurchaseRequestItem.purchase_request_id)
        .join(PurchaseRequestFlow, PurchaseRequest.id == PurchaseRequestFlow.purchase_request_id, isouter=True)
        .join(PhaseManager, PurchaseRequestFlow.phase_id == PhaseManager.id, isouter=True)
        .where(
            and_(
                PurchaseRequestItem.budget_file_id == budget_id,
                PurchaseRequest.current_status.notin_(["completed", "rejected", "cancelled"]),
                or_(
                    PurchaseRequestFlow.id == None,
                    PhaseManager.phase_name.in_(["Indent and Detailed Tech Specification", "Administrative Approval", "Tendering"]),
                    and_(
                        PhaseManager.phase_name == "Technical Evaluation",
                        PurchaseRequestFlow.step_order.in_([1, 2]),
                    ),
                ),
            )
        )
    )
    for pr_item in active_prs_res.scalars().all():
        pr_item.faculty1_id = expert1_id
        pr_item.faculty2_id = expert2_id
        pr_item.committee_nominee_ids = nominee_ids

    await db.commit()
    return {"message": "Budget technical committee nominated successfully"}


@router.post("/files/{budget_id}/director-committee")
async def assign_budget_director_committee(budget_id: int, body: dict, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    from fastapi import HTTPException
    await db.refresh(user, ["role"])
    if not user.role or (user.role.value != "director" and user.role.group_key != "admin"):
        raise HTTPException(status_code=403, detail="Only Director or Admin can nominate Director nominee")

    result = await db.execute(select(BudgetMaster).where(BudgetMaster.id == budget_id))
    b = result.scalar_one_or_none()
    if not b:
        raise HTTPException(status_code=404, detail="Budget file not found")

    fy_res = await db.execute(select(FinancialYear).where(FinancialYear.id == b.financial_year_id))
    fy = fy_res.scalar_one_or_none()
    if fy and fy.is_closed:
        raise HTTPException(status_code=400, detail="The financial year for this budget is closed. Budgets in closed financial years cannot be modified.")

    director_faculty_id = body.get("director_faculty_id")
    if director_faculty_id:
        u_res = await db.execute(select(User).where(User.id == director_faculty_id))
        if not u_res.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="Nominated user not found")

    b.director_faculty_id = director_faculty_id

    if director_faculty_id:
        from app.models.notification import Notification
        notif_dir = Notification(
            user_id=director_faculty_id,
            title="Nominated as Director Nominee",
            message=f"You have been nominated as the Director Nominee for budget file {b.file_no} ({b.item_name}).",
            link="/budget"
        )
        db.add(notif_dir)

    from app.models.purchase_request import PurchaseRequest, PurchaseRequestItem, PurchaseRequestFlow
    from app.models.budget import PhaseManager
    from sqlalchemy import or_
    active_prs_res = await db.execute(
        select(PurchaseRequest)
        .join(PurchaseRequestItem, PurchaseRequest.id == PurchaseRequestItem.purchase_request_id)
        .join(PurchaseRequestFlow, PurchaseRequest.id == PurchaseRequestFlow.purchase_request_id, isouter=True)
        .join(PhaseManager, PurchaseRequestFlow.phase_id == PhaseManager.id, isouter=True)
        .where(
            and_(
                PurchaseRequestItem.budget_file_id == budget_id,
                PurchaseRequest.current_status.notin_(["completed", "rejected", "cancelled"]),
                or_(
                    PurchaseRequestFlow.id == None,
                    PhaseManager.phase_name.in_(["Indent and Detailed Tech Specification", "Administrative Approval", "Tendering"]),
                    and_(
                        PhaseManager.phase_name == "Technical Evaluation",
                        PurchaseRequestFlow.step_order.in_([1, 2]),
                    ),
                ),
            )
        )
    )
    for pr_item in active_prs_res.scalars().all():
        pr_item.faculty3_id = director_faculty_id
        if director_faculty_id and pr_item.committee_nominee_ids is not None:
            nominees = [nid for nid in pr_item.committee_nominee_ids if nid is not None]
            if director_faculty_id not in nominees:
                nominees.append(director_faculty_id)
                pr_item.committee_nominee_ids = nominees

    await db.commit()
    return {"message": "Director nominee assigned successfully to budget file"}


@router.get("/users")
async def get_all_users(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    result = await db.execute(
        select(User).where(User.is_approved == True).order_by(User.name)
    )
    return [{"id": u.id, "name": u.name, "email": u.email, "department_id": u.department_id} for u in result.scalars().all()]


@router.get("/reallocation-candidates")
async def get_reallocation_candidates(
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
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_dean_budget),
):
    """List incomplete previous financial year budget files eligible for re-allocation."""
    from app.services.reallocation_service import list_reallocation_candidates

    return await list_reallocation_candidates(
        db,
        target_financial_year_id=target_financial_year_id,
        financial_year_id=financial_year_id,
        department_id=department_id,
        source_of_fund=source_of_fund,
        item_category=item_category,
        procurement_id=procurement_id,
        workflow_stage=workflow_stage,
        file_status=file_status,
        search=search,
        include_excluded=include_excluded,
        actor=user,
    )


@router.get("/reallocation-candidates/{budget_id}")
async def get_reallocation_candidate_details(
    budget_id: int,
    target_financial_year_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_dean_budget),
):
    """Return full linked AA, PR, PO, GRN, Bill Passing, and signature history for a budget file."""
    from app.services.reallocation_service import get_reallocation_candidate_detail

    return await get_reallocation_candidate_detail(
        db,
        budget_id=budget_id,
        target_financial_year_id=target_financial_year_id,
        actor=user,
    )


@router.post("/reallocate/preview")
async def preview_budget_reallocation(
    payload: ReallocationRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_dean_budget),
):
    """Preview and validate selected previous-FY budget files before reallocation confirmation."""
    from app.services.reallocation_service import preview_reallocation

    return await preview_reallocation(
        db,
        items=[item.model_dump() for item in payload.items],
        target_financial_year_id=payload.target_financial_year_id,
        actor=user,
    )


@router.post("/reallocate")
async def execute_budget_reallocation(
    payload: ReallocationRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_dean_budget),
):
    """Atomically reallocate selected previous-FY budget files into the active target financial year."""
    from app.services.reallocation_service import execute_reallocation

    return await execute_reallocation(
        db,
        items=[item.model_dump() for item in payload.items],
        target_financial_year_id=payload.target_financial_year_id,
        actor=user,
        background_tasks=background_tasks,
    )


@router.get("/reallocations")
async def list_budget_reallocations(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_dean_budget),
):
    """List completed budget re-allocation audit records."""
    res = await db.execute(
        select(BudgetReallocation)
        .options(
            selectinload(BudgetReallocation.source_financial_year),
            selectinload(BudgetReallocation.target_financial_year),
            selectinload(BudgetReallocation.reallocated_by),
            selectinload(BudgetReallocation.original_budget).selectinload(BudgetMaster.department),
        )
        .order_by(BudgetReallocation.created_at.desc(), BudgetReallocation.id.desc())
    )
    rows = res.scalars().all()
    owned_funds = await authorized_fund_names(db, user, "can_reallocate")
    rows = [
        r for r in rows
        if any(fund_name_matches(name, r.original_budget.source_of_fund) for name in owned_funds)
    ]
    return [
        {
            "id": r.id,
            "original_budget_id": r.original_budget_id,
            "reallocated_budget_id": r.reallocated_budget_id,
            "original_file_no": r.original_file_no,
            "revised_file_no": r.revised_file_no,
            "department_code": (
                r.original_budget.department.short_code
                if r.original_budget and r.original_budget.department
                else None
            ),
            "source_financial_year": r.source_financial_year.label if r.source_financial_year else None,
            "target_financial_year": r.target_financial_year.label if r.target_financial_year else None,
            "original_allocation": r.original_allocation,
            "utilized_amount": r.utilized_amount,
            "committed_amount": r.committed_amount,
            "eligible_amount": r.eligible_amount,
            "reallocated_amount": r.reallocated_amount,
            "carried_aa_ids": r.carried_aa_ids or [],
            "carried_pr_ids": r.carried_pr_ids or [],
            "workflow_stage_snapshot": r.workflow_stage_snapshot,
            "remarks": r.remarks,
            "reallocated_by": r.reallocated_by.name if r.reallocated_by else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]

