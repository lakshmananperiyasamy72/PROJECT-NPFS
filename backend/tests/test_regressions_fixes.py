"""Regression tests for confirmed maintainer fixes and institutional committee thresholds."""
import base64
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.core.config import settings
from app.models.administrative_approval import AdministrativeApproval, AdministrativeApprovalNominee
from app.models.asset import Asset
from app.models.budget import BudgetMaster, FinancialYear
from app.models.inventory import (
    Delivery,
    DeliveryItem,
    DeliveryStatus,
    DeptAssetLog,
    Discrepancy,
    DiscrepancyStatus,
    Payment,
    PaymentStatus,
)
from app.models.purchase_request import (
    PurchaseOrder,
    PurchaseRequest,
    PurchaseRequestHistory,
    RequestStatus,
)
from app.models.user import Department, User
from app.routers.admin import add_budget_category, update_budget
from app.routers.administrative_approval import action_aa, create_aa, print_aa
from app.routers.inventory import get_delivery
from app.routers.purchase_requests import add_bill_passing
from app.services.asset_service import AssetService
from app.services.grn_service import GrnService
from app.services.pdf_service import PDFService, resolve_aa_committee_members

# 1x1 transparent PNG
_MINIMAL_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


@pytest.mark.asyncio
async def test_add_budget_category_updates_source_of_fund(db_session):
    """Adding a source_of_fund category updates SourceOfFund so get_stored_categories returns it."""
    db_session.commit = db_session.flush

    adm_res = await db_session.execute(select(User).where(User.email == "admin@nitt.edu"))
    admin = adm_res.scalar_one()

    updated = await add_budget_category(
        {"type": "source_of_fund", "value": "REGRESSION_SOF"},
        db_session,
        current_user=admin,
    )
    assert "REGRESSION_SOF" in updated["source_of_fund_categories"]


@pytest.mark.asyncio
async def test_update_budget_allows_dean_pd_budget(db_session):
    """Dean P&D (Budget) can update temporary budget files to permanent numbers."""
    db_session.commit = db_session.flush

    dean_budget_res = await db_session.execute(select(User).where(User.email == "dean.budget@nitt.edu"))
    dean_budget = dean_budget_res.scalar_one()
    dept_res = await db_session.execute(select(Department).where(Department.short_code == "CSE"))
    dept = dept_res.scalar_one()
    fy_res = await db_session.execute(select(FinancialYear).where(FinancialYear.is_active == True))
    fy = fy_res.scalar_one()

    bm = BudgetMaster(
        department_id=dept.id,
        financial_year_id=fy.id,
        source_of_fund="CAPEX (OH-35)",
        item_name="Temp Budget Reg Test",
        category="computer",
        course_code="N/A",
        unit_cost=50000.0,
        quantity=2,
        total_cost=100000.0,
        file_no="TEMP/REG/001",
    )
    db_session.add(bm)
    await db_session.flush()

    res = await update_budget(
        bm.id,
        {"file_no": "NITT/F.NO.REG001/CAPEX/2026-27/CSE", "remarks": "Allocate permanent file"},
        db_session,
        user=dean_budget,
    )
    assert "Budget" in res["message"]
    await db_session.refresh(bm)
    assert not bm.file_no.startswith("TEMP/")


def _slot_set(members: list[dict]) -> set[str]:
    return {m["slot"] for m in members}


