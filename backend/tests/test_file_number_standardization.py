"""Comprehensive tests for institutional file number standardization and fund/classification/authority separation."""
import asyncio
import re
import uuid
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.main import app
from app.core.security import COOKIE_NAME, create_access_token
from app.models.budget import BudgetMaster, FinancialYear
from app.models.user import Department, User
from tests.conftest import TestSessionLocal


def _cookies(user: User) -> dict[str, str]:
    return {COOKIE_NAME: create_access_token({"sub": str(user.id)})}


@pytest.mark.asyncio
async def test_all_source_of_fund_codes_multi_dept_multi_fy_and_separation():
    async with TestSessionLocal() as db:
        dean_budget = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "dean.budget@nitt.edu"))).scalar_one()
        dean_rc = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "dean.rc@nitt.edu"))).scalar_one()
        dean_sw = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "dean.sw@nitt.edu"))).scalar_one()
        registrar = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "registrar@nitt.edu"))).scalar_one()
        cse = (await db.execute(select(Department).where(Department.short_code == "CSE"))).scalar_one()
        ece = (await db.execute(select(Department).where(Department.short_code == "ECE"))).scalar_one()
        fy_26 = (await db.execute(select(FinancialYear).where(FinancialYear.label == "2026-27"))).scalar_one()
        fy_27 = (await db.execute(select(FinancialYear).where(FinancialYear.label == "2027-28"))).scalar_one_or_none()
        if not fy_27:
            from datetime import date
            fy_27 = FinancialYear(label="2027-28", start_date=date(2027, 4, 1), end_date=date(2028, 3, 31), is_active=False, is_closed=False)
            db.add(fy_27)
            await db.commit()
            await db.refresh(fy_27)

    created_ids: list[int] = []
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            cases = [
                (dean_budget, "CAPEX (OH-35)", "CAPEX", "Academic", cse, fy_26, None),
                (dean_budget, "REVEX (OH-31)", "REVEX", "Teaching & Laboratory", ece, fy_26, None),
                (dean_budget, "OPEX", "OPEX", "Academic", cse, fy_27, None),
                (dean_budget, "IRG", "IRG", "Academic", cse, fy_26, None),
                (dean_rc, "R&C", "R&C", "Research", cse, fy_26, "PRJ-STD-01"),
                (dean_sw, "Student Welfare (SW)", "SW", "Student Welfare", cse, fy_26, None),
                (registrar, "CAPEX (OH-35)", "CAPEX", "Administrative", cse, fy_26, None),
            ]
            for actor, sof, exp_code, cls, dept, fy, proj in cases:
                data = {
                    "department_id": str(dept.id),
                    "financial_year_id": str(fy.id),
                    "source_of_fund": sof,
                    "purchase_classification": cls,
                    "item_name": f"Std Test {exp_code} {dept.short_code}",
                    "category": "computer",
                    "unit_cost": "150000",
                    "quantity": "1",
                    "file_no": "AUTO",
                    "remarks": "Standardization verification",
                }
                if proj:
                    data["project_code"] = proj
                    data["principal_investigator"] = "Dr. A. Kumar"
                    data["project_due_date"] = "2027-03-31"
                resp = await client.post(
                    "/api/admin/budget",
                    data=data,
                    files={"attachment": ("sanction.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                    cookies=_cookies(actor),
                )
                assert resp.status_code == 200, f"{sof}/{actor.email}: {resp.text}"
                body = resp.json()
                created_ids.append(body["id"])
                fno = body["file_no"]
                pattern = rf"^NITT/F\.NO\.\d{{4}}/{re.escape(exp_code)}/{re.escape(fy.label)}/{re.escape(dept.short_code)}$"
                assert re.match(pattern, fno), f"Unexpected format {fno} for {sof}"
                assert body["purchase_classification"] == cls

            # Reject classification string used as source_of_fund
            bad = await client.post(
                "/api/admin/budget",
                data={
                    "department_id": str(cse.id),
                    "financial_year_id": str(fy_26.id),
                    "source_of_fund": "ADMINISTRATIVE",
                    "purchase_classification": "Administrative",
                    "item_name": "Invalid Fund Test",
                    "category": "furniture",
                    "unit_cost": "50000",
                    "quantity": "1",
                    "file_no": "AUTO",
                    "remarks": "Should fail",
                },
                files={"attachment": ("sanction.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                cookies=_cookies(registrar),
            )
            assert bad.status_code == 400

            # Concurrent allocations must produce distinct sequential file numbers without 409 collisions
            async def _alloc(i: int):
                return await client.post(
                    "/api/admin/budget",
                    data={
                        "department_id": str(ece.id),
                        "financial_year_id": str(fy_26.id),
                        "source_of_fund": "CAPEX (OH-35)",
                        "purchase_classification": "Academic",
                        "item_name": f"Concurrent Item {i}",
                        "category": "lab_equipment",
                        "unit_cost": "100000",
                        "quantity": "1",
                        "file_no": "AUTO",
                        "remarks": f"Concurrent {i}",
                    },
                    files={"attachment": ("sanction.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                    cookies=_cookies(dean_budget),
                )

            conc_resps = await asyncio.gather(_alloc(1), _alloc(2), _alloc(3))
            assert all(r.status_code == 200 for r in conc_resps), [r.text for r in conc_resps]
            conc_fnos = [r.json()["file_no"] for r in conc_resps]
            created_ids.extend(r.json()["id"] for r in conc_resps)
            assert len(set(conc_fnos)) == 3
            assert all("/CAPEX/2026-27/ECE" in f for f in conc_fnos)
    finally:
        if created_ids:
            async with TestSessionLocal() as db:
                for bid in created_ids:
                    bm = await db.get(BudgetMaster, bid)
                    if bm:
                        await db.delete(bm)
                await db.commit()


@pytest.mark.asyncio
async def test_capex_administrative_routes_to_registrar_with_capex_file_no_and_isolation():
    async with TestSessionLocal() as db:
        registrar = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "registrar@nitt.edu"))).scalar_one()
        dean_pd = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "dean.pd@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        faculty = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        expert1 = (await db.execute(select(User).where(User.email == "faculty1.cse@nitt.edu"))).scalar_one()
        expert2 = (await db.execute(select(User).where(User.email == "faculty2.cse@nitt.edu"))).scalar_one()
        cse = (await db.execute(select(Department).where(Department.short_code == "CSE"))).scalar_one()
        fy = (await db.execute(select(FinancialYear).where(FinancialYear.is_active.is_(True)))).scalars().first()

    bf_id = None
    aa_id = None
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            alloc = await client.post(
                "/api/admin/budget",
                data={
                    "department_id": str(cse.id),
                    "financial_year_id": str(fy.id),
                    "source_of_fund": "CAPEX (OH-35)",
                    "purchase_classification": "Administrative",
                    "item_name": "Office Laser Printer",
                    "category": "computer",
                    "unit_cost": "300000",
                    "quantity": "1",
                    "file_no": "AUTO",
                    "remarks": "CAPEX funded administrative purchase",
                },
                files={"attachment": ("sanction.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                cookies=_cookies(registrar),
            )
            assert alloc.status_code == 200, alloc.text
            bf_id = alloc.json()["id"]
            file_no = alloc.json()["file_no"]
            assert file_no.startswith("NITT/F.NO.") and "/CAPEX/" in file_no

            nom = await client.post(
                f"/api/budget/files/{bf_id}/committee",
                json={"allocated_initiator_id": faculty.id, "nominee_ids": [expert1.id, expert2.id]},
                cookies=_cookies(hod),
            )
            assert nom.status_code == 200

            draft = await client.post(
                "/api/administrative-approvals/draft",
                json={
                    "budget_file_id": bf_id,
                    "mode_of_procurement": "GeM",
                    "justification": "Administrative office purchase",
                    "laboratory_office": "Registrar Office",
                    "nature_of_item": "Goods",
                    "basis_of_estimation": "Budgetary Quote",
                    "estimated_amount": 300000,
                    "generic_specification_declaration": True,
                    "items": [{"description": "Laser Printer", "quantity": 1, "unit_cost": 300000, "gst_rate": 0}],
                    "form_details": {
                        "nature_of_requirement": "Office",
                        "laboratory_office": "Registrar Office",
                        "basis_quotation_reference_number": "BQ-2026-001",
                        "basis_supplier_name": "Office Systems Ltd",
                        "basis_quoted_amount_including_gst": 300000,
                    },
                },
                cookies=_cookies(faculty),
            )
            assert draft.status_code == 200, draft.text
            aa_id = draft.json()["id"]
            up = await client.post(
                f"/api/administrative-approvals/{aa_id}/attachment?doc_type=basis_of_estimation",
                files={"file": ("boe.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                cookies=_cookies(faculty),
            )
            assert up.status_code == 200
            sub = await client.post(
                "/api/administrative-approvals",
                json={
                    "draft_id": aa_id,
                    "budget_file_id": bf_id,
                    "item_description": "Laser Printer",
                    "gst_rate": 0,
                    "mode_of_procurement": "GeM",
                    "justification": "Administrative office purchase",
                    "laboratory_office": "Registrar Office",
                    "nature_of_item": "Goods",
                    "item_category": "Assets",
                    "stock_availability": "No",
                    "basis_of_estimation": "Budgetary Quote",
                    "estimated_amount": 300000,
                    "generic_specification_declaration": True,
                    "items": [{"description": "Laser Printer", "quantity": 1, "unit_cost": 300000, "gst_rate": 0}],
                    "form_details": {
                        "nature_of_requirement": "Office",
                        "laboratory_office": "Registrar Office",
                        "basis_quotation_reference_number": "BQ-2026-001",
                        "basis_supplier_name": "Office Systems Ltd",
                        "basis_quoted_amount_including_gst": 300000,
                    },
                },
                cookies=_cookies(faculty),
            )
            assert sub.status_code == 200, sub.text

            # HOD approves -> routes to Registrar (NOT Dean P&D)
            hod_act = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "HOD forwards to Registrar"},
                cookies=_cookies(hod),
            )
            assert hod_act.status_code == 200
            assert hod_act.json()["pending_with"] == "Registrar"

            # Dean P&D must be rejected (403) when pending with Registrar
            wrong_act = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Wrong authority"},
                cookies=_cookies(dean_pd),
            )
            assert wrong_act.status_code == 403

            # Search by file_no works in AA list
            search_res = await client.get(f"/api/administrative-approvals?search={file_no}", cookies=_cookies(registrar))
            assert search_res.status_code == 200
            assert any(r["id"] == aa_id and r["file_no"] == file_no for r in search_res.json())

            # Registrar grants AA; file_no stays CAPEX
            reg_act = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Registrar grants"},
                cookies=_cookies(registrar),
            )
            assert reg_act.status_code == 200
            assert reg_act.json()["status"] == "Administrative Approval Granted"

            det = (await client.get(f"/api/administrative-approvals/{aa_id}", cookies=_cookies(registrar))).json()
            assert det["file_no"] == file_no
            assert det["budget_info"]["file_no"] == file_no
            assert det["budget_info"]["source_of_fund"] == "CAPEX (OH-35)"
            assert det["purchase_classification"] == "Office"
    finally:
        async with TestSessionLocal() as db:
            if aa_id:
                from app.models.administrative_approval import AdministrativeApproval, AdministrativeApprovalHistory, AdministrativeApprovalNominee
                await db.execute(AdministrativeApprovalHistory.__table__.delete().where(AdministrativeApprovalHistory.approval_id == aa_id))
                await db.execute(AdministrativeApprovalNominee.__table__.delete().where(AdministrativeApprovalNominee.approval_id == aa_id))
                aa_row = await db.get(AdministrativeApproval, aa_id)
                if aa_row:
                    await db.delete(aa_row)
            if bf_id:
                bm = await db.get(BudgetMaster, bf_id)
                if bm:
                    await db.delete(bm)
            await db.commit()
