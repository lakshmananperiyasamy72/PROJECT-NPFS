"""Playwright pytest fixtures with isolated per-authority browser sessions and failure artifacts."""
from __future__ import annotations

import os
from typing import Any, Callable

import pytest
from playwright.sync_api import BrowserContext, Page


BASE_URL = os.getenv("NPFS_BASE_URL", "http://localhost:5174").rstrip("/")
DEMO_PASSWORD = os.getenv("NPFS_DEMO_PASSWORD", "password")


@pytest.fixture(scope="session")
def base_url() -> str:
    return BASE_URL


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args: dict) -> dict:
    headed = os.getenv("PW_HEADED", "").strip().lower() in {"1", "true", "yes"}
    return {
        **browser_type_launch_args,
        "headless": not headed,
    }


@pytest.fixture
def isolated_context(new_context: Callable[..., BrowserContext], base_url: str) -> Callable[[], BrowserContext]:
    """Factory creating pytest-playwright managed contexts so failure artifacts record while sessions stay isolated."""

    def _create(**kwargs: Any) -> BrowserContext:
        return new_context(base_url=base_url, viewport={"width": 1440, "height": 900}, **kwargs)

    return _create


@pytest.fixture
def login_as(isolated_context: Callable[[], BrowserContext]) -> Callable[[str, str], Page]:
    """Return a fresh authenticated Playwright Page for any authority account."""
    from e2e.pages.login_page import LoginPage

    def _login(email: str, password: str = DEMO_PASSWORD) -> Page:
        ctx = isolated_context()
        page = ctx.new_page()
        lp = LoginPage(page)
        lp.goto()
        lp.login(email, password)
        return page

    return _login
