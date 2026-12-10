"""Fail-closed authority assignment for institutional approval workflows."""
from __future__ import annotations

from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import RoleManager, User


def _norm(value: Optional[str]) -> str:
    return "".join(ch for ch in (value or "").lower() if ch.isalnum())


def _role_matches(role: Optional[RoleManager], requested: str) -> bool:
    if not role:
        return False
    target = _norm(requested)
    values = {_norm(role.group_key), _norm(role.value), _norm(role.name)}
    if target in values:
        return True
    if "dean" in target:
        return "dean" in " ".join(values) and ("adpd" not in target or "adpd" in " ".join(values))
    if "director" in target or "apex" in target:
        return any("director" in value or "apex" in value for value in values)
    if target == "hod":
        return "hod" in values
    return False


async def resolve_authority_user(
    db: AsyncSession,
    step_role: str,
    department_id: Optional[int] = None,
    nominee_id: Optional[int] = None,
) -> Optional[User]:
    """Resolve one configured authority, never a caller-selected approver."""
    if nominee_id:
        return await db.get(User, nominee_id)
    query = select(User).join(RoleManager, User.role_id == RoleManager.id).where(
        User.is_active.is_(True), User.is_approved.is_(True)
    )
    if _norm(step_role) == "hod":
        if department_id is None:
            return None
        query = query.where(User.department_id == department_id)
    result = await db.execute(query.order_by(User.id))
    for candidate in result.scalars().all():
        if _role_matches(candidate.role, step_role):
            return candidate
    return None


def assigned_user_may_act(user: User, assigned_authority_id: Optional[int], step_role: str, department_id: Optional[int]) -> bool:
    """Exact assignment check; legacy rows remain protected by role + department."""
    if assigned_authority_id is not None:
        return user.id == assigned_authority_id
    if _norm(step_role) == "hod":
        return user.department_id == department_id and _role_matches(user.role, step_role)
    return _role_matches(user.role, step_role)