@pytest.mark.asyncio
async def test_aa_committee_cutoffs_gem_and_nongem(db_session):
    """Verify exact matrix cutoffs at Rs 1L (Non-GeM), Rs 2L (GeM), Rs 10L, and Rs 30L."""
    faculty_res = await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))
    faculty = faculty_res.scalar_one()
    f1_res = await db_session.execute(select(User).where(User.email == "faculty1.cse@nitt.edu"))
    f1 = f1_res.scalar_one()
    f2_res = await db_session.execute(select(User).where(User.email == "faculty2.cse@nitt.edu"))
    f2 = f2_res.scalar_one()
    hod_res = await db_session.execute(select(User).where(User.email == "hod.cse@nitt.edu"))
    hod = hod_res.scalar_one()

    class _DummyNom:
        def __init__(self, step_order, nominee):
            self.step_order = step_order
            self.nominee = nominee

    class _DummyAA:
        def __init__(self, mode, sub=None):
            self.mode_of_procurement = mode
            self.sub_procurement_method = sub
            self.pi = faculty
            self.budget_file = None
            self.nominees = [_DummyNom(1, f1), _DummyNom(2, f2)]

    # Non-GeM cutoffs: 1L -> HoD+PI only; 1L+1 -> +Expert 1 & AR/DR
    aa_nongem = _DummyAA("Limited Tender")
    m_1l, tsc_1l = resolve_aa_committee_members(aa_nongem, 100000.0, hod)
    assert _slot_set(m_1l) == {"Chairperson / HoD", "Purchase Indentor (PI)"}
    assert tsc_1l is False

    m_1l_plus, _ = resolve_aa_committee_members(aa_nongem, 100001.0, hod)
    assert _slot_set(m_1l_plus) == {
        "Chairperson / HoD",
        "Purchase Indentor (PI)",
        "Technical Expert 1 (HOD Nominee)",
        "AR/DR (Stores & Purchase)",
    }
    assert any(m["name"] == f1.name for m in m_1l_plus)

    # GeM cutoffs: 2L -> HoD+PI only; 2L+1 -> +Expert 1 & AR/DR
    aa_gem = _DummyAA("GeM")
    m_2l, _ = resolve_aa_committee_members(aa_gem, 200000.0, hod)
    assert _slot_set(m_2l) == {"Chairperson / HoD", "Purchase Indentor (PI)"}

    m_2l_plus, _ = resolve_aa_committee_members(aa_gem, 200001.0, hod)
    assert _slot_set(m_2l_plus) == {
        "Chairperson / HoD",
        "Purchase Indentor (PI)",
        "Technical Expert 1 (HOD Nominee)",
        "AR/DR (Stores & Purchase)",
    }

    # Direct Purchase via GeM sub_procurement_method uses 2L cutoff too
    aa_sub_gem = _DummyAA("Committee Purchase (GFR 155)", sub="gem")
    m_sub_2l, _ = resolve_aa_committee_members(aa_sub_gem, 200000.0, hod)
    assert _slot_set(m_sub_2l) == {"Chairperson / HoD", "Purchase Indentor (PI)"}

    # 10L boundary -> still 1 expert; 10L+1 -> 2 HoD nominees + IA
    m_10l, _ = resolve_aa_committee_members(aa_gem, 1000000.0, hod)
    assert "Technical Expert 2 (HOD Nominee)" not in _slot_set(m_10l)

    m_10l_plus, tsc_10l_plus = resolve_aa_committee_members(aa_gem, 1000001.0, hod)
    assert _slot_set(m_10l_plus) == {
        "Chairperson / HoD",
        "Purchase Indentor (PI)",
        "Technical Expert 1 (HOD Nominee)",
        "AR/DR (Stores & Purchase)",
        "Technical Expert 2 (HOD Nominee)",
        "Internal Auditor (IA)",
    }
    assert tsc_10l_plus is False

    # 30L boundary -> no Director Nominee yet; 30L+1 -> adds Director Nominee & TSC note
    m_30l, tsc_30l = resolve_aa_committee_members(aa_gem, 3000000.0, hod)
    assert "Director Nominee (Faculty)" not in _slot_set(m_30l)
    assert tsc_30l is False

    m_30l_plus, tsc_30l_plus = resolve_aa_committee_members(aa_gem, 3000001.0, hod)
    assert "Director Nominee (Faculty)" in _slot_set(m_30l_plus)
    assert tsc_30l_plus is True


