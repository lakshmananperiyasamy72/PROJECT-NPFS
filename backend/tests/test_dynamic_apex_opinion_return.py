"""Tests for File-wise Dynamic Apex Authority, Recommend & Forward, Seek Opinion, and Return with Member Selection."""
from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.main import app
from app.models.administrative_approval import (
    AdministrativeApproval,
    AdministrativeApprovalOpinion,
    AdministrativeApprovalWorkflow,
)
from app.models.budget import BudgetMaster, ProcurementManager, PurchaseCategory, SourceOfFund
from app.models.user import RoleManager, User
from app.services.workflow_engine import (
    ResolvedWorkflowStep,
    annotate_aa_steps_apex_and_actions,
)


def _step(order: int, role_val: str, user_group: str, *, enabled: bool = True, skipped: bool = False, action_config=None):
    return ResolvedWorkflowStep(
        step_order=order,
        role_id=order,
        role_value=role_val,
        role_name=user_group,
        user_group=user_group,
        is_enabled=enabled,
        is_skipped=skipped,
        action_config=action_config,
    )


def test_dynamic_apex_unit_workflows_a_through_e():
    """Verify Apex resolution excludes submission/disabled/skipped/nomination/info steps."""
    # Workflow A: PI -> HoD (Apex = HoD)
    wf_a = [_step(1, "faculty", "PI"), _step(2, "hod", "HOD")]
    apex_a = annotate_aa_steps_apex_and_actions(wf_a)
    assert apex_a is wf_a[1]
    assert wf_a[0].available_actions == ["submit", "resubmit"]
    assert wf_a[1].is_apex is True
    assert set(wf_a[1].available_actions) == {"approve", "reject", "seek_opinion", "return"}
    assert "recommend_and_forward" not in wf_a[1].available_actions

    # Workflow B: PI -> HoD -> Dean P&D (Apex = Dean P&D)
    wf_b = [_step(1, "faculty", "PI"), _step(2, "hod", "HOD"), _step(3, "dean_pd", "Dean P&D")]
    apex_b = annotate_aa_steps_apex_and_actions(wf_b)
    assert apex_b is wf_b[2]
    assert wf_b[1].is_apex is False
    assert set(wf_b[1].available_actions) == {"recommend_and_forward", "seek_opinion", "return"}
    assert "approve" not in wf_b[1].available_actions
    assert "reject" not in wf_b[1].available_actions
    assert wf_b[2].is_apex is True
    assert set(wf_b[2].available_actions) == {"approve", "reject", "seek_opinion", "return"}

    # Workflow C with skipped/disabled trailing Director and nomination step -> Apex falls back to Dean P&D
    wf_c = [
        _step(1, "hod", "HOD"),
        _step(2, "adpd", "ADPD"),
        _step(3, "dean_pd", "Dean P&D"),
        _step(4, "nominee", "Nominee"),
        _step(5, "director", "Director", skipped=True),
    ]
    apex_c = annotate_aa_steps_apex_and_actions(wf_c)
    assert apex_c is wf_c[2]
    assert wf_c[0].is_apex is False
    assert wf_c[1].is_apex is False
    assert wf_c[2].is_apex is True
    assert wf_c[3].available_actions == []
    assert wf_c[4].available_actions == []


def test_action_config_disables_seek_opinion_and_return():
    wf = [
        _step(1, "hod", "HOD", action_config={"seek_opinion_enabled": False, "return_enabled": False}),
        _step(2, "director", "Director", action_config={"seek_opinion_enabled": True, "return_enabled": False}),
    ]
    annotate_aa_steps_apex_and_actions(wf)
    assert wf[0].available_actions == ["recommend_and_forward"]
    assert wf[1].available_actions == ["approve", "reject", "seek_opinion"]


async def _get_role(db: AsyncSession, value: str) -> RoleManager | None:
    return (await db.execute(select(RoleManager).where(RoleManager.value == value))).scalar_one_or_none()


async def _get_user(db: AsyncSession, email: str) -> User | None:
    from sqlalchemy.orm import selectinload
    return (await db.execute(select(User).options(selectinload(User.role)).where(User.email == email))).scalar_one_or_none()


def _override_user(db: AsyncSession, user: User):
    from app.core.deps import get_current_user

    async def _get_db():
        yield db

    async def _get_user_dep():
        return user

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_current_user] = _get_user_dep


