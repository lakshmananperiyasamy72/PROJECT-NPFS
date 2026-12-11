"""Regression tests for QA finalization: Registrar allocation, 0% GST draft restoration, API aliases, and demo filtering."""
import uuid
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import selectinload

import app.core.config as core_config
from app.main import app
from app.core.security import COOKIE_NAME, create_access_token
from app.models.administrative_approval import AdministrativeApproval, AdministrativeApprovalHistory
from app.models.budget import BudgetMaster, FinancialYear
from app.models.user import Department, User
from tests.conftest import TestSessionLocal


def _cookies(user: User) -> dict[str, str]:
    return {COOKIE_NAME: create_access_token({"sub": str(user.id)})}


@pytest.mark.asyncio
async def test_registrar_allocation_zero_gst_draft_restore_and_missing_sig():
    async with TestSessionLocal() as db:
        registrar = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "registrar@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        faculty = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        expert1 = (await db.execute(select(User).where(User.email == "faculty1.cse@nitt.edu"))).scalar_one()
        expert2 = (await db.execute(select(User).where(User.email == "faculty2.cse@nitt.edu"))).scalar_one()
        cse = (await db.execute(select(Department).where(Department.short_code == "CSE"))).scalar_one()
        fy = (await db.execute(select(FinancialYear).where(FinancialYear.is_active.is_(True)))).scalars().first()

    created_aa_id = None
    created_bf_id = None
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            alloc = await client.post(
                "/api/admin/budget",
                data={
                    "department_id": str(cse.id),
                    "financial_year_id": str(fy.id),
                    "source_of_fund": "CAPEX (OH-35)",
                    "purchase_classification": "Administrative",
                    "item_name": "Administrative Conference Desk",
                    "category": "furniture",
                    "unit_cost": "300000",
                    "quantity": "1",
                    "file_no": "AUTO",
                    "remarks": "Registrar allocation test",
                },
                files={"attachment": ("sanction.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                cookies=_cookies(registrar),
            )
            assert alloc.status_code == 200, alloc.text
            created_bf_id = alloc.json()["id"]
            assert alloc.json()["file_no"].startswith("NITT/F.NO.")
            assert "/CAPEX/" in alloc.json()["file_no"]
            assert alloc.json()["purchase_classification"] == "Administrative"

            cats = await client.get("/api/admin/budget/categories", cookies=_cookies(registrar))
            assert cats.status_code == 200
            assert "CAPEX (OH-35)" in cats.json()["source_of_fund_categories"]
            assert "ADMINISTRATIVE" not in cats.json()["source_of_fund_categories"]

            nom = await client.post(
                f"/api/budget/files/{created_bf_id}/committee",
                json={"allocated_initiator_id": faculty.id, "nominee_ids": [expert1.id, expert2.id]},
                cookies=_cookies(hod),
            )
            assert nom.status_code == 200, nom.text

            draft = await client.post(
                "/api/administrative-approvals/draft",
                json={
                    "budget_file_id": created_bf_id,
                    "mode_of_procurement": "Limited Tender Enquiry",
                    "sub_procurement_method": "outside_gem",
                    "justification": "Zero GST restoration test",
                    "laboratory_office": "Admin Wing",
                    "nature_of_item": "Goods",
                    "basis_of_estimation": "Market Survey",
                    "estimated_amount": 300000,
                    "generic_specification_declaration": True,
                    "items": [{"description": "Desk Zero GST", "quantity": 1, "unit_cost": 300000, "gst_rate": 0}],
                },
                cookies=_cookies(faculty),
            )
            assert draft.status_code == 200, draft.text
            created_aa_id = draft.json()["id"]

            detail = await client.get(f"/api/administrative-approvals/{created_aa_id}", cookies=_cookies(faculty))
            assert detail.status_code == 200, detail.text
            djson = detail.json()
            assert djson["budget_file_id"] == created_bf_id
            assert djson["mode_of_procurement"] == "Limited Tender Enquiry"
            assert djson["sub_procurement_method"] == "outside_gem"
            assert djson["justification"] == "Zero GST restoration test"
            assert djson["generic_specification_declaration"] is True
            assert djson["items"][0]["gst_rate"] == 0
            assert djson["pi_signature_url"] is None or djson["pi_signature_url"].startswith("/static/uploads/")

            sa_alias = await client.get("/api/supporting-approvals", cookies=_cookies(faculty))
            assert sa_alias.status_code == 200
    finally:
        async with TestSessionLocal() as db:
            if created_aa_id:
                aa = await db.get(AdministrativeApproval, created_aa_id)
                if aa:
                    for h in (await db.execute(select(AdministrativeApprovalHistory).where(AdministrativeApprovalHistory.approval_id == created_aa_id))).scalars():
                        await db.delete(h)
                    await db.delete(aa)
            if created_bf_id:
                bm = await db.get(BudgetMaster, created_bf_id)
                if bm:
                    await db.delete(bm)
            await db.commit()


@pytest.mark.asyncio
async def test_demo_filter_hides_synthetic_qa_preserves_real_records(monkeypatch):
    async with TestSessionLocal() as db:
        dean_budget = (await db.execute(select(User).where(User.email == "dean.budget@nitt.edu"))).scalar_one()
        faculty = (await db.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        cse = (await db.execute(select(Department).where(Department.short_code == "CSE"))).scalar_one()
        fy = (await db.execute(select(FinancialYear).where(FinancialYear.is_active.is_(True)))).scalars().first()

        synth_bm = BudgetMaster(
            department_id=cse.id,
            financial_year_id=fy.id,
            source_of_fund="CAPEX (OH-35)",
            item_name="GeM 2L cutoff",
            category="computer",
            course_code="N/A",
            unit_cost=200000.0,
            quantity=1,
            total_allocation=200000.0,
            file_no=f"NITT/QA-{uuid.uuid4().hex[:6]}/CAPEX/2026-27/CSE",
            allocated_initiator_id=faculty.id,
        )
        real_bm = BudgetMaster(
            department_id=cse.id,
            financial_year_id=fy.id,
            source_of_fund="CAPEX (OH-35)",
            item_name="High-Performance Compute Node",
            category="computer",
            course_code="N/A",
            unit_cost=400000.0,
            quantity=1,
            total_allocation=400000.0,
            file_no=f"NITT/F.NO.99{uuid.uuid4().hex[:4].upper()}/CAPEX/2026-27/CSE",
            allocated_initiator_id=faculty.id,
        )
        db.add_all([synth_bm, real_bm])
        await db.commit()
        synth_id, real_id = synth_bm.id, real_bm.id

    try:
        monkeypatch.setattr(core_config.settings, "HIDE_SYNTHETIC_QA_RECORDS", True)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/admin/budget?limit=500", cookies=_cookies(dean_budget))
            assert resp.status_code == 200
            ids = {item["id"] for item in resp.json()["items"]}
            assert real_id in ids
            assert synth_id not in ids

            bf_resp = await client.get("/api/budget/files", cookies=_cookies(faculty))
            assert bf_resp.status_code == 200
            bf_ids = {item["id"] for item in bf_resp.json()}
            assert real_id in bf_ids
            assert synth_id not in bf_ids
    finally:
        async with TestSessionLocal() as db:
            for bid in (synth_id, real_id):
                bm = await db.get(BudgetMaster, bid)
                if bm:
                    await db.delete(bm)
            await db.commit()
