"""Smoke Playwright tests: login, authority dashboards, and session isolation."""
from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from e2e.pages import DashboardPage, BudgetPage, AdministrativeApprovalPage


AUTHORITY_ACCOUNTS = [
    ("dean.budget@nitt.edu", "Dean"),
    ("dean.pd@nitt.edu", "Dean"),
    ("dean.rc@nitt.edu", "Dean"),
    ("dean.sw@nitt.edu", "Dean"),
    ("registrar@nitt.edu", "Registrar"),
    ("director@nitt.edu", "Director"),
    ("hod.cse@nitt.edu", "Dashboard"),
    ("faculty.cse@nitt.edu", "Dashboard"),
    ("sp.stores@nitt.edu", "Dashboard"),
    ("da.stores@nitt.edu", "Dashboard"),
]


@pytest.mark.smoke
def test_unauthenticated_redirects_to_login(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}/dashboard")
    page.wait_for_url("**/login**", timeout=10000)
    expect(page.locator("input[type='email'], input[name='email']")).to_be_visible()


@pytest.mark.smoke
@pytest.mark.parametrize("email,expected_text", AUTHORITY_ACCOUNTS)
def test_authority_login_and_dashboard_render(login_as, email: str, expected_text: str) -> None:
    page = login_as(email)
    dash = DashboardPage(page)
    dash.goto()
    dash.assert_loaded()
    dash.assert_role_heading_contains(expected_text)


@pytest.mark.smoke
def test_m1_budget_and_aa_pages_accessible(login_as) -> None:
    dean_pd = login_as("dean.pd@nitt.edu")
    bp = BudgetPage(dean_pd)
    bp.goto_list()

    faculty = login_as("faculty.cse@nitt.edu")
    aa = AdministrativeApprovalPage(faculty)
    aa.goto_list()
    aa.goto_supporting_approvals()
