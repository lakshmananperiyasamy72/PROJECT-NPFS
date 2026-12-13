from __future__ import annotations

import re
from playwright.sync_api import Page, expect


def spa_goto(page: Page, path: str) -> None:
    """Navigate within the authenticated React Router SPA via links or history API and verify destination URL."""
    base_path = path.split("?")[0]
    link = page.locator(f"a[href='{path}'], a[href='{base_path}']").first
    if link.count() > 0 and link.is_visible():
        link.click()
    else:
        page.evaluate(
            "(targetPath) => { window.history.pushState({}, '', targetPath); window.dispatchEvent(new PopStateEvent('popstate')); }",
            path,
        )
    page.wait_for_load_state("networkidle")
    expect(page).to_have_url(re.compile(rf".*{re.escape(base_path)}(?:\?.*)?$"), timeout=15000)
