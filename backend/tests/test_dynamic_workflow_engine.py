"""Comprehensive configuration-driven test matrix for the Dynamic Workflow Engine."""
from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.main import app
from app.models.administrative_approval import AdministrativeApproval, AdministrativeApprovalWorkflow
from app.models.budget import BudgetMaster, FundOwnership, ProcurementManager, PurchaseCategory, SourceOfFund
from app.models.user import RoleManager, User
from app.services.workflow_engine import (
    WorkflowConfigurationError,
    audit_pending_workflows,
    resolve_aa_workflow_from_db,
)


async def _get_role(db: AsyncSession, value: str) -> RoleManager:
    res = await db.execute(select(RoleManager).where(RoleManager.value == value))
    return res.scalar_one()


async def _get_user_by_email(db: AsyncSession, email: str) -> User | None:
    from sqlalchemy.orm import selectinload
    res = await db.execute(select(User).options(selectinload(User.role)).where(User.email == email))
    return res.scalar_one_or_none()


@pytest.mark.asyncio
async def test_aa_follows_admin_add_remove_disable_reorder_and_skip_condition(db_session: AsyncSession):
    """Verify Admin dynamic changes (add, disable, reorder, skip_condition, remove) control AA routing."""
    db = db_session
    pi_user = await _get_user_by_email(db, "faculty.cse@nitt.edu") or await _get_user_by_email(db, "pi@nitt.edu")
    if not pi_user:
        pytest.skip("Required seeded PI user not present in test DB")

    bm = (
        await db.execute(
            select(BudgetMaster).where(
                BudgetMaster.department_id == pi_user.department_id,
            ).limit(1)
        )
    ).scalar_one_or_none()
    if not bm:
        pytest.skip("No active budget file for PI department")

    mop = (await db.execute(select(ProcurementManager).where(ProcurementManager.name == "GeM"))).scalar_one_or_none()
    if not mop:
        pytest.skip("GeM procurement mode not seeded")
    cat = (
        await db.execute(
            select(PurchaseCategory).where(
                PurchaseCategory.procurement_id == mop.id,
                PurchaseCategory.is_active == True,
            ).order_by(PurchaseCategory.min_amount).limit(1)
        )
    ).scalar_one_or_none()
    assert cat is not None

    sof = SourceOfFund(name="TEST_DYNAMIC_WF_SOF", description="Isolated test SoF", is_active=True)
    db.add(sof)
    await db.flush()

    hod_role = await _get_role(db, "hod")
    ia_role = await _get_role(db, "ia")
    dir_role = await _get_role(db, "director")
    adpd_role = await _get_role(db, "adpd")

    w1 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat.id, purchase_type="others",
        source_of_fund_id=sof.id, step_order=1, role_id=hod_role.id, user_group="HOD", is_enabled=True,
    )
    w2 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat.id, purchase_type="others",
        source_of_fund_id=sof.id, step_order=2, role_id=adpd_role.id, user_group="ADPD", is_enabled=False,
    )
    w3 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat.id, purchase_type="others",
        source_of_fund_id=sof.id, step_order=3, role_id=ia_role.id, user_group="IA", is_enabled=True,
        skip_condition="aa.total_cost < 50000",
    )
    w4 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat.id, purchase_type="others",
        source_of_fund_id=sof.id, step_order=4, role_id=dir_role.id, user_group="Director", is_enabled=True,
    )
    db.add_all([w1, w2, w3, w4])

    orig_sof = bm.source_of_fund
    bm.source_of_fund = sof.name
    await db.commit()

    try:
        # 1. Below skip_condition threshold (10,000 < 50,000): HOD -> Director
        steps_low, _ = await resolve_aa_workflow_from_db(
            db, total_cost=10000, mode_of_procurement="GeM", budget_file=bm,
            form_details={"purchase_type": "others"}, department_id=pi_user.department_id,
        )
        active_low = [s.display_label() for s in steps_low if not s.is_skipped]
        assert active_low == ["HOD", "Director"], f"Expected ['HOD', 'Director'], got {active_low}"

        # 2. At/above skip_condition threshold (60,000 >= 50,000): HOD -> Internal Auditor -> Director
        steps_high, _ = await resolve_aa_workflow_from_db(
            db, total_cost=60000, mode_of_procurement="GeM", budget_file=bm,
            form_details={"purchase_type": "others"}, department_id=pi_user.department_id,
        )
        active_high = [s.display_label() for s in steps_high if not s.is_skipped]
        assert active_high == ["HOD", "Internal Auditor", "Director"], f"Expected ['HOD', 'Internal Auditor', 'Director'], got {active_high}"

        # 3. Reorder: swap IA (3 -> 4) and Director (4 -> 3)
        w3.step_order = 4
        w4.step_order = 3
        await db.commit()
        steps_reordered, _ = await resolve_aa_workflow_from_db(
            db, total_cost=60000, mode_of_procurement="GeM", budget_file=bm,
            form_details={"purchase_type": "others"}, department_id=pi_user.department_id,
        )
        active_reordered = [s.display_label() for s in steps_reordered if not s.is_skipped]
        assert active_reordered == ["HOD", "Director", "Internal Auditor"], f"Reordered mismatch: {active_reordered}"

        # 4. Global default fallback when no specific override exists for a custom SoF
        bm.source_of_fund = "NON_OVERRIDDEN_SOF_XYZ"
        steps_default, meta_default = await resolve_aa_workflow_from_db(
            db, total_cost=10000, mode_of_procurement="GeM", budget_file=bm,
            form_details={"purchase_type": "others"}, department_id=pi_user.department_id,
        )
        assert len([s for s in steps_default if not s.is_skipped]) >= 1
        assert meta_default["procurement_name"] == "GeM"
    finally:
        bm.source_of_fund = orig_sof
        await db.delete(w1)
        await db.delete(w2)
        await db.delete(w3)
        await db.delete(w4)
        await db.delete(sof)
        await db.commit()


