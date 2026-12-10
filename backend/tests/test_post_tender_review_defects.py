"""Regression coverage for post-tender review defects."""
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.security import COOKIE_NAME, create_access_token
from app.main import app
from app.models.budget import BudgetMaster, FinancialYear, ProcurementManager, PurchaseCategory
from app.models.purchase_request import PurchaseRequest, PurchaseRequestItem, RequestStatus
from app.models.user import Department, RoleManager, User
from tests.conftest import TestSessionLocal


def cookies(user: User) -> dict[str, str]:
    return {COOKIE_NAME: create_access_token({"sub": str(user.id)})}


async def make_pr(db, faculty: User, amount: float = 500000.0, with_item: bool = False):
    fy = (await db.execute(select(FinancialYear).where(FinancialYear.is_active == True))).scalar_one()
    category = (await db.execute(select(PurchaseCategory).order_by(PurchaseCategory.id))).scalars().first()
    procurement = (await db.execute(select(ProcurementManager).order_by(ProcurementManager.id))).scalars().first()
    pr = PurchaseRequest(initiator_id=faculty.id, financial_year_id=fy.id, category_id=category.id,
                         procurement_id=procurement.id, purchase_type="Equipment", amount=amount,
                         icr_number=f"ICR-DEFECT-{uuid.uuid4().hex[:8]}", current_status=RequestStatus.IN_PROGRESS,
                         form_data={"bid_system": "two_bid"})
    db.add(pr)
    await db.flush()
    if with_item:
        budget = (await db.execute(select(BudgetMaster).order_by(BudgetMaster.id))).scalars().first()
        budget.committed_amount = 250.0
        db.add(PurchaseRequestItem(purchase_request_id=pr.id, budget_file_id=budget.id, item_description="Test item",
                                   quantity=1, estimated_total=250.0, requirement_type="equipment", availability="not_available",
                                   site_readiness=True))
    await db.commit()
    await db.refresh(pr)
    return pr


@pytest.mark.asyncio
async def test_submit_requires_structured_fields_and_wrong_approver_is_rejected():
    async with TestSessionLocal() as db:
        faculty = (await db.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        director = (await db.execute(select(User).where(User.email == "director@nitt.edu"))).scalar_one()
        ece = (await db.execute(select(Department).where(Department.name.ilike("%ECE%")))).scalars().first()
        faculty_role = (await db.execute(select(RoleManager).where(RoleManager.group_key == "faculty"))).scalars().first()
        other_faculty = User(name="Other Department Faculty", email=f"other-{uuid.uuid4().hex[:6]}@nitt.edu", designation="Assistant Professor", gender="female", hashed_password="test", role_id=faculty_role.id, department_id=ece.id if ece else None, is_active=True, is_approved=True)
        db.add(other_faculty)
        await db.commit()
        pr = await make_pr(db, faculty)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        draft = await client.post(f"/api/post-tender/pr/{pr.id}/forms/tender_cancellation", json={"reason": "No responsive bids"}, cookies=cookies(faculty))
        assert draft.status_code == 200
        form_id = draft.json()["id"]
        assert (await client.post(f"/api/post-tender/forms/{form_id}/submit", cookies=cookies(faculty))).status_code == 422
        complete = await client.post(f"/api/post-tender/pr/{pr.id}/forms/tender_cancellation", json={
            "reason": "No responsive bids", "committee_recommendation": "Cancel and reinitiate",
            "committee": {"venue": "Board Room", "date": "2026-12-10", "time": "10:00", "members": ["HOD"]},
        }, cookies=cookies(faculty))
        form_id = complete.json()["id"]
        assert (await client.post(f"/api/post-tender/forms/{form_id}/submit", cookies=cookies(faculty))).status_code == 200
        assert (await client.post(f"/api/post-tender/forms/{form_id}/approve", cookies=cookies(director))).status_code == 403
        approved = await client.post(f"/api/post-tender/forms/{form_id}/approve", cookies=cookies(hod))
        assert approved.status_code == 200
        assert approved.json()["approval_history"][-1]["signature_path"] is not None
        pdf = await client.get(f"/api/post-tender/forms/{form_id}/pdf", cookies=cookies(faculty))
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
        assert (await client.get(f"/api/post-tender/forms/{form_id}", cookies=cookies(other_faculty))).status_code == 403


@pytest.mark.asyncio
async def test_cancellation_unlocks_budget_once_and_signed_form_is_immutable():
    async with TestSessionLocal() as db:
        faculty = (await db.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        pr = await make_pr(db, faculty, with_item=True)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        body = {"reason": "Tender no longer required", "committee_recommendation": "Cancel", "committee": {"venue": "Board Room", "date": "2026-12-10", "time": "10:00", "members": ["HOD"]}}
        form = (await client.post(f"/api/post-tender/pr/{pr.id}/forms/tender_cancellation", json=body, cookies=cookies(faculty))).json()
        await client.post(f"/api/post-tender/forms/{form['id']}/submit", cookies=cookies(faculty))
        await client.post(f"/api/post-tender/forms/{form['id']}/approve", cookies=cookies(hod))
        applied = await client.post(f"/api/post-tender/forms/{form['id']}/apply", cookies=cookies(hod))
        assert applied.status_code == 200
        assert (await client.post(f"/api/post-tender/forms/{form['id']}/apply", cookies=cookies(hod))).status_code == 409
        async with TestSessionLocal() as verify_db:
            budget = (await verify_db.execute(select(BudgetMaster).order_by(BudgetMaster.id))).scalars().first()
            assert budget.committed_amount == 0
        edited = await client.post(f"/api/post-tender/pr/{pr.id}/forms/tender_cancellation", json={**body, "reason": "Tampered"}, cookies=cookies(faculty))
        assert edited.status_code == 200 and edited.json()["id"] != form["id"]
