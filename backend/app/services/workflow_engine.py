"""Unified System-Wide Dynamic Workflow Engine.

Single source of truth for:
1. Resolving Admin-configured workflows (AdministrativeApprovalWorkflow & WorkFlowHierarchy)
   with strict specificity ranking, Global Default fallback only when permitted,
   no cross-scope merging, and explicit WorkflowConfigurationError on missing/ambiguous config.
2. Evaluating step skip_condition securely via safe_eval against actual request context.
3. Resolving exact assigned authorities (HOD by department, Deans/Registrar by FundOwnership
   or authority_key, exact role_value / user_id) without cross-department or cross-fund leakage.
4. Snapshotting & versioning workflows on new submissions.
5. Auditing existing pending files (dry-run reconciliation report) without mutating historical records.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.administrative_approval import (
    AdministrativeApproval,
    AdministrativeApprovalHistory,
    AdministrativeApprovalWorkflow,
)
from app.models.budget import BudgetMaster, FundOwnership, PhaseManager, PurchaseCategory, ProcurementManager, SourceOfFund
from app.models.purchase_request import (
    PurchaseRequest,
    PurchaseRequestFlow,
    PurchaseRequestHistory,
    PurchaseRequestItem,
    RequestStatus,
    WorkFlowHierarchy,
)
from app.models.user import RoleManager, User
from app.models.workflow_config import ModuleWorkflowStep, WorkflowConfigAudit
from app.services.evaluator import safe_eval
from app.services.fund_ownership import authority_key as user_authority_key, _canonical_fund
from app.services.institutional_rules import (
    canonicalize_procurement_mode,
    resolve_fund_authority,
)


class WorkflowConfigurationError(ValueError):
    """Raised when a required workflow configuration is missing or ambiguous."""


@dataclass
class ResolvedWorkflowStep:
    step_order: int
    role_id: Optional[int] = None
    role_value: Optional[str] = None
    role_name: Optional[str] = None
    user_group: Optional[str] = None
    user_type: Optional[str] = None
    user_id: Optional[int] = None
    skip_condition: Optional[str] = None
    condition_field: Optional[str] = None
    condition_operator: Optional[str] = None
    condition_value: Optional[int] = None
    committee_size: Optional[int] = None
    is_enabled: bool = True
    is_skipped: bool = False
    assigned_authority_id: Optional[int] = None
    assigned_authority_name: Optional[str] = None
    authority_key: Optional[str] = None
    source_scope: Optional[str] = None
    action_config: Optional[Dict[str, Any]] = None
    is_apex: bool = False
    available_actions: List[str] = field(default_factory=list)

    def display_label(self) -> str:
        return self.role_name or self.user_group or self.role_value or self.user_type or f"Step {self.step_order}"

    def to_snapshot_dict(self) -> Dict[str, Any]:
        return {
            "step_order": self.step_order,
            "role_id": self.role_id,
            "role_value": self.role_value,
            "role_name": self.role_name,
            "user_group": self.user_group,
            "user_type": self.user_type,
            "user_id": self.user_id,
            "skip_condition": self.skip_condition,
            "condition_field": self.condition_field,
            "condition_operator": self.condition_operator,
            "condition_value": self.condition_value,
            "committee_size": self.committee_size,
            "is_enabled": self.is_enabled,
            "is_skipped": self.is_skipped,
            "assigned_authority_id": self.assigned_authority_id,
            "assigned_authority_name": self.assigned_authority_name,
            "authority_key": self.authority_key,
            "source_scope": self.source_scope,
            "action_config": self.action_config,
            "is_apex": self.is_apex,
            "available_actions": list(self.available_actions or []),
        }

    @classmethod
    def from_snapshot_dict(cls, data: Dict[str, Any]) -> "ResolvedWorkflowStep":
        return cls(
            step_order=int(data["step_order"]),
            role_id=data.get("role_id"),
            role_value=data.get("role_value"),
            role_name=data.get("role_name"),
            user_group=data.get("user_group"),
            user_type=data.get("user_type"),
            user_id=data.get("user_id"),
            skip_condition=data.get("skip_condition"),
            condition_field=data.get("condition_field"),
            condition_operator=data.get("condition_operator"),
            condition_value=data.get("condition_value"),
            committee_size=data.get("committee_size"),
            is_enabled=bool(data.get("is_enabled", True)),
            is_skipped=bool(data.get("is_skipped", False)),
            assigned_authority_id=data.get("assigned_authority_id"),
            assigned_authority_name=data.get("assigned_authority_name"),
            authority_key=data.get("authority_key"),
            source_scope=data.get("source_scope"),
            action_config=data.get("action_config"),
            is_apex=bool(data.get("is_apex", False)),
            available_actions=list(data.get("available_actions") or []),
        )


DEFAULT_ACTION_CONFIG: Dict[str, Any] = {
    "seek_opinion_enabled": True,
    "allow_previous_members": True,
    "allow_other_faculty": True,
    "opinion_recipient_mode": "multiple",
    "opinion_response_policy": "optional",
    "opinion_min_required": 1,
    "opinion_attachments_enabled": True,
    "return_enabled": True,
    "return_scope": "any_previous",
    "resubmission_policy": "reapprove_workflow",
    "editable_fields_after_return": [
        "item_description",
        "quantity",
        "unit_cost",
        "gst_rate",
        "justification",
        "attachments",
    ],
    "material_change_reapproval": True,
}

NON_APPROVAL_AA_ROLES = {
    "FACULTY",
    "PI",
    "DA",
    "NOMINEE",
    "TECHNICAL_EXPERT",
    "TECH_EXPERT",
    "TC_MEMBER",
    "TECHNICAL_COMMITTEE",
    "INFO",
    "INFORMATIONAL",
}


def normalize_action_config(cfg: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    merged = dict(DEFAULT_ACTION_CONFIG)
    if isinstance(cfg, dict):
        for k, v in cfg.items():
            if v is not None:
                merged[k] = v
    return merged


def is_aa_approval_step(step: ResolvedWorkflowStep) -> bool:
    if not step.is_enabled or step.is_skipped:
        return False
    cfg = step.action_config or {}
    if cfg.get("submission_only") or cfg.get("informational_only") or cfg.get("nomination_only"):
        return False
    role_token = (step.role_value or step.user_group or "").strip().upper()
    if role_token in NON_APPROVAL_AA_ROLES:
        return False
    return True


def annotate_aa_steps_apex_and_actions(steps: List[ResolvedWorkflowStep]) -> Optional[ResolvedWorkflowStep]:
    """Identify the file-wise dynamic Apex step and assign backend-driven available_actions."""
    approval_indices = [idx for idx, s in enumerate(steps) if is_aa_approval_step(s)]
    apex_idx = approval_indices[-1] if approval_indices else None

    for idx, step in enumerate(steps):
        cfg = normalize_action_config(step.action_config)
        step.action_config = cfg
        role_token = (step.role_value or step.user_group or "").strip().upper()

        if not step.is_enabled or step.is_skipped:
            step.is_apex = False
            step.available_actions = []
            continue

        if role_token in {"FACULTY", "PI", "DA"} or cfg.get("submission_only"):
            step.is_apex = False
            step.available_actions = ["submit", "resubmit"]
            continue

        if not is_aa_approval_step(step):
            step.is_apex = False
            step.available_actions = []
            continue

        is_apex = idx == apex_idx
        step.is_apex = is_apex
        if is_apex:
            actions = ["approve", "reject"]
        else:
            actions = ["recommend_and_forward"]
        if cfg.get("seek_opinion_enabled", True):
            actions.append("seek_opinion")
        if cfg.get("return_enabled", True):
            actions.append("return")
        step.available_actions = actions

    return steps[apex_idx] if apex_idx is not None else None


def derive_purchase_type(
    budget_file: Optional[BudgetMaster] = None,
    form_details: Optional[dict] = None,
    explicit_purchase_type: Optional[str] = None,
) -> str:
    """Derive 'research' or 'others' from explicit type, form_details, or budget_file."""
    if explicit_purchase_type:
        pt = explicit_purchase_type.strip().lower()
        if pt in ("research", "others"):
            return pt
    fd = form_details or {}
    fd_pt = (fd.get("purchase_type") or "").strip().lower()
    if fd_pt in ("research", "others"):
        return fd_pt
    nat = (fd.get("nature_of_requirement") or "").strip().lower()
    if "research" in nat:
        return "research"
    if budget_file:
        sof_upper = (budget_file.source_of_fund or "").upper()
        if "R&C" in sof_upper or "RESEARCH" in sof_upper or (budget_file.project_code and budget_file.project_code.strip()):
            return "research"
    return "others"


async def resolve_procurement_mode(
    db: AsyncSession, mode_of_procurement: str
) -> Optional[ProcurementManager]:
    """Match mode_of_procurement strictly to a ProcurementManager row without silent fallback."""
    if not mode_of_procurement or not mode_of_procurement.strip():
        return None
    mops = (await db.execute(select(ProcurementManager).order_by(ProcurementManager.id))).scalars().all()
    raw = mode_of_procurement.strip()
    canonical = canonicalize_procurement_mode(raw)
    raw_lower = raw.lower()
    canonical_lower = canonical.lower()

    # Exact match first (raw or canonical)
    for m in mops:
        m_low = m.name.strip().lower()
        if m_low == raw_lower or m_low == canonical_lower:
            return m

    # Alias mapping for legacy strings
    alias_map = {
        "gfr 154": "direct purchase",
        "gfr 155": "lpc",
        "committee purchase": "lpc",
        "pac": "proprietary purchase",
        "gte": "global tender enquiry",
        "open tender": "cppp",
    }
    mapped = canonical_lower
    for alias, target in alias_map.items():
        if alias in raw_lower:
            mapped = target
            break

    for m in mops:
        if m.name.strip().lower() == mapped:
            return m

    # Substring match only if unique
    matches = [m for m in mops if mapped in m.name.lower() or m.name.lower() in mapped]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise WorkflowConfigurationError(
            f"Ambiguous procurement mode '{mode_of_procurement}' matched multiple entries: {[m.name for m in matches]}"
        )
    return None


async def resolve_purchase_category(
    db: AsyncSession, proc_id: Optional[int], total_cost: float
) -> Optional[PurchaseCategory]:
    """Resolve active PurchaseCategory for procurement_id and amount."""
    if proc_id is None:
        return None
    lookup_cost = max(1, math.ceil(float(total_cost or 0)))
    stmt = select(PurchaseCategory).where(
        and_(
            PurchaseCategory.procurement_id == proc_id,
            PurchaseCategory.min_amount <= lookup_cost,
            PurchaseCategory.max_amount >= lookup_cost,
            PurchaseCategory.is_active == True,
        )
    ).order_by(PurchaseCategory.id)
    cats = (await db.execute(stmt)).scalars().all()
    if len(cats) > 1:
        # Pick narrowest range if overlapping; if identical, raise ambiguity
        narrowest = min(cats, key=lambda c: (c.max_amount - c.min_amount, c.id))
        ties = [c for c in cats if (c.max_amount - c.min_amount) == (narrowest.max_amount - narrowest.min_amount)]
        if len(ties) > 1:
            raise WorkflowConfigurationError(
                f"Ambiguous PurchaseCategory for procurement_id={proc_id}, amount={lookup_cost}: {[c.title for c in ties]}"
            )
        return narrowest
    return cats[0] if cats else None


async def resolve_source_of_fund_id(
    db: AsyncSession, source_of_fund_name: Optional[str]
) -> Optional[int]:
    """Resolve SourceOfFund.id from a budget's source_of_fund string."""
    if not source_of_fund_name or not source_of_fund_name.strip():
        return None
    name = source_of_fund_name.strip()
    sof_id = (
        await db.execute(select(SourceOfFund.id).where(SourceOfFund.name == name))
    ).scalar_one_or_none()
    if sof_id is not None:
        return sof_id
    sof_id = (
        await db.execute(
            select(SourceOfFund.id).where(SourceOfFund.name.istartswith(name + " ")).limit(1)
        )
    ).scalar_one_or_none()
    return sof_id


