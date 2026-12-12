from __future__ import annotations

from playwright.sync_api import Page, expect


class PurchaseRequestPage:
    def __init__(self, page: Page) -> None:
        self.page = page

    def goto_list(self) -> None:
        self.page.goto("/prs")
        self.page.wait_for_load_state("networkidle")

    def goto_detail(self, pr_id: int) -> None:
        self.page.goto(f"/prs/{pr_id}")
        self.page.wait_for_load_state("networkidle")

    def goto_post_tender(self) -> None:
        self.page.goto("/post-tender")
        self.page.wait_for_load_state("networkidle")

    def goto_inventory(self) -> None:
        self.page.goto("/inventory")
        self.page.wait_for_load_state("networkidle")

    def goto_assets(self) -> None:
        self.page.goto("/assets")
        self.page.wait_for_load_state("networkidle")
