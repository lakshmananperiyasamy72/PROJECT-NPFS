from typing import Optional
from app.models.user import User

# Fund-wise ownership mapping for Dean P&D, Dean R&C, Dean SW, and Registrar
FUND_OWNERSHIP_RULES = {
    "dean_pd": ("CAPEX", "OH-35", "OH35", "REVEX", "OH-31", "OH31"),
    "dean_rc": ("R&C", "RESEARCH", "SEED", "PMRF", "PROJECT"),
    "dean_sw": ("SW", "STUDENT", "HOSTEL"),
    "registrar": ("ADMIN", "OFFICE"),
}


def resolve_fund_authority(source_of_fund: Optional[str], project_code: Optional[str] = None) -> str:
    """Resolve the governing Dean/Registrar authority key for a given source of fund."""
    if project_code and project_code.strip():
        return "dean_rc"
    sf = (source_of_fund or "").upper()
    for authority, keywords in FUND_OWNERSHIP_RULES.items():
        if any(k in sf for k in keywords):
            return authority
    return "dean_pd"


def get_user_authority_key(user: User) -> str:
    """Return normalized authority key for a user based on role value / designation / email."""
    role_val = (user.role.value if user.role and user.role.value else "").lower()
    email = (user.email or "").lower()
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
    return user.role.group_key if user.role else ""


def is_user_authorized_for_fund(user: User, source_of_fund: Optional[str], project_code: Optional[str] = None) -> bool:
    """Check whether a Dean/Registrar/Admin user is authorized to manage or approve a fund."""
    role_group = user.role.group_key if user.role else ""
    if role_group == "admin":
        return True
    auth_key = get_user_authority_key(user)
    if auth_key == "dean_budget":
        return True  # Dean Budget retains existing allocation/reallocation responsibilities
    if auth_key in FUND_OWNERSHIP_RULES:
        return resolve_fund_authority(source_of_fund, project_code) == auth_key
    return False


def resolve_aa_category(amount: float, mode_of_procurement: str, source_of_fund: Optional[str] = None) -> dict:
    """Resolve AA category (A-E), committee size, and approval route per Forms1.zip."""
    is_gem = (mode_of_procurement or "").strip().lower() == "gem"
    is_sw = resolve_fund_authority(source_of_fund) == "dean_sw"
    cat_a_limit = 200_000.0 if is_gem else 100_000.0
    cat_b_limit = 500_000.0 if is_sw else 1_000_000.0

    if amount <= cat_a_limit:
        return {"category": "A", "ho_experts": 0, "final_authority": "hod", "requires_bog_fc": False}
    if amount <= cat_b_limit:
        return {"category": "B", "ho_experts": 1, "final_authority": resolve_fund_authority(source_of_fund), "requires_bog_fc": False}
    if amount <= 3_000_000.0:
        return {"category": "C", "ho_experts": 2, "final_authority": "director", "requires_bog_fc": False}
    if amount <= 6_000_000.0:
        return {"category": "D", "ho_experts": 2, "final_authority": "director", "requires_bog_fc": False}
    return {"category": "E", "ho_experts": 2, "final_authority": "director", "requires_bog_fc": True}
