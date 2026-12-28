"""Comprehensive Milestone 1 verification tests:
- Institutional rules router integration (AA & supporting approvals)
- CAPEX research routing (Dean P&D, not Dean R&C)
- Exact Dean & Registrar role matching and wrong-Dean / wrong-Apex rejection
- High-value joint recommendations per Forms1.zip
- Distinct LPC, PAC, Nomination, GTE identities & mandatory supporting approval gating
- Demo accounts for Dean R&C, Dean SW, Registrar
- Historical record preservation, amount boundaries, committee assignments, and PDF signatures
"""
import uuid
from datetime import date
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.security import COOKIE_NAME, create_access_token
from app.main import app
from app.models.administrative_approval import (
    AdministrativeApproval,
    AdministrativeApprovalHistory,
    AdministrativeApprovalNominee,
)
from app.models.budget import BudgetMaster, FinancialYear, ProcurementManager
from app.models.user import Department, RoleManager, User
from app.routers.administrative_approval import realign_aa_routing
from tests.conftest import TestSessionLocal


def _cookies(user: User) -> dict[str, str]:
    return {COOKIE_NAME: create_access_token({"sub": str(user.id)})}


async def _create_budget(
    db,
    *,
    dept_id: int,
    fy_id: int,
    initiator_id: int,
    expert1_id: int,
    expert2_id: int,
    director_faculty_id: int,
    source_of_fund: str,
    total_allocation: float = 10_000_000.0,
    project_code: str | None = None,
) -> BudgetMaster:
    bf = BudgetMaster(
        department_id=dept_id,
        financial_year_id=fy_id,
        source_of_fund=source_of_fund,
        item_name=f"Test Item {uuid.uuid4().hex[:6]}",
        category="Equipment",
        course_code="CS101",
        unit_cost=10000.0,
        quantity=1000,
        total_allocation=total_allocation,
        file_no=f"NITT/TEST/{uuid.uuid4().hex[:6]}",
        committed_amount=0.0,
        utilized_amount=0.0,
        project_code=project_code,
        allocated_initiator_id=initiator_id,
        expert1_id=expert1_id,
        expert2_id=expert2_id,
        director_faculty_id=director_faculty_id,
        nominee_ids=[expert1_id, expert2_id],
    )
    db.add(bf)
    await db.commit()
    await db.refresh(bf)
    return bf


async def _approve_supporting_form(
    client: AsyncClient,
    *,
    bf_id: int,
    form_type: str,
    procurement_mode: str,
    estimated_amount: float,
    faculty: User,
    actor_map: dict[str, User],
) -> int:
    fd: dict = {"estimated_amount": estimated_amount, "purpose": "Research"}
    if form_type == "pac":
        fd.update(
            {
                "make_model": "XRD-900",
                "manufacturer": "Rigaku",
                "clause_6a": True,
                "clause_6b": True,
                "clause_6c": False,
            }
        )
    elif form_type == "lpc":
        fd.update(
            {
                "reasons": "GFR 155 market survey",
                "gem_non_availability_confirmed": True,
                "prospective_vendors": [{"name": "Vendor A", "address": "Trichy", "contact": "9999999999"}],
            }
        )
    elif form_type == "nomination":
        fd.update(
            {
                "supplier_name": "Single Source Vendor",
                "reasons": "GFR 194 single source",
                "reliability_declaration": True,
                "price_reasonableness_declaration": True,
            }
        )

    res = await client.post(
        "/supporting-approvals",
        json={
            "budget_file_id": bf_id,
            "financial_year": "2026-27",
            "procurement_mode": procurement_mode,
            "form_type": form_type,
            "form_data": fd,
        },
        cookies=_cookies(faculty),
    )
    assert res.status_code == 200, res.text
    sa_id = res.json()["id"]

    sub = await client.post(f"/supporting-approvals/{sa_id}/submit", cookies=_cookies(faculty))
    assert sub.status_code == 200, sub.text
    steps = sub.json()["workflow_steps"]

    for step in steps[:-1]:
        actor = actor_map[step["role"]]
        fwd = await client.post(
            f"/supporting-approvals/{sa_id}/act",
            json={"action": "approve_forward", "remarks": f"Forwarded by {step['role']}"},
            cookies=_cookies(actor),
        )
        assert fwd.status_code == 200, fwd.text

    final_actor = actor_map[steps[-1]["role"]]
    app_res = await client.post(
        f"/supporting-approvals/{sa_id}/act",
        json={"action": "approve", "remarks": "Approved"},
        cookies=_cookies(final_actor),
    )
    assert app_res.status_code == 200, app_res.text
    assert app_res.json()["status"] == "approved"

    pdf = await client.get(f"/supporting-approvals/{sa_id}/pdf", cookies=_cookies(faculty))
    assert pdf.status_code == 200
    assert pdf.content[:4] == b"%PDF"
    return sa_id


