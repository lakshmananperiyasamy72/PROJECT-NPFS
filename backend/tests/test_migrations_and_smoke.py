"""Migration safety, non-destructive seed idempotency, and procurement/RBAC smoke tests."""

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import selectinload

import seed as seed_module
from app.core.config import settings
from app.core.security import COOKIE_NAME, create_access_token
from app.main import app
from app.models.budget import BudgetMaster, FinancialYear, ProcurementManager
from app.models.purchase_request import WorkFlowHierarchy
from app.models.user import Department, RoleManager, User
from tests.conftest import TestSessionLocal, test_engine


BACKEND_DIR = Path(__file__).resolve().parents[1]


def _auth_cookies(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id)})
    return {COOKIE_NAME: token}


@pytest.mark.asyncio
async def test_alembic_upgrade_head_idempotent_and_preserves_data():
    """Verify alembic upgrade head succeeds repeatedly without dropping rows or schema columns."""
    suffix = uuid.uuid4().hex[:8]
    sentinel_file_no = f"NITT/F.No.MIG-{suffix}/CAPEX/2026-27/CSE"

    async with TestSessionLocal() as session:
        dept = (await session.execute(select(Department).order_by(Department.id))).scalars().first()
        fy = (await session.execute(select(FinancialYear).where(FinancialYear.is_active == True))).scalar_one()
        faculty = (await session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        assert dept is not None

        sentinel = BudgetMaster(
            department_id=dept.id,
            financial_year_id=fy.id,
            source_of_fund="CAPEX",
            item_name=f"Migration Sentinel {suffix}",
            category="equipment",
            course_code=f"MIG-{suffix}",
            unit_cost=50000.0,
            quantity=1,
            total_allocation=50000.0,
            file_no=sentinel_file_no,
            is_revision=False,
            committed_amount=0.0,
            utilized_amount=0.0,
            allocated_initiator_id=faculty.id,
        )
        session.add(sentinel)
        await session.commit()
        before_users = (await session.execute(text("SELECT count(*) FROM users"))).scalar_one()
        before_budgets = (await session.execute(text("SELECT count(*) FROM budget_master"))).scalar_one()
        before_workflows = (await session.execute(text("SELECT count(*) FROM workflow_hierarchies"))).scalar_one()

    try:
        env = os.environ.copy()
        env["DATABASE_URL"] = settings.DATABASE_URL

        for _ in range(2):
            upgrade_proc = subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=str(BACKEND_DIR),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert upgrade_proc.returncode == 0, (
                f"alembic upgrade head failed:\nSTDOUT:\n{upgrade_proc.stdout}\nSTDERR:\n{upgrade_proc.stderr}"
            )

        current_proc = subprocess.run(
            [sys.executable, "-m", "alembic", "current"],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert current_proc.returncode == 0
        assert "c2e4f6a8b0d2 (head)" in current_proc.stdout

        async with TestSessionLocal() as session:
            after_users = (await session.execute(text("SELECT count(*) FROM users"))).scalar_one()
            after_budgets = (await session.execute(text("SELECT count(*) FROM budget_master"))).scalar_one()
            after_workflows = (await session.execute(text("SELECT count(*) FROM workflow_hierarchies"))).scalar_one()
            kept = (
                await session.execute(select(BudgetMaster).where(BudgetMaster.file_no == sentinel_file_no))
            ).scalar_one_or_none()
            assert kept is not None
            assert after_users == before_users
            assert after_budgets == before_budgets
            assert after_workflows == before_workflows

            def _inspect_schema(sync_conn):
                insp = inspect(sync_conn)
                tables = set(insp.get_table_names())
                pr_cols = {c["name"] for c in insp.get_columns("purchase_requests")}
                ref_cols = {c["name"] for c in insp.get_columns("pr_referrals")}
                return tables, pr_cols, ref_cols

            async with test_engine.connect() as conn:
                tables, pr_cols, ref_cols = await conn.run_sync(_inspect_schema)
            assert "budget_reallocations" in tables
            assert "tender_scheduling_done" in pr_cols
            assert "referral_type" in ref_cols
    finally:
        async with TestSessionLocal() as session:
            row = (
                await session.execute(select(BudgetMaster).where(BudgetMaster.file_no == sentinel_file_no))
            ).scalar_one_or_none()
            if row is not None:
                await session.delete(row)
                await session.commit()


@pytest.mark.asyncio
async def test_seed_idempotent_preserves_custom_records():
    """Verify running seed() with RESET_DEMO_DATA=False never overwrites existing records."""
    suffix = uuid.uuid4().hex[:8]
    sentinel_file_no = f"NITT/F.No.SEED-{suffix}/CAPEX/2026-27/CSE"

    async with TestSessionLocal() as session:
        dept = (await session.execute(select(Department).order_by(Department.id))).scalars().first()
        fy = (await session.execute(select(FinancialYear).where(FinancialYear.is_active == True))).scalar_one()
        faculty = (await session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        sentinel = BudgetMaster(
            department_id=dept.id,
            financial_year_id=fy.id,
            source_of_fund="CAPEX",
            item_name=f"Seed Sentinel {suffix}",
            category="equipment",
            course_code=f"SEED-{suffix}",
            unit_cost=75000.0,
            quantity=1,
            total_allocation=75000.0,
            file_no=sentinel_file_no,
            is_revision=False,
            committed_amount=0.0,
            utilized_amount=0.0,
            allocated_initiator_id=faculty.id,
        )
        session.add(sentinel)
        await session.commit()
        before_users = (await session.execute(text("SELECT count(*) FROM users"))).scalar_one()

    prev_reset = seed_module.RESET_DEMO_DATA
    try:
        seed_module.engine = test_engine
        seed_module.SessionLocal = TestSessionLocal
        seed_module.RESET_DEMO_DATA = False
        await seed_module.seed()

        async with TestSessionLocal() as session:
            after_users = (await session.execute(text("SELECT count(*) FROM users"))).scalar_one()
            kept = (
                await session.execute(select(BudgetMaster).where(BudgetMaster.file_no == sentinel_file_no))
            ).scalar_one_or_none()
            assert kept is not None
            assert after_users == before_users
    finally:
        seed_module.RESET_DEMO_DATA = prev_reset
        async with TestSessionLocal() as session:
            row = (
                await session.execute(select(BudgetMaster).where(BudgetMaster.file_no == sentinel_file_no))
            ).scalar_one_or_none()
            if row is not None:
                await session.delete(row)
                await session.commit()


@pytest.mark.asyncio
async def test_clean_seed_creates_director_and_core_masters():
    """Verify clean-clone seed creates Director and required master data even without CSV imports."""
    async with TestSessionLocal() as session:
        emails = [
            "director@nitt.edu",
            "dean.budget@nitt.edu",
            "hod.cse@nitt.edu",
            "faculty.cse@nitt.edu",
            "sp.stores@nitt.edu",
            "da.stores@nitt.edu",
        ]
        found = {
            u.email
            for u in (await session.execute(select(User).where(User.email.in_(emails)))).scalars().all()
        }
        assert found == set(emails)

        active_fy = (await session.execute(select(FinancialYear).where(FinancialYear.is_active == True))).scalar_one()
        assert active_fy.label == "2026-27"

        procs = (await session.execute(select(ProcurementManager))).scalars().all()
        workflows = (await session.execute(select(WorkFlowHierarchy))).scalars().all()
        roles = (await session.execute(select(RoleManager))).scalars().all()
        assert len(procs) >= 1
        assert len(workflows) >= 1
        assert len(roles) >= 1


@pytest.mark.asyncio
async def test_health_and_unauthenticated_guards():
    """Verify health probe succeeds and protected procurement/budget APIs require auth."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        health_resp = await client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["status"] == "ok"

        for path in (
            "/api/budget/overview",
            "/api/budget/reallocation-candidates",
            "/api/administrative-approvals",
            "/api/pr/",
            "/api/inventory/deliveries",
            "/api/assets/",
        ):
            resp = await client.get(path)
            assert resp.status_code == 401, f"Expected 401 for unauthenticated GET {path}, got {resp.status_code}"


@pytest.mark.asyncio
async def test_role_based_access_and_procurement_smoke(db_session):
    """Verify RBAC boundaries and availability of core NPFS endpoints across key roles."""
    emails = [
        "dean.budget@nitt.edu",
        "hod.cse@nitt.edu",
        "faculty.cse@nitt.edu",
        "sp.stores@nitt.edu",
        "da.stores@nitt.edu",
    ]
    users = {
        u.email: u
        for u in (
            await db_session.execute(
                select(User).options(selectinload(User.role)).where(User.email.in_(emails))
            )
        ).scalars().all()
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Dean Budget endpoints succeed; login endpoint also works cleanly
        login_resp = await client.post(
            "/api/auth/login",
            json={"email": "dean.budget@nitt.edu", "password": "password"},
        )
        assert login_resp.status_code == 200
        for path in (
            "/api/budget/financial-years",
            "/api/budget/overview",
            "/api/budget/files",
            "/api/budget/reallocation-candidates",
            "/api/budget/reallocations",
        ):
            r = await client.get(path)
            assert r.status_code == 200, f"Dean Budget GET {path} failed: {r.status_code} {r.text}"

    # Unauthorized roles must receive 403 on Dean-only budget reallocation endpoints
    for email in ("faculty.cse@nitt.edu", "hod.cse@nitt.edu", "sp.stores@nitt.edu"):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            cookies=_auth_cookies(users[email]),
        ) as c:
            assert (await c.get("/api/budget/reallocation-candidates")).status_code == 403
            assert (await c.post("/api/budget/reallocate", json={"items": []})).status_code == 403

    # Department and Stores core APIs return 200 for authorized users
    for email in ("faculty.cse@nitt.edu", "hod.cse@nitt.edu", "sp.stores@nitt.edu", "da.stores@nitt.edu"):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            cookies=_auth_cookies(users[email]),
        ) as c:
            assert (await c.get("/api/pr/")).status_code == 200
            assert (await c.get("/api/inventory/deliveries")).status_code == 200

    for email in ("faculty.cse@nitt.edu", "hod.cse@nitt.edu"):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            cookies=_auth_cookies(users[email]),
        ) as c:
            assert (await c.get("/api/administrative-approvals")).status_code == 200
            assert (await c.get("/api/assets/")).status_code == 200
            assert (await c.get("/api/assets/dashboard-stats")).status_code == 200
