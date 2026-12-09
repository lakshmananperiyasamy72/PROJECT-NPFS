"""Targeted tests for Stores Received Orders workflow permissions and ₹3L GeM Cat 2 routing."""
import json
import uuid
import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.main import app
from app.models.budget import BudgetMaster, FinancialYear, ProcurementManager, PurchaseCategory
from app.models.purchase_request import PurchaseRequest, PurchaseRequestHistory, PurchaseRequestAssignment
from app.models.user import Department, RoleManager, User
from app.core.security import get_password_hash


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _login(client: AsyncClient, email: str, password: str = "password") -> dict:
    resp = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.status_code} {resp.text}"
    return resp.json()


async def _create_fresh_3l_gem_budget(db_session, initiator: User, suffix: str) -> tuple[BudgetMaster, ProcurementManager]:
    dept = (await db_session.execute(select(Department).where(Department.id == initiator.department_id))).scalar_one()
    fy = (await db_session.execute(select(FinancialYear).where(FinancialYear.is_active == True))).scalar_one()
    gem = (await db_session.execute(select(ProcurementManager).where(ProcurementManager.name == "GeM"))).scalar_one()

    f1 = (await db_session.execute(select(User).where(User.email == "faculty1.cse@nitt.edu"))).scalar_one()
    f2 = (await db_session.execute(select(User).where(User.email == "faculty2.cse@nitt.edu"))).scalar_one()

    bm = BudgetMaster(
        department_id=dept.id,
        financial_year_id=fy.id,
        source_of_fund="CAPEX",
        item_name=f"GeM Cat2 Equipment {suffix}",
        category="equipment",
        course_code=f"CSE-SP-{suffix}",
        unit_cost=300000.0,
        quantity=1,
        total_allocation=450000.0,
        file_no=f"NITT/F.No.SP-{suffix}/CAPEX/2026-27/CSE",
        is_revision=False,
        committed_amount=0.0,
        utilized_amount=0.0,
        allocated_initiator_id=initiator.id,
        expert1_id=f1.id,
        expert2_id=f2.id,
        director_faculty_id=f2.id,
    )
    db_session.add(bm)
    await db_session.commit()
    await db_session.refresh(bm)
    return bm, gem


async def _create_3l_gem_pr(client: AsyncClient, budget_id: int, gem_id: int) -> dict:
    payload = {
        "selected_file_ids": [budget_id],
        "mop": gem_id,
        "emd": 2,
        "performance_security": 3,
        "delivery_location": "CSE Lab",
        "delivery_mode": "Door delivery",
        "basis_of_estimate": "Market survey",
        "form_data": {
            "gem_link": "https://gem.gov.in/bid/test-3l-cat2",
        },
        "items": [
            {
                "budget_file_id": budget_id,
                "quantity": 1,
                "requirement_type": "Research",
                "availability": "No",
                "tech_specs_text": "3L GeM Cat 2 specs",
                "site_readiness": True,
                "installation_required": False,
            }
        ],
    }
    resp = await client.post("/api/pr/", json=payload)
    assert resp.status_code == 200, f"PR create failed: {resp.status_code} {resp.text}"
    return resp.json()


async def _snapshot_pr_audit_state(db_session, pr_id: int) -> dict:
    db_session.expire_all()
    pr = (
        await db_session.execute(
            select(PurchaseRequest)
            .options(
                selectinload(PurchaseRequest.flow),
                selectinload(PurchaseRequest.history),
                selectinload(PurchaseRequest.assignments),
                selectinload(PurchaseRequest.documents),
            )
            .where(PurchaseRequest.id == pr_id)
        )
    ).scalar_one()
    return {
        "current_status": pr.current_status,
        "tender_scheduling_done": pr.tender_scheduling_done,
        "phase_id": pr.flow.phase_id if pr.flow else None,
        "step_order": pr.flow.step_order if pr.flow else None,
        "history": [(h.id, h.status, h.current_approver_id, h.remarks) for h in sorted(pr.history, key=lambda x: x.id)],
        "assignments": [(a.id, a.assigned_by_id, a.assigned_da_id, a.status) for a in sorted(pr.assignments, key=lambda x: x.id)],
        "documents": [(d.id, d.doc_key) for d in sorted(pr.documents, key=lambda x: x.id)],
    }


