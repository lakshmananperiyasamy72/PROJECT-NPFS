from __future__ import annotations

from playwright.sync_api import Page, expect


class BudgetPage:
    def __init__(self, page: Page) -> None:
        self.page = page

    def goto_list(self) -> None:
        self.page.goto("/budget")
        self.page.wait_for_load_state("networkidle")
        expect(self.page.get_by_text("Budget", exact=False).first).to_be_visible()

    def goto_create(self) -> None:
        self.page.goto("/budget/create")
        self.page.wait_for_load_state("networkidle")
        expect(self.page.locator("form").first).to_be_visible(timeout=15000)

    def goto_reallocation(self) -> None:
        self.page.goto("/budget/create?mode=reallocate")
        self.page.wait_for_load_state("networkidle")
