"""Integration tests for newly merged pre-tender (supporting_approvals) and post-tender (post_tender) modules."""
import uuid
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.security import COOKIE_NAME, create_access_token
from app.main import app
from app.models.budget import BudgetMaster, FinancialYear, ProcurementManager, PurchaseCategory
from app.models.purchase_request import PurchaseRequest, RequestStatus
from app.models.user import User
from tests.conftest import TestSessionLocal


def _cookies(user: User) -> dict[str, str]:
    return {COOKIE_NAME: create_access_token({"sub": str(user.id)})}


@pytest.mark.asyncio
async def test_supporting_approvals_lifecycle_and_pdf():
    async with TestSessionLocal() as db:
        faculty = (await db.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        director = (await db.execute(select(User).where(User.email == "director@nitt.edu"))).scalar_one()
        bf = (await db.execute(select(BudgetMaster).order_by(BudgetMaster.id))).scalars().first()
        assert bf is not None

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Create PAC draft
        res = await client.post(
            "/supporting-approvals",
            json={
                "budget_file_id": bf.id,
                "financial_year": "2026-27",
                "procurement_mode": "PAC",
                "form_type": "pac",
                "form_data": {"make_model": "XRD-500", "manufacturer": "Rigaku"},
            },
            cookies=_cookies(faculty),
        )
        assert res.status_code == 200, res.text
        sa_id = res.json()["id"]

        # Submit without mandatory Clause 6(a)/6(b)/6(c) fails
        bad_sub = await client.post(f"/supporting-approvals/{sa_id}/submit", cookies=_cookies(faculty))
        assert bad_sub.status_code == 400

        # Update with valid PAC clauses
        upd = await client.put(
            f"/supporting-approvals/{sa_id}",
            json={
                "form_data": {
                    "make_model": "XRD-500",
                    "manufacturer": "Rigaku",
                    "clause_6a": True,
                    "clause_6b": True,
                    "clause_6c": False,
                }
            },
            cookies=_cookies(faculty),
        )
        assert upd.status_code == 200

        # Submit
        sub = await client.post(f"/supporting-approvals/{sa_id}/submit", cookies=_cookies(faculty))
        assert sub.status_code == 200
        assert sub.json()["status"] == "pending_approval"
        assert sub.json()["pending_with"] == "HOD"

        # Faculty cannot approve
        unauth = await client.post(
            f"/supporting-approvals/{sa_id}/act",
            json={"action": "approve", "remarks": "self"},
            cookies=_cookies(faculty),
        )
        assert unauth.status_code == 403

        # HOD approve_forward -> Dean
        fwd = await client.post(
            f"/supporting-approvals/{sa_id}/act",
            json={"action": "approve_forward", "remarks": "Recommended"},
            cookies=_cookies(hod),
        )
        assert fwd.status_code == 200
        assert fwd.json()["pending_with"] == "Dean"

        # Director approve -> frozen
        app_res = await client.post(
            f"/supporting-approvals/{sa_id}/act",
            json={"action": "approve", "remarks": "Approved"},
            cookies=_cookies(director),
        )
        assert app_res.status_code == 200
        assert app_res.json()["status"] == "approved"
        assert app_res.json()["is_frozen"] is True

        # Editing frozen form is rejected
        frozen_edit = await client.put(
            f"/supporting-approvals/{sa_id}",
            json={"form_data": {"make_model": "Tampered"}},
            cookies=_cookies(faculty),
        )
        assert frozen_edit.status_code == 400

        # PDF generation works
        pdf = await client.get(f"/supporting-approvals/{sa_id}/pdf", cookies=_cookies(faculty))
        assert pdf.status_code == 200
        assert pdf.headers["content-type"].startswith("application/pdf")
        assert pdf.content[:4] == b"%PDF"


@pytest.mark.asyncio
async def test_post_tender_forms_lifecycle_and_validation():
    async with TestSessionLocal() as db:
        faculty = (await db.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        fy = (await db.execute(select(FinancialYear).where(FinancialYear.is_active == True))).scalar_one()
        cat = (await db.execute(select(PurchaseCategory).order_by(PurchaseCategory.id))).scalars().first()
        proc = (await db.execute(select(ProcurementManager).order_by(ProcurementManager.id))).scalars().first()
        pr = PurchaseRequest(
            initiator_id=faculty.id,
            financial_year_id=fy.id,
            category_id=cat.id,
            procurement_id=proc.id,
            purchase_type="Equipment",
            amount=500000.0,
            icr_number=f"ICR-PT-{uuid.uuid4().hex[:6]}",
            current_status=RequestStatus.IN_PROGRESS,
            form_data={"bid_system": "two_bid"},
        )
        db.add(pr)
        await db.commit()
        await db.refresh(pr)
        pr_id = pr.id

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Two-bid technical evaluation rejects quoted_amount
        bad_tech = await client.post(
            f"/api/post-tender/pr/{pr_id}/forms/technical_evaluation_minutes",
            json={"bid_system": "two_bid", "vendors": [{"name": "Vendor A", "quoted_amount": 100000, "qualified": True}]},
            cookies=_cookies(faculty),
        )
        assert bad_tech.status_code == 422

        # Financial comparative ranks L1/L2
        fin_res = await client.post(
            f"/api/post-tender/pr/{pr_id}/forms/financial_comparative",
            json={
                "bid_system": "two_bid",
                "vendors": [
                    {"name": "Vendor B", "quoted_amount": 480000},
                    {"name": "Vendor A", "quoted_amount": 450000},
                ],
            },
            cookies=_cookies(faculty),
        )
        assert fin_res.status_code == 200, fin_res.text
        vendors = fin_res.json()["payload"]["vendors"]
        assert vendors[0]["name"] == "Vendor A" and vendors[0]["ranking"] == "L1"
        assert vendors[1]["name"] == "Vendor B" and vendors[1]["ranking"] == "L2"
        assert vendors[0]["total_quoted_amount"] == "450000.00"

        # Tender cancellation workflow: save -> submit -> approve -> apply
        tc_save = await client.post(
            f"/api/post-tender/pr/{pr_id}/forms/tender_cancellation",
            json={
                "reason": "No responsive bids",
                "committee": {"venue": "Board Room", "date": "2026-12-10", "time": "10:00", "members": ["HOD"]},
                "committee_recommendation": "Cancel and reinitiate after approval",
            },
            cookies=_cookies(faculty),
        )
        assert tc_save.status_code == 200
        tc_id = tc_save.json()["id"]

        tc_sub = await client.post(f"/api/post-tender/forms/{tc_id}/submit", cookies=_cookies(faculty))
        assert tc_sub.status_code == 200
        assert tc_sub.json()["status"] == "pending_approval"

        # Faculty cannot approve
        tc_unauth = await client.post(f"/api/post-tender/forms/{tc_id}/approve", cookies=_cookies(faculty))
        assert tc_unauth.status_code == 403

        tc_app = await client.post(f"/api/post-tender/forms/{tc_id}/approve", cookies=_cookies(hod))
        assert tc_app.status_code == 200
        assert tc_app.json()["status"] == "approved"

        tc_apply = await client.post(f"/api/post-tender/forms/{tc_id}/apply", cookies=_cookies(hod))
        assert tc_apply.status_code == 200
        assert tc_apply.json()["payload"]["applied_at"] is not None

        # Context reflects document_index
        ctx = await client.get(f"/api/post-tender/pr/{pr_id}/context", cookies=_cookies(faculty))
        assert ctx.status_code == 200
        assert len(ctx.json()["document_index"]) >= 2