@pytest.mark.asyncio
async def test_aa_report_sanction_authority_distinct_sigs_and_adpd_ia_print(db_session):
    """Granted AA PDF renders sanction authority signature, distinct actor sigs, and allows ADPD/IA print."""
    db_session.commit = db_session.flush

    emails = [
        "faculty.cse@nitt.edu",
        "faculty1.cse@nitt.edu",
        "faculty2.cse@nitt.edu",
        "hod.cse@nitt.edu",
        "vg.pd@nitt.edu",
        "dean.pd@nitt.edu",
        "ia@nitt.edu",
        "director@nitt.edu",
    ]
    users_map = {}
    sig_dir = Path(settings.STORAGE_PATH) / "signatures"
    sig_dir.mkdir(parents=True, exist_ok=True)
    png_bytes = base64.b64decode(_MINIMAL_PNG_B64)

    for idx, email in enumerate(emails):
        res = await db_session.execute(select(User).where(User.email == email))
        u = res.scalar_one()
        sig_rel = f"signatures/test_distinct_{idx}_{u.id}.png"
        (Path(settings.STORAGE_PATH) / sig_rel).write_bytes(png_bytes)
        u.signature_path = sig_rel
        users_map[email] = u
    await db_session.flush()

    dept_res = await db_session.execute(select(Department).where(Department.short_code == "CSE"))
    dept = dept_res.scalar_one()
    fy_res = await db_session.execute(select(FinancialYear).where(FinancialYear.is_active == True))
    fy = fy_res.scalar_one()

    pi = users_map["faculty.cse@nitt.edu"]
    f1 = users_map["faculty1.cse@nitt.edu"]
    f2 = users_map["faculty2.cse@nitt.edu"]
    hod = users_map["hod.cse@nitt.edu"]
    adpd = users_map["vg.pd@nitt.edu"]
    dean = users_map["dean.pd@nitt.edu"]
    ia = users_map["ia@nitt.edu"]
    director = users_map["director@nitt.edu"]

    bm = BudgetMaster(
        department_id=dept.id,
        financial_year_id=fy.id,
        source_of_fund="CAPEX (OH-35)",
        item_name="Workstation Test",
        category="computer",
        course_code="N/A",
        unit_cost=75000.0,
        quantity=20,
        total_cost=1500000.0,
        file_no="NITT/F.NO.PDFREG/CAPEX/2026-27/CSE",
        allocated_initiator_id=pi.id,
        expert1_id=f1.id,
        expert2_id=f2.id,
        nominee_ids=[f1.id, f2.id],
    )
    db_session.add(bm)
    await db_session.flush()

    aa_res = await create_aa(
        {
            "budget_file_id": bm.id,
            "quantity": 19,
            "item_description": "Workstations",
            "gst_rate": 2.0,
            "mode_of_procurement": "GeM",
            "justification": "19 workstations @ 75000 + 2% GST = 1453500",
            "item_category": "Assets",
            "stock_availability": "No",
            "generic_specification_declaration": True,
        },
        db_session,
        pi,
    )
    aa_id = aa_res["id"]

    # HoD approves -> Pending with ADPD; ADPD can print AA before acting
    await action_aa(aa_id, {"action": "Approve", "remarks": "HoD ok"}, db_session, hod)
    adpd_print_res = await print_aa(aa_id, db_session, adpd)
    assert adpd_print_res.status_code == 200

    await action_aa(aa_id, {"action": "Approve", "remarks": "ADPD ok"}, db_session, adpd)
    await action_aa(aa_id, {"action": "Approve", "remarks": "Dean ok"}, db_session, dean)

    # IA can print AA before acting
    ia_print_res = await print_aa(aa_id, db_session, ia)
    assert ia_print_res.status_code == 200

    await action_aa(aa_id, {"action": "Approve", "remarks": "IA ok"}, db_session, ia)
    grant_res = await action_aa(aa_id, {"action": "Approve", "remarks": "Director granted"}, db_session, director)
    assert grant_res["status"] == "Administrative Approval Granted"

    # Clear identity map to simulate fresh HTTP request session (regression for nominee.department MissingGreenlet)
    pi_sig_path = pi.signature_path
    hod_sig_path = hod.signature_path
    adpd_sig_path = adpd.signature_path
    dean_sig_path = dean.signature_path
    ia_sig_path = ia.signature_path
    director_sig_path = director.signature_path
    f1_name = f1.name
    f2_name = f2.name
    db_session.expire_all()

    pdf_svc = PDFService(db_session)
    _pdf, _fn, _fallback, html = await pdf_svc.generate_aa_pdf(aa_id)
    assert "Approval Audit Trail" in html
    assert "75000.00" in html
    assert "28500.00" in html
    assert "1453500.00" in html
    assert f1_name in html
    assert f2_name in html
    assert pi_sig_path in html
    assert hod_sig_path in html
    assert adpd_sig_path in html
    assert dean_sig_path in html
    assert ia_sig_path in html
    assert director_sig_path in html
    assert hod_sig_path != dean_sig_path


