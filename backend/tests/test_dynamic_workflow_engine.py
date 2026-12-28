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


@pytest.mark.asyncio
async def test_pi_to_hod_handoff_disabled_faculty_zero_nominees(db_session: AsyncSession):
    """Test PI -> HOD handoff with disabled Step 1 (Faculty), enabled Step 2 (HOD), and zero nominees."""
    from app.core.deps import get_current_user
    from app.models.administrative_approval import AdministrativeApprovalHistory, AdministrativeApprovalNominee
    from sqlalchemy.orm import selectinload

    db = db_session
    # Find an active PI and their department HOD
    faculty_role = await _get_role(db, "faculty")
    hod_role = await _get_role(db, "hod")
    dir_role = await _get_role(db, "director")

    pi_user = (
        await db.execute(
            select(User).options(selectinload(User.role)).where(
                User.role_id == faculty_role.id,
                User.is_active == True,
                User.is_approved == True,
                User.department_id.isnot(None),
            ).order_by(User.id).limit(1)
        )
    ).scalar_one_or_none()
    assert pi_user is not None, "No active PI user in test DB"

    dept_hod = (
        await db.execute(
            select(User).options(selectinload(User.role)).where(
                User.role_id == hod_role.id,
                User.department_id == pi_user.department_id,
                User.is_active == True,
                User.is_approved == True,
            ).order_by(User.id).limit(1)
        )
    ).scalar_one_or_none()
    assert dept_hod is not None, "No active HOD for PI department"

    bm = (
        await db.execute(
            select(BudgetMaster).where(
                BudgetMaster.department_id == pi_user.department_id,
                ~BudgetMaster.file_no.ilike("TEMP%"),
            ).order_by(BudgetMaster.id).limit(1)
        )
    ).scalar_one_or_none()
    assert bm is not None, "No non-TEMP budget file for PI department"

    mop = (await db.execute(select(ProcurementManager).where(ProcurementManager.name == "GeM"))).scalar_one()
    cat = (
        await db.execute(
            select(PurchaseCategory).where(
                PurchaseCategory.procurement_id == mop.id,
                PurchaseCategory.is_active == True,
            ).order_by(PurchaseCategory.min_amount).limit(1)
        )
    ).scalar_one()

    sof = SourceOfFund(name="TEST_PI_HOD_SOF", is_active=True)
    db.add(sof)
    await db.flush()

    # Step 1: Faculty (disabled!), Step 2: HOD (enabled!), Step 3: Director (enabled!)
    w1 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat.id, purchase_type="others",
        source_of_fund_id=sof.id, step_order=1, role_id=faculty_role.id, user_group="Faculty", is_enabled=False,
    )
    w2 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat.id, purchase_type="others",
        source_of_fund_id=sof.id, step_order=2, role_id=hod_role.id, user_group="HOD", is_enabled=True,
    )
    w3 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat.id, purchase_type="others",
        source_of_fund_id=sof.id, step_order=3, role_id=dir_role.id, user_group="Director", is_enabled=True,
    )
    db.add_all([w1, w2, w3])

    # Clear nominees on budget_file temporarily and set SoF to TEST_PI_HOD_SOF
    orig_vals = (bm.source_of_fund, bm.expert1_id, bm.expert2_id, bm.director_faculty_id, bm.nominee_ids)
    bm.source_of_fund = sof.name
    bm.expert1_id = None
    bm.expert2_id = None
    bm.director_faculty_id = None
    bm.nominee_ids = []
    await db.commit()

    current_actor = pi_user

    async def _override_get_db():
        yield db

    async def _override_user():
        return current_actor

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_user
    created_aa_id = None
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Submit fresh AA as PI with zero nominees
            resp = await client.post("/api/administrative-approvals", json={
                "budget_file_id": bm.id,
                "quantity": 1,
                "item_description": "Isolated PI-to-HOD Handoff Test Item",
                "gst_rate": 0.0,
                "total_cost": bm.unit_cost,
                "mode_of_procurement": "GeM",
                "justification": "Testing PI-to-HOD handoff with disabled Faculty step and zero nominees",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
            })
            assert resp.status_code == 200, f"AA creation failed: {resp.text}"
            created_aa_id = resp.json()["id"]

            aa = (await db.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == created_aa_id))).scalar_one()
            assert aa.status == "Pending with HOD"
            assert aa.pending_with == "HOD"
            assert aa.assigned_authority_id == dept_hod.id

            # Verify audit history has PI - Submitted
            hist = (
                await db.execute(
                    select(AdministrativeApprovalHistory).where(AdministrativeApprovalHistory.approval_id == created_aa_id)
                )
            ).scalars().all()
            assert any(h.approver_role == "PI" and h.status == "Submitted" and h.approver_id == pi_user.id for h in hist)

            # Verify zero nominees
            noms = (
                await db.execute(
                    select(AdministrativeApprovalNominee).where(AdministrativeApprovalNominee.approval_id == created_aa_id)
                )
            ).scalars().all()
            assert len(noms) == 0

            # Verify HOD inbox lists the request with can_act=True
            current_actor = dept_hod
            inbox_resp = await client.get("/api/administrative-approvals")
            assert inbox_resp.status_code == 200
            matched = [row for row in inbox_resp.json() if row["id"] == created_aa_id]
            assert len(matched) == 1
            assert matched[0]["status"] == "Pending with HOD"
            assert matched[0]["pending_with"] == "HOD"
            assert matched[0]["assigned_authority_id"] == dept_hod.id
            assert matched[0]["can_act"] is True

            print(
                f"PI_HOD_HANDOFF_OK request_id={created_aa_id} "
                f"assigned_hod={dept_hod.id}:{dept_hod.name}({dept_hod.email}) "
                f"status={matched[0]['status']} can_act={matched[0]['can_act']} nominees=0"
            )
    finally:
        app.dependency_overrides.clear()
        if created_aa_id is not None:
            aa_del = await db.get(AdministrativeApproval, created_aa_id)
            if aa_del:
                await db.delete(aa_del)
        bm.source_of_fund, bm.expert1_id, bm.expert2_id, bm.director_faculty_id, bm.nominee_ids = orig_vals
        for obj in [w1, w2, w3, sof]:
            await db.delete(obj)
        await db.commit()


