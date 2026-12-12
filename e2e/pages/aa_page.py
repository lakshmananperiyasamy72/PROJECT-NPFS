from __future__ import annotations

from playwright.sync_api import Page, expect


class AdministrativeApprovalPage:
    def __init__(self, page: Page) -> None:
        self.page = page

    def goto_list(self) -> None:
        self.page.goto("/administrative-approvals")
        self.page.wait_for_load_state("networkidle")
        expect(self.page.get_by_text("Administrative Approval", exact=False).first).to_be_visible()

    def goto_create(self, budget_id: int | None = None) -> None:
        url = f"/administrative-approvals/create?budget_id={budget_id}" if budget_id else "/administrative-approvals/create"
        self.page.goto(url)
        self.page.wait_for_load_state("networkidle")
        expect(self.page.locator("h1, form").first).to_be_visible(timeout=15000)

    def goto_detail(self, aa_id: int) -> None:
        self.page.goto(f"/administrative-approvals/{aa_id}")
        self.page.wait_for_load_state("networkidle")

    def goto_supporting_approvals(self) -> None:
        self.page.goto("/supporting-approvals")
        self.page.wait_for_load_state("networkidle")
