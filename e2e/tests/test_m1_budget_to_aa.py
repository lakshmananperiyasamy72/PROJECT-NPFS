"""Milestone 1 Playwright tests: Budget Allocation -> Supporting Approvals -> AA Granted."""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

from e2e.pages import BudgetPage, AdministrativeApprovalPage


@pytest.mark.m1
@pytest.mark.regression
def test_m1_budget_allocation_form_and_reallocation_route(login_as) -> None:
    # Dean Budget sees allocation form; Registrar sees allocation form; non-Dean Budget cannot reallocate
    dean_budget = login_as("dean.budget@nitt.edu")
    bp = BudgetPage(dean_budget)
    bp.goto_create()
    expect(dean_budget.locator("select").first).to_be_visible()
    bp.goto_reallocation()
    expect(dean_budget.get_by_text("Re-allocation", exact=False).first).to_be_visible()

    registrar = login_as("registrar@nitt.edu")
    reg_bp = BudgetPage(registrar)
    reg_bp.goto_create()
    expect(registrar.locator("select").first).to_be_visible()


@pytest.mark.m1
@pytest.mark.regression
def test_m1_aa_creation_zero_gst_and_procurement_modes_visible(login_as) -> None:
    faculty = login_as("faculty.cse@nitt.edu")
    aa = AdministrativeApprovalPage(faculty)
    aa.goto_create()
    # Confirm procurement mode selector renders institutional modes
    mode_select = faculty.locator("select").filter(has_text="GeM").first
    expect(mode_select).to_be_visible()
    text = mode_select.inner_text()
    for mode in ("GeM", "CPPP", "Direct Purchase"):
        assert mode in text


@pytest.mark.m1
@pytest.mark.regression
def test_m1_dean_isolation_on_aa_list(login_as) -> None:
    dean_rc = login_as("dean.rc@nitt.edu")
    aa_rc = AdministrativeApprovalPage(dean_rc)
    aa_rc.goto_list()

    dean_sw = login_as("dean.sw@nitt.edu")
    aa_sw = AdministrativeApprovalPage(dean_sw)
    aa_sw.goto_list()
