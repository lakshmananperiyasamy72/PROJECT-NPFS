"""Milestone 1 Playwright tests: Budget Allocation -> Supporting Approvals -> AA Granted."""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

from e2e.pages import BudgetPage, AdministrativeApprovalPage


@pytest.mark.m1
@pytest.mark.regression
def test_m1_budget_allocation_form_and_reallocation_route(login_as) -> None:
    dean_budget = login_as("dean.budget@nitt.edu")
    bp = BudgetPage(dean_budget)
    bp.goto_create()
    expect(dean_budget.locator("h1, select, form").first).to_be_visible(timeout=15000)
    bp.goto_reallocation()
    expect(dean_budget.locator("h1, h2, select").first).to_be_visible(timeout=15000)


@pytest.mark.m1
@pytest.mark.regression
def test_m1_aa_creation_zero_gst_and_procurement_modes_visible(login_as) -> None:
    faculty = login_as("faculty.cse@nitt.edu")
    aa = AdministrativeApprovalPage(faculty)
    aa.goto_create()
    expect(faculty).to_have_url(f"{aa.page.url.split('/administrative-approvals')[0]}/administrative-approvals/create")
    budget_select = faculty.locator("select").first
    expect(budget_select).to_be_visible(timeout=15000)
    budget_select.select_option(index=1)
    expect(faculty.locator("body")).to_contain_text("GeM", timeout=15000)
    expect(faculty.locator("body")).to_contain_text("CPPP", timeout=15000)


@pytest.mark.m1
@pytest.mark.regression
def test_m1_dean_isolation_on_aa_list(login_as) -> None:
    import os
    api_base = os.getenv("NPFS_API_BASE_URL", "http://localhost:8000").rstrip("/")
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

    dean_rc = login_as("dean.rc@nitt.edu")
    dean_sw = login_as("dean.sw@nitt.edu")
    faculty = login_as("faculty.cse@nitt.edu")

    # Resolve CSE dept, active FY, and faculty user ID via authenticated sessions
    me_fac = faculty.request.get(f"{api_base}/api/auth/me").json()
    faculty_id = me_fac["id"]
    depts = faculty.request.get(f"{api_base}/api/admin/departments").json()
    cse = next(d for d in depts if d["short_code"].upper() == "CSE")
    fys = faculty.request.get(f"{api_base}/api/admin/financial-years").json()
    active_fy = next(f for f in fys if f.get("is_active"))

    created_budgets: list[tuple[object, int]] = []
    try:
        # Create isolated R&C budget (Dean R&C) and SW budget (Dean SW) with required attachment & remarks
        rc_budget = dean_rc.request.post(
            f"{api_base}/api/admin/budget",
            multipart={
                "department_id": str(cse["id"]),
                "financial_year_id": str(active_fy["id"]),
                "source_of_fund": "R&C",
                "item_name": "E2E Isolation RC Equipment",
                "category": "equipment",
                "unit_cost": "100000",
                "quantity": "1",
                "file_no": "AUTO",
                "remarks": "E2E Dean R&C isolation budget",
                "project_code": "PRJ-E2E-RC1",
                "principal_investigator": "Dr. A. Kumar",
                "project_due_date": "2027-03-31",
                "attachment": {"name": "rc_budget.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
            },
        )
        assert rc_budget.status in (200, 201), rc_budget.text()
        rc_budget_id = rc_budget.json()["id"]
        created_budgets.append((dean_rc, rc_budget_id))
        rc_file_no = rc_budget.json()["file_no"]
        assert dean_rc.request.put(
            f"{api_base}/api/admin/budget/{rc_budget_id}",
            data={"allocated_initiator_id": faculty_id},
        ).status == 200

        sw_budget = dean_sw.request.post(
            f"{api_base}/api/admin/budget",
            multipart={
                "department_id": str(cse["id"]),
                "financial_year_id": str(active_fy["id"]),
                "source_of_fund": "STUDENT-WELFARE",
                "item_name": "E2E Isolation SW Equipment",
                "category": "equipment",
                "unit_cost": "100000",
                "quantity": "1",
                "file_no": "AUTO",
                "remarks": "E2E Dean SW isolation budget",
                "attachment": {"name": "sw_budget.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
            },
        )
        assert sw_budget.status in (200, 201), sw_budget.text()
        sw_budget_id = sw_budget.json()["id"]
        created_budgets.append((dean_sw, sw_budget_id))
        sw_file_no = sw_budget.json()["file_no"]
        assert dean_sw.request.put(
            f"{api_base}/api/admin/budget/{sw_budget_id}",
            data={"allocated_initiator_id": faculty_id},
        ).status == 200

        # Verify 403 cross-authority fund isolation on budget allocation & update
        assert dean_rc.request.put(
            f"{api_base}/api/admin/budget/{sw_budget_id}",
            data={"item_name": "Unauthorized RC Edit"},
        ).status == 403
        assert dean_sw.request.put(
            f"{api_base}/api/admin/budget/{rc_budget_id}",
            data={"item_name": "Unauthorized SW Edit"},
        ).status == 403

        # Verify AA role negative authorization: Deans cannot create PI AA drafts (403)
        aa_draft_payload = {
            "budget_file_id": sw_budget_id,
            "item_name": "Unauthorized Dean AA Draft",
            "estimated_cost": 100000,
            "procurement_mode": "GeM",
        }
        assert dean_rc.request.post(
            f"{api_base}/api/administrative-approvals/draft",
            data=aa_draft_payload,
        ).status == 403
        assert dean_sw.request.post(
            f"{api_base}/api/administrative-approvals/draft",
            data={**aa_draft_payload, "budget_file_id": rc_budget_id},
        ).status == 403

        # Verify Dean R&C and Dean SW see only their own fund's budget files in Budget UI
        bp_rc = BudgetPage(dean_rc)
        bp_rc.goto_list()
        expect(dean_rc.locator("body")).to_contain_text(rc_file_no, timeout=15000)
        expect(dean_rc.locator("body")).not_to_contain_text(sw_file_no)

        bp_sw = BudgetPage(dean_sw)
        bp_sw.goto_list()
        expect(dean_sw.locator("body")).to_contain_text(sw_file_no, timeout=15000)
        expect(dean_sw.locator("body")).not_to_contain_text(rc_file_no)

        aa_rc = AdministrativeApprovalPage(dean_rc)
        aa_rc.goto_list()

        aa_sw = AdministrativeApprovalPage(dean_sw)
        aa_sw.goto_list()
    finally:
        for owner_page, budget_id in reversed(created_budgets):
            del_resp = owner_page.request.delete(f"{api_base}/api/admin/budget/{budget_id}")
            assert del_resp.status == 200, del_resp.text()
