from __future__ import annotations

from playwright.sync_api import Page, expect


class DashboardPage:
    def __init__(self, page: Page) -> None:
        self.page = page

    def goto(self) -> None:
        self.page.goto("/dashboard")
        self.page.wait_for_load_state("networkidle")

    def assert_loaded(self) -> None:
        expect(self.page.locator("h1, h2").first).to_be_visible()

    def assert_role_heading_contains(self, text: str) -> None:
        expect(self.page.get_by_text(text, exact=False).first).to_be_visible()

    def open_budget_management(self) -> None:
        self.page.goto("/budget")
        self.page.wait_for_load_state("networkidle")

    def open_administrative_approvals(self) -> None:
        self.page.goto("/administrative-approvals")
        self.page.wait_for_load_state("networkidle")

    def open_purchase_requests(self) -> None:
        self.page.goto("/prs")
        self.page.wait_for_load_state("networkidle")