def _scope_specificity_rank(
    key: Tuple[Optional[int], Optional[int], Optional[str], Optional[int]],
    proc_id: Optional[int],
    cat_id: Optional[int],
    purchase_type: Optional[str],
    sof_id: Optional[int],
) -> Optional[Tuple[int, int, int, int]]:
    """Return comparability tuple for how specific a scope key (proc, cat, ptype, sof) is.

    Returns None if the key does not match the request context.
    Higher tuple = more specific.
    """
    k_proc, k_cat, k_ptype, k_sof = key
    if k_proc is not None and k_proc != proc_id:
        return None
    if k_cat is not None and k_cat != cat_id:
        return None
    if k_ptype is not None and k_ptype.lower() != (purchase_type or "").lower():
        return None
    if k_sof is not None and k_sof != sof_id:
        return None

    return (
        1 if k_sof is not None else 0,
        1 if k_cat is not None else 0,
        1 if k_proc is not None else 0,
        1 if k_ptype is not None else 0,
    )


def _select_winning_scope(
    rows: List[Any],
    proc_id: Optional[int],
    cat_id: Optional[int],
    purchase_type: Optional[str],
    sof_id: Optional[int],
    allow_global_default: bool = True,
) -> Tuple[Optional[Tuple[Optional[int], Optional[int], Optional[str], Optional[int]]], List[Any]]:
    """Select the single most specific matching scope without merging across scopes."""
    by_key: Dict[Tuple[Optional[int], Optional[int], Optional[str], Optional[int]], List[Any]] = {}
    for row in rows:
        key = (
            getattr(row, "procurement_id", None),
            getattr(row, "category_id", None),
            getattr(row, "purchase_type", None).lower() if getattr(row, "purchase_type", None) else None,
            getattr(row, "source_of_fund_id", None),
        )
        by_key.setdefault(key, []).append(row)

    ranked: List[Tuple[Tuple[int, int, int, int], Tuple, List[Any]]] = []
    for key, key_rows in by_key.items():
        if key == (None, None, None, None) and not allow_global_default:
            continue
        rank = _scope_specificity_rank(key, proc_id, cat_id, purchase_type, sof_id)
        if rank is not None:
            ranked.append((rank, key, key_rows))

    if not ranked:
        return None, []

    ranked.sort(key=lambda item: item[0], reverse=True)
    top_rank = ranked[0][0]
    tied = [item for item in ranked if item[0] == top_rank]
    if len(tied) > 1:
        raise WorkflowConfigurationError(
            f"Ambiguous workflow configurations at specificity {top_rank}: {[t[1] for t in tied]}"
        )
    return tied[0][1], tied[0][2]


