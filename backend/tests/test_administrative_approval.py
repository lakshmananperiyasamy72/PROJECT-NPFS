import pytest
from fastapi import HTTPException
from sqlalchemy import select, and_
from datetime import datetime

from app.models.user import User, Department, RoleManager
from app.models.budget import BudgetMaster, FinancialYear
from app.models.administrative_approval import AdministrativeApproval, AdministrativeApprovalHistory, AdministrativeApprovalNominee
from app.routers.administrative_approval import create_aa, list_aas, get_aa_detail, action_aa, upload_aa_attachment


async def _structured_aa_payload(db_session, total=591180):
    faculty = (await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
    await db_session.refresh(faculty, ["role"])
    budget = (await db_session.execute(select(BudgetMaster).where(BudgetMaster.allocated_initiator_id == faculty.id))).scalars().first()
    assert budget is not None
    budget.quantity = 15
    budget.total_allocation = 2_000_000
    budget.unit_cost = 50_000
    budget.file_no = "NITT/F.No.AA-ITEMS/CAPEX/2026-27/CSE"
    budget.committed_amount = 0
    budget.utilized_amount = 0
    budget.expert1_id = faculty.id
    budget.expert2_id = faculty.id
    draft = AdministrativeApproval(
        budget_file_id=budget.id, pi_id=faculty.id, quantity=1,
        item_description="Draft", gst_rate=0, mode_of_procurement="GeM",
        justification="Draft", gst_amount=0, total_cost=0, status="Draft",
        basis_of_estimation_path="aa_attachments/quote.pdf",
    )
    db_session.add(draft)
    await db_session.flush()
    payload = {
        "draft_id": draft.id, "budget_file_id": budget.id, "quantity": 15,
        "item_description": "Equipment and supplies", "gst_rate": 18,
        "total_cost": -1, "gst_amount": -1,
        "items": [
            {"description": "Workstations", "quantity": 10, "unit_cost": 50000, "gst_rate": 18},
            {"description": "Cables", "quantity": 5, "unit_cost": 200, "gst_rate": 18},
        ],
        "estimated_amount": total,
        "laboratory_office": "CSE Lab 1", "nature_of_item": "Goods",
        "basis_of_estimation": "Budgetary Quote",
        "form_details": {
            "laboratory_office": "CSE Lab 1", "nature_of_requirement": "Research",
            "basis_quotation_reference_number": "Q-01", "basis_supplier_name": "Supplier",
            "basis_quoted_amount_including_gst": "591180",
        },
        "mode_of_procurement": "GeM", "justification": "Required for research",
        "item_category": "Assets", "stock_availability": "No",
        "generic_specification_declaration": True,
    }
    return faculty, budget, draft, payload


@pytest.mark.asyncio
async def test_structured_aa_recalculates_multiple_item_gst_server_side(db_session):
    faculty, _, draft, payload = await _structured_aa_payload(db_session)
    db_session.commit = db_session.flush
    result = await create_aa(payload, db_session, faculty)
    saved = await db_session.get(AdministrativeApproval, result["id"])
    assert saved.id == draft.id
    assert saved.total_cost == 591180
    assert saved.gst_amount == 90180
    assert len(saved.item_details) == 2
    assert saved.item_details[0]["basic_amount"] == 500000
    assert saved.item_details[0]["gst_amount"] == 90000


@pytest.mark.asyncio
async def test_structured_aa_rejects_estimate_mismatch(db_session):
    faculty, _, _, payload = await _structured_aa_payload(db_session, total=591179)
    with pytest.raises(HTTPException) as exc:
        await create_aa(payload, db_session, faculty)
    assert exc.value.status_code == 422
    assert "must match" in exc.value.detail


@pytest.mark.asyncio
async def test_structured_aa_requires_bog_and_fc_only_above_six_million(db_session):
    faculty, budget, _, payload = await _structured_aa_payload(db_session, total=6_000_000)
    db_session.commit = db_session.flush
    budget.total_allocation = 8_000_000
    payload["quantity"] = 1
    payload["items"] = [{"description": "Equipment", "quantity": 1, "unit_cost": 6_000_000, "gst_rate": 0}]
    payload["estimated_amount"] = 6_000_000
    payload["bog_resolution_number"] = None
    payload["fc_resolution_number"] = None
    result = await create_aa(payload, db_session, faculty)
    aa = await db_session.get(AdministrativeApproval, result["id"])
    assert aa.bog_resolution_number is None and aa.fc_resolution_number is None

    _, budget, _, payload = await _structured_aa_payload(db_session, total=6_000_001)
    budget.total_allocation = 8_000_000
    payload["items"] = [{"description": "Equipment", "quantity": 1, "unit_cost": 6_000_001, "gst_rate": 0}]
    payload["estimated_amount"] = 6_000_001
    payload["bog_resolution_number"] = None
    payload["fc_resolution_number"] = None
    with pytest.raises(HTTPException) as exc:
        await create_aa(payload, db_session, faculty)
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_administrative_approval_workflow(db_session):
    # Commit mocks
    db_session.commit = db_session.flush

    # 1. Fetch Users
    faculty_res = await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))
    faculty = faculty_res.scalar_one()
    await db_session.refresh(faculty, ["department", "role"])

    hod_res = await db_session.execute(select(User).where(User.email == "hod.cse@nitt.edu"))
    hod = hod_res.scalar_one()
    await db_session.refresh(hod, ["department", "role"])

    adpd_res = await db_session.execute(select(User).where(User.email == "vg.pd@nitt.edu"))
    adpd = adpd_res.scalar_one()
    await db_session.refresh(adpd, ["department", "role"])

    dean_res = await db_session.execute(select(User).where(User.email == "dean.pd@nitt.edu"))
    dean = dean_res.scalar_one()
    await db_session.refresh(dean, ["department", "role"])

    ia_res = await db_session.execute(select(User).where(User.email == "ia@nitt.edu"))
    ia_user = ia_res.scalar_one()
    await db_session.refresh(ia_user, ["department", "role"])

    dir_role_res = await db_session.execute(select(RoleManager).where(RoleManager.value == "director"))
    dir_role = dir_role_res.scalar_one()
    
    dir_user_res = await db_session.execute(select(User).where(User.role_id == dir_role.id))
    director = dir_user_res.scalars().first()
    if not director:
        director = User(
            name="J. Director",
            email="director@nitt.edu",
            hashed_password="password",
            designation="Director",
            gender="male",
            role_id=dir_role.id,
            is_active=True,
            is_approved=True,
        )
        db_session.add(director)
        await db_session.flush()
    else:
        await db_session.refresh(director, ["role"])

    # 2. Get a budget file
    budget_res = await db_session.execute(
        select(BudgetMaster).where(
            and_(
                BudgetMaster.department_id == faculty.department_id,
                BudgetMaster.allocated_initiator_id == faculty.id
            )
        )
    )
    budget = budget_res.scalars().first()
    assert budget is not None

    # Setup HOD nominees and balance
    budget.expert1_id = faculty.id
    budget.expert2_id = faculty.id
    budget.quantity = 1
    budget.unit_cost = 40000.0
    budget.total_allocation = 50000.0
    budget.committed_amount = 0.0
    budget.utilized_amount = 0.0
    db_session.add(budget)
    await db_session.flush()

    # 3. Create AA request (PI Submission)
    body = {
        "budget_file_id": budget.id,
        "item_description": "Test smart projector for CSE lab",
        "gst_rate": 18.0,
        "mode_of_procurement": "GeM",
        "justification": "Required for presenting research seminars",
        "item_category": "Assets",
        "stock_availability": "No",
        "present_stock": "0",
        "prev_file_no": "None",
        "justification_procurement": "Required",
        "generic_specification_declaration": True
    }

    create_res = await create_aa(body, db_session, faculty)
    assert create_res["message"] == "Administrative Approval request created successfully."
    aa_id = create_res["id"]

    # Verify state in DB
    aa_res = await db_session.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == aa_id))
    aa = aa_res.scalar_one()
    assert aa.status == "Submitted to HOD"
    assert aa.pending_with == "HOD"
    assert aa.total_cost == 47200.0
    assert abs(aa.gst_amount - (40000.0 * 18.0 / 100.0)) < 0.01

    # 4. HOD reviews and approves
    hod_action_body = {
        "action": "Approve",
        "remarks": "Recommended for purchase."
    }
    action_res = await action_aa(aa_id, hod_action_body, db_session, hod)
    assert action_res["status"] == "Pending with ADPD"

    # Nominees should be marked Notified in non-blocking flow
    noms_res = await db_session.execute(
        select(AdministrativeApprovalNominee).where(AdministrativeApprovalNominee.approval_id == aa_id)
    )
    assert all(n.status == "Notified" for n in noms_res.scalars().all())

    # 5. ADPD reviews and approves -> goes to Dean
    adpd_action_body = {
        "action": "Approve",
        "remarks": "Budget verified, recommended."
    }
    action_res = await action_aa(aa_id, adpd_action_body, db_session, adpd)
    assert action_res["status"] == "Pending with Dean"

    # 5a. Dean reviews and approves -> goes to IA
    dean_action_body = {
        "action": "Approve",
        "remarks": "Recommended by Dean."
    }
    action_res = await action_aa(aa_id, dean_action_body, db_session, dean)
    assert action_res["status"] == "Pending with IA"

    # 5b. IA reviews and approves -> goes to Director
    ia_action_body = {
        "action": "Approve",
        "remarks": "Audited and verified."
    }
    action_res = await action_aa(aa_id, ia_action_body, db_session, ia_user)
    assert action_res["status"] == "Pending with Director"

    # 6. Director approves
    dir_action_body = {
        "action": "Approve",
        "remarks": "Approved. Proceed with procurement."
    }
    action_res = await action_aa(aa_id, dir_action_body, db_session, director)
    assert action_res["status"] == "Administrative Approval Granted"
    assert action_res["aa_number"] is not None

    # Check committed budget balance
    await db_session.refresh(budget)
    assert budget.committed_amount == 47200.0


