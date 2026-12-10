"""
Versioned Institutional Rule Resolver for NIT Tiruchirappalli Stores & Purchase (NPFS).
Derived from Forms1.zip (Administrative Approval, Specifications, LPC, PAC, Nomination,
Single/Two-Bid Evaluation, Financial Approval, Negotiation, Cancellation, LD Waiver).

Rule Version: 2026.1
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional, List


RULE_VERSION = "2026.1"

# Canonical role names in role_managers
ROLE_FACULTY = "Faculty"
ROLE_HOD = "HOD"
ROLE_ADMIN = "Admin"
ROLE_ADPD = "Associate Dean P&D"
ROLE_DA = "Dealing Assistant"
ROLE_SP = "Superintendent"
ROLE_CONSULTANT_SP = "Consultant S&P"
ROLE_AR_SP = "Assistant Registrar"
ROLE_DR_SP = "Deputy Registrar"
ROLE_DEAN_PD = "Dean P&D"
ROLE_DEAN_RC = "Dean R&C"
ROLE_DEAN_SW = "Dean SW"
ROLE_REGISTRAR = "Registrar"
ROLE_IA = "Internal Auditor"
ROLE_DIRECTOR = "Director"

# Procurement mode canonical names
MODE_GEM = "GeM"
MODE_CPPP = "CPPP"
MODE_DIRECT = "Direct Purchase"
MODE_LPC = "LPC"
MODE_PAC = "Proprietary Purchase"
MODE_LTE = "Limited Tender"
MODE_NOMINATION = "Nomination"
MODE_GTE = "Global Tender Enquiry"

# Thresholds (INR)
THRESHOLD_1L = Decimal("100000")
THRESHOLD_2L = Decimal("200000")
THRESHOLD_2_5L = Decimal("250000")
THRESHOLD_5L = Decimal("500000")
THRESHOLD_10L = Decimal("1000000")
THRESHOLD_30L = Decimal("3000000")
THRESHOLD_60L = Decimal("6000000")
THRESHOLD_GFR154 = Decimal("25000")


class UnresolvedPolicyError(ValueError):
    """Raised when an institutional authority or policy rule cannot be resolved."""


@dataclass(frozen=True)
class FundAuthorityResolution:
    fund_category: str
    is_student_fund: bool
    middle_approver_role: str
    high_value_recommenders: List[str]
    file_no_authority: str
    stores_rep_middle: str
    stores_rep_high: str
    rule_version: str = RULE_VERSION


@dataclass(frozen=True)
class AARuleResolution:
    category_code: str  # A, B, C, D, E
    category_label: str
    approver_sequence: List[str]
    require_bog_fc: bool
    hod_expert_count: int
    director_nominee_count: int
    committee_roles: List[str]
    stores_rep_role: Optional[str]
    includes_dr_fa: bool
    includes_ia: bool
    fund_authority: FundAuthorityResolution
    rule_version: str = RULE_VERSION


@dataclass(frozen=True)
class FinancialSanctionRule:
    requires_ia: bool
    approver_sequence: List[str]
    require_director: bool
    rule_version: str = RULE_VERSION


def _norm(val: Optional[str]) -> str:
    return (val or "").strip().lower()


def resolve_fund_authority(
    source_of_fund: Optional[str],
    purchase_type: Optional[str] = None,
    nature_of_requirement: Optional[str] = None,
    department_name: Optional[str] = None,
    project_code: Optional[str] = None,
) -> FundAuthorityResolution:
    """Resolve fund-specific Dean/Registrar authority without silent fallbacks."""
    sof = _norm(source_of_fund)
    ptype = _norm(purchase_type)
    nature = _norm(nature_of_requirement)
    dept = _norm(department_name)

    # 1. Student Welfare / Student Fund
    if any(k in sof for k in ("student welfare", "sw", "student fund")):
        return FundAuthorityResolution(
            fund_category="STUDENT_WELFARE",
            is_student_fund=True,
            middle_approver_role=ROLE_DEAN_SW,
            high_value_recommenders=[ROLE_DEAN_SW, ROLE_REGISTRAR],
            file_no_authority=ROLE_DEAN_SW,
            stores_rep_middle=ROLE_AR_SP,
            stores_rep_high=ROLE_DR_SP,
        )

    # 2. Research & Consultancy (R&C)
    if any(k in sof for k in ("r&c", "research", "consultancy", "seed", "pmrf")) or (
        project_code and project_code.strip()
    ) or ptype == "research":
        return FundAuthorityResolution(
            fund_category="RND",
            is_student_fund=False,
            middle_approver_role=ROLE_DEAN_RC,
            high_value_recommenders=[ROLE_DEAN_PD, ROLE_DEAN_RC],
            file_no_authority=ROLE_DEAN_RC,
            stores_rep_middle=ROLE_DR_SP,  # DR (R&C) in form
            stores_rep_high=ROLE_DR_SP,
        )

    # 3. Administrative sections / units (Office purchases)
    if any(k in nature for k in ("office", "administrative")) or any(
        k in dept for k in ("registrar", "admin", "establishment", "estate", "accounts")
    ):
        return FundAuthorityResolution(
            fund_category="ADMIN_OFFICE",
            is_student_fund=False,
            middle_approver_role=ROLE_REGISTRAR,
            high_value_recommenders=[ROLE_DEAN_PD, ROLE_REGISTRAR],
            file_no_authority=ROLE_DEAN_PD,
            stores_rep_middle=ROLE_AR_SP,
            stores_rep_high=ROLE_DR_SP,
        )

    # 4. Institute Planning & Development (CAPEX OH-35, REVEX OH-31, Hostel fund)
    if any(k in sof for k in ("oh-35", "oh-31", "capex", "revex", "hostel", "institute")):
        return FundAuthorityResolution(
            fund_category="INSTITUTE_PLANNING",
            is_student_fund=False,
            middle_approver_role=ROLE_DEAN_PD,
            high_value_recommenders=[ROLE_DEAN_PD],
            file_no_authority=ROLE_DEAN_PD,
            stores_rep_middle=ROLE_AR_SP,
            stores_rep_high=ROLE_DR_SP,
        )

    raise UnresolvedPolicyError(
        f"Unresolved fund/context authority for source_of_fund='{source_of_fund}', "
        f"purchase_type='{purchase_type}', nature='{nature_of_requirement}'."
    )


def resolve_aa_rules(
    estimated_amount: float | Decimal,
    procurement_mode: str,
    fund_authority: FundAuthorityResolution,
) -> AARuleResolution:
    """Resolve AA category, committee composition, and approval sequence."""
    amt = Decimal(str(estimated_amount))
    mode = _norm(procurement_mode)
    is_gem = mode == "gem"

    low_limit = THRESHOLD_2L if is_gem else THRESHOLD_1L
    mid_limit = THRESHOLD_5L if fund_authority.is_student_fund else THRESHOLD_10L

    if amt <= low_limit:
        return AARuleResolution(
            category_code="A",
            category_label=f"Up to Rs. {'2L (GeM)' if is_gem else '1L (Non-GeM)'}",
            approver_sequence=[ROLE_HOD],
            require_bog_fc=False,
            hod_expert_count=0,
            director_nominee_count=0,
            committee_roles=[ROLE_HOD, ROLE_FACULTY],
            stores_rep_role=None,
            includes_dr_fa=False,
            includes_ia=False,
            fund_authority=fund_authority,
        )

    if amt <= mid_limit:
        return AARuleResolution(
            category_code="B",
            category_label=f"Above {'2L' if is_gem else '1L'} to {'5L (Student Fund)' if fund_authority.is_student_fund else '10L'}",
            approver_sequence=[ROLE_HOD, fund_authority.middle_approver_role],
            require_bog_fc=False,
            hod_expert_count=1,
            director_nominee_count=0,
            committee_roles=[ROLE_HOD, ROLE_FACULTY, "HoD Expert 1", fund_authority.stores_rep_middle],
            stores_rep_role=fund_authority.stores_rep_middle,
            includes_dr_fa=False,
            includes_ia=False,
            fund_authority=fund_authority,
        )

    if amt <= THRESHOLD_30L:
        return AARuleResolution(
            category_code="C",
            category_label=f"Above {'5L' if fund_authority.is_student_fund else '10L'} to 30L",
            approver_sequence=[ROLE_HOD, *fund_authority.high_value_recommenders, ROLE_DIRECTOR],
            require_bog_fc=False,
            hod_expert_count=2,
            director_nominee_count=0,
            committee_roles=[
                ROLE_HOD,
                ROLE_FACULTY,
                "HoD Expert 1",
                "HoD Expert 2",
                fund_authority.stores_rep_high,
                "DR (F&A)",
                ROLE_IA,
            ],
            stores_rep_role=fund_authority.stores_rep_high,
            includes_dr_fa=True,
            includes_ia=True,
            fund_authority=fund_authority,
        )

    if amt <= THRESHOLD_60L:
        return AARuleResolution(
            category_code="D",
            category_label="Above 30L to 60L",
            approver_sequence=[ROLE_HOD, *fund_authority.high_value_recommenders, ROLE_DIRECTOR],
            require_bog_fc=False,
            hod_expert_count=2,
            director_nominee_count=1,
            committee_roles=[
                ROLE_HOD,
                ROLE_FACULTY,
                "HoD Expert 1",
                "HoD Expert 2",
                "Director Nominee",
                fund_authority.stores_rep_high,
                "DR (F&A)",
                ROLE_IA,
            ],
            stores_rep_role=fund_authority.stores_rep_high,
            includes_dr_fa=True,
            includes_ia=True,
            fund_authority=fund_authority,
        )

    return AARuleResolution(
        category_code="E",
        category_label="Above 60L",
        approver_sequence=[ROLE_HOD, *fund_authority.high_value_recommenders, ROLE_DIRECTOR],
        require_bog_fc=True,
        hod_expert_count=2,
        director_nominee_count=1,
        committee_roles=[
            ROLE_HOD,
            ROLE_FACULTY,
            "HoD Expert 1",
            "HoD Expert 2",
            "Director Nominee",
            fund_authority.stores_rep_high,
            "DR (F&A)",
            ROLE_IA,
        ],
        stores_rep_role=fund_authority.stores_rep_high,
        includes_dr_fa=True,
        includes_ia=True,
        fund_authority=fund_authority,
    )


def resolve_financial_sanction_rules(
    estimated_amount: float | Decimal,
    procurement_mode: str,
    fund_authority: FundAuthorityResolution,
) -> FinancialSanctionRule:
    """Resolve Financial Sanction rules including Internal Audit > Rs. 2.5L."""
    amt = Decimal(str(estimated_amount))
    aa_rule = resolve_aa_rules(amt, procurement_mode, fund_authority)
    requires_ia = amt > THRESHOLD_2_5L
    seq = [ROLE_HOD, ROLE_CONSULTANT_SP, ROLE_AR_SP]
    if requires_ia:
        seq.append(ROLE_IA)
    if aa_rule.category_code == "B":
        seq.append(fund_authority.middle_approver_role)
    elif aa_rule.category_code in ("C", "D", "E"):
        seq.extend(fund_authority.high_value_recommenders)
        seq.append(ROLE_DIRECTOR)
    return FinancialSanctionRule(
        requires_ia=requires_ia,
        approver_sequence=seq,
        require_director=aa_rule.category_code in ("C", "D", "E"),
    )


def validate_procurement_eligibility(
    estimated_amount: float | Decimal,
    procurement_mode: str,
) -> None:
    """Enforce distinct procurement eligibility rules (separate from AA thresholds)."""
    amt = Decimal(str(estimated_amount))
    mode = _norm(procurement_mode)
    if mode == "direct purchase" and amt > THRESHOLD_GFR154:
        raise ValueError(
            f"Direct Purchase (GFR 154) is only eligible up to Rs. {THRESHOLD_GFR154:,.0f}."
        )
    if mode in ("global tender enquiry", "gte"):
        raise UnresolvedPolicyError(
            "Global Tender Enquiry (GTE) institutional eligibility and authority rules are not yet configured."
        )