def _evaluate_skip_condition(skip_condition: Optional[str], context: Dict[str, Any]) -> bool:
    """Safely evaluate skip_condition; fail-secure (do not skip) on runtime error."""
    if not skip_condition or not skip_condition.strip():
        return False
    try:
        return bool(safe_eval(skip_condition, context))
    except Exception:
        return False


async def resolve_fund_authority_key(
    db: AsyncSession,
    source_of_fund_id: Optional[int],
    source_of_fund_name: Optional[str],
    department_id: Optional[int] = None,
    department_name: Optional[str] = None,
    nature_of_requirement: Optional[str] = None,
    project_code: Optional[str] = None,
    for_aa: bool = True,
) -> Optional[str]:
    """Resolve authoritative fund owner key (e.g. 'dean_rc', 'dean_sw', 'dean_pd', 'dean_budget', 'registrar').

    1. Checks Admin-configured `FundOwnership` rows in DB first (department-specific then global).
    2. Falls back to `institutional_rules.resolve_fund_authority` only if no `FundOwnership` rows exist for this SoF.
    """
    if source_of_fund_id is not None:
        fo_rows = (
            await db.execute(
                select(FundOwnership).where(
                    FundOwnership.source_of_fund_id == source_of_fund_id,
                    FundOwnership.is_active == True,
                )
            )
        ).scalars().all()
        if fo_rows:
            # Prefer department-specific match, then global (department_id IS NULL)
            dept_matches = [r for r in fo_rows if department_id is not None and r.department_id == department_id]
            global_matches = [r for r in fo_rows if r.department_id is None]
            candidates = dept_matches or global_matches
            if for_aa:
                aa_auths = [r for r in candidates if r.is_aa_authority]
                if aa_auths:
                    return aa_auths[0].authority_key
            alloc_auths = [r for r in candidates if r.can_allocate]
            if alloc_auths:
                return alloc_auths[0].authority_key
            return candidates[0].authority_key

    # Fallback to institutional fund authority rules if FundOwnership table has no rows for this SoF
    if source_of_fund_name or nature_of_requirement or project_code:
        try:
            res = resolve_fund_authority(
                source_of_fund=source_of_fund_name,
                purchase_type=None,
                nature_of_requirement=nature_of_requirement,
                department_name=department_name,
                project_code=project_code,
            )
            role_map = {
                "Dean R&C": "dean_rc",
                "Dean SW": "dean_sw",
                "Dean P&D": "dean_pd",
                "Registrar": "registrar",
            }
            if res.middle_approver_role in role_map:
                return role_map[res.middle_approver_role]
        except Exception:
            pass
    return None