@pytest.mark.asyncio
async def test_pr_creation_with_administrative_approval(db_session):
    from sqlalchemy.orm import selectinload
    # Setup mocks
    db_session.commit = db_session.flush

    # 1. Fetch Users
    faculty_res = await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))
    faculty = faculty_res.scalar_one()
    await db_session.refresh(faculty, ["department", "role"])

    # 2. Get a budget file
    budget_res = await db_session.execute(
        select(BudgetMaster).where(
            and_(
                BudgetMaster.department_id == faculty.department_id,
                BudgetMaster.allocated_initiator_id == faculty.id
            )
        )
    )
    budget = budget_res.scalars().first()
    assert budget is not None

    # Setup HOD nominees and balance
    budget.expert1_id = faculty.id
    budget.expert2_id = faculty.id
    budget.quantity = 1
    budget.unit_cost = 40000.0
    budget.total_allocation = 50000.0
    budget.committed_amount = 47200.0  # Simulated: AA total cost is already committed
    budget.utilized_amount = 0.0
    db_session.add(budget)
    await db_session.flush()

    # 3. Create and grant Administrative Approval
    aa = AdministrativeApproval(
        budget_file_id=budget.id,
        pi_id=faculty.id,
        quantity=1,
        item_description="Test smart projector for CSE lab",
        gst_rate=18.0,
        mode_of_procurement="GeM",
        justification="Required for presenting research seminars",
        gst_amount=7200.0,
        total_cost=47200.0,
        status="Administrative Approval Granted",
        pending_with=None
    )
    db_session.add(aa)
    await db_session.flush()

    # 4. Create PR with this AA reference
    from app.schemas.pr_create import PRCreatePayload, PRItemCreate
    from app.routers.purchase_requests import _persist_pr
    from fastapi import BackgroundTasks
    
    item = PRItemCreate(
        budget_file_id=budget.id,
        quantity=1,
        charges=18.0,
        requirement_type="Research",
        warranty=12.0,
        delivery_period=4.0,
        installation_required=False,
        site_readiness=True,
        availability="No",
        tech_specs_text="Tentative specifications",
    )
    
    # We must provide gem_link as it's GeM mop=1
    payload = PRCreatePayload(
        selected_file_ids=[budget.id],
        mop=1,
        nominee_id=None,
        basis_of_estimate="L1 Quote",
        emd=0.0,
        performance_security=0.0,
        delivery_location="CSE Department",
        delivery_mode="Courier",
        items=[item],
        administrative_approval_id=aa.id,
        form_data={"specs": {}, "gem_link": "http://gem.gov.in"} # gem link is required in validation
    )
    
    bg_tasks = BackgroundTasks()
    res = await _persist_pr(payload, faculty, db_session, bg_tasks)
    assert res is not None
    assert "id" in res

    # Verify that the AA's committed amount of 47200.0 was released,
    # and replaced by the PR's locked estimated total of 40000.0
    await db_session.refresh(budget)
    assert budget.committed_amount == 40000.0
    
    # Check that PR has advanced beyond the Administrative Approval phase
    from app.models.purchase_request import PurchaseRequest, PurchaseRequestFlow
    from app.models.budget import PhaseManager
    
    pr_res = await db_session.execute(
        select(PurchaseRequest)
        .options(selectinload(PurchaseRequest.flow).selectinload(PurchaseRequestFlow.phase))
        .where(PurchaseRequest.id == res["id"])
    )
    pr_obj = pr_res.scalar_one()
    
    assert pr_obj.administrative_approval_id == aa.id
    assert pr_obj.flow is not None
    
    # Check that the current phase is NOT "Administrative Approval"
    assert pr_obj.flow.phase.phase_name != "Administrative Approval"


