"""Fail-closed authority assignment for institutional approval workflows."""
from __future__ import annotations

from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.user import RoleManager, User


def _norm(value: Optional[str]) -> str:
    return "".join(ch for ch in (value or "").lower() if ch.isalnum())


def _role_matches(role: Optional[RoleManager], requested: str) -> bool:
    if not role:
        return False
    target = _norm(requested)
    role_val = _norm(role.value)
    role_name = _norm(role.name)
    role_group = _norm(role.group_key)

    # Exact Dean matching: Dean R&C, Dean SW, Dean P&D, and ADPD must never cross-match.
    if target in ("deanpd", "deanrc", "deansw"):
        return role_val == target or role_name == target
    if target in ("dean", "deanapprover"):
        return role_val == "deanpd" or role_name == "deanpd"
    if target in ("adpd", "associatedeanpd"):
        return role_val == "adpd" or role_name == "associatedeanpd" or role_group == "verifiergeneral"

    # Exact Apex matching: Director and Registrar share group_key='apex_approver' and must never cross-match.
    if target == "director":
        return role_val == "director" or role_name == "director"
    if target == "registrar":
        return role_val == "registrar" or role_name == "registrar"
    if target == "apexapprover":
        return role_val == "director" or role_name == "director"

    if target == "hod":
        return role_val == "hod" or role_group == "hod"
    if target == "superintendent":
        return role_val == "superintendent" or role_name == "superintendent"
    if target in ("dealingassistant", "da"):
        return role_val == "dealingassistant" or role_group == "verifierda"
    if target in ("ia", "internalauditor"):
        return role_val == "ia" or role_name == "internalauditor" or role_group == "internalaudit"

    return target in {role_group, role_val, role_name}


async def resolve_authority_user(
    db: AsyncSession,
    step_role: str,
    department_id: Optional[int] = None,
    nominee_id: Optional[int] = None,
) -> Optional[User]:
    """Resolve one configured authority, never a caller-selected approver."""
    if nominee_id:
        return await db.get(User, nominee_id)
    query = (
        select(User)
        .options(selectinload(User.role))
        .join(RoleManager, User.role_id == RoleManager.id)
        .where(User.is_active.is_(True), User.is_approved.is_(True))
    )
    if _norm(step_role) == "hod":
        if department_id is None:
            return None
        query = query.where(User.department_id == department_id)
    result = await db.execute(query.order_by(User.id))
    target_norm = _norm(step_role)
    matches = [candidate for candidate in result.scalars().all() if _role_matches(candidate.role, step_role)]
    if not matches:
        return None
    # Prefer user whose designation matches the requested role (e.g., Dean P&D over Dean P&D (Budget)).
    preferred_norm = "deanpd" if target_norm in ("dean", "deanpd", "deanapprover") else target_norm
    for candidate in matches:
        if _norm(candidate.designation) == preferred_norm:
            return candidate
    return matches[0]


def assigned_user_may_act(user: User, assigned_authority_id: Optional[int], step_role: str, department_id: Optional[int]) -> bool:
    """Exact assignment check; legacy rows remain protected by role + department."""
    if assigned_authority_id is not None:
        return user.id == assigned_authority_id
    if _norm(step_role) == "hod":
        return user.department_id == department_id and _role_matches(user.role, step_role)
    return _role_matches(user.role, step_role)