async def resolve_user_for_authority_key(
    db: AsyncSession, auth_key: str, department_id: Optional[int] = None
) -> Optional[User]:
    """Resolve the active approved User matching an exact authority_key."""
    users = (
        await db.execute(
            select(User)
            .options(selectinload(User.role))
            .where(User.is_active == True, User.is_approved == True)
            .order_by(User.id)
        )
    ).scalars().all()

    key_norm = (auth_key or "").strip().lower()
    if key_norm == "hod" and department_id is not None:
        for u in users:
            if u.department_id == department_id and u.role and (u.role.value == "hod" or u.role.group_key == "hod"):
                return u
        return None

    for u in users:
        if user_authority_key(u) == key_norm:
            return u

    # Fallback: match by exact role.value
    for u in users:
        if u.role and u.role.value.lower() == key_norm:
            return u
    return None


async def resolve_step_assigned_user(
    db: AsyncSession,
    step: ResolvedWorkflowStep,
    department_id: Optional[int] = None,
    source_of_fund_id: Optional[int] = None,
    source_of_fund_name: Optional[str] = None,
    department_name: Optional[str] = None,
    nature_of_requirement: Optional[str] = None,
    project_code: Optional[str] = None,
    initiator_id: Optional[int] = None,
) -> Optional[User]:
    """Resolve the exact User responsible for a workflow step without cross-dept/cross-fund leakage."""
    if step.user_id:
        u = (
            await db.execute(
                select(User).options(selectinload(User.role)).where(User.id == step.user_id, User.is_active == True)
            )
        ).scalar_one_or_none()
        if u:
            return u

    if step.user_type == "purchase_initiator" and initiator_id:
        return (
            await db.execute(select(User).options(selectinload(User.role)).where(User.id == initiator_id))
        ).scalar_one_or_none()

    role_val = (step.role_value or "").strip().lower()
    group_val = (step.user_group or "").strip().lower()

    # HOD must strictly belong to the request's department
    if role_val == "hod" or group_val == "hod":
        if department_id is None:
            return None
        return (
            await db.execute(
                select(User)
                .options(selectinload(User.role))
                .join(RoleManager, User.role_id == RoleManager.id)
                .where(
                    User.is_active == True,
                    User.is_approved == True,
                    User.department_id == department_id,
                    or_(RoleManager.value == "hod", RoleManager.group_key == "hod"),
                )
                .order_by(User.id)
                .limit(1)
            )
        ).scalar_one_or_none()

    # Dean step: resolve exact Dean via FundOwnership / fund authority
    if role_val == "dean_pd" or group_val in ("dean", "dean_approver", "dean_pd"):
        auth_key = await resolve_fund_authority_key(
            db,
            source_of_fund_id=source_of_fund_id,
            source_of_fund_name=source_of_fund_name,
            department_id=department_id,
            department_name=department_name,
            nature_of_requirement=nature_of_requirement,
            project_code=project_code,
            for_aa=True,
        )
        if auth_key:
            dean_user = await resolve_user_for_authority_key(db, auth_key, department_id=department_id)
            if dean_user:
                return dean_user
        # Default to Dean P&D (not Dean Budget) if no fund-specific Dean matched
        return await resolve_user_for_authority_key(db, "dean_pd", department_id=department_id)

    # Exact role_id match (distinguishes registrar vs director even though both share apex_approver group)
    if step.role_id:
        return (
            await db.execute(
                select(User)
                .options(selectinload(User.role))
                .where(User.role_id == step.role_id, User.is_active == True, User.is_approved == True)
                .order_by(User.id)
                .limit(1)
            )
        ).scalar_one_or_none()

    # Group/alias match fallback
    from app.services.authority_assignment import resolve_authority_user
    target = step.role_value or step.user_group
    if target:
        return await resolve_authority_user(db, target, department_id=department_id)
    return None