@pytest.mark.asyncio
async def test_administrative_approval_file_upload(db_session, tmp_path, monkeypatch):
    # Setup mocks
    db_session.commit = db_session.flush
    
    from app.core.config import settings
    monkeypatch.setattr(settings, "STORAGE_PATH", str(tmp_path))
    
    # 1. Fetch Users
    faculty_res = await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))
    faculty = faculty_res.scalar_one()
    await db_session.refresh(faculty, ["role"])
    
    # 2. Get a budget file
    budget_res = await db_session.execute(
        select(BudgetMaster).where(BudgetMaster.allocated_initiator_id == faculty.id)
    )
    budget = budget_res.scalars().first()
    assert budget is not None
    
    aa = AdministrativeApproval(
        budget_file_id=budget.id,
        pi_id=faculty.id,
        quantity=1,
        item_description="Test Item",
        gst_rate=18.0,
        mode_of_procurement="GeM",
        justification="Required",
        gst_amount=180.0,
        total_cost=1180.0,
        status="Submitted to HOD",
        pending_with="HOD"
    )
    db_session.add(aa)
    await db_session.flush()
    
    # 3. Test Invalid Extension
    from fastapi import UploadFile, HTTPException
    import io
    
    f_invalid_ext = UploadFile(filename="test.txt", file=io.BytesIO(b"some text"))
    with pytest.raises(HTTPException) as exc_info:
        await upload_aa_attachment(aa_id=aa.id, file=f_invalid_ext, db=db_session, user=faculty)
    assert exc_info.value.status_code == 400
    assert "Attachment must be PDF, PNG, JPG, or JPEG" in exc_info.value.detail
    
    # 4. Test Invalid Magic Bytes
    f_invalid_pdf = UploadFile(filename="test.pdf", file=io.BytesIO(b"some text"))
    with pytest.raises(HTTPException) as exc_info:
        await upload_aa_attachment(aa_id=aa.id, file=f_invalid_pdf, db=db_session, user=faculty)
    assert exc_info.value.status_code == 400
    assert "Invalid PDF file" in exc_info.value.detail
    
    # 5. Test Valid PDF
    pdf_content = b"%PDF-1.4 test content"
    f_valid = UploadFile(filename="test.pdf", file=io.BytesIO(pdf_content))
    res = await upload_aa_attachment(aa_id=aa.id, file=f_valid, db=db_session, user=faculty)
    assert res["message"] == "Attachment uploaded successfully."
    assert res["attachment_path"].endswith(".pdf")
    
    # Verify DB update
    await db_session.refresh(aa)
    assert aa.attachment_path == res["attachment_path"]


