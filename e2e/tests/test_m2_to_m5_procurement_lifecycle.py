"""Milestones 2-5 Playwright tests: PR, Stores Received Orders, Tendering, TE, FS, PO, GRN, Assets & Bill Passing."""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

from e2e.pages import PurchaseRequestPage


@pytest.mark.m2
@pytest.mark.regression
def test_m2_purchase_requests_and_stores_views(login_as) -> None:
    sp = login_as("sp.stores@nitt.edu")
    pr_sp = PurchaseRequestPage(sp)
    pr_sp.goto_list()
    expect(sp.locator("body")).to_contain_text("Purchase")

    da = login_as("da.stores@nitt.edu")
    pr_da = PurchaseRequestPage(da)
    pr_da.goto_list()
    expect(da.locator("body")).to_contain_text("Purchase")


@pytest.mark.m3
@pytest.mark.regression
def test_m3_technical_evaluation_and_post_tender_routes(login_as) -> None:
    nominee = login_as("faculty1.cse@nitt.edu")
    pr_nom = PurchaseRequestPage(nominee)
    pr_nom.goto_list()

    director = login_as("director@nitt.edu")
    pr_dir = PurchaseRequestPage(director)
    pr_dir.goto_post_tender()


@pytest.mark.m4
@pytest.mark.m5
@pytest.mark.regression
def test_m4_m5_inventory_delivery_grn_and_assets_routes(login_as) -> None:
    sp = login_as("sp.stores@nitt.edu")
    pr_sp = PurchaseRequestPage(sp)
    pr_sp.goto_inventory()
    pr_sp.goto_assets()
    expect(sp.locator("body")).to_contain_text("Asset")