@pytest.mark.asyncio
async def test_grn_discrepancy_resolution_assets_idempotency_and_bill_limit(db_session):
    """Test repeat mismatch, auto-resolution, Payment unblock, asset idempotency, sig URLs, and bill <= PO limit."""
    db_session.commit = db_session.flush

    fac_res = await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))
    faculty = fac_res.scalar_one()
    hod_res = await db_session.execute(select(User).where(User.email == "hod.cse@nitt.edu"))
    hod = hod_res.scalar_one()
    da_res = await db_session.execute(select(User).where(User.email == "da.stores@nitt.edu"))
    da = da_res.scalar_one()
    dept_res = await db_session.execute(select(Department).where(Department.short_code == "CSE"))
    dept = dept_res.scalar_one()
    fy_res = await db_session.execute(select(FinancialYear).where(FinancialYear.is_active == True))
    fy = fy_res.scalar_one()

    faculty.signature_path = "signatures/reg_fac.png"
    hod.signature_path = "signatures/reg_hod.png"
    da.signature_path = "signatures/reg_da.png"
    await db_session.flush()

    pr = PurchaseRequest(
        amount=100000.0,
        purchase_type="research",
        initiator_id=faculty.id,
        category_id=2,
        financial_year_id=fy.id,
        procurement_id=1,
        current_status=RequestStatus.PO_ISSUED,
    )
    db_session.add(pr)
    await db_session.flush()

    po = PurchaseOrder(
        purchase_request_id=pr.id,
        po_number=f"PO/REG/{pr.id}",
        vendor_name="Reg Vendor",
        po_amount=102000.0,
        issued_by_id=da.id,
    )
    db_session.add(po)

    delivery = Delivery(
        po_id=pr.id,
        department_id=dept.id,
        status=DeliveryStatus.INITIATOR_CONFIRMED,
        invoice_number="INV-REG-1",
    )
    db_session.add(delivery)
    await db_session.flush()

    di = DeliveryItem(
        delivery_id=delivery.id,
        name="Workstation",
        category="computer",
        challan_quantity=3,
        unit_price=33333.33,
    )
    db_session.add(di)
    await db_session.flush()

    grn_svc = GrnService(db_session)
    await grn_svc.log_dept_receipt(
        di.id,
        {"quantity": 3, "condition": "working", "building": "CSE", "room": "101", "custodian_name": faculty.name},
        hod,
    )
    # 1st mismatch -> OPEN discrepancy + DISCREPANCY status
    await grn_svc.log_stores_receipt(
        di.id,
        {"quantity": 2, "condition": "working", "building": "CSE", "room": "101", "custodian_name": faculty.name},
        da,
    )
    await db_session.refresh(delivery)
    assert delivery.status == DeliveryStatus.DISCREPANCY

    # Repeat mismatch must update cleanly rather than hitting unique constraint error
    await grn_svc.log_stores_receipt(
        di.id,
        {"quantity": 1, "condition": "working", "building": "CSE", "room": "101", "custodian_name": faculty.name},
        da,
    )
    disc_res = await db_session.execute(select(Discrepancy).where(Discrepancy.delivery_item_id == di.id))
    disc = disc_res.scalar_one()
    assert disc.status == DiscrepancyStatus.OPEN
    assert disc.stores_qty == 1

    # Simulate pre-existing blocked payment to verify reconciliation unblocks it
    pmt = Payment(delivery_id=delivery.id, invoice_number="INV-REG-1", amount=100000.0, status="blocked")
    db_session.add(pmt)
    await db_session.flush()

    # Bill passing stays blocked while delivery is in DISCREPANCY
    with pytest.raises(HTTPException) as exc_blocked:
        await add_bill_passing(
            pr.id,
            {"invoice_number": "INV-REG-1", "bill_amount": 100000.0},
            db_session,
            user=faculty,
        )
    assert exc_blocked.value.status_code == 400

    # Resolve discrepancy by updating stores quantity to match 3
    await grn_svc.log_stores_receipt(
        di.id,
        {"quantity": 3, "condition": "working", "building": "CSE", "room": "101", "custodian_name": faculty.name},
        da,
    )
    await db_session.refresh(delivery)
    await db_session.refresh(disc)
    await db_session.refresh(pmt)
    assert delivery.status == DeliveryStatus.VERIFIED
    assert disc.status == DiscrepancyStatus.RESOLVED
    assert disc.resolved_at is not None
    assert pmt.status == PaymentStatus.PENDING

    # Asset creation must be exact and idempotent
    assets_res = await db_session.execute(select(Asset).where(Asset.delivery_item_id == di.id))
    assert len(assets_res.scalars().all()) == 3
    asset_svc = AssetService(db_session)
    dept_log_obj = (
        await db_session.execute(select(DeptAssetLog).where(DeptAssetLog.delivery_item_id == di.id))
    ).scalar_one()
    dup_assets = await asset_svc.create_assets_from_grn(di, dept_log_obj)
    assert len(dup_assets) == 3

    # Delivery endpoint returns /static/uploads/ signature paths
    del_payload = await get_delivery(delivery.id, db_session, user=faculty)
    assert del_payload["purchase_request"]["initiator_signature_path"] == "/static/uploads/signatures/reg_fac.png"
    assert del_payload["items"][0]["dept_log"]["logged_by_signature_path"] == "/static/uploads/signatures/reg_hod.png"

    # Bill passing exceeding PO limit is rejected; bill within limit succeeds
    with pytest.raises(HTTPException) as exc_over_po:
        await add_bill_passing(
            pr.id,
            {"invoice_number": "INV-REG-1", "bill_amount": 102001.0},
            db_session,
            user=faculty,
        )
    assert exc_over_po.value.status_code == 400
    assert "exceeds Purchase Order limit" in exc_over_po.value.detail

    ok_res = await add_bill_passing(
        pr.id,
        {"invoice_number": "INV-REG-1", "bill_amount": 102000.0},
        db_session,
        user=faculty,
    )
    assert "updated successfully" in ok_res["message"]

    # Stage 2 (HoD) also enforces PO limit
    with pytest.raises(HTTPException) as exc_hod_over:
        await add_bill_passing(
            pr.id,
            {"bill_amount": 103000.0},
            db_session,
            user=hod,
        )
    assert exc_hod_over.value.status_code == 400
    assert "exceeds Purchase Order limit" in exc_hod_over.value.detail


