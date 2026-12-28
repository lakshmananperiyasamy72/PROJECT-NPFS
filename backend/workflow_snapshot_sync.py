"""Portable workflow snapshot export, diff, and idempotent import using stable domain keys."""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DEFAULT_SNAPSHOT_PATH = BACKEND_DIR / "workflow_snapshots" / "published_workflows.json"


def _scope_sort_key(rule: Dict[str, Any]) -> Tuple:
    sc = rule.get("scope") or {}
    cat = sc.get("category") or {}
    return (
        str(sc.get("module") or ""),
        str(sc.get("procurement_mode") or ""),
        int(cat.get("min_amount") or 0),
        int(cat.get("max_amount") or 0),
        str(cat.get("requirement_type") or ""),
        str(sc.get("purchase_type") or ""),
        str(sc.get("source_of_fund") or ""),
        str(sc.get("department") or ""),
    )


def _load_snapshot_file(snapshot_path: Path = DEFAULT_SNAPSHOT_PATH) -> Dict[str, Any]:
    if not snapshot_path.exists():
        return {"schema_version": 1, "aa_rules": []}
    with open(snapshot_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        return {"schema_version": 1, "aa_rules": []}
    data.setdefault("schema_version", 1)
    data.setdefault("aa_rules", [])
    return data


def _write_snapshot_file(data: Dict[str, Any], snapshot_path: Path = DEFAULT_SNAPSHOT_PATH) -> None:
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    data["aa_rules"] = sorted(data.get("aa_rules") or [], key=_scope_sort_key)
    with open(snapshot_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
        fh.write("\n")


async def export_aa_rule_to_snapshot(
    db,
    *,
    category_id: Optional[int],
    procurement_id: Optional[int],
    purchase_type: Optional[str],
    source_of_fund_id: Optional[int],
    version: int,
    published_by_label: str,
    published_at: Optional[datetime] = None,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
) -> Path:
    """Export the exact published AA workflow rule to the deterministic snapshot JSON using stable domain keys."""
    from sqlalchemy import and_, select
    from sqlalchemy.orm import selectinload
    from app.models.administrative_approval import AdministrativeApprovalWorkflow
    from app.models.budget import ProcurementManager, PurchaseCategory, SourceOfFund

    proc = await db.get(ProcurementManager, procurement_id) if procurement_id else None
    cat = await db.get(PurchaseCategory, category_id) if category_id else None
    sof = await db.get(SourceOfFund, source_of_fund_id) if source_of_fund_id else None

    rows = (
        await db.execute(
            select(AdministrativeApprovalWorkflow)
            .options(selectinload(AdministrativeApprovalWorkflow.role))
            .where(
                and_(
                    AdministrativeApprovalWorkflow.category_id == category_id,
                    AdministrativeApprovalWorkflow.procurement_id == procurement_id,
                    AdministrativeApprovalWorkflow.purchase_type == purchase_type,
                    AdministrativeApprovalWorkflow.source_of_fund_id == source_of_fund_id,
                )
            )
            .order_by(AdministrativeApprovalWorkflow.step_order, AdministrativeApprovalWorkflow.id)
        )
    ).scalars().all()

    rule_entry: Dict[str, Any] = {
        "scope": {
            "module": "administrative_approval",
            "procurement_mode": proc.name if proc else None,
            "category": {
                "title": cat.title,
                "min_amount": int(cat.min_amount),
                "max_amount": int(cat.max_amount),
                "min_inclusive": True,
                "max_inclusive": True,
                "requirement_type": cat.requirement_type,
            } if cat else None,
            "purchase_type": purchase_type,
            "source_of_fund": sof.name if sof else None,
            "department": None,
        },
        "version": int(version),
        "published_by": published_by_label,
        "published_at": (published_at or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "steps": [
            {
                "step_order": int(r.step_order),
                "role_value": r.role.value if r.role else None,
                "user_group": r.user_group,
                "is_enabled": bool(r.is_enabled),
                "skip_condition": r.skip_condition,
                "action_config": r.action_config,
            }
            for r in rows
        ],
    }

    data = _load_snapshot_file(snapshot_path)
    new_key = _scope_sort_key(rule_entry)
    remaining = [r for r in data.get("aa_rules", []) if _scope_sort_key(r) != new_key]
    remaining.append(rule_entry)
    data["aa_rules"] = remaining
    _write_snapshot_file(data, snapshot_path)
    return snapshot_path


async def _resolve_scope_ids(db, scope: Dict[str, Any], *, create_missing_category: bool = False) -> Tuple[Optional[int], Optional[int], Optional[str], Optional[int]]:
    from sqlalchemy import and_, select
    from app.models.budget import ProcurementManager, PurchaseCategory, SourceOfFund

    proc_name = scope.get("procurement_mode")
    proc_id: Optional[int] = None
    if proc_name:
        proc = (await db.execute(select(ProcurementManager).where(ProcurementManager.name == proc_name))).scalar_one_or_none()
        if proc:
            proc_id = proc.id

    cat_spec = scope.get("category")
    cat_id: Optional[int] = None
    if isinstance(cat_spec, dict) and proc_id is not None:
        min_amt = int(cat_spec["min_amount"])
        max_amt = int(cat_spec["max_amount"])
        req_type = cat_spec.get("requirement_type")
        candidates = (
            await db.execute(
                select(PurchaseCategory)
                .where(
                    and_(
                        PurchaseCategory.procurement_id == proc_id,
                        PurchaseCategory.min_amount == min_amt,
                        PurchaseCategory.max_amount == max_amt,
                        PurchaseCategory.requirement_type == req_type,
                    )
                )
                .order_by(PurchaseCategory.is_active.desc(), PurchaseCategory.id.desc())
            )
        ).scalars().all()
        target_title = cat_spec.get("title")
        cat = next((c for c in candidates if c.is_active and target_title and c.title == target_title), None)
        if not cat:
            cat = next((c for c in candidates if c.is_active), None) or (candidates[0] if candidates else None)
        if not cat and create_missing_category:
            cat = PurchaseCategory(
                title=cat_spec.get("title") or f"{proc_name}: Rs. {min_amt:,} to Rs. {max_amt:,}",
                procurement_id=proc_id,
                min_amount=min_amt,
                max_amount=max_amt,
                requirement_type=req_type,
                is_active=True,
            )
            db.add(cat)
            await db.flush()
        if cat:
            cat_id = cat.id

    sof_name = scope.get("source_of_fund")
    sof_id: Optional[int] = None
    if sof_name:
        sof = (await db.execute(select(SourceOfFund).where(SourceOfFund.name == sof_name))).scalar_one_or_none()
        if not sof and create_missing_category:
            sof = SourceOfFund(name=sof_name, is_active=True)
            db.add(sof)
            await db.flush()
        if sof:
            sof_id = sof.id

    return proc_id, cat_id, scope.get("purchase_type"), sof_id


def _normalize_steps(steps: List[Dict[str, Any]]) -> List[Tuple]:
    return [
        (
            int(s.get("step_order") or idx + 1),
            s.get("role_value"),
            s.get("user_group"),
            bool(s.get("is_enabled", True)),
            s.get("skip_condition") or None,
            json.dumps(s.get("action_config") or {}, sort_keys=True),
        )
        for idx, s in enumerate(sorted(steps, key=lambda x: int(x.get("step_order") or 0)))
    ]


async def compute_snapshot_diff(db, snapshot_path: Path = DEFAULT_SNAPSHOT_PATH) -> List[Dict[str, Any]]:
    """Compare bundled snapshot rules against local DB rules without mutating anything."""
    from sqlalchemy import and_, select
    from sqlalchemy.orm import selectinload
    from app.models.administrative_approval import AdministrativeApprovalWorkflow

    data = _load_snapshot_file(snapshot_path)
    diffs: List[Dict[str, Any]] = []
    for idx, rule in enumerate(data.get("aa_rules", [])):
        scope = rule.get("scope") or {}
        proc_id, cat_id, ptype, sof_id = await _resolve_scope_ids(db, scope, create_missing_category=False)
        local_rows = []
        if (scope.get("procurement_mode") is None or proc_id is not None) and (scope.get("category") is None or cat_id is not None) and (scope.get("source_of_fund") is None or sof_id is not None):
            local_rows = (
                await db.execute(
                    select(AdministrativeApprovalWorkflow)
                    .options(selectinload(AdministrativeApprovalWorkflow.role))
                    .where(
                        and_(
                            AdministrativeApprovalWorkflow.procurement_id == proc_id,
                            AdministrativeApprovalWorkflow.category_id == cat_id,
                            AdministrativeApprovalWorkflow.purchase_type == ptype,
                            AdministrativeApprovalWorkflow.source_of_fund_id == sof_id,
                        )
                    )
                    .order_by(AdministrativeApprovalWorkflow.step_order, AdministrativeApprovalWorkflow.id)
                )
            ).scalars().all()

        local_steps = [
            {
                "step_order": r.step_order,
                "role_value": r.role.value if r.role else None,
                "user_group": r.user_group,
                "is_enabled": bool(r.is_enabled),
                "skip_condition": r.skip_condition,
                "action_config": r.action_config,
            }
            for r in local_rows
        ]
        snap_steps = rule.get("steps") or []
        if not local_rows:
            status = "missing_in_db"
        elif _normalize_steps(local_steps) == _normalize_steps(snap_steps):
            status = "in_sync"
        else:
            status = "local_differs"

        diffs.append({
            "index": idx,
            "scope": scope,
            "snapshot_version": rule.get("version", 1),
            "status": status,
            "snapshot_steps": snap_steps,
            "local_steps": local_steps,
        })
    return diffs


async def import_published_snapshots(
    db,
    *,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    overwrite_existing: bool = False,
    target_indices: Optional[List[int]] = None,
    changed_by_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Import bundled published workflow snapshots into the local DB.

    - Resolves local IDs by stable domain keys.
    - Idempotent: skips rules already in sync.
    - Preserves existing client-admin rules when `overwrite_existing=False`.
    """
    from sqlalchemy import and_, func, select
    from sqlalchemy.orm import selectinload
    from app.models.administrative_approval import AdministrativeApproval, AdministrativeApprovalWorkflow
    from app.models.user import RoleManager
    from app.services.workflow_engine import record_workflow_config_audit

    data = _load_snapshot_file(snapshot_path)
    roles = {r.value: r for r in (await db.execute(select(RoleManager))).scalars().all()}

    imported: List[Dict[str, Any]] = []
    skipped_in_sync: List[int] = []
    preserved_conflicts: List[Dict[str, Any]] = []

    for idx, rule in enumerate(data.get("aa_rules", [])):
        if target_indices is not None and idx not in target_indices:
            continue
        scope = rule.get("scope") or {}
        proc_id, cat_id, ptype, sof_id = await _resolve_scope_ids(db, scope, create_missing_category=True)
        if scope.get("procurement_mode") and proc_id is None:
            preserved_conflicts.append({"index": idx, "scope": scope, "reason": f"Procurement mode '{scope.get('procurement_mode')}' not found"})
            continue

        existing_rows = (
            await db.execute(
                select(AdministrativeApprovalWorkflow)
                .options(selectinload(AdministrativeApprovalWorkflow.role))
                .where(
                    and_(
                        AdministrativeApprovalWorkflow.procurement_id == proc_id,
                        AdministrativeApprovalWorkflow.category_id == cat_id,
                        AdministrativeApprovalWorkflow.purchase_type == ptype,
                        AdministrativeApprovalWorkflow.source_of_fund_id == sof_id,
                    )
                )
                .order_by(AdministrativeApprovalWorkflow.step_order, AdministrativeApprovalWorkflow.id)
            )
        ).scalars().all()

        local_norm = _normalize_steps([
            {
                "step_order": r.step_order,
                "role_value": r.role.value if r.role else None,
                "user_group": r.user_group,
                "is_enabled": bool(r.is_enabled),
                "skip_condition": r.skip_condition,
                "action_config": r.action_config,
            }
            for r in existing_rows
        ])
        snap_steps = rule.get("steps") or []
        snap_norm = _normalize_steps(snap_steps)

        if existing_rows and local_norm == snap_norm:
            skipped_in_sync.append(idx)
            continue

        if existing_rows and not overwrite_existing:
            preserved_conflicts.append({
                "index": idx,
                "scope": scope,
                "reason": "Local DB has a different published rule (preserved by default)",
            })
            continue

        for old_row in existing_rows:
            active_count = await db.scalar(
                select(func.count(AdministrativeApproval.id)).where(
                    and_(
                        AdministrativeApproval.pending_with == old_row.user_group,
                        AdministrativeApproval.status.notin_(["Administrative Approval Granted", "Rejected", "Cancelled", "Draft"]),
                    )
                )
            ) or 0
            if active_count:
                old_row.is_enabled = False
            else:
                await db.delete(old_row)
        await db.flush()

        created_ids: List[int] = []
        for s in sorted(snap_steps, key=lambda x: int(x.get("step_order") or 0)):
            rv = s.get("role_value")
            role_obj = roles.get(rv) if rv else None
            row = AdministrativeApprovalWorkflow(
                category_id=cat_id,
                procurement_id=proc_id,
                purchase_type=ptype,
                source_of_fund_id=sof_id,
                step_order=int(s["step_order"]),
                role_id=role_obj.id if role_obj else None,
                user_group=s.get("user_group") or (role_obj.name if role_obj else "Role"),
                is_enabled=bool(s.get("is_enabled", True)),
                skip_condition=s.get("skip_condition"),
                action_config=s.get("action_config"),
            )
            db.add(row)
            await db.flush()
            created_ids.append(row.id)

        audit = await record_workflow_config_audit(
            db,
            workflow_type="aa",
            module_key="administrative_approval",
            action="import_overwrite" if existing_rows else "import",
            changed_by_id=changed_by_id,
            details={
                "snapshot_version": rule.get("version", 1),
                "scope": scope,
                "step_ids": created_ids,
            },
        )
        imported.append({"index": idx, "scope": scope, "version": audit.version, "step_ids": created_ids})

    await db.commit()

    if overwrite_existing and target_indices is None:
        from app.models.budget import ProcurementManager, PurchaseCategory

        proc_names = {
            (r.get("scope") or {}).get("procurement_mode")
            for r in data.get("aa_rules", [])
            if (r.get("scope") or {}).get("procurement_mode")
        }
        active_keys = set()
        for r in data.get("aa_rules", []):
            sc = r.get("scope") or {}
            cat_spec = sc.get("category")
            if sc.get("procurement_mode") and isinstance(cat_spec, dict):
                active_keys.add((
                    sc["procurement_mode"],
                    cat_spec.get("title"),
                    int(cat_spec["min_amount"]),
                    int(cat_spec["max_amount"]),
                    cat_spec.get("requirement_type"),
                ))
        if proc_names:
            procs = (await db.execute(select(ProcurementManager).where(ProcurementManager.name.in_(proc_names)))).scalars().all()
            proc_id_to_name = {p.id: p.name for p in procs}
            all_cats = (
                await db.execute(
                    select(PurchaseCategory)
                    .where(PurchaseCategory.procurement_id.in_(list(proc_id_to_name.keys())))
                    .order_by(PurchaseCategory.id)
                )
            ).scalars().all()
            seen_active = set()
            for c in all_cats:
                pname = proc_id_to_name.get(c.procurement_id)
                key = (pname, c.title, int(c.min_amount), int(c.max_amount), c.requirement_type)
                if key in active_keys and key not in seen_active:
                    c.is_active = True
                    seen_active.add(key)
                else:
                    c.is_active = False
            await db.commit()

    return {
        "imported_count": len(imported),
        "imported": imported,
        "skipped_in_sync": len(skipped_in_sync),
        "preserved_conflicts": preserved_conflicts,
    }


async def _cli_main() -> None:
    from app.core.database import AsyncSessionLocal
    overwrite = "--overwrite" in sys.argv
    async with AsyncSessionLocal() as db:
        res = await import_published_snapshots(db, overwrite_existing=overwrite)
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    asyncio.run(_cli_main())