@pytest.mark.asyncio
async def test_administrative_approval_admin_endpoints(db_session):
    # Mock admin auth dependency
    admin_mock = None
    db_session.commit = db_session.flush

    from app.routers.admin import (
        list_aa_workflows,
        create_aa_workflow,
        update_aa_workflow,
        delete_aa_workflow,
        toggle_aa_workflow,
        reorder_aa_workflows,
        reset_aa_workflows,
    )

    # 1. Reset workflows to default
    await reset_aa_workflows({"category_id": 1, "procurement_id": 1, "purchase_type": "department"}, db_session, admin_mock)
    
    # Seed 3 custom steps to test with
    from app.models.administrative_approval import AdministrativeApprovalWorkflow
    db_session.add_all([
        AdministrativeApprovalWorkflow(category_id=1, procurement_id=1, purchase_type="department", step_order=1, user_group="HOD", is_enabled=True),
        AdministrativeApprovalWorkflow(category_id=1, procurement_id=1, purchase_type="department", step_order=2, user_group="ADPD", is_enabled=True),
        AdministrativeApprovalWorkflow(category_id=1, procurement_id=1, purchase_type="department", step_order=3, user_group="Director", is_enabled=True),
    ])
    await db_session.flush()

    # 2. List workflows
    steps = await list_aa_workflows(db_session, admin_mock)
    my_steps = [s for s in steps if s["category_id"] == 1 and s["procurement_id"] == 1 and s["purchase_type"] == "department"]
    assert len(my_steps) == 3
    assert my_steps[0]["user_group"] == "HOD"
    assert my_steps[1]["user_group"] == "ADPD"
    assert my_steps[2]["user_group"] == "Director"

    # 3. Create a workflow step
    new_step_res = await create_aa_workflow(
        {"user_group": "Dean", "step_order": 4, "category_id": 1, "procurement_id": 1, "purchase_type": "department"},
        db_session,
        admin_mock
    )
    assert new_step_res["message"] == "Workflow step created"
    new_step_id = new_step_res["id"]

    # List and check count
    steps = await list_aa_workflows(db_session, admin_mock)
    my_steps = [s for s in steps if s["category_id"] == 1 and s["procurement_id"] == 1 and s["purchase_type"] == "department"]
    assert len(my_steps) == 4
    assert my_steps[3]["user_group"] == "Dean"

    # 4. Update a workflow step
    update_res = await update_aa_workflow(
        new_step_id,
        {"user_group": "Dean P&D"},
        db_session,
        admin_mock
    )
    assert update_res["message"] == "Workflow step updated"

    # 5. Toggle a workflow step
    toggle_res = await toggle_aa_workflow(
        new_step_id,
        db_session,
        admin_mock
    )
    assert toggle_res["message"] == "Toggled"
    assert toggle_res["is_enabled"] is False

    # 6. Reorder workflows
    all_steps = await list_aa_workflows(db_session, admin_mock)
    my_steps = [s for s in all_steps if s["category_id"] == 1 and s["procurement_id"] == 1 and s["purchase_type"] == "department"]
    step_ids = [s["id"] for s in my_steps]
    reversed_ids = list(reversed(step_ids))
    
    reorder_res = await reorder_aa_workflows(
        {"step_ids": reversed_ids},
        db_session,
        admin_mock
    )
    assert reorder_res["message"] == "Reordered successfully"

    # 7. Delete a workflow step
    delete_res = await delete_aa_workflow(
        new_step_id,
        db_session,
        admin_mock
    )
    assert delete_res["message"] == "Workflow step deleted"

    # List and verify remaining
    steps = await list_aa_workflows(db_session, admin_mock)
    my_steps = [s for s in steps if s["category_id"] == 1 and s["procurement_id"] == 1 and s["purchase_type"] == "department"]
    assert len(my_steps) == 3


