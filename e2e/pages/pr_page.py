from __future__ import annotations

import re
from playwright.sync_api import Page, expect

from e2e.pages._nav import spa_goto


class PurchaseRequestPage:
    def __init__(self, page: Page) -> None:
        self.page = page

    def goto_list(self) -> None:
        spa_goto(self.page, "/pr")
        expect(self.page.locator("body")).to_contain_text(re.compile(r"Purchase|Indent", re.I), timeout=15000)

    def goto_detail(self, pr_id: int) -> None:
        spa_goto(self.page, f"/pr/{pr_id}")

    def goto_post_tender(self) -> None:
        spa_goto(self.page, "/post-tender")
        expect(self.page.locator("h1, h2").first).to_be_visible(timeout=15000)

    def goto_inventory(self) -> None:
        spa_goto(self.page, "/inventory/deliveries")
        expect(self.page.locator("body")).to_contain_text(re.compile(r"Deliver|GRN|Inventory", re.I), timeout=15000)

    def goto_assets(self) -> None:
        spa_goto(self.page, "/assets")
        expect(self.page.locator("body")).to_contain_text(re.compile(r"Asset", re.I), timeout=15000)