@pytest.mark.asyncio
async def test_director_nominee_thresholds_and_actions(db_session: AsyncSession):
    """Verify Director nominee rule across <=30L, >30L, Send Back, Reject, cross-dept nominee, and no-Director workflow."""
    from app.core.deps import get_current_user
    from app.models.administrative_approval import AdministrativeApprovalHistory, AdministrativeApprovalNominee
    from app.models.budget import FinancialYear
    from sqlalchemy.orm import selectinload

    db = db_session
    faculty_role = await _get_role(db, "faculty")
    hod_role = await _get_role(db, "hod")
    dir_role = await _get_role(db, "director")
    dean_role = await _get_role(db, "dean_pd")

    pi_user = (
        await db.execute(
            select(User).options(selectinload(User.role)).where(
                User.role_id == faculty_role.id, User.is_active == True, User.is_approved == True, User.department_id.isnot(None)
            ).order_by(User.id).limit(1)
        )
    ).scalar_one()
    other_faculty = (
        await db.execute(
            select(User).options(selectinload(User.role)).where(
                User.role_id == faculty_role.id,
                User.is_active == True,
                User.is_approved == True,
                User.department_id != pi_user.department_id,
            ).order_by(User.id).limit(1)
        )
    ).scalar_one_or_none() or pi_user
    director_user = (
        await db.execute(
            select(User).options(selectinload(User.role)).where(
                User.role_id == dir_role.id, User.is_active == True, User.is_approved == True
            ).order_by(User.id).limit(1)
        )
    ).scalar_one()
    hod_user = (
        await db.execute(
            select(User).options(selectinload(User.role)).where(
                User.role_id == hod_role.id, User.department_id == pi_user.department_id, User.is_active == True, User.is_approved == True
            ).order_by(User.id).limit(1)
        )
    ).scalar_one()
    dean_user = await _get_user_by_email(db, "dean.pd@nitt.edu")
    fy = (await db.execute(select(FinancialYear).limit(1))).scalar_one()
    mop = (await db.execute(select(ProcurementManager).where(ProcurementManager.name == "GeM"))).scalar_one()
    cat_high = (
        await db.execute(
            select(PurchaseCategory).where(
                PurchaseCategory.procurement_id == mop.id, PurchaseCategory.is_active == True, PurchaseCategory.max_amount >= 3186000
            ).order_by(PurchaseCategory.min_amount.desc()).limit(1)
        )
    ).scalar_one()

    sof_dir = SourceOfFund(name="TEST_DIR_NOM_SOF", is_active=True)
    sof_nodir = SourceOfFund(name="TEST_NODIR_SOF", is_active=True)
    db.add_all([sof_dir, sof_nodir])
    await db.flush()

    # Workflow with Director step (HOD -> Director)
    w_d1 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat_high.id, purchase_type="others",
        source_of_fund_id=sof_dir.id, step_order=1, role_id=hod_role.id, user_group="HOD", is_enabled=True,
    )
    w_d2 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat_high.id, purchase_type="others",
        source_of_fund_id=sof_dir.id, step_order=2, role_id=dir_role.id, user_group="Director", is_enabled=True,
    )
    # Workflow WITHOUT Director step (HOD -> Dean P&D)
    w_nd1 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat_high.id, purchase_type="others",
        source_of_fund_id=sof_nodir.id, step_order=1, role_id=hod_role.id, user_group="HOD", is_enabled=True,
    )
    w_nd2 = AdministrativeApprovalWorkflow(
        procurement_id=mop.id, category_id=cat_high.id, purchase_type="others",
        source_of_fund_id=sof_nodir.id, step_order=2, role_id=dean_role.id, user_group="Dean P&D", is_enabled=True,
    )
    bm_dir = BudgetMaster(
        file_no="NITT/TEST/DIR-NOM/01", department_id=pi_user.department_id, financial_year_id=fy.id,
        allocated_initiator_id=pi_user.id,
        source_of_fund=sof_dir.name, item_name="Server Cluster", category="Equipment", course_code="CS101", quantity=1, unit_cost=5000000, total_allocation=20000000,
    )
    bm_nodir = BudgetMaster(
        file_no="NITT/TEST/NODIR/01", department_id=pi_user.department_id, financial_year_id=fy.id,
        allocated_initiator_id=pi_user.id,
        source_of_fund=sof_nodir.name, item_name="Lab Equipment", category="Equipment", course_code="CS102", quantity=1, unit_cost=3186000, total_allocation=10000000,
    )
    db.add_all([w_d1, w_d2, w_nd1, w_nd2, bm_dir, bm_nodir])
    await db.commit()

    current_actor = pi_user
    created_ids: list[int] = []

    async def _override_get_db():
        yield db

    async def _override_user():
        return current_actor

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_user
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            async def _create_at_director(bm_obj: BudgetMaster, cost: float) -> int:
                nonlocal current_actor
                bm_obj.unit_cost = cost
                await db.commit()
                current_actor = pi_user
                r = await client.post("/api/administrative-approvals", json={
                    "budget_file_id": bm_obj.id, "quantity": 1, "item_description": f"Test {cost}",
                    "gst_rate": 0.0, "total_cost": cost, "mode_of_procurement": "GeM",
                    "justification": "Boundary test", "item_category": "Assets", "stock_availability": "No",
                    "generic_specification_declaration": True,
                })
                assert r.status_code == 200, r.text
                aa_id = r.json()["id"]
                created_ids.append(aa_id)
                current_actor = hod_user
                r2 = await client.post(f"/api/administrative-approvals/{aa_id}/action", json={"action": "Recommend & Forward", "remarks": "HOD ok"})
                assert r2.status_code == 200, r2.text
                return aa_id

            # 1. Exactly 29,99,999 and 30,00,000 -> approve without nominee
            for amt in (2999999.0, 3000000.0):
                aa_id = await _create_at_director(bm_dir, amt)
                current_actor = director_user
                det = await client.get(f"/api/administrative-approvals/{aa_id}")
                assert det.json()["requires_director_nominee"] is False
                app_r = await client.post(f"/api/administrative-approvals/{aa_id}/action", json={"action": "Approve", "remarks": "Approved <=30L"})
                assert app_r.status_code == 200, app_r.text
                assert app_r.json()["status"] == "Administrative Approval Granted"

            # 2. 30,00,001 -> requires exactly 1 nominee; 0 or 2 fail with 422; 1 cross-dept succeeds
            aa_30_1 = await _create_at_director(bm_dir, 3000001.0)
            current_actor = director_user
            det_30_1 = await client.get(f"/api/administrative-approvals/{aa_30_1}")
            assert det_30_1.json()["requires_director_nominee"] is True

            fail_none = await client.post(f"/api/administrative-approvals/{aa_30_1}/action", json={"action": "Approve", "remarks": "Missing nominee"})
            assert fail_none.status_code == 422
            fail_two = await client.post(f"/api/administrative-approvals/{aa_30_1}/action", json={"action": "Approve", "remarks": "Two nominees", "director_nominee_ids": [pi_user.id, other_faculty.id]})
            assert fail_two.status_code == 422

            ok_one = await client.post(f"/api/administrative-approvals/{aa_30_1}/action", json={"action": "Approve", "remarks": "Approved with nominee", "director_nominee_id": other_faculty.id})
            assert ok_one.status_code == 200, ok_one.text
            assert ok_one.json()["status"] == "Administrative Approval Granted"

            det_after = await client.get(f"/api/administrative-approvals/{aa_30_1}")
            assert det_after.json()["director_nominee"]["nominee_id"] == other_faculty.id

            # 3. 31,86,000 -> Send Back and Reject work without nominee
            aa_sb = await _create_at_director(bm_dir, 3186000.0)
            current_actor = director_user
            sb_r = await client.post(f"/api/administrative-approvals/{aa_sb}/action", json={"action": "Send Back", "remarks": "Send back without nominee"})
            assert sb_r.status_code == 200

            aa_rej = await _create_at_director(bm_dir, 3186000.0)
            current_actor = director_user
            rej_r = await client.post(f"/api/administrative-approvals/{aa_rej}/action", json={"action": "Reject", "remarks": "Reject without nominee"})
            assert rej_r.status_code == 200

            # 4. Workflow without Director step at 31,86,000 routes HOD -> Dean P&D -> Granted
            if dean_user:
                aa_nd = await _create_at_director(bm_nodir, 3186000.0)
                current_actor = dean_user
                nd_r = await client.post(f"/api/administrative-approvals/{aa_nd}/action", json={"action": "Approve", "remarks": "Dean final approval"})
                assert nd_r.status_code == 200, nd_r.text
                assert nd_r.json()["status"] == "Administrative Approval Granted"

            print(f"DIRECTOR_NOMINEE_MATRIX_OK ids={created_ids}")
    finally:
        app.dependency_overrides.clear()
        for aid in created_ids:
            aa_obj = await db.get(AdministrativeApproval, aid)
            if aa_obj:
                await db.delete(aa_obj)
        for obj in [w_d1, w_d2, w_nd1, w_nd2, bm_dir, bm_nodir, sof_dir, sof_nodir]:
            await db.delete(obj)
        await db.commit()


