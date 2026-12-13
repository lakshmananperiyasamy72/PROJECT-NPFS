from __future__ import annotations

from playwright.sync_api import Page, expect

from e2e.pages._nav import spa_goto


class AdministrativeApprovalPage:
    def __init__(self, page: Page) -> None:
        self.page = page

    def goto_list(self) -> None:
        spa_goto(self.page, "/administrative-approvals")
        expect(self.page.get_by_text("Administrative Approval", exact=False).first).to_be_visible()

    def goto_create(self, budget_id: int | None = None) -> None:
        url = f"/administrative-approvals/create?budget_id={budget_id}" if budget_id else "/administrative-approvals/create"
        spa_goto(self.page, url)
        expect(self.page.locator("h1, form").first).to_be_visible(timeout=15000)

    def goto_detail(self, aa_id: int) -> None:
        spa_goto(self.page, f"/administrative-approvals/{aa_id}")

    def goto_supporting_approvals(self) -> None:
        spa_goto(self.page, "/supporting-approvals")
