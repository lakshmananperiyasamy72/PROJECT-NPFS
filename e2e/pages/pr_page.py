from __future__ import annotations

from playwright.sync_api import Page

from e2e.pages._nav import spa_goto


class PurchaseRequestPage:
    def __init__(self, page: Page) -> None:
        self.page = page

    def goto_list(self) -> None:
        spa_goto(self.page, "/pr")

    def goto_detail(self, pr_id: int) -> None:
        spa_goto(self.page, f"/pr/{pr_id}")

    def goto_post_tender(self) -> None:
        spa_goto(self.page, "/post-tender")

    def goto_inventory(self) -> None:
        spa_goto(self.page, "/inventory/deliveries")

    def goto_assets(self) -> None:
        spa_goto(self.page, "/assets")
