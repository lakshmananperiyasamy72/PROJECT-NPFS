"""Pytest configuration and isolated database/storage fixtures for backend tests."""
import os
import sys
import asyncio
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _resolve_test_database_url() -> str:
    explicit = os.getenv("TEST_DATABASE_URL", "").strip()
    if explicit:
        url = explicit
    else:
        raw = os.getenv(
            "DATABASE_URL",
            "postgresql+asyncpg://nitinventory:nitinventory_secret@db:5432/nitinventory_test",
        )
        parsed = urlparse(raw)
        db_name = parsed.path.lstrip("/") or "nitinventory"
        if not db_name.endswith("_test"):
            db_name = f"{db_name}_test"
        url = urlunparse(parsed._replace(path=f"/{db_name}"))

    final_db = urlparse(url).path.lstrip("/")
    if not final_db.endswith("_test"):
        raise RuntimeError(
            f"Refusing to run pytest against non-test database '{final_db}'. "
            "Target database name must end with '_test'."
        )
    return url


TEST_DATABASE_URL = _resolve_test_database_url()
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

import app.core.config as core_config  # noqa: E402
import app.core.database as core_db  # noqa: E402

core_config.settings.DATABASE_URL = TEST_DATABASE_URL
core_config.settings.HIDE_SYNTHETIC_QA_RECORDS = False
test_engine = create_async_engine(
    TEST_DATABASE_URL,
    echo=False,
    poolclass=NullPool,
)
TestSessionLocal = async_sessionmaker(
    test_engine,
    expire_on_commit=False,
    class_=AsyncSession,
)
core_db.engine = test_engine
core_db.AsyncSessionLocal = TestSessionLocal


@pytest.fixture(scope="session", autouse=True)
def _isolated_test_environment(tmp_path_factory):
    """Ensure storage is isolated and nitinventory_test is freshly seeded once per test session."""
    storage_dir = tmp_path_factory.mktemp("test_storage")
    for sub in ("qr", "attachments", "pdfs", "aa_attachments", "budget_attachments", "signatures"):
        (storage_dir / sub).mkdir(parents=True, exist_ok=True)
    core_config.settings.STORAGE_PATH = str(storage_dir)
    os.environ["STORAGE_PATH"] = str(storage_dir)

    import seed as seed_module

    seed_module.engine = test_engine
    seed_module.SessionLocal = TestSessionLocal
    seed_module.RESET_DEMO_DATA = True

    async def _bootstrap():
        await seed_module.create_tables()
        await seed_module.seed()
        await test_engine.dispose()

    asyncio.run(_bootstrap())
    yield


@pytest_asyncio.fixture
async def db_session():
    """Provide an async SQLAlchemy session bound to the isolated _test database."""
    async with TestSessionLocal() as session:
        try:
            yield session
        finally:
            await session.rollback()
            await session.close()