def _is_stores_action_eligible(pr_item: dict) -> bool:
    """Mirror the Stores action-queue eligibility check using persisted flow fields."""
    flow = pr_item.get("flow")
    if not flow:
        return False
    if pr_item.get("current_status") in ("po_issued", "completed", "rejected", "cancelled", "budget_file_allocation"):
        return False
    return (
        flow.get("phase_name") == "Tendering"
        or flow.get("expected_group") in ("verifier_sp", "verifier_da")
        or flow.get("expected_role_value") in ("superintendent", "consultant_sp", "assistant_registrar", "deputy_registrar", "dealing_assistant")
    )


@pytest.mark.asyncio
async def test_3lakh_gem_cat2_stores_routing_before_and_after_dean_approval(db_session):
    """₹3L GeM Cat 2 PR is ineligible for Stores before Dean P&D approval and routes to Superintendent at Tendering Step 1 after."""
    suffix = uuid.uuid4().hex[:8]
    faculty = (await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
    sp_role = (await db_session.execute(select(RoleManager).where(RoleManager.value == "superintendent"))).scalar_one()
    da = (await db_session.execute(select(User).where(User.email == "da.stores@nitt.edu"))).scalar_one()
    sp_role_id = sp_role.id
    da_id = da.id

    bm, gem = await _create_fresh_3l_gem_budget(db_session, faculty, suffix)

    async with _client() as fac_c, _client() as hod_c, _client() as dean_c, _client() as sp_c, _client() as da_c:
        await _login(fac_c, "faculty.cse@nitt.edu")
        created = await _create_3l_gem_pr(fac_c, bm.id, gem.id)
        pr_id = created["id"]
        icr_number = created["icr_number"]

        # Verify Cat 2 amount and category assignment
        pr_detail = (await fac_c.get(f"/api/pr/{pr_id}")).json()
        assert pr_detail["amount"] == 300000.0
        assert pr_detail["procurement"]["name"] == "GeM"
        cat_obj = (await db_session.execute(select(PurchaseCategory).where(PurchaseCategory.id == pr_detail["category"]["id"]))).scalar_one()
        assert cat_obj.min_amount <= 300000 <= cat_obj.max_amount
        assert cat_obj.max_amount == 1_000_000

        # HOD approves indent -> moves to Dean P&D (Indent Step 3)
        await _login(hod_c, "hod.cse@nitt.edu")
        hod_adv = await hod_c.post(f"/api/pr/{pr_id}/advance", json={"remarks": "HOD approves 3L GeM Cat2"})
        assert hod_adv.status_code == 200, hod_adv.text

        # Before Dean P&D approves: ineligible for Stores action queue
        await _login(sp_c, "sp.stores@nitt.edu")
        await _login(da_c, "da.stores@nitt.edu")

        sp_list_before = (await sp_c.get("/api/pr/", params={"limit": 200})).json()["items"]
        sp_entry_before = next(item for item in sp_list_before if item["id"] == pr_id)
        assert sp_entry_before["icr_number"] == icr_number
        assert sp_entry_before["flow"]["phase_name"] == "Indent and Detailed Tech Specification"
        assert sp_entry_before["flow"]["step_order"] == 3
        assert sp_entry_before["flow"]["expected_group"] == "dean_approver"
        assert sp_entry_before["flow"]["expected_role_name"] == "Dean P&D"
        assert sp_entry_before["flow"]["expected_role_value"] == "dean_pd"
        assert sp_entry_before["flow"]["expected_user_id"] is None
        assert not _is_stores_action_eligible(sp_entry_before)

        da_list_before = (await da_c.get("/api/pr/", params={"limit": 200})).json()["items"]
        da_entry_before = next(item for item in da_list_before if item["id"] == pr_id)
        assert not _is_stores_action_eligible(da_entry_before)

        # Stores actions before Dean approval must fail with 403 and zero state change
        before_state = await _snapshot_pr_audit_state(db_session, pr_id)
        assign_early = await sp_c.post(f"/api/pr/{pr_id}/assign-da", json={"da_id": da_id})
        assert assign_early.status_code == 403
        sched_early = await da_c.post(f"/api/pr/{pr_id}/tender-schedule", json={"remarks": "Too early"})
        assert sched_early.status_code == 403
        assert await _snapshot_pr_audit_state(db_session, pr_id) == before_state

        # Dean P&D approves indent -> transitions same ICR to Tendering Step 1 (Superintendent)
        await _login(dean_c, "dean.pd@nitt.edu")
        dean_adv = await dean_c.post(f"/api/pr/{pr_id}/advance", json={"remarks": "Dean P&D approves indent"})
        assert dean_adv.status_code == 200, dean_adv.text

        sp_list_after = (await sp_c.get("/api/pr/", params={"limit": 200})).json()["items"]
        sp_entry_after = next(item for item in sp_list_after if item["id"] == pr_id)
        assert sp_entry_after["icr_number"] == icr_number
        assert sp_entry_after["flow"]["phase_name"] == "Tendering"
        assert sp_entry_after["flow"]["step_order"] == 1
        assert sp_entry_after["flow"]["step_type"] == "da_assigner"
        assert sp_entry_after["flow"]["expected_group"] == "verifier_sp"
        assert sp_entry_after["flow"]["expected_role_id"] == sp_role_id
        assert sp_entry_after["flow"]["expected_role_name"] == "Superintendent (DA Assigner)"
        assert sp_entry_after["flow"]["expected_role_value"] == "superintendent"
        assert sp_entry_after["flow"]["expected_user_id"] is None
        assert _is_stores_action_eligible(sp_entry_after)

        # DA still cannot schedule before SP assigns a DA (no auto-assign in Tendering)
        pre_assign_state = await _snapshot_pr_audit_state(db_session, pr_id)
        sched_before_assign = await da_c.post(f"/api/pr/{pr_id}/tender-schedule", json={"remarks": "Before assign"})
        assert sched_before_assign.status_code == 403
        assert await _snapshot_pr_audit_state(db_session, pr_id) == pre_assign_state


@pytest.mark.asyncio
async def test_assign_da_authorization_and_eligible_da_validation(db_session):
    """Only authorized Superintendent can assign an eligible active/approved DA at Tendering Step 1."""
    suffix = uuid.uuid4().hex[:8]
    faculty = (await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
    sp = (await db_session.execute(select(User).where(User.email == "sp.stores@nitt.edu"))).scalar_one()
    da1 = (await db_session.execute(select(User).where(User.email == "da.stores@nitt.edu"))).scalar_one()
    da_role = (await db_session.execute(select(RoleManager).where(RoleManager.value == "dealing_assistant"))).scalar_one()
    faculty_id = faculty.id
    sp_id = sp.id
    da1_id = da1.id
    da_role_id = da_role.id

    # Create ineligible DA records (inactive and unapproved)
    inactive_da = User(
        name=f"Inactive DA {suffix}",
        email=f"inactive.da.{suffix}@nitt.edu",
        hashed_password=get_password_hash("password"),
        designation="Dealing Assistant",
        gender="male",
        role_id=da_role.id,
        is_active=False,
        is_approved=True,
    )
    unapproved_da = User(
        name=f"Unapproved DA {suffix}",
        email=f"unapproved.da.{suffix}@nitt.edu",
        hashed_password=get_password_hash("password"),
        designation="Dealing Assistant",
        gender="female",
        role_id=da_role.id,
        is_active=True,
        is_approved=False,
    )
    db_session.add_all([inactive_da, unapproved_da])
    await db_session.commit()
    inactive_da_id = inactive_da.id
    unapproved_da_id = unapproved_da.id

    bm, gem = await _create_fresh_3l_gem_budget(db_session, faculty, suffix)

    async with _client() as fac_c, _client() as hod_c, _client() as dean_c, _client() as sp_c:
        await _login(fac_c, "faculty.cse@nitt.edu")
        created = await _create_3l_gem_pr(fac_c, bm.id, gem.id)
        pr_id = created["id"]

        await _login(hod_c, "hod.cse@nitt.edu")
        assert (await hod_c.post(f"/api/pr/{pr_id}/advance", json={"remarks": "HOD ok"})).status_code == 200

        await _login(dean_c, "dean.pd@nitt.edu")
        assert (await dean_c.post(f"/api/pr/{pr_id}/advance", json={"remarks": "Dean ok"})).status_code == 200

        state_at_step1 = await _snapshot_pr_audit_state(db_session, pr_id)

        # Invalid roles (including other verifier_sp roles Consultant/AR/DR and DA) must receive 403
        for email in (
            "faculty.cse@nitt.edu",
            "hod.cse@nitt.edu",
            "dean.pd@nitt.edu",
            "consultant.stores@nitt.edu",
            "ar.stores@nitt.edu",
            "dr.stores@nitt.edu",
            "da.stores@nitt.edu",
        ):
            async with _client() as other_c:
                await _login(other_c, email)
                resp = await other_c.post(f"/api/pr/{pr_id}/assign-da", json={"da_id": da1_id})
                assert resp.status_code == 403, f"Expected 403 for {email}, got {resp.status_code}: {resp.text}"
        assert await _snapshot_pr_audit_state(db_session, pr_id) == state_at_step1

        # Superintendent cannot assign non-DA, inactive DA, unapproved DA, or malformed da_id
        await _login(sp_c, "sp.stores@nitt.edu")
        das_resp = await sp_c.get("/api/pr/dealing-assistants")
        assert das_resp.status_code == 200
        eligible_ids = {d["id"] for d in das_resp.json()}
        assert da1_id in eligible_ids
        assert inactive_da_id not in eligible_ids
        assert unapproved_da_id not in eligible_ids

        for bad_payload, expected_status in (
            ({"da_id": faculty_id}, 400),
            ({"da_id": sp_id}, 400),
            ({"da_id": inactive_da_id}, 400),
            ({"da_id": unapproved_da_id}, 400),
            ({"da_id": None}, 400),
            ({"da_id": True}, 400),
            ({}, 400),
            ({"da_id": 9999999}, 404),
        ):
            resp = await sp_c.post(f"/api/pr/{pr_id}/assign-da", json=bad_payload)
            assert resp.status_code == expected_status, f"Bad payload {bad_payload} returned {resp.status_code}: {resp.text}"
        assert await _snapshot_pr_audit_state(db_session, pr_id) == state_at_step1

        # Valid Superintendent assignment succeeds and advances to Tendering Step 2
        ok_resp = await sp_c.post(f"/api/pr/{pr_id}/assign-da", json={"da_id": da1_id})
        assert ok_resp.status_code == 200, ok_resp.text

        detail = (await sp_c.get(f"/api/pr/{pr_id}")).json()
        assert detail["flow"]["phase_name"] == "Tendering"
        assert detail["flow"]["step_order"] == 2
        assert detail["flow"]["step_type"] == "verifier_da"
        assert detail["flow"]["expected_group"] == "verifier_da"
        assert detail["flow"]["expected_role_id"] == da_role_id
        assert detail["flow"]["expected_role_value"] == "dealing_assistant"
        assert detail["flow"]["expected_user_id"] == da1_id
        assert detail["assignments"][-1]["assigned_da_id"] == da1_id
        assert detail["assignments"][-1]["assigned_by_id"] == sp_id

        # Re-calling assign-da at Step 2 must return 403 without changing state
        state_at_step2 = await _snapshot_pr_audit_state(db_session, pr_id)
        again = await sp_c.post(f"/api/pr/{pr_id}/assign-da", json={"da_id": da1_id})
        assert again.status_code == 403
        assert await _snapshot_pr_audit_state(db_session, pr_id) == state_at_step2


@pytest.mark.asyncio
async def test_dean_sp_da_handoff_rejected_other_da_and_pr2_isolation(db_session):
    """Verify Dean -> Superintendent -> assigned DA, 403 for another DA/invalid role, and isolation of PR2."""
    suffix = uuid.uuid4().hex[:8]
    faculty = (await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
    sp = (await db_session.execute(select(User).where(User.email == "sp.stores@nitt.edu"))).scalar_one()
    da1 = (await db_session.execute(select(User).where(User.email == "da.stores@nitt.edu"))).scalar_one()
    da_role = (await db_session.execute(select(RoleManager).where(RoleManager.value == "dealing_assistant"))).scalar_one()
    faculty_id = faculty.id
    sp_id = sp.id
    da1_id = da1.id
    da_role_id = da_role.id

    da2_email = f"da2.stores.{suffix}@nitt.edu"
    da2 = User(
        name=f"DA Two {suffix}",
        email=da2_email,
        hashed_password=get_password_hash("password"),
        designation="Dealing Assistant",
        gender="female",
        role_id=da_role.id,
        is_active=True,
        is_approved=True,
    )
    db_session.add(da2)
    await db_session.commit()
    await db_session.refresh(da2)
    da1_id = da1.id
    da2_id = da2.id

    bm1, gem = await _create_fresh_3l_gem_budget(db_session, faculty, f"{suffix}1")
    bm2, _ = await _create_fresh_3l_gem_budget(db_session, faculty, f"{suffix}2")

    async with (
        _client() as fac_c,
        _client() as hod_c,
        _client() as dean_c,
        _client() as sp_c,
        _client() as da1_c,
        _client() as da2_c,
        _client() as con_c,
    ):
        await _login(fac_c, "faculty.cse@nitt.edu")
        pr1 = await _create_3l_gem_pr(fac_c, bm1.id, gem.id)
        pr2 = await _create_3l_gem_pr(fac_c, bm2.id, gem.id)
        pr1_id, pr2_id = pr1["id"], pr2["id"]

        await _login(hod_c, "hod.cse@nitt.edu")
        for pid in (pr1_id, pr2_id):
            assert (await hod_c.post(f"/api/pr/{pid}/advance", json={"remarks": "HOD ok"})).status_code == 200

        await _login(dean_c, "dean.pd@nitt.edu")
        for pid in (pr1_id, pr2_id):
            assert (await dean_c.post(f"/api/pr/{pid}/advance", json={"remarks": "Dean ok"})).status_code == 200

        # Superintendent assigns PR1 -> DA1 and PR2 -> DA2
        await _login(sp_c, "sp.stores@nitt.edu")
        assert (await sp_c.post(f"/api/pr/{pr1_id}/assign-da", json={"da_id": da1_id})).status_code == 200
        assert (await sp_c.post(f"/api/pr/{pr2_id}/assign-da", json={"da_id": da2_id})).status_code == 200

        # List isolation: DA1 sees PR1 (not PR2), DA2 sees PR2 (not PR1)
        await _login(da1_c, "da.stores@nitt.edu")
        await _login(da2_c, da2_email)
        await _login(con_c, "consultant.stores@nitt.edu")

        da1_items = (await da1_c.get("/api/pr/", params={"limit": 200})).json()["items"]
        da2_items = (await da2_c.get("/api/pr/", params={"limit": 200})).json()["items"]
        da1_ids = {i["id"] for i in da1_items}
        da2_ids = {i["id"] for i in da2_items}
        assert pr1_id in da1_ids and pr2_id not in da1_ids
        assert pr2_id in da2_ids and pr1_id not in da2_ids

        pr1_row = next(i for i in da1_items if i["id"] == pr1_id)
        assert pr1_row["flow"]["phase_name"] == "Tendering"
        assert pr1_row["flow"]["step_order"] == 2
        assert pr1_row["flow"]["expected_role_value"] == "dealing_assistant"
        assert pr1_row["flow"]["expected_user_id"] == da1_id

        pr1_before = await _snapshot_pr_audit_state(db_session, pr1_id)
        pr2_before = await _snapshot_pr_audit_state(db_session, pr2_id)

        # Another DA (DA2) and invalid roles (SP, Consultant, Faculty) get HTTP 403 on PR1 with no mutation
        for bad_client in (da2_c, sp_c, con_c, fac_c):
            sched_resp = await bad_client.post(f"/api/pr/{pr1_id}/tender-schedule", json={"remarks": "Unauthorized"})
            assert sched_resp.status_code == 403, f"Expected 403, got {sched_resp.status_code}: {sched_resp.text}"
            adv_resp = await bad_client.post(f"/api/pr/{pr1_id}/advance", json={"remarks": "Unauthorized advance"})
            assert adv_resp.status_code == 403, f"Expected 403, got {adv_resp.status_code}: {adv_resp.text}"

        # DA1 cannot act on PR2 either
        assert (await da1_c.post(f"/api/pr/{pr2_id}/tender-schedule", json={"remarks": "Wrong PR"})).status_code == 403
        assert (await da1_c.post(f"/api/pr/{pr2_id}/advance", json={"remarks": "Wrong PR"})).status_code == 403

        assert await _snapshot_pr_audit_state(db_session, pr1_id) == pr1_before
        assert await _snapshot_pr_audit_state(db_session, pr2_id) == pr2_before

        # Assigned DA1 schedules PR1 (multipart with draft PDF) and advances to Step 3 (Superintendent)
        sched_ok = await da1_c.post(
            f"/api/pr/{pr1_id}/tender-schedule",
            data={"payload": json.dumps({"remarks": "Tender scheduled by DA1"})},
            files={"draft_tender_document": ("draft_tender.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
        )
        assert sched_ok.status_code == 200, sched_ok.text

        adv_ok = await da1_c.post(f"/api/pr/{pr1_id}/advance", json={"remarks": "Scheduled tender submitted to SP"})
        assert adv_ok.status_code == 200, adv_ok.text

        pr1_after = (await sp_c.get(f"/api/pr/{pr1_id}")).json()
        assert pr1_after["tender_scheduling_done"] is True
        assert pr1_after["flow"]["phase_name"] == "Tendering"
        assert pr1_after["flow"]["step_order"] == 3
        assert pr1_after["flow"]["expected_role_value"] == "superintendent"
        assert pr1_after["flow"]["expected_user_id"] == sp_id

        # DA1 cannot re-schedule PR1 now that PR1 is at Step 3 (Superintendent review)
        assert (await da1_c.post(f"/api/pr/{pr1_id}/tender-schedule", json={"remarks": "Out of step"})).status_code == 403

        # Unrelated PR2 remains completely isolated and untouched
        assert await _snapshot_pr_audit_state(db_session, pr2_id) == pr2_before


@pytest.mark.asyncio
async def test_reassigned_da_replaces_previous_da_permissions(db_session):
    """After send-back and reassignment to DA2, previous DA1 loses visibility and gets 403."""
    suffix = uuid.uuid4().hex[:8]
    faculty = (await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
    da1 = (await db_session.execute(select(User).where(User.email == "da.stores@nitt.edu"))).scalar_one()
    da_role = (await db_session.execute(select(RoleManager).where(RoleManager.value == "dealing_assistant"))).scalar_one()

    da2_email = f"da2.reassign.{suffix}@nitt.edu"
    da2 = User(
        name=f"DA Reassign {suffix}",
        email=da2_email,
        hashed_password=get_password_hash("password"),
        designation="Dealing Assistant",
        gender="male",
        role_id=da_role.id,
        is_active=True,
        is_approved=True,
    )
    db_session.add(da2)
    await db_session.commit()
    await db_session.refresh(da2)
    da1_id = da1.id
    da2_id = da2.id

    bm, gem = await _create_fresh_3l_gem_budget(db_session, faculty, suffix)

    async with (
        _client() as fac_c,
        _client() as hod_c,
        _client() as dean_c,
        _client() as sp_c,
        _client() as da1_c,
        _client() as da2_c,
    ):
        await _login(fac_c, "faculty.cse@nitt.edu")
        pr_id = (await _create_3l_gem_pr(fac_c, bm.id, gem.id))["id"]

        await _login(hod_c, "hod.cse@nitt.edu")
        assert (await hod_c.post(f"/api/pr/{pr_id}/advance", json={"remarks": "HOD ok"})).status_code == 200

        await _login(dean_c, "dean.pd@nitt.edu")
        assert (await dean_c.post(f"/api/pr/{pr_id}/advance", json={"remarks": "Dean ok"})).status_code == 200

        await _login(sp_c, "sp.stores@nitt.edu")
        assert (await sp_c.post(f"/api/pr/{pr_id}/assign-da", json={"da_id": da1_id})).status_code == 200

        # DA1 sends back to Tendering Step 1, then SP reassigns to DA2
        await _login(da1_c, "da.stores@nitt.edu")
        assert (await da1_c.post(f"/api/pr/{pr_id}/send-back", json={"reason": "Reassign needed"})).status_code == 200
        assert (await sp_c.post(f"/api/pr/{pr_id}/assign-da", json={"da_id": da2_id})).status_code == 200

        await _login(da2_c, da2_email)
        da1_ids = {i["id"] for i in (await da1_c.get("/api/pr/", params={"limit": 200})).json()["items"]}
        da2_ids = {i["id"] for i in (await da2_c.get("/api/pr/", params={"limit": 200})).json()["items"]}
        assert pr_id not in da1_ids
        assert pr_id in da2_ids

        before_state = await _snapshot_pr_audit_state(db_session, pr_id)
        assert (await da1_c.post(f"/api/pr/{pr_id}/tender-schedule", json={"remarks": "Stale DA1"})).status_code == 403
        assert (await da1_c.post(f"/api/pr/{pr_id}/advance", json={"remarks": "Stale DA1"})).status_code == 403
        assert await _snapshot_pr_audit_state(db_session, pr_id) == before_state

        sched_da2 = await da2_c.post(
            f"/api/pr/{pr_id}/tender-schedule",
            data={"payload": json.dumps({"remarks": "Scheduled by DA2"})},
            files={"draft_tender_document": ("draft2.pdf", b"%PDF-1.4\n%test2\n", "application/pdf")},
        )
        assert sched_da2.status_code == 200, sched_da2.text

