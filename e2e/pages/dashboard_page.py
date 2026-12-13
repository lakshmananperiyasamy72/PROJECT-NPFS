from __future__ import annotations

import re
from playwright.sync_api import Page, expect

from e2e.pages._nav import spa_goto


class DashboardPage:
    def __init__(self, page: Page) -> None:
        self.page = page

    def goto(self) -> None:
        open_btn = self.page.get_by_role("link", name=re.compile(r"Open Dashboard|Dashboard", re.I)).first
        if open_btn.count() > 0 and open_btn.is_visible():
            open_btn.click()
            self.page.wait_for_load_state("networkidle")
        else:
            spa_goto(self.page, "/dashboard")
        expect(self.page).to_have_url(re.compile(r".*/dashboard$"), timeout=15000)

    def assert_loaded(self) -> None:
        expect(self.page).to_have_url(re.compile(r".*/dashboard$"), timeout=15000)
        expect(self.page.locator("h1, h2").first).to_be_visible()

    def assert_role_heading_contains(self, text: str) -> None:
        expect(self.page.get_by_text(text, exact=False).first).to_be_visible()

    def open_budget_management(self) -> None:
        spa_goto(self.page, "/budget")

    def open_administrative_approvals(self) -> None:
        spa_goto(self.page, "/administrative-approvals")

    def open_purchase_requests(self) -> None:
        spa_goto(self.page, "/pr")
