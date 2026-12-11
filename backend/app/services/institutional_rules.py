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
    is_administrative_section: bool = False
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
    purchase_classification: Optional[str] = None,
    department_unit_type: Optional[str] = None,
) -> FundAuthorityResolution:
    """Resolve fund-specific Dean/Registrar authority without silent fallbacks."""
    sof = _norm(source_of_fund)
    ptype = _norm(purchase_type)
    nature = _norm(nature_of_requirement)
    classification = _norm(purchase_classification)
    dept = _norm(department_name)
    is_admin_sec = _norm(department_unit_type) == "administrative"

    # 1. Student Welfare / Student Fund
    if any(k in sof for k in ("student welfare", "student-welfare", "sw", "student fund")):
        return FundAuthorityResolution(
            fund_category="STUDENT_WELFARE",
            is_student_fund=True,
            middle_approver_role=ROLE_DEAN_SW,
            high_value_recommenders=[ROLE_DEAN_SW, ROLE_REGISTRAR],
            file_no_authority=ROLE_DEAN_SW,
            stores_rep_middle=ROLE_AR_SP,
            stores_rep_high=ROLE_DR_SP,
            is_administrative_section=is_admin_sec,
        )

    # 2. Research & Consultancy (R&C)
    # Only R&C-funded purchases or explicit project codes route to Dean R&C.
    # CAPEX/REVEX purchases with purchase_type/nature="Research" must NOT route to Dean R&C.
    if any(k in sof for k in ("r&c", "research", "consultancy", "seed", "pmrf", "project")) or (
        project_code and project_code.strip()
    ):
        return FundAuthorityResolution(
            fund_category="RND",
            is_student_fund=False,
            middle_approver_role=ROLE_DEAN_RC,
            high_value_recommenders=[ROLE_DEAN_PD, ROLE_DEAN_RC],
            file_no_authority=ROLE_DEAN_RC,
            stores_rep_middle=ROLE_DR_SP,  # DR (R&C) in form
            stores_rep_high=ROLE_DR_SP,
            is_administrative_section=is_admin_sec,
        )

    # 3. Administrative sections / units (Office/Administrative classification or administrative department)
    if (
        is_admin_sec
        or any(k in sof for k in ("administrative", "admin"))
        or any(k in classification for k in ("office", "administrative"))
        or any(k in nature for k in ("office", "administrative"))
        or any(k in dept for k in ("registrar", "admin", "establishment", "estate", "accounts"))
    ):
        return FundAuthorityResolution(
            fund_category="ADMIN_OFFICE",
            is_student_fund=False,
            middle_approver_role=ROLE_REGISTRAR,
            high_value_recommenders=[ROLE_DEAN_PD, ROLE_REGISTRAR],
            file_no_authority=ROLE_DEAN_PD,
            stores_rep_middle=ROLE_AR_SP,
            stores_rep_high=ROLE_DR_SP,
            is_administrative_section=is_admin_sec,
        )

    # 4. Institute Planning & Development (CAPEX OH-35, REVEX OH-31, OPEX, IRG, Hostel fund)
    if any(k in sof for k in ("oh-35", "oh-31", "capex", "revex", "opex", "irg", "hostel", "institute")):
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
    first_verifier = ROLE_SP if fund_authority.is_administrative_section else ROLE_HOD
    initiator_role = ROLE_DA if fund_authority.is_administrative_section else ROLE_FACULTY

    if amt <= low_limit:
        seq = [ROLE_SP, fund_authority.middle_approver_role] if fund_authority.is_administrative_section else [ROLE_HOD]
        return AARuleResolution(
            category_code="A",
            category_label=f"Up to Rs. {'2L (GeM)' if is_gem else '1L (Non-GeM)'}",
            approver_sequence=seq,
            require_bog_fc=False,
            hod_expert_count=0,
            director_nominee_count=0,
            committee_roles=[first_verifier, initiator_role],
            stores_rep_role=None,
            includes_dr_fa=False,
            includes_ia=False,
            fund_authority=fund_authority,
        )

    if amt <= mid_limit:
        return AARuleResolution(
            category_code="B",
            category_label=f"Above {'2L' if is_gem else '1L'} to {'5L (Student Fund)' if fund_authority.is_student_fund else '10L'}",
            approver_sequence=[first_verifier, fund_authority.middle_approver_role],
            require_bog_fc=False,
            hod_expert_count=0 if fund_authority.is_administrative_section else 1,
            director_nominee_count=0,
            committee_roles=(
                [first_verifier, initiator_role, fund_authority.stores_rep_middle]
                if fund_authority.is_administrative_section
                else [ROLE_HOD, ROLE_FACULTY, "HoD Expert 1", fund_authority.stores_rep_middle]
            ),
            stores_rep_role=fund_authority.stores_rep_middle,
            includes_dr_fa=False,
            includes_ia=False,
            fund_authority=fund_authority,
        )

    if amt <= THRESHOLD_30L:
        return AARuleResolution(
            category_code="C",
            category_label=f"Above {'5L' if fund_authority.is_student_fund else '10L'} to 30L",
            approver_sequence=[first_verifier, *fund_authority.high_value_recommenders, ROLE_DIRECTOR],
            require_bog_fc=False,
            hod_expert_count=0 if fund_authority.is_administrative_section else 2,
            director_nominee_count=0,
            committee_roles=(
                [first_verifier, initiator_role, fund_authority.stores_rep_high, "DR (F&A)", ROLE_IA]
                if fund_authority.is_administrative_section
                else [ROLE_HOD, ROLE_FACULTY, "HoD Expert 1", "HoD Expert 2", fund_authority.stores_rep_high, "DR (F&A)", ROLE_IA]
            ),
            stores_rep_role=fund_authority.stores_rep_high,
            includes_dr_fa=True,
            includes_ia=True,
            fund_authority=fund_authority,
        )

    if amt <= THRESHOLD_60L:
        return AARuleResolution(
            category_code="D",
            category_label="Above 30L to 60L",
            approver_sequence=[first_verifier, *fund_authority.high_value_recommenders, ROLE_DIRECTOR],
            require_bog_fc=False,
            hod_expert_count=0 if fund_authority.is_administrative_section else 2,
            director_nominee_count=1,
            committee_roles=(
                [first_verifier, initiator_role, "Director Nominee", fund_authority.stores_rep_high, "DR (F&A)", ROLE_IA]
                if fund_authority.is_administrative_section
                else [ROLE_HOD, ROLE_FACULTY, "HoD Expert 1", "HoD Expert 2", "Director Nominee", fund_authority.stores_rep_high, "DR (F&A)", ROLE_IA]
            ),
            stores_rep_role=fund_authority.stores_rep_high,
            includes_dr_fa=True,
            includes_ia=True,
            fund_authority=fund_authority,
        )

    return AARuleResolution(
        category_code="E",
        category_label="Above 60L",
        approver_sequence=[first_verifier, *fund_authority.high_value_recommenders, ROLE_DIRECTOR],
        require_bog_fc=True,
        hod_expert_count=0 if fund_authority.is_administrative_section else 2,
        director_nominee_count=1,
        committee_roles=(
            [first_verifier, initiator_role, "Director Nominee", fund_authority.stores_rep_high, "DR (F&A)", ROLE_IA]
            if fund_authority.is_administrative_section
            else [ROLE_HOD, ROLE_FACULTY, "HoD Expert 1", "HoD Expert 2", "Director Nominee", fund_authority.stores_rep_high, "DR (F&A)", ROLE_IA]
        ),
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


def canonicalize_procurement_mode(procurement_mode: Optional[str]) -> str:
    """Map UI/legacy procurement labels to canonical procurement mode identities without collapsing LPC/PAC/Nomination/GTE."""
    mode = _norm(procurement_mode)
    if "gfr 154" in mode or mode == "direct purchase":
        return MODE_DIRECT
    if "gfr 155" in mode or "committee purchase" in mode or mode == "lpc":
        return MODE_LPC
    if "pac" in mode or "proprietary" in mode:
        return MODE_PAC
    if "nomination" in mode:
        return MODE_NOMINATION
    if "limited tender" in mode:
        return MODE_LTE
    if "global tender" in mode or mode == "gte":
        return MODE_GTE
    if "cppp" in mode:
        return MODE_CPPP
    if "gem" in mode:
        return MODE_GEM
    return (procurement_mode or "").strip()


def required_supporting_form_type(
    procurement_mode: Optional[str],
    sub_procurement_method: Optional[str] = None,
) -> Optional[str]:
    """Return the mandatory supporting approval form_type ('pac', 'nomination', 'lpc', 'gte') for a procurement mode."""
    canonical = canonicalize_procurement_mode(procurement_mode)
    if canonical == MODE_PAC:
        return "pac"
    if canonical == MODE_NOMINATION:
        return "nomination"
    if canonical == MODE_LPC:
        return "lpc"
    if canonical == MODE_GTE:
        return "gte"
    return None


def resolve_supporting_approval_rules(
    form_type: str,
    estimated_amount: float | Decimal,
    procurement_mode: str,
    fund_authority: FundAuthorityResolution,
) -> List[str]:
    """Resolve the exact authority sequence for a supporting approval form per Forms1.zip."""
    ft = _norm(form_type)
    amt = Decimal(str(estimated_amount))
    canonical_mode = canonicalize_procurement_mode(procurement_mode)
    is_gem = canonical_mode == MODE_GEM
    low_limit = THRESHOLD_2L if is_gem else THRESHOLD_1L
    mid_limit = THRESHOLD_5L if fund_authority.is_student_fund else THRESHOLD_10L

    if ft == "specifications":
        seq = [ROLE_HOD]
        if amt > low_limit:
            seq.append("Nominee 1")
        if amt > mid_limit:
            seq.append("Nominee 2")
        if amt > THRESHOLD_30L:
            seq.append("Director Nominee")
        return seq

    if ft == "pac":
        # Form - Approval for PAC.docx: HoD -> Dean(P&D)/Dean(R&C) (or high-value recommenders) -> Director
        if amt > mid_limit:
            recommenders = list(fund_authority.high_value_recommenders)
        else:
            rec = ROLE_DEAN_RC if fund_authority.fund_category == "RND" else ROLE_DEAN_PD
            recommenders = [rec]
        return [ROLE_HOD, *recommenders, ROLE_DIRECTOR]

    # LPC and Nomination: HoD -> fund-specific middle/high-value recommenders -> Director
    if amt > mid_limit:
        recommenders = list(fund_authority.high_value_recommenders)
    else:
        recommenders = [fund_authority.middle_approver_role]
    return [ROLE_HOD, *recommenders, ROLE_DIRECTOR]


def validate_procurement_eligibility(
    estimated_amount: float | Decimal,
    procurement_mode: str,
) -> None:
    """Enforce distinct procurement eligibility rules (separate from AA thresholds)."""
    amt = Decimal(str(estimated_amount))
    canonical = canonicalize_procurement_mode(procurement_mode)
    if canonical == MODE_DIRECT and amt > THRESHOLD_GFR154:
        raise ValueError(
            f"Direct Purchase (GFR 154) is only eligible up to Rs. {THRESHOLD_GFR154:,.0f}."
        )
    if canonical == MODE_GTE:
        raise UnresolvedPolicyError(
            "Global Tender Enquiry (GTE) institutional eligibility and authority rules are not yet configured."
        )


# --- Dean-specific fund ownership & authority helpers ---

FUND_OWNERSHIP_RULES = {
    "dean_pd": ("CAPEX", "OH-35", "OH35", "REVEX", "OH-31", "OH31"),
    "dean_rc": ("R&C", "RESEARCH", "SEED", "PMRF", "PROJECT"),
    "dean_sw": ("SW", "STUDENT", "HOSTEL"),
    "registrar": ("ADMIN", "OFFICE"),
}


def resolve_fund_authority_key(source_of_fund: Optional[str], project_code: Optional[str] = None) -> Optional[str]:
    """Return string authority key (e.g. 'dean_pd', 'dean_rc', 'dean_sw', 'registrar') or None if unresolved."""
    res = resolve_fund_authority(source_of_fund, project_code=project_code)
    if res and res.resolved and res.authority_role:
        role_lower = res.authority_role.lower()
        if "r&c" in role_lower or "rc" in role_lower:
            return "dean_rc"
        if "sw" in role_lower or "student" in role_lower:
            return "dean_sw"
        if "registrar" in role_lower:
            return "registrar"
        if "p&d" in role_lower or "pd" in role_lower:
            return "dean_pd"
    return None


def get_user_authority_key(user) -> str:
    """Return normalized authority key for a user based on role value / email."""
    role_val = (user.role.value if getattr(user, "role", None) and user.role.value else "").lower()
    email = (getattr(user, "email", None) or "").lower()
    if role_val in ("dean_pd", "dean_rc", "dean_sw", "registrar", "dean_budget"):
        return role_val
    if "dean.rc" in email:
        return "dean_rc"
    if "dean.sw" in email:
        return "dean_sw"
    if "registrar" in email:
        return "registrar"
    if "dean.budget" in email:
        return "dean_budget"
    if "dean.pd" in email:
        return "dean_pd"
    return user.role.group_key if getattr(user, "role", None) else ""


def is_user_authorized_for_fund(user, source_of_fund: Optional[str], project_code: Optional[str] = None) -> bool:
    """Check whether a Dean/Registrar/Admin user is authorized to manage or approve a fund."""
    role_group = user.role.group_key if getattr(user, "role", None) else ""
    if role_group == "admin":
        return True
    auth_key = get_user_authority_key(user)
    if auth_key == "dean_budget":
        return True
    if auth_key in FUND_OWNERSHIP_RULES:
        resolved_key = resolve_fund_authority_key(source_of_fund, project_code)
        return resolved_key is not None and resolved_key == auth_key
    return False


def resolve_aa_category(amount: float, mode_of_procurement: str, source_of_fund: Optional[str] = None) -> dict:
    """Resolve AA category (A-E), committee size, and approval route per Forms1.zip."""
    is_gem = (mode_of_procurement or "").strip().lower() == "gem"
    is_sw = resolve_fund_authority_key(source_of_fund) == "dean_sw"
    cat_a_limit = 200_000.0 if is_gem else 100_000.0
    cat_b_limit = 500_000.0 if is_sw else 1_000_000.0

    if amount <= cat_a_limit:
        return {"category": "A", "ho_experts": 0, "final_authority": "hod", "requires_bog_fc": False}
    if amount <= cat_b_limit:
        return {"category": "B", "ho_experts": 1, "final_authority": resolve_fund_authority_key(source_of_fund), "requires_bog_fc": False}
    if amount <= 3_000_000.0:
        return {"category": "C", "ho_experts": 2, "final_authority": "director", "requires_bog_fc": False}
    if amount <= 6_000_000.0:
        return {"category": "D", "ho_experts": 2, "final_authority": "director", "requires_bog_fc": False}
    return {"category": "E", "ho_experts": 2, "final_authority": "director", "requires_bog_fc": True}
