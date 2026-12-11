"""Single source of truth for NIT Tiruchirappalli institutional budget file numbering.

Standard structure:
  Permanent : NITT/F.NO.<SEQUENCE>/<FUND_CODE>/<FINANCIAL_YEAR>/<DEPARTMENT>
  Temporary : TEMP/F.NO.<SEQUENCE>/<FUND_CODE>/<FINANCIAL_YEAR>/<DEPARTMENT>
  Revised   : NITT/R<SEQUENCE>/<FUND_CODE>/<FINANCIAL_YEAR>/<DEPARTMENT>
"""
from __future__ import annotations

import re
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession


CANONICAL_FUND_CODES: dict[str, str] = {
    "capex": "CAPEX",
    "capex (oh-35)": "CAPEX",
    "capex(oh-35)": "CAPEX",
    "oh-35": "CAPEX",
    "oh35": "CAPEX",
    "revex": "REVEX",
    "revex (oh-31)": "REVEX",
    "revex(oh-31)": "REVEX",
    "oh-31": "REVEX",
    "oh31": "REVEX",
    "opex": "OPEX",
    "irg": "IRG",
    "r&c": "R&C",
    "r&c project": "R&C",
    "research": "R&C",
    "research & consultancy": "R&C",
    "student welfare": "SW",
    "student welfare (sw)": "SW",
    "student-welfare": "SW",
    "sw": "SW",
    "student fund": "SW",
    "seed": "SEED",
    "seed grant": "SEED",
    "pmrf": "PMRF",
    "hostel": "HOSTEL",
    "hostel fund": "HOSTEL",
}

NON_FUND_CLASSIFICATIONS: set[str] = {
    "administrative",
    "admin",
    "office",
    "academic",
    "teaching & laboratory",
    "teaching and laboratory",
}

PURCHASE_CLASSIFICATIONS: tuple[str, ...] = (
    "Academic",
    "Research",
    "Teaching & Laboratory",
    "Administrative",
    "Office",
    "Student Welfare",
)

STANDARD_FILE_NO_PATTERN = re.compile(
    r"^(NITT|TEMP)/F\.NO\.([0-9]{4,})/([A-Z0-9&-]+)/([^/]+)/([A-Z0-9_-]+)$"
)


def normalize_fund_token(source_of_fund: Optional[str]) -> str:
    """Resolve deterministic canonical short fund code for file numbering without hitting DB."""
    raw = (source_of_fund or "").strip()
    key = raw.lower()
    if key in CANONICAL_FUND_CODES:
        return CANONICAL_FUND_CODES[key]
    if key.startswith("capex"):
        return "CAPEX"
    if key.startswith("revex"):
        return "REVEX"
    if "student" in key and ("welfare" in key or "fund" in key):
        return "SW"
    if key.startswith("r&c") or key.startswith("research"):
        return "R&C"
    if key.startswith("seed"):
        return "SEED"
    if key.startswith("hostel"):
        return "HOSTEL"
    # Strip trailing parenthetical qualifiers like "Custom (CST)" -> "CUSTOM"
    cleaned = re.sub(r"\s*\([^)]*\)\s*", "", raw).strip().upper()
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned or "GEN"


def is_classification_not_fund(source_of_fund: Optional[str]) -> bool:
    """Return True when a string represents a purchase classification rather than a fund head."""
    return (source_of_fund or "").strip().lower() in NON_FUND_CLASSIFICATIONS


def default_classification_for_authority(
    authority: Optional[str],
    source_of_fund: Optional[str] = None,
    requested: Optional[str] = None,
) -> Optional[str]:
    """Validate and normalize purchase classification independently from source of fund."""
    cleaned = (requested or "").strip() or None
    if authority == "registrar":
        if cleaned is None:
            return "Administrative"
        if cleaned.lower() not in ("administrative", "office"):
            raise HTTPException(
                status_code=403,
                detail="Registrar budget allocations must use Administrative or Office purchase classification.",
            )
        return cleaned
    if cleaned:
        return cleaned
    key = (source_of_fund or "").strip().lower()
    if "student" in key:
        return "Student Welfare"
    if key in {"r&c", "r&c project", "seed grant", "pmrf"} or "research" in key:
        return "Research"
    return None