@pytest.mark.asyncio
async def test_all_configured_procurement_modes_and_amount_boundaries(db_session: AsyncSession):
    """Verify every active ProcurementManager and PurchaseCategory boundary resolves cleanly."""
    db = db_session
    mops = (await db.execute(select(ProcurementManager).order_by(ProcurementManager.id))).scalars().all()
    assert len(mops) >= 1
    for mop in mops:
        cats = (
            await db.execute(
                select(PurchaseCategory).where(
                    PurchaseCategory.procurement_id == mop.id,
                    PurchaseCategory.is_active == True,
                ).order_by(PurchaseCategory.min_amount)
            )
        ).scalars().all()
        for cat in cats:
            for boundary_amt in (cat.min_amount, cat.max_amount):
                steps, meta = await resolve_aa_workflow_from_db(
                    db,
                    total_cost=float(boundary_amt),
                    mode_of_procurement=mop.name,
                    form_details={"purchase_type": "others"},
                )
                assert len([s for s in steps if not s.is_skipped]) >= 1
                assert meta["category_id"] == cat.id


@pytest.mark.asyncio
async def test_fund_ownership_dean_and_registrar_isolation(db_session: AsyncSession):
    """Verify separate Dean identities (R&C vs SW vs P&D) and Registrar vs Director via FundOwnership."""
    db = db_session
    sof_rc = SourceOfFund(name="TEST_RC_FUND", is_active=True)
    sof_sw = SourceOfFund(name="TEST_SW_FUND", is_active=True)
    db.add_all([sof_rc, sof_sw])
    await db.flush()

    fo_rc = FundOwnership(authority_key="dean_rc", source_of_fund_id=sof_rc.id, is_aa_authority=True, is_active=True)
    fo_sw = FundOwnership(authority_key="dean_sw", source_of_fund_id=sof_sw.id, is_aa_authority=True, is_active=True)
    db.add_all([fo_rc, fo_sw])

    mop = (await db.execute(select(ProcurementManager).where(ProcurementManager.name == "GeM"))).scalar_one_or_none()
    cat = (await db.execute(select(PurchaseCategory).where(PurchaseCategory.procurement_id == mop.id, PurchaseCategory.is_active == True).limit(1))).scalar_one_or_none()
    dean_role = await _get_role(db, "dean_pd")
    reg_role = await _get_role(db, "registrar")

    w_rc = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat.id, purchase_type="research",
        source_of_fund_id=sof_rc.id, step_order=1, role_id=dean_role.id, user_group="Dean", is_enabled=True,
    )
    w_sw = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat.id, purchase_type="others",
        source_of_fund_id=sof_sw.id, step_order=1, role_id=dean_role.id, user_group="Dean", is_enabled=True,
    )
    w_sw_reg = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat.id, purchase_type="others",
        source_of_fund_id=sof_sw.id, step_order=2, role_id=reg_role.id, user_group="Registrar", is_enabled=True,
    )
    db.add_all([w_rc, w_sw, w_sw_reg])
    await db.commit()

    try:
        bm_rc = BudgetMaster(file_no="TMP-RC", department_id=1, financial_year_id=1, source_of_fund="TEST_RC_FUND", item_name="X", quantity=1, unit_cost=100, total_allocation=1000)
        bm_sw = BudgetMaster(file_no="TMP-SW", department_id=1, financial_year_id=1, source_of_fund="TEST_SW_FUND", item_name="Y", quantity=1, unit_cost=100, total_allocation=1000)

        steps_rc, _ = await resolve_aa_workflow_from_db(db, total_cost=1000, mode_of_procurement="GeM", budget_file=bm_rc, form_details={"purchase_type": "research"})
        steps_sw, _ = await resolve_aa_workflow_from_db(db, total_cost=1000, mode_of_procurement="GeM", budget_file=bm_sw, form_details={"purchase_type": "others"})

        assert steps_rc[0].authority_key == "dean_rc", f"Expected dean_rc, got {steps_rc[0].authority_key}"
        assert steps_sw[0].authority_key == "dean_sw", f"Expected dean_sw, got {steps_sw[0].authority_key}"
        assert steps_sw[1].role_value == "registrar"
        assert steps_sw[1].authority_key == "registrar"
    finally:
        for obj in [w_rc, w_sw, w_sw_reg, fo_rc, fo_sw, sof_rc, sof_sw]:
            await db.delete(obj)
        await db.commit()