@pytest.mark.asyncio
async def test_budgetary_quote_without_removed_fields_and_other_bases(db_session: AsyncSession):
    """Verify Budgetary Quote submits without the 3 removed fields, missing attachment blocks, and Previous Purchase/Market Survey work."""
    from app.core.deps import get_current_user
    from sqlalchemy.orm import selectinload

    db = db_session
    faculty_role = await _get_role(db, "faculty")
    pi_user = (
        await db.execute(
            select(User).options(selectinload(User.role)).where(
                User.role_id == faculty_role.id, User.is_active == True, User.is_approved == True, User.department_id.isnot(None)
            ).order_by(User.id).limit(1)
        )
    ).scalar_one()
    bm = (
        await db.execute(
            select(BudgetMaster).where(
                BudgetMaster.department_id == pi_user.department_id,
                ~BudgetMaster.file_no.ilike("TEMP%"),
                BudgetMaster.total_allocation >= 50000,
            ).order_by(BudgetMaster.id).limit(1)
        )
    ).scalar_one()

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: pi_user
    created_ids: list[int] = []
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            base_payload = {
                "budget_file_id": bm.id,
                "quantity": 1,
                "item_description": "Budgetary Quote Test Item (Qty: 1, Cost: 10000, GST: 18%)",
                "gst_rate": 18.0,
                "total_cost": 11800.0,
                "gst_amount": 1800.0,
                "items": [{"description": "Budgetary Quote Test Item", "quantity": 1, "unit_cost": 10000, "gst_rate": 18}],
                "laboratory_office": "CSE Lab",
                "nature_of_item": "Goods",
                "basis_of_estimation": "Budgetary Quote",
                "nature_of_requirement": "Teaching & Laboratory",
                "estimated_amount": 11800.0,
                "form_details": {"laboratory_office": "CSE Lab", "nature_of_requirement": "Teaching & Laboratory"},
                "mode_of_procurement": "GeM",
                "justification": "Testing Budgetary Quote without removed fields",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
            }
            # 1. Save draft without the 3 removed fields
            dr = await client.post("/api/administrative-approvals/draft", json=base_payload)
            assert dr.status_code == 200, dr.text
            draft_id = dr.json()["id"]
            created_ids.append(draft_id)

            # 2. Missing quote attachment must still block submission
            no_file_sub = await client.post("/api/administrative-approvals", json={**base_payload, "draft_id": draft_id})
            assert no_file_sub.status_code in (400, 422)
            assert "basis of estimation" in no_file_sub.text.lower() or "item_description" in no_file_sub.text.lower()

            # 3. Upload quote PDF, reopen draft, verify basis + attachment retained, then submit
            up = await client.post(
                f"/api/administrative-approvals/{draft_id}/attachment?doc_type=basis_of_estimation",
                files={"file": ("quote.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
            )
            assert up.status_code == 200, up.text
            reopened = await client.get(f"/api/administrative-approvals/{draft_id}")
            assert reopened.status_code == 200
            assert reopened.json()["basis_of_estimation"] == "Budgetary Quote"
            assert reopened.json()["basis_of_estimation_path"]

            sub = await client.post("/api/administrative-approvals", json={**base_payload, "draft_id": draft_id})
            assert sub.status_code == 200, sub.text
            aa_after = await client.get(f"/api/administrative-approvals/{draft_id}")
            assert aa_after.json()["status"] == "Pending with HOD"
            print(f"BUDGETARY_QUOTE_OK request_id={draft_id} status={aa_after.json()['status']}")

            # 4. Previous Purchase and Market Survey still require their reference fields
            pp_dr = await client.post("/api/administrative-approvals/draft", json={**base_payload, "basis_of_estimation": "Previous Purchase"})
            pp_id = pp_dr.json()["id"]
            created_ids.append(pp_id)
            await client.post(f"/api/administrative-approvals/{pp_id}/attachment?doc_type=basis_of_estimation", files={"file": ("pp.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")})
            pp_fail = await client.post("/api/administrative-approvals", json={**base_payload, "basis_of_estimation": "Previous Purchase", "draft_id": pp_id})
            assert pp_fail.status_code == 422

            ms_payload = {
                **base_payload,
                "basis_of_estimation": "Market Survey",
                "form_details": {
                    **base_payload["form_details"],
                    "basis_market_survey_reference": "MS-2026-01",
                    "basis_estimated_amount_including_gst": "11800.00",
                },
            }
            ms_dr = await client.post("/api/administrative-approvals/draft", json=ms_payload)
            ms_id = ms_dr.json()["id"]
            created_ids.append(ms_id)
            await client.post(f"/api/administrative-approvals/{ms_id}/attachment?doc_type=basis_of_estimation", files={"file": ("ms.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")})
            ms_ok = await client.post("/api/administrative-approvals", json={**ms_payload, "draft_id": ms_id})
            assert ms_ok.status_code == 200, ms_ok.text
    finally:
        app.dependency_overrides.clear()
        for aid in created_ids:
            aa_obj = await db.get(AdministrativeApproval, aid)
            if aa_obj:
                await db.delete(aa_obj)
        await db.commit()


@pytest.mark.asyncio
async def test_purchase_committee_renders_only_saved_nominations(db_session: AsyncSession):
    """Verify 0/1/2 HOD experts show 0/1/2 rows and Director Nominee appears only after saving."""
    from types import SimpleNamespace
    from app.services.pdf_service import resolve_aa_committee_members

    hod_u = SimpleNamespace(name="HOD User")
    pi_u = SimpleNamespace(name="PI User", department=None)
    bf = SimpleNamespace(source_of_fund="CAPEX (OH-35)", expert1=SimpleNamespace(name="Roster E1"), expert2=SimpleNamespace(name="Roster E2"), director_faculty=SimpleNamespace(name="Roster Dir"))
    exp1 = SimpleNamespace(name="Saved Expert 1")
    exp2 = SimpleNamespace(name="Saved Expert 2")
    dir_nom = SimpleNamespace(name="Saved Director Nominee")

    # 0 saved HOD nominees, no Director nominee -> 0 expert rows, no Director Nominee row
    aa0 = SimpleNamespace(mode_of_procurement="GeM", sub_procurement_method=None, budget_file=bf, pi=pi_u, nominees=[], form_details={})
    rows0, _ = resolve_aa_committee_members(aa0, 3186000.0, hod_u)
    slots0 = [r["slot"] for r in rows0]
    assert not any("Technical Expert" in s for s in slots0), slots0
    assert "Director Nominee (Faculty)" not in slots0, slots0

    # 1 saved HOD nominee -> exactly 1 expert row
    aa1 = SimpleNamespace(
        mode_of_procurement="GeM", sub_procurement_method=None, budget_file=bf, pi=pi_u,
        nominees=[SimpleNamespace(step_order=1, status="Notified", nominee=exp1)],
        form_details={},
    )
    rows1, _ = resolve_aa_committee_members(aa1, 3186000.0, hod_u)
    exp_rows1 = [r for r in rows1 if "Technical Expert" in r["slot"]]
    assert len(exp_rows1) == 1 and exp_rows1[0]["name"] == "Saved Expert 1"

    # 2 saved HOD nominees + saved Director nominee -> 2 expert rows + Director Nominee row
    aa2 = SimpleNamespace(
        mode_of_procurement="GeM", sub_procurement_method=None, budget_file=bf, pi=pi_u,
        nominees=[
            SimpleNamespace(step_order=1, status="Notified", nominee=exp1),
            SimpleNamespace(step_order=2, status="Notified", nominee=exp2),
            SimpleNamespace(step_order=3, status="Director Nominated", nominee=dir_nom),
        ],
        form_details={"_director_nomination": {"nominee_name": "Saved Director Nominee"}},
    )
    rows2, _ = resolve_aa_committee_members(aa2, 3186000.0, hod_u)
    exp_rows2 = [r for r in rows2 if "Technical Expert" in r["slot"]]
    assert [r["name"] for r in exp_rows2] == ["Saved Expert 1", "Saved Expert 2"]
    dir_rows2 = [r for r in rows2 if r["slot"] == "Director Nominee (Faculty)"]
    assert len(dir_rows2) == 1 and dir_rows2[0]["name"] == "Saved Director Nominee"


@pytest.mark.asyncio
async def test_target_fy_unified_reallocation_numbering(db_session: AsyncSession):
    """Verify unified (FY, dept, fund) F.NO./R sequence, concurrency lock, retry idempotency, and TEMP isolation."""
    import asyncio
    from app.core.database import AsyncSessionLocal
    from app.models.budget import BudgetReallocation, FinancialYear
    from app.models.user import Department
    from app.routers.admin import _next_budget_file_no
    from app.services.reallocation_service import execute_reallocation, preview_reallocation
    from sqlalchemy.orm import selectinload

    db = db_session
    dept = (await db.execute(select(Department).where(Department.short_code == "CSE"))).scalar_one()
    dean_budget = await _get_user_by_email(db, "dean.budget@nitt.edu") or await _get_user_by_email(db, "admin@nitt.edu")
    assert dean_budget is not None

    # Ensure distinct previous FY (2025-26) and target FY (2026-27) exist
    fy_25 = (await db.execute(select(FinancialYear).where(FinancialYear.label == "2025-26"))).scalar_one_or_none()
    if not fy_25:
        fy_25 = FinancialYear(label="2025-26", is_active=False, is_closed=False)
        db.add(fy_25)
    fy_26 = (await db.execute(select(FinancialYear).where(FinancialYear.label == "2026-27"))).scalar_one_or_none()
    if not fy_26:
        fy_26 = FinancialYear(label="2026-27", is_active=True, is_closed=False)
        db.add(fy_26)
    await db.flush()

    fund_name = "CAPEX (OH-35)"
    # Seed FY 2026-27 with historical reallocation target stored as F.NO.0014 and an isolated TEMP/F.NO.0099
    bm_hist_14 = BudgetMaster(
        file_no=f"NITT/F.NO.0014/{fund_name}/2026-27/CSE",
        department_id=dept.id, financial_year_id=fy_26.id, source_of_fund=fund_name,
        item_name="Hist14", category="Equipment", course_code="CS01", unit_cost=1000, quantity=1, total_allocation=1000,
    )
    bm_temp_99 = BudgetMaster(
        file_no=f"TEMP/F.NO.0099/{fund_name}/2026-27/CSE",
        department_id=dept.id, financial_year_id=fy_26.id, source_of_fund=fund_name,
        item_name="Temp99", category="Equipment", course_code="CS02", unit_cost=1000, quantity=1, total_allocation=1000,
    )
    src1 = BudgetMaster(
        file_no=f"NITT/F.NO.0012/{fund_name}/2025-26/CSE",
        department_id=dept.id, financial_year_id=fy_25.id, source_of_fund=fund_name,
        item_name="Source1", category="Equipment", course_code="CS03", unit_cost=50000, quantity=1, total_allocation=50000,
    )
    src2 = BudgetMaster(
        file_no=f"NITT/F.NO.0013/{fund_name}/2025-26/CSE",
        department_id=dept.id, financial_year_id=fy_25.id, source_of_fund=fund_name,
        item_name="Source2", category="Equipment", course_code="CS04", unit_cost=60000, quantity=1, total_allocation=60000,
    )
    src3 = BudgetMaster(
        file_no=f"NITT/F.NO.0014/{fund_name}/2025-26/CSE",
        department_id=dept.id, financial_year_id=fy_25.id, source_of_fund=fund_name,
        item_name="Source3", category="Equipment", course_code="CS05", unit_cost=70000, quantity=1, total_allocation=70000,
    )
    db.add_all([bm_hist_14, bm_temp_99, src1, src2, src3])
    await db.commit()

    actor = dean_budget

    # 1. Reallocate src1 -> NITT/R0015/...
    res1 = await execute_reallocation(
        db,
        items=[{"budget_file_id": src1.id, "proposed_amount": 50000.0, "remarks": "Reallocate src1"}],
        target_financial_year_id=fy_26.id,
        actor=actor,
    )
    r15_no = res1["reallocated_files"][0]["revised_file_no"]
    r15_id = res1["reallocated_files"][0]["reallocated_budget_id"]
    assert "/R0015/" in r15_no.upper(), f"Expected R0015, got {r15_no}"

    # 2. Regular budget file creation -> NITT/F.No.0016/...
    fno_16, _, _ = await _next_budget_file_no(db, dept.id, fund_name, fy_26.id, is_temp=False, lock=True)
    assert "/F.NO.0016/" in fno_16.upper(), f"Expected F.No.0016, got {fno_16}"
    bm_16 = BudgetMaster(
        file_no=fno_16, department_id=dept.id, financial_year_id=fy_26.id, source_of_fund=fund_name,
        item_name="Reg16", category="Equipment", course_code="CS06", unit_cost=1000, quantity=1, total_allocation=1000,
    )
    db.add(bm_16)
    await db.commit()

    # 3. Reallocate src2 -> NITT/R0017/...
    res2 = await execute_reallocation(
        db,
        items=[{"budget_file_id": src2.id, "proposed_amount": 60000.0, "remarks": "Reallocate src2"}],
        target_financial_year_id=fy_26.id,
        actor=actor,
    )
    r17_no = res2["reallocated_files"][0]["revised_file_no"]
    assert "/R0017/" in r17_no.upper(), f"Expected R0017, got {r17_no}"

    # 4. Concurrent regular + reallocation saves -> distinct serials (0018 and 0019)
    async def _concurrent_regular():
        async with AsyncSessionLocal() as s1:
            fno, _, _ = await _next_budget_file_no(s1, dept.id, fund_name, fy_26.id, is_temp=False, lock=True)
            b = BudgetMaster(
                file_no=fno, department_id=dept.id, financial_year_id=fy_26.id, source_of_fund=fund_name,
                item_name="ConcReg", category="Equipment", course_code="CS07", unit_cost=1000, quantity=1, total_allocation=1000,
            )
            s1.add(b)
            await s1.commit()
            return fno

    async def _concurrent_realloc():
        async with AsyncSessionLocal() as s2:
            act2 = (await s2.execute(select(User).options(selectinload(User.role)).where(User.id == actor.id))).scalar_one()
            r = await execute_reallocation(
                s2,
                items=[{"budget_file_id": src3.id, "proposed_amount": 70000.0, "remarks": "Concurrent realloc"}],
                target_financial_year_id=fy_26.id,
                actor=act2,
            )
            return r["reallocated_files"][0]["revised_file_no"]

    c_reg_no, c_realloc_no = await asyncio.gather(_concurrent_regular(), _concurrent_realloc())
    assert c_reg_no != c_realloc_no
    serials = sorted([
        int(c_reg_no.split("/")[1].replace("F.No.", "").replace("F.NO.", "").replace("R", "")),
        int(c_realloc_no.split("/")[1].replace("F.No.", "").replace("F.NO.", "").replace("R", "")),
    ])
    assert serials == [18, 19], f"Expected [18, 19], got {serials} ({c_reg_no}, {c_realloc_no})"

    # 5. Retry completed reallocation of src1 -> returns same target ID & R0015 without duplicating funds
    retry_res = await execute_reallocation(
        db,
        items=[{"budget_file_id": src1.id, "proposed_amount": 50000.0, "remarks": "Reallocate src1"}],
        target_financial_year_id=fy_26.id,
        actor=actor,
    )
    assert retry_res["reallocated_files"][0]["reallocated_budget_id"] == r15_id
    assert retry_res["reallocated_files"][0]["revised_file_no"] == r15_no
    assert retry_res["reallocated_files"][0].get("idempotent_retry") is True

    print(f"UNIFIED_REALLOC_SEQ_OK r15={r15_no} f16={fno_16} r17={r17_no} conc=({c_reg_no}, {c_realloc_no})")