@pytest.mark.asyncio
async def test_pr_pdf_with_signed_committee_nominees_avoids_unbound_sig_date(db_session):
    """Regression: generate_pr_pdf must not raise UnboundLocalError when committee nominees have signed."""
    sig_dir = Path(settings.STORAGE_PATH) / "signatures"
    sig_dir.mkdir(parents=True, exist_ok=True)
    png_bytes = base64.b64decode(_MINIMAL_PNG_B64)

    fac_res = await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))
    faculty = fac_res.scalar_one()
    f1_res = await db_session.execute(select(User).where(User.email == "faculty1.cse@nitt.edu"))
    f1 = f1_res.scalar_one()
    f1_sig = f"signatures/pr_pdf_f1_{f1.id}.png"
    (Path(settings.STORAGE_PATH) / f1_sig).write_bytes(png_bytes)
    f1.signature_path = f1_sig

    fy_res = await db_session.execute(select(FinancialYear).where(FinancialYear.is_active == True))
    fy = fy_res.scalar_one()

    pr = PurchaseRequest(
        amount=500000.0,
        purchase_type="research",
        initiator_id=faculty.id,
        category_id=2,
        financial_year_id=fy.id,
        procurement_id=1,
        current_status=RequestStatus.IN_PROGRESS,
        faculty1_id=f1.id,
        committee_nominee_ids=[f1.id],
    )
    db_session.add(pr)
    await db_session.flush()

    hist = PurchaseRequestHistory(
        purchase_request_id=pr.id,
        current_approver_id=f1.id,
        status="Technical Evaluation Approved",
        remarks="Signed by committee nominee",
        acted_at=datetime.utcnow(),
        frozen_signature_path=f1_sig,
    )
    db_session.add(hist)
    await db_session.flush()

    pdf_svc = PDFService(db_session)
    _pdf, _fn, _fallback, html = await pdf_svc.generate_pr_pdf(pr, module=None)
    assert f1_sig in html