@pytest.mark.asyncio
async def test_demo_accounts_and_procurement_modes_end_to_end():
    async with TestSessionLocal() as db:
        faculty = (await db.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        expert1 = (await db.execute(select(User).where(User.email == "faculty1.cse@nitt.edu"))).scalar_one()
        expert2 = (await db.execute(select(User).where(User.email == "faculty2.cse@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        dean_pd = (await db.execute(select(User).where(User.email == "dean.pd@nitt.edu"))).scalar_one()
        dean_rc = (await db.execute(select(User).where(User.email == "dean.rc@nitt.edu"))).scalar_one()
        dean_sw = (await db.execute(select(User).where(User.email == "dean.sw@nitt.edu"))).scalar_one()
        registrar = (await db.execute(select(User).where(User.email == "registrar@nitt.edu"))).scalar_one()
        director = (await db.execute(select(User).where(User.email == "director@nitt.edu"))).scalar_one()

        for u, expected_val in (
            (dean_pd, "dean_pd"),
            (dean_rc, "dean_rc"),
            (dean_sw, "dean_sw"),
            (registrar, "registrar"),
            (director, "director"),
        ):
            await db.refresh(u, ["role"])
            assert u.is_active and u.is_approved
            assert u.role is not None and u.role.value == expected_val

        # Distinct procurement modes exist
        proc_names = {p.name for p in (await db.execute(select(ProcurementManager))).scalars().all()}
        for required_proc in ("GeM", "CPPP", "Direct Purchase", "LPC", "Proprietary Purchase", "Limited Tender", "Nomination", "Global Tender Enquiry"):
            assert required_proc in proc_names

        fy = (await db.execute(select(FinancialYear).where(FinancialYear.is_active.is_(True)))).scalars().first()
        assert fy is not None

        bf_capex = await _create_budget(
            db,
            dept_id=faculty.department_id,
            fy_id=fy.id,
            initiator_id=faculty.id,
            expert1_id=expert1.id,
            expert2_id=expert2.id,
            director_faculty_id=expert2.id,
            source_of_fund="CAPEX (OH-35)",
        )
        bf_rnd = await _create_budget(
            db,
            dept_id=faculty.department_id,
            fy_id=fy.id,
            initiator_id=faculty.id,
            expert1_id=expert1.id,
            expert2_id=expert2.id,
            director_faculty_id=expert2.id,
            source_of_fund="R&C Project",
            project_code="RND-2026-01",
        )
        bf_sw = await _create_budget(
            db,
            dept_id=faculty.department_id,
            fy_id=fy.id,
            initiator_id=faculty.id,
            expert1_id=expert1.id,
            expert2_id=expert2.id,
            director_faculty_id=expert2.id,
            source_of_fund="Student Welfare (SW)",
        )
        bf_office = await _create_budget(
            db,
            dept_id=faculty.department_id,
            fy_id=fy.id,
            initiator_id=faculty.id,
            expert1_id=expert1.id,
            expert2_id=expert2.id,
            director_faculty_id=expert2.id,
            source_of_fund="REVEX (OH-31)",
        )

    actor_map = {
        "HOD": hod,
        "Dean P&D": dean_pd,
        "Dean R&C": dean_rc,
        "Dean SW": dean_sw,
        "Registrar": registrar,
        "Director": director,
    }

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. CAPEX with research purpose must route to Dean P&D (NOT Dean R&C), and wrong Dean is rejected (403)
        aa_capex_b = await client.post(
            "/api/administrative-approvals",
            json={
                "budget_file_id": bf_capex.id,
                "quantity": 1,
                "item_description": "Research Oscilloscope",
                "gst_rate": 18.0,
                "mode_of_procurement": "GeM",
                "justification": "Research lab",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "total_cost": 250000.0,
                "gst_amount": 38135.59,
            },
            cookies=_cookies(faculty),
        )
        assert aa_capex_b.status_code == 200, aa_capex_b.text
        aa_id = aa_capex_b.json()["id"]

        # HOD recommends & forwards -> must go to Dean P&D
        r = await client.post(f"/api/administrative-approvals/{aa_id}/action", json={"action": "Recommend & Forward", "remarks": "HOD ok"}, cookies=_cookies(hod))
        assert r.status_code == 200
        assert r.json()["pending_with"] == "Dean P&D"

        # Wrong Deans (Dean R&C, Dean SW) must be rejected with 403
        for wrong_dean in (dean_rc, dean_sw):
            bad = await client.post(f"/api/administrative-approvals/{aa_id}/action", json={"action": "Approve", "remarks": "Wrong"}, cookies=_cookies(wrong_dean))
            assert bad.status_code == 403

        r = await client.post(f"/api/administrative-approvals/{aa_id}/action", json={"action": "Approve", "remarks": "Dean PD ok"}, cookies=_cookies(dean_pd))
        assert r.status_code == 200
        assert r.json()["status"] == "Administrative Approval Granted"

        # 2. High-value Student Welfare (>5L) -> HOD -> Dean SW -> Registrar -> Director
        aa_sw = await client.post(
            "/api/administrative-approvals",
            json={
                "budget_file_id": bf_sw.id,
                "quantity": 1,
                "item_description": "Student Gym Equipment",
                "gst_rate": 18.0,
                "mode_of_procurement": "CPPP",
                "justification": "Student welfare",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "total_cost": 600000.0,
                "gst_amount": 91525.42,
            },
            cookies=_cookies(faculty),
        )
        assert aa_sw.status_code == 200, aa_sw.text
        sw_id = aa_sw.json()["id"]
        assert (await client.post(f"/api/administrative-approvals/{sw_id}/action", json={"action": "Recommend & Forward", "remarks": "HOD"}, cookies=_cookies(hod))).json()["pending_with"] == "Dean SW"
        assert (await client.post(f"/api/administrative-approvals/{sw_id}/action", json={"action": "Approve", "remarks": "Wrong"}, cookies=_cookies(dean_pd))).status_code == 403
        assert (await client.post(f"/api/administrative-approvals/{sw_id}/action", json={"action": "Recommend & Forward", "remarks": "Dean SW"}, cookies=_cookies(dean_sw))).json()["pending_with"] == "Registrar"
        # Director cannot act on Registrar step!
        assert (await client.post(f"/api/administrative-approvals/{sw_id}/action", json={"action": "Approve", "remarks": "Wrong"}, cookies=_cookies(director))).status_code == 403
        assert (await client.post(f"/api/administrative-approvals/{sw_id}/action", json={"action": "Recommend & Forward", "remarks": "Registrar"}, cookies=_cookies(registrar))).json()["pending_with"] == "Director"
        # Registrar cannot act on Director step!
        assert (await client.post(f"/api/administrative-approvals/{sw_id}/action", json={"action": "Approve", "remarks": "Wrong"}, cookies=_cookies(registrar))).status_code == 403
        sw_done = await client.post(f"/api/administrative-approvals/{sw_id}/action", json={"action": "Approve", "remarks": "Director"}, cookies=_cookies(director))
        assert sw_done.status_code == 200
        assert sw_done.json()["status"] == "Administrative Approval Granted"

        # 3. High-value R&C (>10L) -> HOD -> Dean P&D -> Dean R&C -> Director
        aa_rnd = await client.post(
            "/api/administrative-approvals",
            json={
                "budget_file_id": bf_rnd.id,
                "quantity": 1,
                "item_description": "R&C Spectrometer",
                "gst_rate": 18.0,
                "mode_of_procurement": "Limited Tender",
                "justification": "R&C Project",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "total_cost": 1500000.0,
                "gst_amount": 228813.56,
            },
            cookies=_cookies(faculty),
        )
        assert aa_rnd.status_code == 200, aa_rnd.text
        rnd_id = aa_rnd.json()["id"]
        assert (await client.post(f"/api/administrative-approvals/{rnd_id}/action", json={"action": "Recommend & Forward", "remarks": "HOD"}, cookies=_cookies(hod))).json()["pending_with"] == "Dean P&D"
        assert (await client.post(f"/api/administrative-approvals/{rnd_id}/action", json={"action": "Recommend & Forward", "remarks": "Dean PD"}, cookies=_cookies(dean_pd))).json()["pending_with"] == "Dean R&C"
        assert (await client.post(f"/api/administrative-approvals/{rnd_id}/action", json={"action": "Recommend & Forward", "remarks": "Dean RC"}, cookies=_cookies(dean_rc))).json()["pending_with"] == "Director"
        rnd_done = await client.post(f"/api/administrative-approvals/{rnd_id}/action", json={"action": "Approve", "remarks": "Director"}, cookies=_cookies(director))
        assert rnd_done.json()["status"] == "Administrative Approval Granted"

        # 4. Direct Purchase (<=25k passes, >25k blocked) & GTE blocked
        dp_bad = await client.post(
            "/api/administrative-approvals",
            json={
                "budget_file_id": bf_capex.id,
                "quantity": 1,
                "item_description": "Over-limit Direct Purchase",
                "gst_rate": 18.0,
                "mode_of_procurement": "Direct Purchase (GFR 154)",
                "justification": "Test",
                "item_category": "Consumables",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "total_cost": 26000.0,
                "gst_amount": 3966.10,
            },
            cookies=_cookies(faculty),
        )
        assert dp_bad.status_code == 422

        dp_ok = await client.post(
            "/api/administrative-approvals",
            json={
                "budget_file_id": bf_capex.id,
                "quantity": 1,
                "item_description": "Lab Consumables",
                "gst_rate": 18.0,
                "mode_of_procurement": "Direct Purchase",
                "justification": "GFR 154",
                "item_category": "Consumables",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "total_cost": 20000.0,
                "gst_amount": 3050.85,
            },
            cookies=_cookies(faculty),
        )
        assert dp_ok.status_code == 200
        dp_done = await client.post(f"/api/administrative-approvals/{dp_ok.json()['id']}/action", json={"action": "Approve", "remarks": "HOD"}, cookies=_cookies(hod))
        assert dp_done.json()["status"] == "Administrative Approval Granted"

        gte_bad = await client.post(
            "/api/administrative-approvals",
            json={
                "budget_file_id": bf_capex.id,
                "quantity": 1,
                "item_description": "GTE Item",
                "gst_rate": 18.0,
                "mode_of_procurement": "Global Tender Enquiry",
                "justification": "GTE",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "total_cost": 500000.0,
                "gst_amount": 76271.19,
            },
            cookies=_cookies(faculty),
        )
        assert gte_bad.status_code == 422

        # 5. Supporting approval gating: LPC, PAC, Nomination cannot be bypassed or satisfied by unrelated form
        lpc_id = await _approve_supporting_form(
            client, bf_id=bf_capex.id, form_type="lpc", procurement_mode="LPC", estimated_amount=150000.0, faculty=faculty, actor_map=actor_map
        )
        pac_id = await _approve_supporting_form(
            client, bf_id=bf_capex.id, form_type="pac", procurement_mode="Proprietary Purchase", estimated_amount=150000.0, faculty=faculty, actor_map=actor_map
        )
        nom_id = await _approve_supporting_form(
            client, bf_id=bf_capex.id, form_type="nomination", procurement_mode="Nomination", estimated_amount=150000.0, faculty=faculty, actor_map=actor_map
        )

        # Unrelated form rejected: PAC AA with approved LPC form -> 422
        pac_wrong = await client.post(
            "/api/administrative-approvals",
            json={
                "budget_file_id": bf_capex.id,
                "quantity": 1,
                "item_description": "PAC Item",
                "gst_rate": 18.0,
                "mode_of_procurement": "PAC",
                "justification": "PAC",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "total_cost": 150000.0,
                "gst_amount": 22881.36,
                "supporting_approval_ids": [lpc_id],
            },
            cookies=_cookies(faculty),
        )
        assert pac_wrong.status_code == 422

        # Bypass without supporting form rejected -> 422
        nom_bypass = await client.post(
            "/api/administrative-approvals",
            json={
                "budget_file_id": bf_capex.id,
                "quantity": 1,
                "item_description": "Nomination Item",
                "gst_rate": 18.0,
                "mode_of_procurement": "Nomination",
                "justification": "Nomination",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "total_cost": 150000.0,
                "gst_amount": 22881.36,
            },
            cookies=_cookies(faculty),
        )
        assert nom_bypass.status_code == 422

        # Matching supporting approvals succeed through AA Granted
        for mode, sa_id in (("LPC", lpc_id), ("Proprietary Purchase", pac_id), ("Nomination", nom_id)):
            aa_res = await client.post(
                "/api/administrative-approvals",
                json={
                    "budget_file_id": bf_capex.id,
                    "quantity": 1,
                    "item_description": f"{mode} Item",
                    "gst_rate": 18.0,
                    "mode_of_procurement": mode,
                    "justification": mode,
                    "item_category": "Assets",
                    "stock_availability": "No",
                    "generic_specification_declaration": True,
                    "total_cost": 150000.0,
                    "gst_amount": 22881.36,
                    "supporting_approval_ids": [sa_id],
                },
                cookies=_cookies(faculty),
            )
            assert aa_res.status_code == 200, aa_res.text
            aid = aa_res.json()["id"]
            assert (await client.post(f"/api/administrative-approvals/{aid}/action", json={"action": "Recommend & Forward", "remarks": "HOD"}, cookies=_cookies(hod))).json()["pending_with"] == "Dean P&D"
            done = await client.post(f"/api/administrative-approvals/{aid}/action", json={"action": "Approve", "remarks": "Dean"}, cookies=_cookies(dean_pd))
            assert done.json()["status"] == "Administrative Approval Granted"


@pytest.mark.asyncio
async def test_historical_aa_record_preserved():
    async with TestSessionLocal() as db:
        faculty = (await db.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        bf = (await db.execute(select(BudgetMaster).order_by(BudgetMaster.id))).scalars().first()
        assert bf is not None

        legacy_aa = AdministrativeApproval(
            budget_file_id=bf.id,
            pi_id=faculty.id,
            quantity=1,
            item_description="Legacy Signed AA",
            gst_rate=18.0,
            mode_of_procurement="GeM",
            justification="Historical record",
            gst_amount=9000.0,
            total_cost=59000.0,
            status="Administrative Approval Granted",
            pending_with=None,
            aa_number=f"AA/2025-26/CSE/HIST-{uuid.uuid4().hex[:4]}",
            form_details=None,
        )
        db.add(legacy_aa)
        await db.flush()
        db.add(
            AdministrativeApprovalHistory(
                approval_id=legacy_aa.id,
                approver_role="ADPD",
                approver_id=hod.id,
                status="Approved",
                remarks="Legacy ADPD approval",
            )
        )
        await db.commit()

        await realign_aa_routing(db, legacy_aa)
        await db.refresh(legacy_aa)
        assert legacy_aa.status == "Administrative Approval Granted"
        assert legacy_aa.pending_with is None


@pytest.mark.asyncio
async def test_amount_boundaries_committee_assignments_and_aa_pdf_signatures(tmp_path):
    import io
    from pathlib import Path
    from PIL import Image
    from app.core.config import settings

    sig_dir = Path(settings.STORAGE_PATH) / "signatures"
    sig_dir.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    Image.new("RGB", (20, 10), color=(0, 0, 0)).save(buf, format="PNG")
    png_bytes = buf.getvalue()
    for fname in ("hod.png", "dean_pd.png", "registrar.png", "director.png"):
        (sig_dir / fname).write_bytes(png_bytes)

    async with TestSessionLocal() as db:
        faculty = (await db.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
        expert1 = (await db.execute(select(User).where(User.email == "faculty1.cse@nitt.edu"))).scalar_one()
        expert2 = (await db.execute(select(User).where(User.email == "faculty2.cse@nitt.edu"))).scalar_one()
        hod = (await db.execute(select(User).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
        dean_pd = (await db.execute(select(User).where(User.email == "dean.pd@nitt.edu"))).scalar_one()
        dean_sw = (await db.execute(select(User).where(User.email == "dean.sw@nitt.edu"))).scalar_one()
        registrar = (await db.execute(select(User).where(User.email == "registrar@nitt.edu"))).scalar_one()
        director = (await db.execute(select(User).where(User.email == "director@nitt.edu"))).scalar_one()

        hod.signature_path = "signatures/hod.png"
        dean_pd.signature_path = "signatures/dean_pd.png"
        registrar.signature_path = "signatures/registrar.png"
        director.signature_path = "signatures/director.png"

        fy = (await db.execute(select(FinancialYear).where(FinancialYear.is_active.is_(True)))).scalars().first()
        bf_capex = await _create_budget(
            db,
            dept_id=faculty.department_id,
            fy_id=fy.id,
            initiator_id=faculty.id,
            expert1_id=expert1.id,
            expert2_id=expert2.id,
            director_faculty_id=expert2.id,
            source_of_fund="CAPEX (OH-35)",
            total_allocation=50_000_000.0,
        )
        bf_sw = await _create_budget(
            db,
            dept_id=faculty.department_id,
            fy_id=fy.id,
            initiator_id=faculty.id,
            expert1_id=expert1.id,
            expert2_id=expert2.id,
            director_faculty_id=expert2.id,
            source_of_fund="Student Welfare (SW)",
            total_allocation=10_000_000.0,
        )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Boundary matrix: (budget_id, mode, amount, expected_roles_after_hod)
        boundary_cases = [
            (bf_capex.id, "CPPP", 100000.0, []),  # Cat A
            (bf_capex.id, "CPPP", 100001.0, ["Dean P&D"]),  # Cat B
            (bf_capex.id, "GeM", 200000.0, []),  # Cat A
            (bf_capex.id, "GeM", 200001.0, ["Dean P&D"]),  # Cat B
            (bf_sw.id, "CPPP", 500000.0, ["Dean SW"]),  # Cat B (SW <= 5L)
            (bf_sw.id, "CPPP", 500001.0, ["Dean SW", "Registrar", "Director"]),  # Cat C (SW > 5L)
            (bf_capex.id, "GeM", 1000000.0, ["Dean P&D"]),  # Cat B
            (bf_capex.id, "GeM", 1000001.0, ["Dean P&D", "Director"]),  # Cat C
            (bf_capex.id, "GeM", 3000000.0, ["Dean P&D", "Director"]),  # Cat C
            (bf_capex.id, "GeM", 3000001.0, ["Dean P&D", "Director"]),  # Cat D
        ]
        role_actor = {
            "Dean P&D": dean_pd,
            "Dean SW": dean_sw,
            "Registrar": registrar,
            "Director": director,
        }

        last_sw_cat_c_id = None
        for bf_id, mode, amt, next_roles in boundary_cases:
            res = await client.post(
                "/api/administrative-approvals",
                json={
                    "budget_file_id": bf_id,
                    "quantity": 1,
                    "item_description": f"Boundary {mode} {amt}",
                    "gst_rate": 18.0,
                    "mode_of_procurement": mode,
                    "justification": "Boundary test",
                    "item_category": "Assets",
                    "stock_availability": "No",
                    "generic_specification_declaration": True,
                    "total_cost": amt,
                    "gst_amount": round(amt * 18.0 / 118.0, 2),
                },
                cookies=_cookies(faculty),
            )
            assert res.status_code == 200, res.text
            aid = res.json()["id"]

            hod_act = "Recommend & Forward" if next_roles else "Approve"
            step_res = await client.post(
                f"/api/administrative-approvals/{aid}/action",
                json={"action": hod_act, "remarks": "HOD boundary"},
                cookies=_cookies(hod),
            )
            assert step_res.status_code == 200
            if not next_roles:
                assert step_res.json()["status"] == "Administrative Approval Granted"
            else:
                for idx, role_name in enumerate(next_roles):
                    assert step_res.json()["pending_with"] == role_name
                    act_name = "Recommend & Forward" if idx < len(next_roles) - 1 else "Approve"
                    step_res = await client.post(
                        f"/api/administrative-approvals/{aid}/action",
                        json={"action": act_name, "remarks": f"{role_name} ok"},
                        cookies=_cookies(role_actor[role_name]),
                    )
                    assert step_res.status_code == 200
                assert step_res.json()["status"] == "Administrative Approval Granted"

            if bf_id == bf_sw.id and amt == 500001.0:
                last_sw_cat_c_id = aid

        # Verify committee assignments persisted on AA
        async with TestSessionLocal() as db:
            noms = (
                await db.execute(
                    select(AdministrativeApprovalNominee)
                    .where(AdministrativeApprovalNominee.approval_id == last_sw_cat_c_id)
                    .order_by(AdministrativeApprovalNominee.step_order)
                )
            ).scalars().all()
            assert [n.nominee_id for n in noms] == [expert1.id, expert2.id]

        # Verify AA print PDF succeeds with signatures
        pdf_resp = await client.get(
            f"/api/administrative-approvals/{last_sw_cat_c_id}/print",
            cookies=_cookies(faculty),
        )
        assert pdf_resp.status_code == 200
        assert pdf_resp.headers["content-type"].startswith("application/pdf")
        assert pdf_resp.content[:4] == b"%PDF"

        # Structured >60L (6,000,001) requires BoG & FC resolutions
        exact_total = 6_000_001.0
        draft_resp = await client.post(
            "/api/administrative-approvals/draft",
            json={
                "budget_file_id": bf_capex.id,
                "item_description": "Supercomputer Cluster",
                "mode_of_procurement": "GeM",
                "justification": "Above 60L BoG/FC check",
                "item_category": "Assets",
                "stock_availability": "No",
                "generic_specification_declaration": True,
                "items": [{"description": "Node", "quantity": 1, "unit_cost": exact_total, "gst_rate": 0.0}],
            },
            cookies=_cookies(faculty),
        )
        assert draft_resp.status_code == 200, draft_resp.text
        draft_id = draft_resp.json()["id"]
        up_resp = await client.post(
            f"/api/administrative-approvals/{draft_id}/attachment?doc_type=basis_of_estimation",
            files={"file": ("quote.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
            cookies=_cookies(faculty),
        )
        assert up_resp.status_code == 200, up_resp.text

        base_payload = {
            "draft_id": draft_id,
            "budget_file_id": bf_capex.id,
            "quantity": 1,
            "item_description": "Supercomputer Cluster",
            "gst_rate": 0.0,
            "mode_of_procurement": "GeM",
            "justification": "Above 60L BoG/FC check",
            "item_category": "Assets",
            "nature_of_item": "Goods",
            "basis_of_estimation": "Market Survey",
            "estimated_amount": exact_total,
            "stock_availability": "No",
            "generic_specification_declaration": True,
            "items": [{"description": "Node", "quantity": 1, "unit_cost": exact_total, "gst_rate": 0.0}],
            "form_details": {
                "laboratory_office": "AI Lab",
                "nature_of_requirement": "Research",
                "basis_market_survey_reference": "MS-2026-01",
                "basis_estimated_amount_including_gst": exact_total,
            },
        }
        no_bog = await client.post("/api/administrative-approvals", json=base_payload, cookies=_cookies(faculty))
        assert no_bog.status_code == 422

        with_bog = await client.post(
            "/api/administrative-approvals",
            json={**base_payload, "bog_resolution_number": "BOG-2026-10", "fc_resolution_number": "FC-2026-10"},
            cookies=_cookies(faculty),
        )
        assert with_bog.status_code == 200, with_bog.text
        cat_e_id = with_bog.json()["id"]
        for idx_e, actor in enumerate((hod, dean_pd, director)):
            act_e = "Recommend & Forward" if idx_e < 2 else "Approve"
            res_e = await client.post(
                f"/api/administrative-approvals/{cat_e_id}/action",
                json={"action": act_e, "remarks": "Cat E ok"},
                cookies=_cookies(actor),
            )
            assert res_e.status_code == 200
        assert res_e.json()["status"] == "Administrative Approval Granted"
