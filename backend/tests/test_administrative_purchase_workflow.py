"""End-to-end tests for the Administrative Purchase Workflow (Registrar -> Superintendent -> DA -> Superintendent -> Competent Authority)."""
import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.main import app
from app.core.security import COOKIE_NAME, create_access_token, get_password_hash
from app.models.user import User, Department, RoleManager
from app.models.budget import BudgetMaster, FinancialYear
from app.models.administrative_approval import (
    AdministrativeApproval,
    AdministrativeApprovalHistory,
    AdministrativeApprovalNominee,
)
from tests.conftest import TestSessionLocal


def _cookies(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id)})
    return {COOKIE_NAME: token}


@pytest.mark.asyncio
async def test_administrative_capex_workflow_permissions_and_pdf():
    async with TestSessionLocal() as db:
        registrar = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "registrar@nitt.edu"))).scalar_one()
        sp = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "sp.stores@nitt.edu"))).scalar_one()
        da = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "da.stores@nitt.edu"))).scalar_one()
        hod_cse = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        faculty_cse = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        dean_pd = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "dean.pd@nitt.edu"))).scalar_one()
        admin_sec = (await db.execute(select(Department).where(Department.short_code == "ADMINISTRATIVE"))).scalar_one()
        fy = (await db.execute(select(FinancialYear).where(FinancialYear.is_active.is_(True)))).scalar_one()
        da_role = (await db.execute(select(RoleManager).where(RoleManager.value == "dealing_assistant"))).scalar_one()

        # Create a second DA to verify unauthorized DA isolation
        other_da = User(
            title="Mr.",
            name="Other DA",
            email="other.da.qa@nitt.edu",
            hashed_password=get_password_hash("password"),
            designation="Dealing Assistant",
            gender="male",
            role_id=da_role.id,
            department_id=None,
            is_active=True,
            is_approved=True,
        )
        db.add(other_da)
        await db.commit()
        await db.refresh(other_da)

    bf_id = None
    aa_id = None
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Registrar allocates CAPEX (OH-35) to Administrative Section (ADMINISTRATIVE)
            alloc = await client.post(
                "/api/admin/budget",
                data={
                    "department_id": str(admin_sec.id),
                    "financial_year_id": str(fy.id),
                    "source_of_fund": "CAPEX (OH-35)",
                    "purchase_classification": "Administrative",
                    "item_name": "Administrative Office Server",
                    "category": "computer",
                    "unit_cost": "300000",
                    "quantity": "1",
                    "file_no": "AUTO",
                    "remarks": "CAPEX administrative section allocation",
                },
                files={"attachment": ("sanction.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                cookies=_cookies(registrar),
            )
            assert alloc.status_code == 200, alloc.text
            bf_id = alloc.json()["id"]
            file_no = alloc.json()["file_no"]
            assert file_no.startswith("NITT/F.NO.")
            assert f"/CAPEX/{fy.label.upper()}/ADMINISTRATIVE" in file_no
            assert alloc.json()["department_unit_type"] == "administrative"

            # 2. Unauthorized user (HOD CSE) cannot assign DA for administrative section
            bad_assign = await client.post(
                f"/api/budget/files/{bf_id}/assign-da",
                json={"allocated_initiator_id": da.id},
                cookies=_cookies(hod_cse),
            )
            assert bad_assign.status_code == 403

            # Non-DA user cannot be assigned as initiator on administrative section
            bad_target = await client.post(
                f"/api/budget/files/{bf_id}/assign-da",
                json={"allocated_initiator_id": faculty_cse.id},
                cookies=_cookies(sp),
            )
            assert bad_target.status_code == 400

            # 3. Superintendent sees eligible DAs and assigns DA Stores
            das_res = await client.get("/api/budget/dealing-assistants", cookies=_cookies(sp))
            assert das_res.status_code == 200
            assert any(item["id"] == da.id for item in das_res.json())

            assign_res = await client.post(
                f"/api/budget/files/{bf_id}/assign-da",
                json={"allocated_initiator_id": da.id},
                cookies=_cookies(sp),
            )
            assert assign_res.status_code == 200, assign_res.text

            # 4. Unassigned DA and CSE faculty cannot see or prepare AA for this budget
            other_files = await client.get("/api/budget/files", cookies=_cookies(other_da))
            assert other_files.status_code == 200
            assert all(f["id"] != bf_id for f in other_files.json())

            unauth_draft = await client.post(
                "/api/administrative-approvals/draft",
                json={"budget_file_id": bf_id, "mode_of_procurement": "GeM", "items": [{"description": "Server", "quantity": 1, "unit_cost": 300000, "gst_rate": 0}]},
                cookies=_cookies(other_da),
            )
            assert unauth_draft.status_code == 403

            unauth_fac = await client.post(
                "/api/administrative-approvals/draft",
                json={"budget_file_id": bf_id, "mode_of_procurement": "GeM", "items": [{"description": "Server", "quantity": 1, "unit_cost": 300000, "gst_rate": 0}]},
                cookies=_cookies(faculty_cse),
            )
            assert unauth_fac.status_code == 403

            # 5. Assigned DA sees file and prepares + submits AA
            da_files = await client.get("/api/budget/files", cookies=_cookies(da))
            assert da_files.status_code == 200
            assert any(f["id"] == bf_id and f["file_no"] == file_no for f in da_files.json())

            draft = await client.post(
                "/api/administrative-approvals/draft",
                json={
                    "budget_file_id": bf_id,
                    "mode_of_procurement": "GeM",
                    "justification": "Office server upgrade",
                    "laboratory_office": "Administrative Section",
                    "nature_of_item": "Goods",
                    "basis_of_estimation": "Budgetary Quote",
                    "estimated_amount": 300000,
                    "generic_specification_declaration": True,
                    "items": [{"description": "Office Server", "quantity": 1, "unit_cost": 300000, "gst_rate": 0}],
                    "form_details": {
                        "nature_of_requirement": "Office",
                        "laboratory_office": "Administrative Section",
                        "basis_quotation_reference_number": "BQ-ADM-001",
                        "basis_supplier_name": "Admin Tech Pvt Ltd",
                        "basis_quoted_amount_including_gst": 300000,
                    },
                },
                cookies=_cookies(da),
            )
            assert draft.status_code == 200, draft.text
            aa_id = draft.json()["id"]

            up = await client.post(
                f"/api/administrative-approvals/{aa_id}/attachment?doc_type=basis_of_estimation",
                files={"file": ("boe.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                cookies=_cookies(da),
            )
            assert up.status_code == 200

            sub = await client.post(
                "/api/administrative-approvals",
                json={
                    "draft_id": aa_id,
                    "budget_file_id": bf_id,
                    "item_description": "Office Server",
                    "gst_rate": 0,
                    "mode_of_procurement": "GeM",
                    "justification": "Office server upgrade",
                    "laboratory_office": "Administrative Section",
                    "nature_of_item": "Goods",
                    "item_category": "Assets",
                    "stock_availability": "No",
                    "basis_of_estimation": "Budgetary Quote",
                    "estimated_amount": 300000,
                    "generic_specification_declaration": True,
                    "items": [{"description": "Office Server", "quantity": 1, "unit_cost": 300000, "gst_rate": 0}],
                    "form_details": {
                        "nature_of_requirement": "Office",
                        "laboratory_office": "Administrative Section",
                        "basis_quotation_reference_number": "BQ-ADM-001",
                        "basis_supplier_name": "Admin Tech Pvt Ltd",
                        "basis_quoted_amount_including_gst": 300000,
                    },
                },
                cookies=_cookies(da),
            )
            assert sub.status_code == 200, sub.text

            det_sp = (await client.get(f"/api/administrative-approvals/{aa_id}", cookies=_cookies(sp))).json()
            assert det_sp["pending_with"] == "Superintendent"
            assert det_sp["file_no"] == file_no

            # 6. Registrar / HOD CSE / Dean P&D cannot skip Superintendent
            for wrong_user in (registrar, hod_cse, dean_pd):
                r_wrong = await client.post(
                    f"/api/administrative-approvals/{aa_id}/action",
                    json={"action": "Approve", "remarks": "Attempt skip"},
                    cookies=_cookies(wrong_user),
                )
                assert r_wrong.status_code == 403

            # 7. Superintendent returns to DA -> DA resubmits -> Superintendent forwards to Registrar
            ret = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Send Back", "remarks": "Clarify rack mount requirement"},
                cookies=_cookies(sp),
            )
            assert ret.status_code == 200
            assert ret.json()["status"] == "Returned to PI"
            assert ret.json()["pending_with"] == "PI"

            resub = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Updated specifications", "total_cost": 300000, "gst_amount": 0},
                cookies=_cookies(da),
            )
            assert resub.status_code == 200
            assert resub.json()["pending_with"] == "Superintendent"

            sp_fwd = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Verified by Superintendent Stores"},
                cookies=_cookies(sp),
            )
            assert sp_fwd.status_code == 200
            assert sp_fwd.json()["pending_with"] == "Registrar"

            # Dean P&D cannot approve when pending with Registrar
            wrong_dean = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Wrong Dean"},
                cookies=_cookies(dean_pd),
            )
            assert wrong_dean.status_code == 403

            # 8. Registrar grants AA -> Administrative Approval Granted & PDF generated
            reg_ok = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Sanctioned by Registrar"},
                cookies=_cookies(registrar),
            )
            assert reg_ok.status_code == 200
            assert reg_ok.json()["status"] == "Administrative Approval Granted"

            final_det = (await client.get(f"/api/administrative-approvals/{aa_id}", cookies=_cookies(registrar))).json()
            assert final_det["file_no"] == file_no
            assert "/ADMINISTRATIVE/" in final_det["aa_number"]
            assert final_det["budget_info"]["file_no"] == file_no

            pdf_res = await client.get(f"/api/administrative-approvals/{aa_id}/print", cookies=_cookies(registrar))
            assert pdf_res.status_code == 200
            ct = pdf_res.headers.get("content-type", "")
            assert ("application/pdf" in ct and pdf_res.content.startswith(b"%PDF")) or (
                "text/html" in ct and file_no in pdf_res.text
            )
    finally:
        async with TestSessionLocal() as db:
            if aa_id:
                await db.execute(AdministrativeApprovalHistory.__table__.delete().where(AdministrativeApprovalHistory.approval_id == aa_id))
                await db.execute(AdministrativeApprovalNominee.__table__.delete().where(AdministrativeApprovalNominee.approval_id == aa_id))
                aa_row = await db.get(AdministrativeApproval, aa_id)
                if aa_row:
                    await db.delete(aa_row)
            if bf_id:
                bm = await db.get(BudgetMaster, bf_id)
                if bm:
                    await db.delete(bm)
            od = (await db.execute(select(User).where(User.email == "other.da.qa@nitt.edu"))).scalar_one_or_none()
            if od:
                await db.delete(od)
            await db.commit()


