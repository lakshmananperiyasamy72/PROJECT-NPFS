import pytest
from sqlalchemy import select
from app.models.user import User
from app.models.budget import BudgetMaster, FinancialYear
from app.routers.budget import get_budget_files, budget_overview
from app.routers.admin import list_budget


@pytest.mark.asyncio
async def test_budget_role_scoping(db_session):
    db_session.commit = db_session.flush

    # 1. Fetch users: HOD, Faculty
    hod = (await db_session.execute(select(User).where(User.email == "hod.cse@nitt.edu"))).scalar_one()
    faculty = (await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()

    # Fetch active financial year
    fy = (await db_session.execute(select(FinancialYear).where(FinancialYear.is_active == True).limit(1))).scalar_one()

    # Create 2 new distinct budgets in the department
    new_budget1 = BudgetMaster(
        department_id=hod.department_id,
        financial_year_id=fy.id,
        source_of_fund="CAPEX",
        item_name="Isolated Scoping Test Budget 1",
        category="equipment",
        course_code="N/A",
        unit_cost=50000.0,
        quantity=2,
        total_allocation=100000.0,
        file_no="TEST-FILE-SCOPING-1",
        is_revision=False,
        allocated_initiator_id=None
    )
    new_budget2 = BudgetMaster(
        department_id=hod.department_id,
        financial_year_id=fy.id,
        source_of_fund="CAPEX",
        item_name="Isolated Scoping Test Budget 2",
        category="equipment",
        course_code="N/A",
        unit_cost=30000.0,
        quantity=1,
        total_allocation=30000.0,
        file_no="TEST-FILE-SCOPING-2",
        is_revision=False,
        allocated_initiator_id=None
    )
    db_session.add(new_budget1)
    db_session.add(new_budget2)
    await db_session.flush()

    try:
        # 2. Test HOD can view both new budget files of their department
        hod_files = await get_budget_files(db_session, user=hod)
        hod_file_ids = {b["id"] for b in hod_files}
        assert new_budget1.id in hod_file_ids
        assert new_budget2.id in hod_file_ids

        # 3. Test Faculty (with nothing allocated yet) sees neither
        fac_files_initial = await get_budget_files(db_session, user=faculty)
        fac_file_ids_initial = {b["id"] for b in fac_files_initial}
        assert new_budget1.id not in fac_file_ids_initial
        assert new_budget2.id not in fac_file_ids_initial

        # 4. Allocate new_budget1 to Faculty and verify Faculty can see it (but not new_budget2)
        new_budget1.allocated_initiator_id = faculty.id
        await db_session.flush()

        fac_files_allocated = await get_budget_files(db_session, user=faculty)
        fac_file_ids_allocated = {b["id"] for b in fac_files_allocated}
        assert new_budget1.id in fac_file_ids_allocated
        assert new_budget2.id not in fac_file_ids_allocated

        # Verify list_budget scoped for faculty
        admin_list_fac = await list_budget(db=db_session, user=faculty, limit=50)
        admin_list_fac_ids = {b["id"] for b in admin_list_fac["items"]}
        assert new_budget1.id in admin_list_fac_ids
        assert new_budget2.id not in admin_list_fac_ids

    finally:
        # Clean up
        await db_session.delete(new_budget1)
        await db_session.delete(new_budget2)
        await db_session.flush()


def test_fund_sql_patterns_covers_all_canonical_funds():
    from app.services.fund_ownership import fund_name_matches, fund_sql_patterns

    assert fund_name_matches("R&C", "SEED-GRANT")
    assert fund_name_matches("R&C", "PMRF")
    assert fund_name_matches("STUDENT-WELFARE", "SW-HOSTEL")
    assert fund_name_matches("OPEX", "OPEX-LAB")
    assert fund_name_matches("IRG", "IRG-CONSULTANCY")
    assert not fund_name_matches("CAPEX (OH-35)", "SEED-GRANT")

    patterns = fund_sql_patterns([
        "CAPEX (OH-35)",
        "REVEX (OH-31)",
        "OPEX",
        "IRG",
        "R&C",
        "STUDENT-WELFARE",
        "ADMINISTRATIVE",
    ])
    assert patterns == [
        "CAPEX%",
        "REVEX%",
        "OPEX%",
        "IRG%",
        "R&C%",
        "SEED%",
        "PMRF%",
        "STUDENT%",
        "SW%",
        "ADMINISTRATIVE%",
    ]


@pytest.mark.asyncio
async def test_update_budget_checks_authority_fund_permission(db_session):
    from fastapi import HTTPException
    from app.models.user import Department
    from app.routers.admin import update_budget

    db_session.commit = db_session.flush

    dean_pd = (await db_session.execute(select(User).where(User.email == "dean.pd@nitt.edu"))).scalar_one()
    dept = (await db_session.execute(select(Department).limit(1))).scalar_one()
    fy = (await db_session.execute(select(FinancialYear).where(FinancialYear.is_active == True).limit(1))).scalar_one()

    bm = BudgetMaster(
        department_id=dept.id,
        financial_year_id=fy.id,
        source_of_fund="CAPEX (OH-35)",
        item_name="Authority Update Coverage Test",
        category="equipment",
        course_code="N/A",
        unit_cost=25000.0,
        quantity=1,
        total_allocation=25000.0,
        file_no="NITT/F.NO.9991/CAPEX/2026-27/CSE",
        is_revision=False,
    )
    db_session.add(bm)
    await db_session.flush()

    try:
        res = await update_budget(
            bm.id,
            {"item_name": "Authority Update Coverage Test Updated"},
            db_session,
            _=dean_pd,
        )
        assert res["message"] == "Budget updated"

        with pytest.raises(HTTPException) as exc_info:
            await update_budget(
                bm.id,
                {"source_of_fund": "R&C"},
                db_session,
                _=dean_pd,
            )
        assert exc_info.value.status_code == 403
        assert "not authorized" in exc_info.value.detail.lower()
    finally:
        await db_session.delete(bm)
        await db_session.flush()


@pytest.mark.asyncio
async def test_delete_budget_cleans_attachment_and_enforces_scoping(db_session, tmp_path, monkeypatch):
    import os
    from fastapi import HTTPException
    from app.core.config import settings
    from app.routers.admin import delete_budget

    db_session.commit = db_session.flush
    monkeypatch.setattr(settings, "STORAGE_PATH", str(tmp_path))

    faculty = (await db_session.execute(select(User).where(User.email == "faculty.cse@nitt.edu"))).scalar_one()
    dean_rc = (await db_session.execute(select(User).where(User.email == "dean.rc@nitt.edu"))).scalar_one()
    dean_sw = (await db_session.execute(select(User).where(User.email == "dean.sw@nitt.edu"))).scalar_one()
    fy = (await db_session.execute(select(FinancialYear).where(FinancialYear.is_active == True).limit(1))).scalar_one()

    att_dir = tmp_path / "budget_attachments"
    att_dir.mkdir(parents=True, exist_ok=True)
    att_file = att_dir / "test_cleanup.pdf"
    att_file.write_bytes(b"%PDF-1.4\n%%EOF")

    bm = BudgetMaster(
        department_id=faculty.department_id,
        financial_year_id=fy.id,
        source_of_fund="STUDENT-WELFARE",
        item_name="Delete Coverage Test SW",
        category="equipment",
        course_code="N/A",
        unit_cost=10000.0,
        quantity=1,
        total_allocation=10000.0,
        file_no="NITT/F.NO.9992/SW/2026-27/CSE",
        attachment_path="budget_attachments/test_cleanup.pdf",
        is_revision=False,
    )
    db_session.add(bm)
    await db_session.flush()

    with pytest.raises(HTTPException) as exc_fac:
        await delete_budget(bm.id, db_session, user=faculty)
    assert exc_fac.value.status_code == 403

    with pytest.raises(HTTPException) as exc_404:
        await delete_budget(99999999, db_session, user=dean_sw)
    assert exc_404.value.status_code == 404

    with pytest.raises(HTTPException) as exc_rc:
        await delete_budget(bm.id, db_session, user=dean_rc)
    assert exc_rc.value.status_code == 403

    res = await delete_budget(bm.id, db_session, user=dean_sw)
    assert res["id"] == bm.id
    assert not os.path.exists(att_file)
