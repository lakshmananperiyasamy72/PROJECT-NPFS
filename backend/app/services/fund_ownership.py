"""Fail-closed fund ownership and permission resolution."""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget import FundOwnership, SourceOfFund
from app.models.user import User


AUTHORITY_DEAN_PD = "dean_pd"
AUTHORITY_DEAN_RC = "dean_rc"
AUTHORITY_DEAN_SW = "dean_sw"
AUTHORITY_REGISTRAR = "registrar"
AUTHORITY_DEAN_BUDGET = "dean_budget"


def authority_key(user: User) -> Optional[str]:
    """Resolve a distinct authority key, including the legacy Dean Budget role."""
    role_value = (user.role.value or "").strip().lower() if user.role else ""
    designation = (user.designation or "").strip().lower()
    if role_value == "dean_pd" and designation == "dean p&d (budget)":
        return AUTHORITY_DEAN_BUDGET
    if role_value == "dean_pd":
        return AUTHORITY_DEAN_PD
    if role_value == "dean_rc":
        return AUTHORITY_DEAN_RC
    if role_value == "dean_sw":
        return AUTHORITY_DEAN_SW
    if role_value == "registrar":
        return AUTHORITY_REGISTRAR
    return None


def _canonical_fund(name: Optional[str]) -> str:
    value = (name or "").strip().lower()
    if value.startswith("capex"):
        return "capex"
    if value.startswith("revex"):
        return "revex"
    if value.startswith("r&c") or value.startswith("research") or value.startswith("consultancy"):
        return "research"
    if "student" in value and ("welfare" in value or "fund" in value):
        return "student_welfare"
    if value.startswith("administrative") or value.startswith("admin"):
        return "administrative"
    return value


def fund_name_matches(configured_name: str, actual_name: Optional[str]) -> bool:
    return _canonical_fund(configured_name) == _canonical_fund(actual_name)


def fund_sql_patterns(configured_names: list[str]) -> list[str]:
    """Return SQL prefix patterns for configured canonical fund names."""
    patterns: list[str] = []
    for name in configured_names:
        canonical = _canonical_fund(name)
        if canonical == "capex":
            patterns.append("CAPEX%")
        elif canonical == "revex":
            patterns.append("REVEX%")
        elif canonical == "opex":
            patterns.append("OPEX%")
        elif canonical == "irg":
            patterns.append("IRG%")
        elif canonical == "research":
            patterns.extend(["R&C%", "SEED%", "PMRF%"])
        elif canonical == "student_welfare":
            patterns.extend(["STUDENT%", "SW%"])
        elif canonical == "administrative":
            patterns.append("ADMINISTRATIVE%")
    return patterns


async def authorized_fund_names(
    db: AsyncSession,
    user: User,
    permission: str,
) -> list[str]:
    key = authority_key(user)
    if key is None:
        return []
    if permission not in {"can_allocate", "can_reallocate", "is_aa_authority"}:
        raise ValueError(f"Unknown fund permission '{permission}'")

    query = (
        select(SourceOfFund.name)
        .join(FundOwnership, FundOwnership.source_of_fund_id == SourceOfFund.id)
        .where(
            FundOwnership.authority_key == key,
            FundOwnership.is_active.is_(True),
            getattr(FundOwnership, permission).is_(True),
            SourceOfFund.is_active.is_(True),
        )
    )
    if user.department_id is not None:
        query = query.where(
            (FundOwnership.department_id.is_(None))
            | (FundOwnership.department_id == user.department_id)
        )
    else:
        query = query.where(FundOwnership.department_id.is_(None))

    result = await db.execute(query.order_by(SourceOfFund.name))
    return list(result.scalars().all())


async def require_fund_permission(
    db: AsyncSession,
    user: User,
    source_of_fund: Optional[str],
    permission: str,
) -> None:
    authorized = await authorized_fund_names(db, user, permission)
    if not any(fund_name_matches(name, source_of_fund) for name in authorized):
        raise HTTPException(status_code=403, detail="Fund is not authorized for this authority")


async def is_fund_authorized(
    db: AsyncSession,
    user: User,
    source_of_fund: Optional[str],
    permission: str,
) -> bool:
    authorized = await authorized_fund_names(db, user, permission)
    return any(fund_name_matches(name, source_of_fund) for name in authorized)


def is_administrative_classification(value: Optional[str]) -> bool:
    low = (value or "").strip().lower()
    return any(tok in low for tok in ("administrative", "office"))


def is_administrative_section_budget(budget) -> bool:
    dept = getattr(budget, "department", None)
    return (getattr(dept, "unit_type", None) or "").strip().lower() == "administrative"


def registrar_can_access_budget(budget) -> bool:
    """Registrar accesses administrative section budgets, Administrative/Office classifications, or legacy ADMINISTRATIVE."""
    if is_administrative_section_budget(budget):
        return True
    if _canonical_fund(getattr(budget, "source_of_fund", None)) == "administrative":
        return True
    return is_administrative_classification(getattr(budget, "purchase_classification", None))