@pytest.mark.asyncio
async def test_duplicate_steps_and_nomineeless_routing(db_session):
    db_session.commit = db_session.flush

    # 1. Fetch Users
    faculty_res = await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))
    faculty = faculty_res.scalar_one()
    await db_session.refresh(faculty, ["department", "role"])

    hod_res = await db_session.execute(select(User).where(User.email == "hod.cse@nitt.edu"))
    hod = hod_res.scalar_one()
    await db_session.refresh(hod, ["department", "role"])

    adpd_res = await db_session.execute(select(User).where(User.email == "vg.pd@nitt.edu"))
    adpd = adpd_res.scalar_one()
    await db_session.refresh(adpd, ["department", "role"])

    dean_res = await db_session.execute(select(User).where(User.email == "dean.pd@nitt.edu"))
    dean = dean_res.scalar_one()
    await db_session.refresh(dean, ["department", "role"])

    dir_role_res = await db_session.execute(select(RoleManager).where(RoleManager.value == "director"))
    dir_role = dir_role_res.scalar_one()
    director_res = await db_session.execute(select(User).where(User.role_id == dir_role.id))
    director = director_res.scalars().first()
    if not director:
        director = User(
            name="J. Director",
            email="director@nitt.edu",
            hashed_password="password",
            designation="Director",
            gender="male",
            role_id=dir_role.id,
            is_active=True,
            is_approved=True,
        )
        db_session.add(director)
        await db_session.flush()
    else:
        await db_session.refresh(director, ["role"])

    # 2. Setup Category and Procurement Mode
    from app.models.budget import PurchaseCategory, ProcurementManager
    proc = ProcurementManager(name="Super Unique Procurement")
    db_session.add(proc)
    await db_session.flush()

    cat = PurchaseCategory(
        title="Special Category",
        min_amount=1000.0,
        max_amount=10000.0,
        procurement_id=proc.id
    )
    db_session.add(cat)
    await db_session.flush()

    # 3. Add steps with duplicate groups: HOD -> ADPD -> Dean -> Dean -> Director
    from app.models.administrative_approval import AdministrativeApprovalWorkflow
    steps_data = [
        ("HOD", 1),
        ("ADPD", 2),
        ("Dean", 3),
        ("Dean", 4),
        ("Director", 5)
    ]
    for grp, order in steps_data:
        db_session.add(AdministrativeApprovalWorkflow(
            category_id=cat.id,
            procurement_id=proc.id,
            purchase_type="research",
            step_order=order,
            user_group=grp,
            is_enabled=True
        ))
    await db_session.flush()

    # 4. Get financial year and create nominee-less budget
    fy_res = await db_session.execute(select(FinancialYear).limit(1))
    fy = fy_res.scalar_one()

    budget = BudgetMaster(
        department_id=faculty.department_id,
        financial_year_id=fy.id,
        source_of_fund="OPEX",
        item_name="Smart Board Boardless",
        category="equipment",
        course_code="CSE-TEST-1",
        unit_cost=3000.0,
        quantity=1,
        total_allocation=5000.0,
        file_no="NITT/F.No.9999/OPEX/2026-27/CSE",
        is_revision=False,
        committed_amount=0.0,
        utilized_amount=0.0,
        allocated_initiator_id=faculty.id,
        expert1_id=None,
        expert2_id=None,
        nominee_ids=None
    )
    db_session.add(budget)
    await db_session.flush()

    # 5. Create AA request (PI Submission)
    body = {
        "budget_file_id": budget.id,
        "item_description": "Test Smart Board for Super Unique Procurement",
        "gst_rate": 18.0,
        "mode_of_procurement": "Super Unique Procurement",
        "justification": "Required for lab upgrades",
        "item_category": "Assets",
        "stock_availability": "No",
        "present_stock": "0",
        "prev_file_no": "None",
        "justification_procurement": "Required",
        "generic_specification_declaration": True
    }

    print("FACULTY DEPT EXPERTS:", faculty.department.expert1_id, faculty.department.expert2_id)
    create_res = await create_aa(body, db_session, faculty)
    assert create_res["message"] == "Administrative Approval request created successfully."
    aa_id = create_res["id"]

    # 6. Action 1: HOD Approves
    action_res = await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "HOD approval, no nominees"},
        db=db_session,
        user=hod
    )
    assert action_res["status"] == "Pending with ADPD"

    # 7. Action 2: ADPD Approves -> Pending with Dean (idx 2)
    action_res = await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "ADPD approves"},
        db=db_session,
        user=adpd
    )
    assert action_res["status"] == "Pending with Dean"

    # Verify that the DB record's pending_with is indeed Dean
    aa_res = await db_session.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == aa_id))
    aa = aa_res.scalar_one()
    assert aa.pending_with == "Dean"

    # 8. Action 3: First Dean Approves -> Pending with Dean (idx 3)
    action_res = await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "First Dean approves"},
        db=db_session,
        user=dean
    )
    assert action_res["status"] == "Pending with Dean"

    # 9. Action 4: Second Dean Approves -> Pending with Director
    # Since our state-machine history-tracing keeps track, it must advance to Director
    action_res = await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "Second Dean approves"},
        db=db_session,
        user=dean
    )
    assert action_res["status"] == "Pending with Director"

    # Action 5: Director Approves -> Administrative Approval Granted
    action_res = await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "Director approves"},
        db=db_session,
        user=director
    )
    assert action_res["status"] == "Administrative Approval Granted"


