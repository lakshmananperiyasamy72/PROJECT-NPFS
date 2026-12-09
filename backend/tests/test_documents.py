from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.main import app
from app.models.budget import BudgetMaster
from app.models.user import User


async def _request_as(db_session, user: User, path: str):
    async def override_db():
        yield db_session

    async def override_user():
        return user

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.get("/api/documents/file", params={"path": path})
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_budget_attachment_is_scoped_and_streamed(db_session):
    owner_result = await db_session.execute(
        select(User)
        .options(selectinload(User.role))
        .where(User.email == "faculty.cse@nitt.edu")
    )
    owner = owner_result.scalar_one()
    budget_result = await db_session.execute(
        select(BudgetMaster).where(BudgetMaster.department_id == owner.department_id).limit(1)
    )
    budget = budget_result.scalar_one()
    relative_path = "budget_attachments/report with space.pdf"
    budget.attachment_path = relative_path
    budget.allocated_initiator_id = owner.id
    await db_session.flush()

    file_path = Path(settings.STORAGE_PATH) / relative_path
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(b"%PDF-1.4 test")

    allowed = await _request_as(db_session, owner, relative_path)
    assert allowed.status_code == 200
    assert allowed.content == b"%PDF-1.4 test"
    assert allowed.headers["content-type"] == "application/pdf"
    assert "inline;" in allowed.headers["content-disposition"]
    assert "filename*=UTF-8''report%20with%20space.pdf" in allowed.headers["content-disposition"]

    other_department_user = User(
        name="Unrelated Faculty",
        email="document-test-unrelated@example.test",
        hashed_password="not-used",
        designation="Faculty",
        gender="other",
        role_id=owner.role_id,
        department_id=None,
    )
    db_session.add(other_department_user)
    await db_session.flush()

    denied = await _request_as(db_session, other_department_user, relative_path)
    assert denied.status_code == 403


@pytest.mark.asyncio
async def test_document_endpoint_rejects_traversal_and_unreferenced_files(db_session):
    owner_result = await db_session.execute(
        select(User)
        .options(selectinload(User.role))
        .where(User.email == "faculty.cse@nitt.edu")
    )
    owner = owner_result.scalar_one()

    traversal = await _request_as(db_session, owner, "../secrets.txt")
    assert traversal.status_code == 400

    unreferenced = await _request_as(db_session, owner, "attachments/not-in-database.pdf")
    assert unreferenced.status_code == 404
