"""Integration and regression tests for pre-tender supporting_approvals and post_tender modules."""
import uuid
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.security import COOKIE_NAME, create_access_token
from app.main import app
from app.models.budget import BudgetMaster, FinancialYear, ProcurementManager, PurchaseCategory
from app.models.purchase_request import PurchaseRequest, RequestStatus
from app.models.user import Department, RoleManager, User
from tests.conftest import TestSessionLocal


def _cookies(user: User) -> dict[str, str]:
    return {COOKIE_NAME: create_access_token({"sub": str(user.id)})}


@pytest.mark.asyncio
async def test_supporting_approvals_lifecycle_rbac_seek_opinion_and_pdf():
    async with TestSessionLocal() as db:
        faculty = (await db.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        adpd_role = (await db.execute(select(RoleManager).where(RoleManager.value == "adpd"))).scalar_one()
        adpd = (await db.execute(select(User).where(User.role_id == adpd_role.id))).scalars().first()
        dean_role = (await db.execute(select(RoleManager).where(RoleManager.group_key == "dean_approver"))).scalars().first()
        dean = (await db.execute(select(User).where(User.role_id == dean_role.id))).scalars().first()
        ia_role = (await db.execute(select(RoleManager).where(RoleManager.value == "ia"))).scalars().first()
        ia_user = (await db.execute(select(User).where(User.role_id == ia_role.id))).scalars().first()
        assert adpd is not None and dean is not None and ia_user is not None
        director = (await db.execute(select(User).where(User.email == "director@nitt.edu"))).scalar_one()
        bf = (await db.execute(select(BudgetMaster).order_by(BudgetMaster.id))).scalars().first()
        other_dept = (await db.execute(select(Department).where(Department.id != faculty.department_id))).scalars().first()
        faculty_role = (await db.execute(select(RoleManager).where(RoleManager.value == "faculty"))).scalar_one()
        assert bf is not None and other_dept is not None

        outsider = User(
            name="Outsider Faculty",
            email=f"outsider.{uuid.uuid4().hex[:6]}@nitt.edu",
            hashed_password=faculty.hashed_password,
            role_id=faculty_role.id,
            department_id=other_dept.id,
            designation="Assistant Professor",
            gender="male",
            is_active=True,
            is_approved=True,
        )
        db.add(outsider)
        await db.commit()
        await db.refresh(outsider)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Create PAC draft
        res = await client.post(
            "/supporting-approvals",
            json={
                "budget_file_id": bf.id,
                "financial_year": "2026-27",
                "procurement_mode": "PAC",
                "form_type": "pac",
                "form_data": {"make_model": "XRD-500", "manufacturer": "Rigaku", "estimated_amount": 400000},
            },
            cookies=_cookies(faculty),
        )
        assert res.status_code == 200, res.text
        sa_id = res.json()["id"]

        # Unauthorized outsider cannot read or download PDF
        assert (await client.get(f"/supporting-approvals/{sa_id}", cookies=_cookies(outsider))).status_code == 403
        assert (await client.get(f"/supporting-approvals/{sa_id}/pdf", cookies=_cookies(outsider))).status_code == 403
        assert (
            await client.put(f"/supporting-approvals/{sa_id}", json={"form_data": {}}, cookies=_cookies(outsider))
        ).status_code == 403

        # Submit without mandatory Clause 6(a)/6(b)/6(c) fails
        assert (await client.post(f"/supporting-approvals/{sa_id}/submit", cookies=_cookies(faculty))).status_code == 400

        # Update with valid PAC clauses and submit
        assert (
            await client.put(
                f"/supporting-approvals/{sa_id}",
                json={
                    "form_data": {
                        "make_model": "XRD-500",
                        "manufacturer": "Rigaku",
                        "estimated_amount": 400000,
                        "clause_6a": True,
                        "clause_6b": True,
                        "clause_6c": False,
                    }
                },
                cookies=_cookies(faculty),
            )
        ).status_code == 200

        sub = await client.post(f"/supporting-approvals/{sa_id}/submit", cookies=_cookies(faculty))
        assert sub.status_code == 200
        assert sub.json()["status"] == "pending_approval"
        assert sub.json()["pending_with"] == "HOD"

        # Editing while pending_approval is blocked
        assert (
            await client.put(
                f"/supporting-approvals/{sa_id}",
                json={"form_data": {"make_model": "Tampered"}},
                cookies=_cookies(faculty),
            )
        ).status_code == 400

        # Out-of-order approval: Director and ADPD cannot act while pending_with == HOD
        assert (
            await client.post(
                f"/supporting-approvals/{sa_id}/act",
                json={"action": "approve", "remarks": "skip"},
                cookies=_cookies(director),
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/supporting-approvals/{sa_id}/act",
                json={"action": "approve_forward", "remarks": "skip"},
                cookies=_cookies(adpd),
            )
        ).status_code == 403

        # HOD seeks opinion from PI -> blocks act while pending -> PI responds -> control returns to HOD
        elig = await client.get(f"/supporting-approvals/{sa_id}/eligible-opinion-recipients", cookies=_cookies(hod))
        assert elig.status_code == 200
        assert any(r["user_id"] == faculty.id for r in elig.json())

        seek = await client.post(
            f"/supporting-approvals/{sa_id}/seek-opinion",
            json={"referred_to_id": faculty.id, "query": "Clarify OEM warranty", "consultation_scope": "workflow"},
            cookies=_cookies(hod),
        )
        assert seek.status_code == 200

        # Blocked while opinion is pending
        assert (
            await client.post(
                f"/supporting-approvals/{sa_id}/act",
                json={"action": "approve_forward", "remarks": "premature"},
                cookies=_cookies(hod),
            )
        ).status_code == 400

        # PI responds
        resp = await client.post(
            f"/supporting-approvals/{sa_id}/respond-opinion",
            json={"response": "5 years OEM warranty confirmed."},
            cookies=_cookies(faculty),
        )
        assert resp.status_code == 200

        # HOD returns draft to PI -> PI corrects and resubmits
        ret = await client.post(
            f"/supporting-approvals/{sa_id}/act",
            json={"action": "return", "remarks": "Add dealer details"},
            cookies=_cookies(hod),
        )
        assert ret.status_code == 200
        assert ret.json()["status"] == "returned"
        assert ret.json()["pending_with"] == "PI"

        assert (
            await client.put(
                f"/supporting-approvals/{sa_id}",
                json={
                    "form_data": {
                        "make_model": "XRD-500",
                        "manufacturer": "Rigaku",
                        "authorized_dealers": "Rigaku India",
                        "estimated_amount": 400000,
                        "clause_6a": True,
                        "clause_6b": True,
                        "clause_6c": False,
                    }
                },
                cookies=_cookies(faculty),
            )
        ).status_code == 200
        assert (await client.post(f"/supporting-approvals/{sa_id}/submit", cookies=_cookies(faculty))).status_code == 200

        # HOD cannot final-approve an intermediate step
        assert (
            await client.post(
                f"/supporting-approvals/{sa_id}/act",
                json={"action": "approve", "remarks": "try final"},
                cookies=_cookies(hod),
            )
        ).status_code == 400

        # Step through every intermediate authority in configured workflow_steps
        actor_map = {
            "HOD": hod,
            "ADPD": adpd,
            "Dean": dean,
            "Dean P&D": dean,
            "IA": ia_user,
            "Director": director,
        }
        steps = sub.json()["workflow_steps"]
        for step in steps[:-1]:
            actor = actor_map[step["role"]]
            fwd = await client.post(
                f"/supporting-approvals/{sa_id}/act",
                json={"action": "approve_forward", "remarks": f"Forwarded by {step['role']}"},
                cookies=_cookies(actor),
            )
            assert fwd.status_code == 200, fwd.text
        final_actor = actor_map[steps[-1]["role"]]

        app_res = await client.post(
            f"/supporting-approvals/{sa_id}/act",
            json={"action": "approve", "remarks": "Approved"},
            cookies=_cookies(final_actor),
        )
        assert app_res.status_code == 200
        assert app_res.json()["status"] == "approved"
        assert app_res.json()["is_frozen"] is True

        # Editing frozen form is rejected
        assert (
            await client.put(
                f"/supporting-approvals/{sa_id}",
                json={"form_data": {"make_model": "Tampered"}},
                cookies=_cookies(faculty),
            )
        ).status_code == 400

        # Institutional PDF generation works
        pdf = await client.get(f"/supporting-approvals/{sa_id}/pdf", cookies=_cookies(faculty))
        assert pdf.status_code == 200
        assert pdf.headers["content-type"].startswith("application/pdf")
        assert pdf.content[:4] == b"%PDF"


@pytest.mark.asyncio
async def test_specifications_gte_validation_tsc_routing_and_aa_gating():
    async with TestSessionLocal() as db:
        faculty = (await db.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        bf = (
            await db.execute(
                select(BudgetMaster)
                .where(BudgetMaster.allocated_initiator_id == faculty.id)
                .order_by(BudgetMaster.id)
            )
        ).scalars().first()
        if bf is None:
            bf = (await db.execute(select(BudgetMaster).order_by(BudgetMaster.id))).scalars().first()
        assert bf is not None

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Specifications missing mandatory fields fails on submit
        spec_res = await client.post(
            "/supporting-approvals",
            json={
                "budget_file_id": bf.id,
                "procurement_mode": "CPPP",
                "form_type": "specifications",
                "form_data": {"estimated_amount": 600000, "item_name": "GPU Server"},
            },
            cookies=_cookies(faculty),
        )
        assert spec_res.status_code == 200
        spec_id = spec_res.json()["id"]
        assert (await client.post(f"/supporting-approvals/{spec_id}/submit", cookies=_cookies(faculty))).status_code == 400

        # GTE validation
        gte_res = await client.post(
            "/supporting-approvals",
            json={
                "budget_file_id": bf.id,
                "procurement_mode": "Global Tender Enquiry",
                "form_type": "gte",
                "form_data": {"estimated_amount": 1200000},
            },
            cookies=_cookies(faculty),
        )
        assert gte_res.status_code == 200
        gte_id = gte_res.json()["id"]
        assert (await client.post(f"/supporting-approvals/{gte_id}/submit", cookies=_cookies(faculty))).status_code == 400

        # Premature AA submission with unapproved supporting_approval_ids is rejected (422)
        aa_fail = await client.post(
            "/api/administrative-approvals",
            json={
                "budget_file_id": bf.id,
                "quantity": 1,
                "item_description": "GPU Server",
                "gst_rate": 18.0,
                "mode_of_procurement": "CPPP",
                "justification": "Research need",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "total_cost": 10000.0,
                "gst_amount": 1525.42,
                "supporting_approval_ids": [spec_id],
            },
            cookies=_cookies(faculty),
        )
        assert aa_fail.status_code == 422, aa_fail.text

        # Complete valid specifications (TSC approves at HOD when no extra nominees on budget file)
        assert (
            await client.put(
                f"/supporting-approvals/{spec_id}",
                json={
                    "form_data": {
                        "estimated_amount": 80000,
                        "meeting_venue": "CSE Conf Hall",
                        "meeting_date": "2026-12-10",
                        "nature_of_item": "Goods",
                        "category_of_item": "Asset",
                        "item_name": "Workstation",
                        "specifications_text": "32GB RAM, 1TB NVMe",
                        "purpose": "Research",
                        "warranty_months": "36",
                        "delivery_weeks": "4",
                        "delivery_location": "CSE Dept",
                        "generic_declaration": True,
                    }
                },
                cookies=_cookies(faculty),
            )
        ).status_code == 200
        assert (await client.post(f"/supporting-approvals/{spec_id}/submit", cookies=_cookies(faculty))).status_code == 200
        tsc_app = await client.post(
            f"/supporting-approvals/{spec_id}/act",
            json={"action": "approve", "remarks": "TSC approved"},
            cookies=_cookies(hod),
        )
        assert tsc_app.status_code == 200
        assert tsc_app.json()["status"] == "approved"

        # Now AA submission with approved supporting_approval_ids succeeds and links sa.aa_id
        aa_ok = await client.post(
            "/api/administrative-approvals",
            json={
                "budget_file_id": bf.id,
                "quantity": 1,
                "item_description": "Workstation",
                "gst_rate": 18.0,
                "mode_of_procurement": "GeM",
                "justification": "Research need",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "total_cost": 10000.0,
                "gst_amount": 1525.42,
                "supporting_approval_ids": [spec_id],
            },
            cookies=_cookies(faculty),
        )
        assert aa_ok.status_code == 200, aa_ok.text
        spec_after = await client.get(f"/supporting-approvals/{spec_id}", cookies=_cookies(faculty))
        assert spec_after.json()["aa_id"] == aa_ok.json()["id"]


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
        bad_tech = await client.post(
            f"/api/post-tender/pr/{pr_id}/forms/technical_evaluation_minutes",
            json={"bid_system": "two_bid", "vendors": [{"name": "Vendor A", "quoted_amount": 100000, "qualified": True}]},
            cookies=_cookies(faculty),
        )
        assert bad_tech.status_code == 422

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

        assert (await client.post(f"/api/post-tender/forms/{tc_id}/submit", cookies=_cookies(faculty))).status_code == 200
        assert (await client.post(f"/api/post-tender/forms/{tc_id}/approve", cookies=_cookies(faculty))).status_code == 403
        assert (await client.post(f"/api/post-tender/forms/{tc_id}/approve", cookies=_cookies(hod))).status_code == 200

        tc_apply = await client.post(f"/api/post-tender/forms/{tc_id}/apply", cookies=_cookies(hod))
        assert tc_apply.status_code == 200
        assert tc_apply.json()["payload"]["applied_at"] is not None