@pytest.mark.asyncio
async def test_dynamic_workflow_realignment(db_session):
    db_session.commit = db_session.flush

    # 1. Fetch Users
    faculty_res = await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))
    faculty = faculty_res.scalar_one()
    await db_session.refresh(faculty, ["department", "role"])

    hod_res = await db_session.execute(select(User).where(User.email == "hod.cse@nitt.edu"))
    hod = hod_res.scalar_one()
    await db_session.refresh(hod, ["department", "role"])

    adpd_res = await db_session.execute(select(User).where(User.email == "vg.pd@nitt.edu"))
    adpd = adpd_res.scalar_one()
    await db_session.refresh(adpd, ["department", "role"])

    dean_res = await db_session.execute(select(User).where(User.email == "dean.pd@nitt.edu"))
    dean = dean_res.scalar_one()
    await db_session.refresh(dean, ["department", "role"])

    dir_role_res = await db_session.execute(select(RoleManager).where(RoleManager.value == "director"))
    dir_role = dir_role_res.scalar_one()
    director_res = await db_session.execute(select(User).where(User.role_id == dir_role.id))
    director = director_res.scalars().first()
    if not director:
        director = User(
            name="J. Director",
            email="director@nitt.edu",
            hashed_password="password",
            designation="Director",
            gender="male",
            role_id=dir_role.id,
            is_active=True,
            is_approved=True,
        )
        db_session.add(director)
        await db_session.flush()
    else:
        await db_session.refresh(director, ["role"])

    # 2. Setup Category and Procurement Mode
    from app.models.budget import PurchaseCategory, ProcurementManager
    proc = ProcurementManager(name="Realignment Procurement")
    db_session.add(proc)
    await db_session.flush()

    cat = PurchaseCategory(
        title="Realignment Category",
        min_amount=1000.0,
        max_amount=10000.0,
        procurement_id=proc.id
    )
    db_session.add(cat)
    await db_session.flush()

    # 3. Add initial workflow steps: HOD -> ADPD -> Dean -> Director
    from app.models.administrative_approval import AdministrativeApprovalWorkflow
    steps_data = [
        ("HOD", 1),
        ("ADPD", 2),
        ("Dean", 3),
        ("Director", 4)
    ]
    db_steps = []
    for grp, order in steps_data:
        step_obj = AdministrativeApprovalWorkflow(
            category_id=cat.id,
            procurement_id=proc.id,
            purchase_type="research",
            step_order=order,
            user_group=grp,
            is_enabled=True
        )
        db_steps.append(step_obj)
        db_session.add(step_obj)
    await db_session.flush()

    # 4. Create budget
    fy_res = await db_session.execute(select(FinancialYear).limit(1))
    fy = fy_res.scalar_one()

    budget = BudgetMaster(
        department_id=faculty.department_id,
        financial_year_id=fy.id,
        source_of_fund="OPEX",
        item_name="Realignment Board",
        category="equipment",
        course_code="CSE-TEST-2",
        unit_cost=3000.0,
        quantity=1,
        total_allocation=5000.0,
        file_no="NITT/F.No.8888/OPEX/2026-27/CSE",
        is_revision=False,
        committed_amount=0.0,
        utilized_amount=0.0,
        allocated_initiator_id=faculty.id,
        expert1_id=None,
        expert2_id=None,
        nominee_ids=None
    )
    db_session.add(budget)
    await db_session.flush()

    # 5. Create AA request
    body = {
        "budget_file_id": budget.id,
        "item_description": "Test board for Realignment",
        "gst_rate": 18.0,
        "mode_of_procurement": "Realignment Procurement",
        "justification": "Required for upgrades",
        "item_category": "Assets",
        "stock_availability": "No",
        "present_stock": "0",
        "prev_file_no": "None",
        "justification_procurement": "Required",
        "generic_specification_declaration": True
    }

    create_res = await create_aa(body, db_session, faculty)
    aa_id = create_res["id"]

    # 6. HOD Approves
    await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "HOD approves"},
        db=db_session,
        user=hod
    )

    # Fetch request and verify Pending with ADPD
    aa_res = await db_session.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == aa_id))
    aa = aa_res.scalar_one()
    assert aa.pending_with == "ADPD"

    # 7. Modify Workflow: Delete ADPD step (Order 2) and re-normalize step orders
    adpd_step = db_steps[1]
    await db_session.delete(adpd_step)
    await db_session.flush()

    db_steps[2].step_order = 2
    db_steps[3].step_order = 3
    await db_session.flush()

    # 8. Load request detail and assert that realignment dynamically healed it to point to Dean!
    await get_aa_detail(aa_id=aa_id, db=db_session, user=faculty)
    await db_session.refresh(aa)
    assert aa.pending_with == "Dean"

    # 9. Dean approves
    await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "Dean approves"},
        db=db_session,
        user=dean
    )
    await db_session.refresh(aa)
    assert aa.pending_with == "Director"

    # 10. Delete Director step
    director_step = db_steps[3]
    await db_session.delete(director_step)
    await db_session.flush()

    # 11. Load details and verify dynamic alignment auto-grants
    await get_aa_detail(aa_id=aa_id, db=db_session, user=faculty)
    await db_session.refresh(aa)
    assert aa.status == "Administrative Approval Granted"
    assert aa.pending_with is None


