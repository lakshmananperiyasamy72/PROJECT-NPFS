from __future__ import annotations

from playwright.sync_api import Page


def spa_goto(page: Page, path: str) -> None:
    """Navigate within the authenticated React Router SPA without triggering RefreshRedirect."""
    page.evaluate(
        "(targetPath) => { window.history.pushState({}, '', targetPath); window.dispatchEvent(new PopStateEvent('popstate')); }",
        path,
    )
    page.wait_for_load_state("networkidle")
