from __future__ import annotations

from playwright.sync_api import Page, expect


class LoginPage:
    def __init__(self, page: Page) -> None:
        self.page = page

    def goto(self) -> None:
        self.page.goto("/login")
        expect(self.page.locator("input[type='email'], input[name='email']")).to_be_visible()

    def login(self, email: str, password: str = "password") -> None:
        self.page.locator("input[type='email'], input[name='email']").fill(email)
        self.page.locator("input[type='password'], input[name='password']").fill(password)
        self.page.locator("button[type='submit']").click()
        self.page.wait_for_url(lambda url: "/login" not in url, timeout=15000)
        self.page.wait_for_load_state("networkidle")