@pytest.mark.asyncio
async def test_workflow_realignment_insert_middle(db_session):
    db_session.commit = db_session.flush

    # 1. Fetch Users
    faculty_res = await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))
    faculty = faculty_res.scalar_one()
    await db_session.refresh(faculty, ["department", "role"])

    hod_res = await db_session.execute(select(User).where(User.email == "hod.cse@nitt.edu"))
    hod = hod_res.scalar_one()
    await db_session.refresh(hod, ["department", "role"])

    adpd_res = await db_session.execute(select(User).where(User.email == "vg.pd@nitt.edu"))
    adpd = adpd_res.scalar_one()
    await db_session.refresh(adpd, ["department", "role"])

    dean_res = await db_session.execute(select(User).where(User.email == "dean.pd@nitt.edu"))
    dean = dean_res.scalar_one()
    await db_session.refresh(dean, ["department", "role"])

    dir_role_res = await db_session.execute(select(RoleManager).where(RoleManager.value == "director"))
    dir_role = dir_role_res.scalar_one()
    director_res = await db_session.execute(select(User).where(User.role_id == dir_role.id))
    director = director_res.scalars().first()
    if not director:
        director = User(
            name="J. Director",
            email="director@nitt.edu",
            hashed_password="password",
            designation="Director",
            gender="male",
            role_id=dir_role.id,
            is_active=True,
            is_approved=True,
        )
        db_session.add(director)
        await db_session.flush()
    else:
        await db_session.refresh(director, ["role"])

    ia_res = await db_session.execute(select(User).where(User.email == "ia@nitt.edu"))
    ia_user = ia_res.scalar_one()
    await db_session.refresh(ia_user, ["department", "role"])

    # 2. Setup Category and Procurement Mode
    from app.models.budget import PurchaseCategory, ProcurementManager
    proc = ProcurementManager(name="Insert Middle Procurement")
    db_session.add(proc)
    await db_session.flush()

    cat = PurchaseCategory(
        title="Insert Middle Category",
        min_amount=1000.0,
        max_amount=10000.0,
        procurement_id=proc.id
    )
    db_session.add(cat)
    await db_session.flush()

    # 3. Add initial workflow steps: HOD -> ADPD -> Dean
    from app.models.administrative_approval import AdministrativeApprovalWorkflow
    steps_data = [
        ("HOD", 1),
        ("ADPD", 2),
        ("Dean", 3)
    ]
    db_steps = []
    for grp, order in steps_data:
        step_obj = AdministrativeApprovalWorkflow(
            category_id=cat.id,
            procurement_id=proc.id,
            purchase_type="research",
            step_order=order,
            user_group=grp,
            is_enabled=True
        )
        db_steps.append(step_obj)
        db_session.add(step_obj)
    await db_session.flush()

    # 4. Create budget
    fy_res = await db_session.execute(select(FinancialYear).limit(1))
    fy = fy_res.scalar_one()

    budget = BudgetMaster(
        department_id=faculty.department_id,
        financial_year_id=fy.id,
        source_of_fund="OPEX",
        item_name="Insert Middle Board",
        category="equipment",
        course_code="CSE-TEST-3",
        unit_cost=3000.0,
        quantity=1,
        total_allocation=5000.0,
        file_no="NITT/F.No.7777/OPEX/2026-27/CSE",
        is_revision=False,
        committed_amount=0.0,
        utilized_amount=0.0,
        allocated_initiator_id=faculty.id,
        expert1_id=None,
        expert2_id=None,
        nominee_ids=None
    )
    db_session.add(budget)
    await db_session.flush()

    # 5. Create AA request
    body = {
        "budget_file_id": budget.id,
        "item_description": "Test board for Insert Middle",
        "gst_rate": 18.0,
        "mode_of_procurement": "Insert Middle Procurement",
        "justification": "Required for upgrades",
        "item_category": "Assets",
        "stock_availability": "No",
        "present_stock": "0",
        "prev_file_no": "None",
        "justification_procurement": "Required",
        "generic_specification_declaration": True
    }

    create_res = await create_aa(body, db_session, faculty)
    aa_id = create_res["id"]

    # 6. HOD Approves (routes to ADPD)
    await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "HOD approves"},
        db=db_session,
        user=hod
    )

    # Fetch request and verify Pending with ADPD
    aa_res = await db_session.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == aa_id))
    aa = aa_res.scalar_one()
    assert aa.pending_with == "ADPD"

    # 7. ADPD Approves (routes to Dean)
    await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "ADPD approves"},
        db=db_session,
        user=adpd
    )
    await db_session.refresh(aa)
    assert aa.pending_with == "Dean"

    # 8. Modify Workflow: Insert "IA" step at Order 2 (between HOD and ADPD)
    # New order: HOD (1) -> IA (2) -> ADPD (3) -> Dean (4)
    db_steps[1].step_order = 3
    db_steps[2].step_order = 4
    
    ia_step = AdministrativeApprovalWorkflow(
        category_id=cat.id,
        procurement_id=proc.id,
        purchase_type="research",
        step_order=2,
        user_group="IA",
        is_enabled=True
    )
    db_session.add(ia_step)
    await db_session.flush()

    # 9. Load request detail and assert that realignment dynamically healed it to point to IA!
    await get_aa_detail(aa_id=aa_id, db=db_session, user=faculty)
    await db_session.refresh(aa)
    assert aa.pending_with == "IA"

    # 10. IA Approves (since HOD and ADPD are already approved, it should skip ADPD and route to Dean!)
    await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "IA approves"},
        db=db_session,
        user=ia_user
    )
    await db_session.refresh(aa)
    assert aa.pending_with == "Dean"

    # 11. Dean approves (routes to Administrative Approval Granted)
    action_res = await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "Dean approves"},
        db=db_session,
        user=dean
    )
    await db_session.refresh(aa)
    assert action_res["status"] == "Administrative Approval Granted"
    assert aa.pending_with is None


