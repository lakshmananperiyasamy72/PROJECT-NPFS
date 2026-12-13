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

    dean_rc = login_as("dean.rc@nitt.edu")
    dean_sw = login_as("dean.sw@nitt.edu")
    faculty = login_as("faculty.cse@nitt.edu")

    # Resolve CSE dept and active FY via authenticated faculty session
    depts = faculty.request.get(f"{api_base}/api/admin/departments").json()
    cse = next(d for d in depts if d["short_code"].upper() == "CSE")
    fys = faculty.request.get(f"{api_base}/api/admin/financial-years").json()
    active_fy = next(f for f in fys if f.get("is_active"))

    # Create isolated R&C budget (Dean R&C) and SW budget (Dean SW)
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
        },
    )
    assert rc_budget.status in (200, 201), rc_budget.text()
    rc_budget_id = rc_budget.json()["id"]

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
        },
    )
    assert sw_budget.status in (200, 201), sw_budget.text()
    sw_budget_id = sw_budget.json()["id"]

    # Create draft AAs under each budget and verify cross-authority isolation in UI & API (403)
    rc_aa = faculty.request.post(
        f"{api_base}/api/administrative-approvals",
        json={
            "budget_id": rc_budget_id,
            "purchase_category": "Equipment",
            "procurement_mode": "GeM",
            "purchase_type": "Research",
            "nature_of_requirement": "Research",
            "justification": "E2E Dean R&C isolation check",
            "items": [{"item_name": "RC Sensor", "quantity": 1, "unit_cost": 50000.0, "gst_rate": 0.0}],
        },
    )
    assert rc_aa.status in (200, 201), rc_aa.text()
    rc_aa_no = rc_aa.json()["aa_number"]
    rc_aa_id = rc_aa.json()["id"]

    sw_aa = faculty.request.post(
        f"{api_base}/api/administrative-approvals",
        json={
            "budget_id": sw_budget_id,
            "purchase_category": "Equipment",
            "procurement_mode": "GeM",
            "purchase_type": "Academic",
            "nature_of_requirement": "Student Welfare",
            "justification": "E2E Dean SW isolation check",
            "items": [{"item_name": "SW Kit", "quantity": 1, "unit_cost": 50000.0, "gst_rate": 0.0}],
        },
    )
    assert sw_aa.status in (200, 201), sw_aa.text()
    sw_aa_no = sw_aa.json()["aa_number"]
    sw_aa_id = sw_aa.json()["id"]

    # Verify 403 cross-authority detail access
    assert dean_rc.request.get(f"{api_base}/api/administrative-approvals/{sw_aa_id}").status == 403
    assert dean_sw.request.get(f"{api_base}/api/administrative-approvals/{rc_aa_id}").status == 403

    aa_rc = AdministrativeApprovalPage(dean_rc)
    aa_rc.goto_list()
    expect(dean_rc.locator("body")).to_contain_text(rc_aa_no, timeout=15000)
    expect(dean_rc.locator("body")).not_to_contain_text(sw_aa_no)

    aa_sw = AdministrativeApprovalPage(dean_sw)
    aa_sw.goto_list()
    expect(dean_sw.locator("body")).to_contain_text(sw_aa_no, timeout=15000)
    expect(dean_sw.locator("body")).not_to_contain_text(rc_aa_no)