async def resolve_fund_code(db: AsyncSession, source_of_fund: str) -> str:
    """Resolve persisted master fund code from SourceOfFund.code or canonical mapping."""
    from app.models.budget import SourceOfFund

    raw = (source_of_fund or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Source of fund is required")

    res = await db.execute(
        select(SourceOfFund).where(func.lower(SourceOfFund.name) == raw.lower()).limit(1)
    )
    sof = res.scalar_one_or_none()
    if sof and sof.code and sof.code.strip():
        return sof.code.strip().upper()
    return normalize_fund_token(raw)


def _equivalent_fund_names(fund_code: str, raw_source_of_fund: str) -> set[str]:
    names = {raw_source_of_fund.strip().lower()}
    for name_key, code in CANONICAL_FUND_CODES.items():
        if code == fund_code:
            names.add(name_key)
    return names


async def next_budget_file_no(
    db: AsyncSession,
    department_id: int,
    source_of_fund: str,
    financial_year_id: int,
    *,
    is_temp: bool = False,
    lock: bool = False,
) -> tuple[str, object, object]:
    """Generate sequential institutional file number: NITT/F.NO.<SEQ>/<FUND_CODE>/<FY>/<DEPT>."""
    from app.models.budget import BudgetMaster, BudgetReallocation, FinancialYear
    from app.models.user import Department

    dept_res = await db.execute(select(Department).where(Department.id == department_id))
    dept = dept_res.scalar_one_or_none()
    if not dept:
        raise HTTPException(status_code=404, detail="Department not found")

    fy_res = await db.execute(select(FinancialYear).where(FinancialYear.id == financial_year_id))
    fy = fy_res.scalar_one_or_none()
    if not fy:
        raise HTTPException(status_code=404, detail="Financial Year not found")

    dept_code = dept.short_code.strip().upper()
    fy_label = fy.label.strip().upper()
    fund_code = await resolve_fund_code(db, source_of_fund)
    prefix = "TEMP" if is_temp else "NITT"

    if lock and db.bind and db.bind.dialect.name == "postgresql":
        lock_key = f"budget_fno:{fy_label}:{dept_code}:{fund_code}:{'T' if is_temp else 'P'}"
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock_key})

    if is_temp:
        scope_filter = BudgetMaster.file_no.ilike("TEMP/%")
    else:
        scope_filter = or_(
            BudgetMaster.file_no.ilike("NITT/%"),
            ~BudgetMaster.file_no.ilike("TEMP/%"),
        )

    existing_res = await db.execute(
        select(BudgetMaster.file_no, BudgetMaster.source_of_fund).where(
            and_(
                BudgetMaster.department_id == department_id,
                BudgetMaster.financial_year_id == financial_year_id,
                scope_filter,
            )
        )
    )
    equiv_names = _equivalent_fund_names(fund_code, source_of_fund)
    matched_nos: list[str] = []
    for fno, sof_val in existing_res.all():
        if not fno:
            continue
        row_code = normalize_fund_token(sof_val)
        if row_code == fund_code or (sof_val or "").strip().lower() in equiv_names:
            matched_nos.append(fno)

    existing_upper = {f.upper() for f in matched_nos}
    parsed_nums: list[int] = []
    for fno in matched_nos:
        m = re.match(r"^(?:TEMP|NITT)/F\.NO\.(\d+)/", fno, re.IGNORECASE)
        if m:
            seq_val = int(m.group(1))
            # Exclude demo/seed ranges (e.g., 9000+) from pushing regular sequence numbers
            if seq_val < 9000:
                parsed_nums.append(seq_val)

    next_num = (max(parsed_nums) if parsed_nums else len([n for n in parsed_nums]) ) + 1
    if not parsed_nums and matched_nos:
        # Count only non-9xxx files to start sequence naturally if mixed legacy entries exist
        non_high = [
            f for f in matched_nos
            if not re.match(r"^(?:TEMP|NITT)/(?:F\.NO\.|R)9\d{3,}/", f, re.IGNORECASE)
        ]
        next_num = len(non_high) + 1

    while True:
        candidate = f"{prefix}/F.NO.{next_num:04d}/{fund_code}/{fy_label}/{dept_code}"
        cand_upper = candidate.upper()
        if cand_upper not in existing_upper:
            dup_bm = (
                await db.execute(
                    select(BudgetMaster.id)
                    .where(func.upper(BudgetMaster.file_no) == cand_upper)
                    .limit(1)
                )
            ).scalar_one_or_none()
            dup_realloc = (
                await db.execute(
                    select(BudgetReallocation.id)
                    .where(func.upper(BudgetReallocation.revised_file_no) == cand_upper)
                    .limit(1)
                )
            ).scalar_one_or_none()
            if dup_bm is None and dup_realloc is None:
                return candidate, dept, fy
        next_num += 1


def validate_explicit_file_no(
    file_no: str,
    *,
    expected_fund_code: str,
    expected_dept_code: str,
    expected_fy_label: str,
    is_temp: bool,
) -> str:
    """Validate an explicitly supplied permanent/temp file number without allowing mismatched fund codes."""
    normalized = file_no.strip().upper()
    if not normalized:
        raise HTTPException(status_code=400, detail="File number cannot be empty")
    if is_temp and not normalized.startswith("TEMP/"):
        raise HTTPException(status_code=403, detail="HOD can only create temporary budget files (starting with TEMP/)")
    if not is_temp and normalized.startswith("TEMP/"):
        raise HTTPException(status_code=400, detail="Permanent budget file numbers cannot start with TEMP/")

    parts = normalized.split("/")
    if len(parts) == 5 and parts[0] in ("NITT", "TEMP") and parts[1].startswith("F.NO."):
        seg_fund = parts[2]
        if is_classification_not_fund(seg_fund):
            raise HTTPException(
                status_code=400,
                detail=f"File number fund segment '{seg_fund}' is a purchase classification, not a source of fund.",
            )
        if normalize_fund_token(seg_fund) != expected_fund_code and seg_fund != expected_fund_code:
            raise HTTPException(
                status_code=400,
                detail=f"File number fund code '{seg_fund}' does not match allocated Source of Fund code '{expected_fund_code}'.",
            )
    return normalized