@pytest.mark.asyncio
async def test_administrative_approval_source_of_fund_workflow_merging(db_session):
    # Commit mocks
    db_session.commit = db_session.flush

    # 1. Fetch Users
    faculty_res = await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))
    faculty = faculty_res.scalar_one()
    await db_session.refresh(faculty, ["department", "role"])

    hod_res = await db_session.execute(select(User).where(User.email == "hod.cse@nitt.edu"))
    hod = hod_res.scalar_one()
    await db_session.refresh(hod, ["department", "role"])

    adpd_res = await db_session.execute(select(User).where(User.email == "vg.pd@nitt.edu"))
    adpd = adpd_res.scalar_one()
    await db_session.refresh(adpd, ["department", "role"])

    dean_res = await db_session.execute(select(User).where(User.email == "dean.pd@nitt.edu"))
    dean = dean_res.scalar_one()
    await db_session.refresh(dean, ["department", "role"])

    # 2. Setup Category and Procurement Mode
    from app.models.budget import PurchaseCategory, ProcurementManager, SourceOfFund
    proc = ProcurementManager(name="SOF Merge Procurement")
    db_session.add(proc)
    await db_session.flush()

    cat = PurchaseCategory(
        title="SOF Merge Category",
        min_amount=1000.0,
        max_amount=10000.0,
        procurement_id=proc.id
    )
    db_session.add(cat)
    await db_session.flush()

    # Create a new source of fund specifically for this test
    sof = SourceOfFund(name="TEST_CAPES", description="Test Capes Fund")
    db_session.add(sof)
    await db_session.flush()

    # 3. Add default workflow steps: HOD (1) -> ADPD (2)
    from app.models.administrative_approval import AdministrativeApprovalWorkflow
    
    step1 = AdministrativeApprovalWorkflow(
        category_id=cat.id,
        procurement_id=proc.id,
        purchase_type="research",
        step_order=1,
        user_group="HOD",
        is_enabled=True,
        source_of_fund_id=None  # default
    )
    step2 = AdministrativeApprovalWorkflow(
        category_id=cat.id,
        procurement_id=proc.id,
        purchase_type="research",
        step_order=2,
        user_group="ADPD",
        is_enabled=True,
        source_of_fund_id=None  # default
    )
    db_session.add(step1)
    db_session.add(step2)
    await db_session.flush()

    # 4. Add a fund-specific step: Dean (3) with category_id = None, procurement_id = None, source_of_fund_id = sof.id
    step3 = AdministrativeApprovalWorkflow(
        category_id=None,
        procurement_id=None,
        purchase_type="research",
        step_order=3,
        user_group="Dean",
        is_enabled=True,
        source_of_fund_id=sof.id
    )
    db_session.add(step3)
    await db_session.flush()

    # 5. Create budget with source_of_fund="TEST_CAPES"
    fy_res = await db_session.execute(select(FinancialYear).limit(1))
    fy = fy_res.scalar_one()

    budget = BudgetMaster(
        department_id=faculty.department_id,
        financial_year_id=fy.id,
        source_of_fund="TEST_CAPES",
        item_name="SOF Merge Board",
        category="equipment",
        course_code="CSE-TEST-4",
        unit_cost=3000.0,
        quantity=1,
        total_allocation=5000.0,
        file_no="NITT/F.No.8888/CAPES/2026-27/CSE",
        is_revision=False,
        committed_amount=0.0,
        utilized_amount=0.0,
        allocated_initiator_id=faculty.id,
        expert1_id=None,
        expert2_id=None,
        nominee_ids=None
    )
    db_session.add(budget)
    await db_session.flush()

    # 6. Create AA request
    body = {
        "budget_file_id": budget.id,
        "item_description": "Test board for SOF Merge",
        "gst_rate": 18.0,
        "mode_of_procurement": "SOF Merge Procurement",
        "justification": "Required for upgrades",
        "item_category": "Assets",
        "stock_availability": "No",
        "present_stock": "0",
        "prev_file_no": "None",
        "justification_procurement": "Required",
        "generic_specification_declaration": True
    }

    create_res = await create_aa(body, db_session, faculty)
    aa_id = create_res["id"]

    # Verify that the workflow resolves to: HOD (1) -> ADPD (2) -> Dean (3)
    # The first step is HOD
    aa_res = await db_session.execute(select(AdministrativeApproval).where(AdministrativeApproval.id == aa_id))
    aa = aa_res.scalar_one()
    assert aa.pending_with == "HOD"

    # 7. HOD Approves (routes to ADPD)
    await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "HOD approves"},
        db=db_session,
        user=hod
    )
    await db_session.refresh(aa)
    assert aa.pending_with == "ADPD"

    # 8. ADPD Approves (routes to Dean)
    await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "ADPD approves"},
        db=db_session,
        user=adpd
    )
    await db_session.refresh(aa)
    assert aa.pending_with == "Dean"

    # 9. Dean approves (routes to Administrative Approval Granted)
    action_res = await action_aa(
        aa_id=aa_id,
        body={"action": "Approve", "remarks": "Dean approves"},
        db=db_session,
        user=dean
    )
    await db_session.refresh(aa)
    assert action_res["status"] == "Administrative Approval Granted"
    assert aa.pending_with is None