async def resolve_aa_workflow_from_db(
    db: AsyncSession,
    *,
    total_cost: float,
    mode_of_procurement: str,
    budget_file: Optional[BudgetMaster] = None,
    form_details: Optional[dict] = None,
    department_id: Optional[int] = None,
    department_name: Optional[str] = None,
    aa_obj: Optional[Any] = None,
    allow_global_default: bool = True,
) -> Tuple[List[ResolvedWorkflowStep], Dict[str, Any]]:
    """Resolve Administrative Approval workflow strictly from Admin Settings (`AdministrativeApprovalWorkflow`).

    Returns (active_steps, metadata_dict).
    Raises WorkflowConfigurationError when configuration is missing or ambiguous.
    """
    mop = await resolve_procurement_mode(db, mode_of_procurement)
    if mop is None:
        raise WorkflowConfigurationError(
            f"Procurement method '{mode_of_procurement}' is not configured in Admin Settings."
        )
    cat = await resolve_purchase_category(db, mop.id, total_cost)
    if cat is None:
        raise WorkflowConfigurationError(
            f"No active Purchase Category configured for '{mop.name}' and amount Rs. {total_cost:,.2f}."
        )

    purchase_type = derive_purchase_type(budget_file=budget_file, form_details=form_details)
    sof_name = budget_file.source_of_fund if budget_file else None
    sof_id = await resolve_source_of_fund_id(db, sof_name)

    all_rows = (
        await db.execute(
            select(AdministrativeApprovalWorkflow)
            .options(selectinload(AdministrativeApprovalWorkflow.role))
            .order_by(AdministrativeApprovalWorkflow.step_order, AdministrativeApprovalWorkflow.id)
        )
    ).scalars().all()

    winning_key, scope_rows = _select_winning_scope(
        all_rows,
        proc_id=mop.id,
        cat_id=cat.id,
        purchase_type=purchase_type,
        sof_id=sof_id,
        allow_global_default=allow_global_default,
    )
    if not scope_rows:
        raise WorkflowConfigurationError(
            f"No Administrative Approval workflow configured for procurement='{mop.name}', "
            f"category='{cat.title}', purchase_type='{purchase_type}', source_of_fund='{sof_name or 'Any'}'."
        )

    enabled_rows = [r for r in scope_rows if r.is_enabled]
    if not enabled_rows:
        raise WorkflowConfigurationError(
            f"All Administrative Approval workflow steps are disabled for scope {winning_key}."
        )

    # Detect duplicate step_order within the winning scope
    seen_orders: Dict[int, AdministrativeApprovalWorkflow] = {}
    for r in enabled_rows:
        if r.step_order in seen_orders:
            raise WorkflowConfigurationError(
                f"Ambiguous AA workflow in scope {winning_key}: duplicate enabled step_order={r.step_order}."
            )
        seen_orders[r.step_order] = r

    enabled_rows.sort(key=lambda r: r.step_order)

    # Build evaluation context for skip_condition
    eval_obj = aa_obj or type(
        "_AAContext",
        (),
        {
            "total_cost": total_cost,
            "amount": total_cost,
            "mode_of_procurement": mop.name,
            "purchase_type": purchase_type,
            "form_details": form_details or {},
            "source_of_fund": sof_name,
        },
    )()
    eval_ctx = {"aa": eval_obj, "pr": eval_obj, "total_cost": total_cost, "amount": total_cost}

    scope_label = f"proc={winning_key[0]},cat={winning_key[1]},type={winning_key[2]},sof={winning_key[3]}"
    resolved_steps: List[ResolvedWorkflowStep] = []
    for row in enabled_rows:
        is_skipped = _evaluate_skip_condition(row.skip_condition, eval_ctx)
        step = ResolvedWorkflowStep(
            step_order=row.step_order,
            role_id=row.role_id,
            role_value=row.role.value if row.role else None,
            role_name=row.role.name if row.role else None,
            user_group=row.user_group or (row.role.name if row.role else None),
            skip_condition=row.skip_condition,
            is_enabled=row.is_enabled,
            is_skipped=is_skipped,
            source_scope=scope_label,
            action_config=normalize_action_config(getattr(row, "action_config", None)),
        )
        if not is_skipped:
            assigned_user = await resolve_step_assigned_user(
                db,
                step,
                department_id=department_id,
                source_of_fund_id=sof_id,
                source_of_fund_name=sof_name,
                department_name=department_name,
                nature_of_requirement=(form_details or {}).get("nature_of_requirement"),
                project_code=budget_file.project_code if budget_file else None,
            )
            if assigned_user:
                step.assigned_authority_id = assigned_user.id
                step.assigned_authority_name = assigned_user.name
                step.authority_key = user_authority_key(assigned_user)
        resolved_steps.append(step)

    active_steps = [s for s in resolved_steps if not s.is_skipped]
    if not active_steps:
        raise WorkflowConfigurationError(
            f"All enabled AA workflow steps were skipped by skip_condition for scope {winning_key}."
        )

    apex_step = annotate_aa_steps_apex_and_actions(resolved_steps)
    if apex_step is None:
        raise WorkflowConfigurationError(
            f"No valid Administrative Approval authority exists in resolved workflow for scope {winning_key}."
        )

    latest_version = (
        await db.execute(
            select(WorkflowConfigAudit.version)
            .where(
                and_(
                    WorkflowConfigAudit.workflow_type == "aa",
                    WorkflowConfigAudit.module_key == "administrative_approval",
                )
            )
            .order_by(WorkflowConfigAudit.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none() or 1

    meta = {
        "procurement_id": mop.id,
        "procurement_name": mop.name,
        "category_id": cat.id,
        "category_title": cat.title,
        "purchase_type": purchase_type,
        "source_of_fund_id": sof_id,
        "source_of_fund": sof_name,
        "winning_scope": scope_label,
        "rule_id": scope_label,
        "version": int(latest_version),
        "apex_step_order": apex_step.step_order,
        "apex_role": apex_step.role_value or apex_step.user_group,
        "apex_user_group": apex_step.user_group,
        "apex_authority_name": apex_step.assigned_authority_name,
        "resolved_at": datetime.now(timezone.utc).isoformat(),
    }
    return resolved_steps, meta


async def resolve_pr_phase_steps_from_db(
    db: AsyncSession,
    pr: PurchaseRequest,
    phase_id: int,
    allow_global_default: bool = True,
) -> List[ResolvedWorkflowStep]:
    """Resolve WorkFlowHierarchy steps for a PR & phase using specificity ranking and no scope merging."""
    sof_name = None
    dept_id = None
    dept_name = None
    project_code = None

    item = (
        await db.execute(
            select(PurchaseRequestItem).where(PurchaseRequestItem.purchase_request_id == pr.id).limit(1)
        )
    ).scalar_one_or_none()
    if item and item.budget_file_id:
        bm = (
            await db.execute(
                select(BudgetMaster).options(selectinload(BudgetMaster.department)).where(BudgetMaster.id == item.budget_file_id)
            )
        ).scalar_one_or_none()
        if bm:
            sof_name = bm.source_of_fund
            dept_id = bm.department_id
            dept_name = bm.department.name if bm.department else None
            project_code = bm.project_code

    if dept_id is None and pr.initiator_id:
        init_user = (
            await db.execute(select(User).options(selectinload(User.department)).where(User.id == pr.initiator_id))
        ).scalar_one_or_none()
        if init_user:
            dept_id = init_user.department_id
            dept_name = init_user.department.name if init_user.department else None

    sof_id = await resolve_source_of_fund_id(db, sof_name)

    all_rows = (
        await db.execute(
            select(WorkFlowHierarchy)
            .options(selectinload(WorkFlowHierarchy.role), selectinload(WorkFlowHierarchy.user))
            .where(WorkFlowHierarchy.phase_id == phase_id)
            .order_by(WorkFlowHierarchy.step_order, WorkFlowHierarchy.id)
        )
    ).scalars().all()

    winning_key, scope_rows = _select_winning_scope(
        all_rows,
        proc_id=pr.procurement_id,
        cat_id=pr.category_id,
        purchase_type=pr.purchase_type,
        sof_id=sof_id,
        allow_global_default=allow_global_default,
    )
    if not scope_rows:
        return []

    enabled_rows = [r for r in scope_rows if r.is_enabled]
    seen_orders: Dict[int, WorkFlowHierarchy] = {}
    for r in enabled_rows:
        if r.step_order in seen_orders:
            raise WorkflowConfigurationError(
                f"Ambiguous PR workflow in phase {phase_id}, scope {winning_key}: duplicate step_order={r.step_order}."
            )
        seen_orders[r.step_order] = r

    enabled_rows.sort(key=lambda r: r.step_order)
    eval_ctx = {"pr": pr, "amount": pr.amount}
    scope_label = f"phase={phase_id},proc={winning_key[0]},cat={winning_key[1]},type={winning_key[2]},sof={winning_key[3]}"

    steps: List[ResolvedWorkflowStep] = []
    for row in enabled_rows:
        is_skipped = _evaluate_skip_condition(row.skip_condition, eval_ctx)
        step = ResolvedWorkflowStep(
            step_order=row.step_order,
            role_id=row.role_id,
            role_value=row.role.value if row.role else None,
            role_name=row.role.name if row.role else None,
            user_group=row.user_group,
            user_type=row.user_type,
            user_id=row.user_id,
            skip_condition=row.skip_condition,
            condition_field=row.condition_field,
            condition_operator=row.condition_operator,
            condition_value=row.condition_value,
            committee_size=row.committee_size,
            is_enabled=row.is_enabled,
            is_skipped=is_skipped,
            source_scope=scope_label,
        )
        if not is_skipped:
            assigned_user = await resolve_step_assigned_user(
                db,
                step,
                department_id=dept_id,
                source_of_fund_id=sof_id,
                source_of_fund_name=sof_name,
                department_name=dept_name,
                project_code=project_code,
                initiator_id=pr.initiator_id,
            )
            if assigned_user:
                step.assigned_authority_id = assigned_user.id
                step.assigned_authority_name = assigned_user.name
                step.authority_key = user_authority_key(assigned_user)
        steps.append(step)
    return steps


async def audit_pending_workflows(db: AsyncSession) -> List[Dict[str, Any]]:
    """Dry-run audit of all existing pending files across AA and PR modules.

    Never mutates historical records. Returns structured mismatch report rows.
    """
    mismatches: List[Dict[str, Any]] = []

    # 1. Audit pending Administrative Approvals
    aa_rows = (
        await db.execute(
            select(AdministrativeApproval)
            .options(
                selectinload(AdministrativeApproval.pi).selectinload(User.department),
                selectinload(AdministrativeApproval.budget_file).selectinload(BudgetMaster.department),
                selectinload(AdministrativeApproval.assigned_authority),
                selectinload(AdministrativeApproval.history),
            )
            .where(
                AdministrativeApproval.status.notin_(["Administrative Approval Granted", "Rejected", "Draft"])
            )
            .order_by(AdministrativeApproval.id)
        )
    ).scalars().all()

    for aa in aa_rows:
        dept_id = aa.budget_file.department_id if aa.budget_file else (aa.pi.department_id if aa.pi else None)
        dept_name = (
            aa.budget_file.department.name
            if aa.budget_file and aa.budget_file.department
            else (aa.pi.department.name if aa.pi and aa.pi.department else None)
        )
        actual_steps = [h.approver_role for h in sorted(aa.history, key=lambda x: x.acted_at or datetime.min)]
        actual_workflow_str = " -> ".join(actual_steps + ([f"[{aa.pending_with}]"] if aa.pending_with else []))

        try:
            configured_steps, _ = await resolve_aa_workflow_from_db(
                db,
                total_cost=aa.total_cost,
                mode_of_procurement=aa.mode_of_procurement,
                budget_file=aa.budget_file,
                form_details=aa.form_details,
                department_id=dept_id,
                department_name=dept_name,
                aa_obj=None,
            )
            active_steps = [s for s in configured_steps if not s.is_skipped]
            configured_str = " -> ".join(s.display_label() for s in active_steps)

            # Determine expected next step from history (after last Returned/Rejected)
            last_reset_idx = -1
            sorted_hist = sorted(aa.history, key=lambda x: x.acted_at or datetime.min)
            for idx, h in enumerate(sorted_hist):
                if h.status in ("Returned", "Rejected"):
                    last_reset_idx = idx
            valid_hist = sorted_hist[last_reset_idx + 1 :]
            approved_roles = {
                (h.approver_role or "").strip().lower()
                for h in valid_hist
                if h.status == "Approved"
            }

            expected_step: Optional[ResolvedWorkflowStep] = None
            for s in active_steps:
                candidates = {
                    (s.role_value or "").lower(),
                    (s.role_name or "").lower(),
                    (s.user_group or "").lower(),
                } - {""}
                if not (candidates & approved_roles):
                    expected_step = s
                    break

            if aa.status == "Returned to PI":
                expected_auth = "PI"
            elif expected_step:
                expected_auth = expected_step.display_label()
            else:
                expected_auth = "Administrative Approval Granted"

            current_auth = aa.pending_with or aa.status
            mismatch_reasons: List[str] = []
            if aa.status != "Returned to PI":
                if expected_step:
                    exp_labels = {
                        (expected_step.role_value or "").lower(),
                        (expected_step.role_name or "").lower(),
                        (expected_step.user_group or "").lower(),
                    } - {""}
                    if (aa.pending_with or "").strip().lower() not in exp_labels:
                        mismatch_reasons.append(
                            f"pending_with '{aa.pending_with}' != expected '{expected_auth}'"
                        )
                    if (
                        expected_step.assigned_authority_id
                        and aa.assigned_authority_id != expected_step.assigned_authority_id
                    ):
                        mismatch_reasons.append(
                            f"assigned_authority_id {aa.assigned_authority_id} != expected {expected_step.assigned_authority_id} ({expected_step.assigned_authority_name})"
                        )
                else:
                    mismatch_reasons.append("All configured steps already approved; status should be Granted")

            if mismatch_reasons:
                mismatches.append(
                    {
                        "file_id": f"AA-{aa.id}",
                        "record_id": aa.id,
                        "module": "Administrative Approval",
                        "current_authority": f"{current_auth} (user_id={aa.assigned_authority_id})",
                        "expected_authority": f"{expected_auth} (user_id={expected_step.assigned_authority_id if expected_step else None})",
                        "configured_workflow": configured_str,
                        "actual_workflow": actual_workflow_str,
                        "mismatch_reason": "; ".join(mismatch_reasons),
                        "proposed_correction": f"Set pending_with='{expected_auth}', assigned_authority_id={expected_step.assigned_authority_id if expected_step else None}",
                    }
                )
        except WorkflowConfigurationError as cfg_err:
            mismatches.append(
                {
                    "file_id": f"AA-{aa.id}",
                    "record_id": aa.id,
                    "module": "Administrative Approval",
                    "current_authority": f"{aa.pending_with} (user_id={aa.assigned_authority_id})",
                    "expected_authority": "CONFIGURATION_ERROR",
                    "configured_workflow": "MISSING_OR_AMBIGUOUS",
                    "actual_workflow": actual_workflow_str,
                    "mismatch_reason": str(cfg_err),
                    "proposed_correction": "Configure matching AdministrativeApprovalWorkflow in Admin Settings",
                }
            )

    # 2. Audit pending Purchase Requests
    pr_rows = (
        await db.execute(
            select(PurchaseRequest)
            .options(selectinload(PurchaseRequest.flow).selectinload(PurchaseRequestFlow.phase))
            .where(PurchaseRequest.current_status == RequestStatus.IN_PROGRESS)
            .order_by(PurchaseRequest.id)
        )
    ).scalars().all()

    for pr in pr_rows:
        if not pr.flow:
            mismatches.append(
                {
                    "file_id": pr.icr_number or f"PR-{pr.id}",
                    "record_id": pr.id,
                    "module": "Purchase Request",
                    "current_authority": "None",
                    "expected_authority": "Phase 1 Step 1",
                    "configured_workflow": "N/A",
                    "actual_workflow": "Missing PurchaseRequestFlow",
                    "mismatch_reason": "in_progress PR has no PurchaseRequestFlow row",
                    "proposed_correction": "Initialize PurchaseRequestFlow in Phase 1",
                }
            )
            continue
        try:
            phase_steps = await resolve_pr_phase_steps_from_db(db, pr, pr.flow.phase_id)
            active_steps = [s for s in phase_steps if not s.is_skipped]
            configured_str = " -> ".join(s.display_label() for s in active_steps)
            step_orders = {s.step_order: s for s in active_steps}
            if pr.flow.step_order not in step_orders:
                first_step = active_steps[0] if active_steps else None
                mismatches.append(
                    {
                        "file_id": pr.icr_number or f"PR-{pr.id}",
                        "record_id": pr.id,
                        "module": f"Purchase Request ({pr.flow.phase.phase_name if pr.flow.phase else pr.flow.phase_id})",
                        "current_authority": f"step_order={pr.flow.step_order}",
                        "expected_authority": f"step_order={first_step.step_order} ({first_step.display_label()})" if first_step else "NO_ACTIVE_STEPS",
                        "configured_workflow": configured_str or "NONE",
                        "actual_workflow": f"phase={pr.flow.phase_id}, step={pr.flow.step_order}",
                        "mismatch_reason": f"Current step_order={pr.flow.step_order} is disabled, skipped, or missing from configured phase workflow",
                        "proposed_correction": f"Realign step_order to {first_step.step_order}" if first_step else "Configure phase steps",
                    }
                )
        except WorkflowConfigurationError as cfg_err:
            mismatches.append(
                {
                    "file_id": pr.icr_number or f"PR-{pr.id}",
                    "record_id": pr.id,
                    "module": "Purchase Request",
                    "current_authority": f"phase={pr.flow.phase_id}, step={pr.flow.step_order}",
                    "expected_authority": "CONFIGURATION_ERROR",
                    "configured_workflow": "MISSING_OR_AMBIGUOUS",
                    "actual_workflow": f"phase={pr.flow.phase_id}, step={pr.flow.step_order}",
                    "mismatch_reason": str(cfg_err),
                    "proposed_correction": "Fix WorkFlowHierarchy in Admin Settings",
                }
            )

    return mismatches


async def record_workflow_config_audit(
    db: AsyncSession,
    *,
    workflow_type: str,
    action: str,
    changed_by_id: Optional[int],
    module_key: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> WorkflowConfigAudit:
    """Persist a versioned audit record for any Admin workflow/fund-ownership configuration change."""
    from sqlalchemy import func as sa_func
    max_v = (
        await db.execute(
            select(sa_func.max(WorkflowConfigAudit.version)).where(
                WorkflowConfigAudit.workflow_type == workflow_type
            )
        )
    ).scalar() or 0
    entry = WorkflowConfigAudit(
        workflow_type=workflow_type,
        module_key=module_key,
        action=action,
        changed_by_id=changed_by_id,
        details=details,
        version=int(max_v) + 1,
    )
    db.add(entry)
    return entry


async def resolve_module_workflow_from_db(
    db: AsyncSession,
    *,
    module_key: str,
    sub_type: Optional[str] = None,
    procurement_id: Optional[int] = None,
    category_id: Optional[int] = None,
    source_of_fund_id: Optional[int] = None,
    source_of_fund_name: Optional[str] = None,
    department_id: Optional[int] = None,
    department_name: Optional[str] = None,
    initiator_id: Optional[int] = None,
    context_obj: Optional[Any] = None,
    allow_global_default: bool = True,
) -> List[ResolvedWorkflowStep]:
    """Resolve Admin-configured workflow steps for any module (`supporting_approval`, `bill_passing`, `delivery_grn`, `asset_disposal`, `post_tender`).

    Uses the exact same specificity ranking, no-scope-merging, skip_condition evaluation,
    and FundOwnership/department authority resolution as AA and PR.
    """
    if source_of_fund_id is None and source_of_fund_name:
        source_of_fund_id = await resolve_source_of_fund_id(db, source_of_fund_name)

    rows = (
        await db.execute(
            select(ModuleWorkflowStep)
            .options(selectinload(ModuleWorkflowStep.role), selectinload(ModuleWorkflowStep.user))
            .where(
                ModuleWorkflowStep.module_key == module_key,
                ModuleWorkflowStep.is_published == True,
            )
            .order_by(ModuleWorkflowStep.step_order, ModuleWorkflowStep.id)
        )
    ).scalars().all()

    if not rows:
        return []

    sub_norm = (sub_type or "").strip().lower() or None
    by_key: Dict[Tuple, List[ModuleWorkflowStep]] = {}
    for r in rows:
        r_sub = (r.sub_type or "").strip().lower() or None
        if r_sub is not None and r_sub != sub_norm:
            continue
        if r.procurement_id is not None and r.procurement_id != procurement_id:
            continue
        if r.category_id is not None and r.category_id != category_id:
            continue
        if r.source_of_fund_id is not None and r.source_of_fund_id != source_of_fund_id:
            continue
        if r.department_id is not None and r.department_id != department_id:
            continue
        key = (r_sub, r.procurement_id, r.category_id, r.source_of_fund_id, r.department_id)
        if key == (None, None, None, None, None) and not allow_global_default:
            continue
        by_key.setdefault(key, []).append(r)

    if not by_key:
        return []

    def _rank(k: Tuple) -> Tuple[int, int, int, int, int]:
        return (
            1 if k[4] is not None else 0,  # department_id
            1 if k[3] is not None else 0,  # source_of_fund_id
            1 if k[2] is not None else 0,  # category_id
            1 if k[1] is not None else 0,  # procurement_id
            1 if k[0] is not None else 0,  # sub_type
        )

    ranked = sorted(by_key.items(), key=lambda kv: _rank(kv[0]), reverse=True)
    top_rank = _rank(ranked[0][0])
    tied = [kv for kv in ranked if _rank(kv[0]) == top_rank]
    if len(tied) > 1:
        raise WorkflowConfigurationError(
            f"Ambiguous module workflow for '{module_key}' at specificity {top_rank}: {[t[0] for t in tied]}"
        )

    winning_key, scope_rows = tied[0]
    enabled_rows = [r for r in scope_rows if r.is_enabled]
    if not enabled_rows:
        raise WorkflowConfigurationError(
            f"All workflow steps are disabled for module '{module_key}' scope {winning_key}."
        )

    seen_orders: Dict[int, ModuleWorkflowStep] = {}
    for r in enabled_rows:
        if r.step_order in seen_orders:
            raise WorkflowConfigurationError(
                f"Ambiguous module workflow for '{module_key}' scope {winning_key}: duplicate step_order={r.step_order}."
            )
        seen_orders[r.step_order] = r

    enabled_rows.sort(key=lambda r: r.step_order)
    eval_ctx = {
        "obj": context_obj,
        "aa": context_obj,
        "pr": context_obj,
        "sa": context_obj,
        "amount": getattr(context_obj, "amount", getattr(context_obj, "total_cost", 0)) if context_obj else 0,
    }
    scope_label = f"module={module_key},sub={winning_key[0]},proc={winning_key[1]},cat={winning_key[2]},sof={winning_key[3]},dept={winning_key[4]}"

    resolved: List[ResolvedWorkflowStep] = []
    for r in enabled_rows:
        is_skipped = _evaluate_skip_condition(r.skip_condition, eval_ctx)
        step = ResolvedWorkflowStep(
            step_order=r.step_order,
            role_id=r.role_id,
            role_value=r.role.value if r.role else None,
            role_name=r.role.name if r.role else None,
            user_group=r.user_group or (r.role.name if r.role else None),
            user_id=r.user_id,
            skip_condition=r.skip_condition,
            is_enabled=r.is_enabled,
            is_skipped=is_skipped,
            source_scope=scope_label,
        )
        if not is_skipped:
            assigned_user = await resolve_step_assigned_user(
                db,
                step,
                department_id=department_id,
                source_of_fund_id=source_of_fund_id,
                source_of_fund_name=source_of_fund_name,
                department_name=department_name,
                initiator_id=initiator_id,
            )
            if assigned_user:
                step.assigned_authority_id = assigned_user.id
                step.assigned_authority_name = assigned_user.name
                step.authority_key = user_authority_key(assigned_user)
        resolved.append(step)
    return resolved

