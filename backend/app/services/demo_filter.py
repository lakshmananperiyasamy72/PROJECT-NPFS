"""Non-destructive demo-view filtering for synthetic QA/test records."""
from __future__ import annotations

from typing import Optional

from sqlalchemy import not_, or_

from app.core.config import settings
from app.models.administrative_approval import AdministrativeApproval
from app.models.budget import BudgetMaster

_SYNTHETIC_FILE_PREFIXES = (
    "nitt/qa",
    "nitt/f.no.e2e-",
    "test-file-scoping",
)

_SYNTHETIC_FILE_CONTAINS = (
    "/matrix_sof_ovr/",
)

_SYNTHETIC_ITEM_PREFIXES = (
    "qa ",
    "gfr 155 >25k",
    "cat2 two-bid",
    "gst boundary check",
    "routetest ",
    "sof ",
    "conc po ",
    "concurrent ",
    "duplicate guard test",
    "rejection & sendback test",
    "simultaneous file ",
    "ui low value lab printer",
    "ui gem high-end plotter",
    "ui non-gem signal analyzer",
    "pr reject budget check",
    "aa to reject",
    "file a workstations",
    "file b servers",
    "file c oscilloscope",
)

_SYNTHETIC_CONTAINS = (
    "cutoff",
)


def _matches_synthetic_text(value: Optional[str], prefixes: tuple[str, ...]) -> bool:
    val = (value or "").strip().lower()
    if not val:
        return False
    return val.startswith(prefixes) or any(tok in val for tok in _SYNTHETIC_CONTAINS)


def is_synthetic_budget(bm: Optional[BudgetMaster]) -> bool:
    """Return True if a budget file is a synthetic QA/test artifact."""
    if not settings.HIDE_SYNTHETIC_QA_RECORDS or bm is None:
        return False
    fno = (bm.file_no or "").strip().lower()
    if fno.startswith(_SYNTHETIC_FILE_PREFIXES) or any(tok in fno for tok in _SYNTHETIC_FILE_CONTAINS):
        return True
    return _matches_synthetic_text(bm.item_name, _SYNTHETIC_ITEM_PREFIXES)


def synthetic_budget_exclusion_clause():
    """SQLAlchemy filter excluding synthetic QA/test BudgetMaster records in demo views."""
    if not settings.HIDE_SYNTHETIC_QA_RECORDS:
        return None
    clauses = [
        BudgetMaster.file_no.ilike(f"{p}%") for p in _SYNTHETIC_FILE_PREFIXES
    ] + [
        BudgetMaster.file_no.ilike(f"%{tok}%") for tok in _SYNTHETIC_FILE_CONTAINS
    ] + [
        BudgetMaster.item_name.ilike(f"{p}%") for p in _SYNTHETIC_ITEM_PREFIXES
    ] + [
        BudgetMaster.item_name.ilike(f"%{tok}%") for tok in _SYNTHETIC_CONTAINS
    ]
    return not_(or_(*clauses))


def synthetic_aa_exclusion_clause():
    """SQLAlchemy filter excluding synthetic QA/test AdministrativeApproval records in demo views."""
    if not settings.HIDE_SYNTHETIC_QA_RECORDS:
        return None
    budget_clause = synthetic_budget_exclusion_clause()
    aa_clauses = [
        AdministrativeApproval.item_description.ilike(f"{p}%") for p in _SYNTHETIC_ITEM_PREFIXES
    ] + [
        AdministrativeApproval.item_description.ilike(f"%{tok}%") for tok in _SYNTHETIC_CONTAINS
    ]
    aa_clause = not_(or_(*aa_clauses))
    return aa_clause if budget_clause is None else (budget_clause & aa_clause)