@pytest.mark.asyncio
async def test_dynamic_apex_opinion_and_return_e2e(db_session: AsyncSession):
    """End-to-end verification of Dynamic Apex (403 on intermediate Approve), Seek Opinion blocking, and Return."""
    db = db_session
    pi_user = await _get_user(db, "faculty.cse@nitt.edu") or await _get_user(db, "pi@nitt.edu")
    hod_user = await _get_user(db, "hod.cse@nitt.edu") or await _get_user(db, "hod@nitt.edu")
    dir_user = await _get_user(db, "director@nitt.edu")
    if not (pi_user and hod_user and dir_user):
        pytest.skip("Seeded PI/HOD/Director users not available in isolated DB")

    bm = (
        await db.execute(
            select(BudgetMaster).where(BudgetMaster.department_id == pi_user.department_id).limit(1)
        )
    ).scalar_one_or_none()
    mop = (await db.execute(select(ProcurementManager).where(ProcurementManager.name == "GeM"))).scalar_one_or_none()
    if not (bm and mop):
        pytest.skip("Required budget file or GeM procurement mode not seeded")

    cat = (
        await db.execute(
            select(PurchaseCategory)
            .where(PurchaseCategory.procurement_id == mop.id, PurchaseCategory.is_active == True)
            .order_by(PurchaseCategory.min_amount)
            .limit(1)
        )
    ).scalar_one_or_none()
    assert cat is not None

    sof = SourceOfFund(name="TEST_APEX_SOF", description="Apex Test SoF", is_active=True)
    db.add(sof)
    await db.flush()
    bm.source_of_fund = sof.name

    hod_role = await _get_role(db, "hod")
    dir_role = await _get_role(db, "director")
    assert hod_role and dir_role

    db.add(
        AdministrativeApprovalWorkflow(
            category_id=cat.id,
            procurement_id=mop.id,
            purchase_type=None,
            source_of_fund_id=sof.id,
            step_order=1,
            role_id=hod_role.id,
            user_group="HOD",
            is_enabled=True,
        )
    )
    db.add(
        AdministrativeApprovalWorkflow(
            category_id=cat.id,
            procurement_id=mop.id,
            purchase_type=None,
            source_of_fund_id=sof.id,
            step_order=2,
            role_id=dir_role.id,
            user_group="Director",
            is_enabled=True,
        )
    )
    await db.flush()

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. PI creates AA -> routes to HOD (intermediate)
            _override_user(db, pi_user)
            res = await client.post(
                "/api/administrative-approvals",
                json={
                    "budget_file_id": bm.id,
                    "quantity": 1,
                    "item_description": "Test Apex Equipment",
                    "gst_rate": 18,
                    "mode_of_procurement": "GeM",
                    "justification": "Testing dynamic Apex",
                    "item_category": "Equipment",
                    "stock_availability": "No",
                    "generic_specification_declaration": True,
                },
            )
            assert res.status_code in (200, 201), res.text
            aa_id = res.json()["id"]

            # 2. Intermediate HOD cannot Approve (403)
            _override_user(db, hod_user)
            detail_hod = await client.get(f"/api/administrative-approvals/{aa_id}")
            assert detail_hod.status_code == 200
            d_json = detail_hod.json()
            assert d_json["is_apex"] is False
            assert "recommend_and_forward" in d_json["available_actions"]
            assert "approve" not in d_json["available_actions"]

            bad_approve = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Should fail for intermediate"},
            )
            assert bad_approve.status_code == 403

            # 3. HOD Recommends & Forwards -> advances to Director (Apex)
            fwd_res = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Recommend & Forward", "remarks": "Recommended by HOD"},
            )
            assert fwd_res.status_code == 200, fwd_res.text

            # 4. Director seeks mandatory opinion from HOD (all_required)
            _override_user(db, dir_user)
            detail_dir = await client.get(f"/api/administrative-approvals/{aa_id}")
            assert detail_dir.status_code == 200
            assert detail_dir.json()["is_apex"] is True
            assert "approve" in detail_dir.json()["available_actions"]

            op_res = await client.post(
                f"/api/administrative-approvals/{aa_id}/opinion",
                json={
                    "recipient_user_ids": [hod_user.id],
                    "recipient_source": "previous_member",
                    "subject": "Clarify spec",
                    "remarks": "Please confirm technical need",
                    "response_policy": "all_required",
                },
            )
            assert op_res.status_code == 200, op_res.text

            # Director cannot approve while mandatory opinion is pending (409)
            blocked_res = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Trying before opinion"},
            )
            assert blocked_res.status_code == 409

            # HOD submits opinion; duplicate submit is 409
            _override_user(db, hod_user)
            resp_op = await client.post(
                f"/api/administrative-approvals/{aa_id}/opinion/respond",
                json={"remarks": "Confirmed essential requirement"},
            )
            assert resp_op.status_code == 200, resp_op.text
            dup_op = await client.post(
                f"/api/administrative-approvals/{aa_id}/opinion/respond",
                json={"remarks": "Duplicate attempt"},
            )
            assert dup_op.status_code == 409

            # 5. Director cannot return to self (400) or arbitrary invalid user (403)
            _override_user(db, dir_user)
            self_ret = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Return", "return_to_user_id": dir_user.id, "remarks": "Self return"},
            )
            assert self_ret.status_code == 400

            bad_ret = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Return", "return_to_user_id": 999999, "remarks": "Invalid target"},
            )
            assert bad_ret.status_code == 403

            # 6. Director approves as Apex -> AA Granted
            ok_res = await client.post(
                f"/api/administrative-approvals/{aa_id}/action",
                json={"action": "Approve", "remarks": "Final Apex Approval"},
            )
            assert ok_res.status_code == 200, ok_res.text
            final_detail = await client.get(f"/api/administrative-approvals/{aa_id}")
            assert final_detail.json()["status"] == "Administrative Approval Granted"
    finally:
        app.dependency_overrides.clear()