@pytest.mark.asyncio
async def test_administrative_revex_registrar_section_high_value_route_to_director():
    async with TestSessionLocal() as db:
        registrar = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "registrar@nitt.edu"))).scalar_one()
        sp = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "sp.stores@nitt.edu"))).scalar_one()
        da = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "da.stores@nitt.edu"))).scalar_one()
        dean_pd = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "dean.pd@nitt.edu"))).scalar_one()
        director = (await db.execute(select(User).options(selectinload(User.role)).where(User.email == "director@nitt.edu"))).scalar_one()
        reg_sec = (await db.execute(select(Department).where(Department.short_code == "REGISTRAR"))).scalar_one()
        fy = (await db.execute(select(FinancialYear).where(FinancialYear.is_active.is_(True)))).scalar_one()

    bf_id = None
    aa_id = None
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            alloc = await client.post(
                "/api/admin/budget",
                data={
                    "department_id": str(reg_sec.id),
                    "financial_year_id": str(fy.id),
                    "source_of_fund": "REVEX (OH-31)",
                    "purchase_classification": "Administrative",
                    "item_name": "Campus Wide AMC",
                    "category": "computer",
                    "unit_cost": "1200000",
                    "quantity": "1",
                    "file_no": "AUTO",
                    "remarks": "REVEX high-value administrative procurement",
                },
                files={"attachment": ("sanction.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                cookies=_cookies(registrar),
            )
            assert alloc.status_code == 200, alloc.text
            bf_id = alloc.json()["id"]
            file_no = alloc.json()["file_no"]
            assert f"/REVEX/{fy.label.upper()}/REGISTRAR" in file_no

            assign_res = await client.post(
                f"/api/budget/files/{bf_id}/assign-da",
                json={"allocated_initiator_id": da.id},
                cookies=_cookies(sp),
            )
            assert assign_res.status_code == 200

            draft = await client.post(
                "/api/administrative-approvals/draft",
                json={
                    "budget_file_id": bf_id,
                    "mode_of_procurement": "GeM",
                    "justification": "Annual Maintenance Contract",
                    "laboratory_office": "Registrar Office",
                    "nature_of_item": "Services",
                    "basis_of_estimation": "Budgetary Quote",
                    "estimated_amount": 1200000,
                    "generic_specification_declaration": True,
                    "items": [{"description": "Campus AMC", "quantity": 1, "unit_cost": 1200000, "gst_rate": 0}],
                    "form_details": {
                        "nature_of_requirement": "Office",
                        "laboratory_office": "Registrar Office",
                        "basis_quotation_reference_number": "BQ-REG-002",
                        "basis_supplier_name": "Service Corp",
                        "basis_quoted_amount_including_gst": 1200000,
                    },
                },
                cookies=_cookies(da),
            )
            assert draft.status_code == 200
            aa_id = draft.json()["id"]
            await client.post(
                f"/api/administrative-approvals/{aa_id}/attachment?doc_type=basis_of_estimation",
                files={"file": ("boe.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
                cookies=_cookies(da),
            )
            sub = await client.post(
                "/api/administrative-approvals",
                json={
                    "draft_id": aa_id,
                    "budget_file_id": bf_id,
                    "item_description": "Campus AMC",
                    "gst_rate": 0,
                    "mode_of_procurement": "GeM",
                    "justification": "Annual Maintenance Contract",
                    "laboratory_office": "Registrar Office",
                    "nature_of_item": "Services",
                    "item_category": "Assets",
                    "stock_availability": "No",
                    "basis_of_estimation": "Budgetary Quote",
                    "estimated_amount": 1200000,
                    "generic_specification_declaration": True,
                    "items": [{"description": "Campus AMC", "quantity": 1, "unit_cost": 1200000, "gst_rate": 0}],
                    "form_details": {
                        "nature_of_requirement": "Office",
                        "laboratory_office": "Registrar Office",
                        "basis_quotation_reference_number": "BQ-REG-002",
                        "basis_supplier_name": "Service Corp",
                        "basis_quoted_amount_including_gst": 1200000,
                    },
                },
                cookies=_cookies(da),
            )
            assert sub.status_code == 200, sub.text

            # Sequence above 10L: Superintendent -> Dean P&D -> Registrar -> Director
            s1 = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Superintendent forwards"},
                cookies=_cookies(sp),
            )
            assert s1.status_code == 200
            assert s1.json()["pending_with"] == "Dean P&D"

            s2 = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Dean P&D recommends"},
                cookies=_cookies(dean_pd),
            )
            assert s2.status_code == 200
            assert s2.json()["pending_with"] == "Registrar"

            s3 = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Registrar recommends"},
                cookies=_cookies(registrar),
            )
            assert s3.status_code == 200
            assert s3.json()["pending_with"] == "Director"

            s4 = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Director approves"},
                cookies=_cookies(director),
            )
            assert s4.status_code == 200
            assert s4.json()["status"] == "Administrative Approval Granted"
    finally:
        async with TestSessionLocal() as db:
            if aa_id:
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
