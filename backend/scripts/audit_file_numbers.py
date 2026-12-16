"""Read-only audit tool for NPFS budget file numbers and downstream references (schema-agnostic)."""
from __future__ import annotations

import asyncio
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import AsyncSessionLocal
from app.services.file_number_service import normalize_fund_token


STANDARD_PERM_RE = re.compile(r"^NITT/(?:F\.NO\.|R)\d{4}/([A-Z0-9&-]+)/([^/]+)/([A-Z0-9_-]+)$")
_SYNTH_PREFIXES = ("nitt/qa", "nitt/f.no.e2e-", "test-file-scoping")
_SYNTH_CONTAINS = ("cutoff", "routetest", "conc po", "concurrent ", "matrix_sof_ovr", "ene-bneffn")


def _is_synth(file_no: str, sof: str) -> bool:
    low = (file_no or "").strip().lower()
    sof_low = (sof or "").strip().lower()
    return (
        any(low.startswith(p) for p in _SYNTH_PREFIXES)
        or any(t in low for t in _SYNTH_CONTAINS)
        or sof_low == "matrix_sof_ovr"
    )


async def run_audit() -> dict:
    async with AsyncSessionLocal() as db:
        budgets = (
            await db.execute(
                text(
                    "SELECT b.id, b.file_no, b.source_of_fund, COALESCE(d.short_code, '') AS dept, "
                    "COALESCE(fy.label, '') AS fy, b.committed_amount, b.utilized_amount, b.is_revision "
                    "FROM budget_master b "
                    "LEFT JOIN departments d ON d.id = b.department_id "
                    "LEFT JOIN financial_years fy ON fy.id = b.financial_year_id "
                    "ORDER BY b.id"
                )
            )
        ).mappings().all()

        aa_rows = (
            await db.execute(text("SELECT id, budget_file_id, status, aa_number FROM administrative_approvals"))
        ).mappings().all()
        realloc_rows = (
            await db.execute(
                text("SELECT id, original_budget_id, reallocated_budget_id, original_file_no, revised_file_no FROM budget_reallocations")
            )
        ).mappings().all()
        pr_items = (
            await db.execute(text("SELECT budget_file_id FROM purchase_request_items WHERE budget_file_id IS NOT NULL"))
        ).scalars().all()

        aa_by_bm: dict[int, list] = defaultdict(list)
        for aa in aa_rows:
            aa_by_bm[aa["budget_file_id"]].append(aa)

        pr_count_by_bm: dict[int, int] = defaultdict(int)
        for bid in pr_items:
            pr_count_by_bm[bid] += 1

        fno_groups: dict[str, list[int]] = defaultdict(list)
        for b in budgets:
            fno_groups[(b["file_no"] or "").strip().upper()].append(b["id"])

        findings = {
            "total_budget_files": len(budgets),
            "missing_file_no": [],
            "duplicate_file_no": [],
            "incorrect_fund_code": [],
            "invalid_financial_year": [],
            "incorrect_department_code": [],
            "non_standard_format": [],
            "synthetic_qa_records": [],
            "downstream_reference_mismatches": [],
            "signed_or_approved_count": 0,
            "unsigned_draft_fix_candidates": [],
        }

        for k, ids in fno_groups.items():
            if k and len(ids) > 1:
                findings["duplicate_file_no"].append({"file_no_upper": k, "budget_ids": ids})

        bm_by_id = {b["id"]: b for b in budgets}
        for r in realloc_rows:
            orig = bm_by_id.get(r["original_budget_id"])
            rev = bm_by_id.get(r["reallocated_budget_id"])
            if orig and orig["file_no"] != r["original_file_no"]:
                findings["downstream_reference_mismatches"].append({
                    "type": "reallocation_original_mismatch",
                    "reallocation_id": r["id"],
                    "budget_id": orig["id"],
                    "budget_file_no": orig["file_no"],
                    "reallocation_original_file_no": r["original_file_no"],
                })
            if rev and rev["file_no"] != r["revised_file_no"]:
                findings["downstream_reference_mismatches"].append({
                    "type": "reallocation_revised_mismatch",
                    "reallocation_id": r["id"],
                    "budget_id": rev["id"],
                    "budget_file_no": rev["file_no"],
                    "reallocation_revised_file_no": r["revised_file_no"],
                })

        for b in budgets:
            fno = (b["file_no"] or "").strip()
            dept_code = (b["dept"] or "").strip().upper()
            fy_label = (b["fy"] or "").strip().upper()
            expected_fund_code = normalize_fund_token(b["source_of_fund"])
            linked_aas = aa_by_bm.get(b["id"], [])
            is_signed_or_approved = (
                any(aa["status"] == "Administrative Approval Granted" or aa["aa_number"] for aa in linked_aas)
                or pr_count_by_bm.get(b["id"], 0) > 0
                or (b["committed_amount"] or 0) > 0
                or (b["utilized_amount"] or 0) > 0
            )
            if is_signed_or_approved:
                findings["signed_or_approved_count"] += 1

            if not fno:
                findings["missing_file_no"].append({"id": b["id"]})
                continue

            if _is_synth(fno, b["source_of_fund"]):
                findings["synthetic_qa_records"].append({
                    "id": b["id"], "file_no": fno, "source_of_fund": b["source_of_fund"],
                })

            parts = fno.split("/")
            if len(parts) == 5:
                seg_prefix, seg_seq, seg_fund, seg_fy, seg_dept = parts
                if normalize_fund_token(seg_fund) != expected_fund_code or seg_fund.upper() != expected_fund_code:
                    findings["incorrect_fund_code"].append({
                        "id": b["id"], "file_no": fno, "source_of_fund": b["source_of_fund"],
                        "actual_seg": seg_fund, "expected_code": expected_fund_code,
                        "locked": is_signed_or_approved,
                    })
                if fy_label and seg_fy.upper() != fy_label:
                    findings["invalid_financial_year"].append({
                        "id": b["id"], "file_no": fno, "expected_fy": fy_label, "actual_fy": seg_fy,
                    })
                if dept_code and seg_dept.upper() != dept_code:
                    findings["incorrect_department_code"].append({
                        "id": b["id"], "file_no": fno, "expected_dept": dept_code, "actual_dept": seg_dept,
                    })
            if not STANDARD_PERM_RE.match(fno) and not fno.startswith("TEMP/F.NO."):
                findings["non_standard_format"].append({
                    "id": b["id"], "file_no": fno, "source_of_fund": b["source_of_fund"],
                    "locked": is_signed_or_approved,
                })
                if not is_signed_or_approved and not _is_synth(fno, b["source_of_fund"]):
                    findings["unsigned_draft_fix_candidates"].append({
                        "id": b["id"], "file_no": fno, "source_of_fund": b["source_of_fund"],
                        "expected_code": expected_fund_code, "dept": dept_code, "fy": fy_label,
                    })

        return findings


if __name__ == "__main__":
    report = asyncio.run(run_audit())
    summary = {k: (len(v) if isinstance(v, list) else v) for k, v in report.items()}
    print("SUMMARY:", json.dumps(summary, indent=2))
    print("INCORRECT_FUND_SAMPLES:", json.dumps(report["incorrect_fund_code"][:10], indent=2))
    print("SYNTHETIC_SAMPLES:", json.dumps(report["synthetic_qa_records"][:10], indent=2))
    print("NON_STD_SAMPLES:", json.dumps(report["non_standard_format"][:10], indent=2))
    print("DOWNSTREAM_MISMATCHES:", json.dumps(report["downstream_reference_mismatches"], indent=2))
