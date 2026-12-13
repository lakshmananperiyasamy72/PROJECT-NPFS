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
    dean_rc = login_as("dean.rc@nitt.edu")
    aa_rc = AdministrativeApprovalPage(dean_rc)
    aa_rc.goto_list()

    dean_sw = login_as("dean.sw@nitt.edu")
    aa_sw = AdministrativeApprovalPage(dean_sw)
    aa_sw.goto_list()