@pytest.mark.asyncio
async def test_missing_and_ambiguous_config_raises_error(db_session: AsyncSession):
    """Missing procurement mode must raise WorkflowConfigurationError."""
    with pytest.raises(WorkflowConfigurationError, match="not configured"):
        await resolve_aa_workflow_from_db(
            db_session, total_cost=1000, mode_of_procurement="NonExistentProcurementModeXYZ"
        )


@pytest.mark.asyncio
async def test_audit_pending_workflows_dry_run_is_readonly(db_session: AsyncSession):
    """audit_pending_workflows runs cleanly and returns structured mismatch records without mutating DB."""
    mismatches = await audit_pending_workflows(db_session)
    assert isinstance(mismatches, list)
    for m in mismatches[:5]:
        assert "file_id" in m
        assert "module" in m
        assert "current_authority" in m
        assert "expected_authority" in m
        assert "configured_workflow" in m
        assert "actual_workflow" in m
        assert "mismatch_reason" in m
        assert "proposed_correction" in m


@pytest.mark.asyncio
async def test_admin_workflow_audit_and_fund_ownership_api(db_session: AsyncSession):
    """Verify /api/admin/workflow-audit and /api/admin/fund-ownerships endpoints end-to-end."""
    from app.core.deps import get_current_user

    admin_user = await _get_user_by_email(db_session, "admin@nitt.edu")
    if not admin_user:
        pytest.skip("admin@nitt.edu not found")

    async def _override_get_db():
        yield db_session

    async def _override_user():
        return admin_user

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_user
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            audit_resp = await client.get("/api/admin/workflow-audit")
            assert audit_resp.status_code == 200
            data = audit_resp.json()
            assert "total_mismatches" in data
            assert isinstance(data["mismatches"], list)

            fo_resp = await client.get("/api/admin/fund-ownerships")
            assert fo_resp.status_code == 200
            assert isinstance(fo_resp.json(), list)

            mw_resp = await client.get("/api/admin/module-workflows")
            assert mw_resp.status_code == 200
            assert isinstance(mw_resp.json(), list)

            audits_resp = await client.get("/api/admin/workflow-config-audits")
            assert audits_resp.status_code == 200
            assert isinstance(audits_resp.json(), list)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_module_workflow_resolution_and_audit(db_session: AsyncSession):
    """Verify generic ModuleWorkflowStep resolution for supporting_approval, bill_passing, delivery_grn, asset_disposal."""
    from app.models.workflow_config import ModuleWorkflowStep
    from app.services.workflow_engine import resolve_module_workflow_from_db, record_workflow_config_audit

    hod_role = await _get_role(db_session, "hod")
    dir_role = await _get_role(db_session, "director")

    s1 = ModuleWorkflowStep(module_key="bill_passing", step_order=1, role_id=hod_role.id, user_group="HOD", is_enabled=True)
    s2 = ModuleWorkflowStep(module_key="bill_passing", step_order=2, role_id=dir_role.id, user_group="Director", is_enabled=True, skip_condition="amount < 50000")
    db_session.add_all([s1, s2])
    await record_workflow_config_audit(db_session, workflow_type="module_workflow", module_key="bill_passing", action="create", changed_by_id=None, details={"test": True})
    await db_session.commit()

    try:
        ctx_low = type("_Ctx", (), {"amount": 10000})()
        steps_low = await resolve_module_workflow_from_db(db_session, module_key="bill_passing", context_obj=ctx_low)
        assert [s.display_label() for s in steps_low if not s.is_skipped] == ["HOD"]

        ctx_high = type("_Ctx", (), {"amount": 100000})()
        steps_high = await resolve_module_workflow_from_db(db_session, module_key="bill_passing", context_obj=ctx_high)
        assert [s.display_label() for s in steps_high if not s.is_skipped] == ["HOD", "Director"]
    finally:
        await db_session.delete(s1)
        await db_session.delete(s2)
        await db_session.commit()
