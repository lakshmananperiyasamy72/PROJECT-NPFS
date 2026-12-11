"""Unit tests for the versioned institutional rule resolver (Forms1.zip)."""
import unittest
from app.services.institutional_rules import (
    RULE_VERSION,
    ROLE_HOD,
    ROLE_DEAN_PD,
    ROLE_DEAN_RC,
    ROLE_DEAN_SW,
    ROLE_REGISTRAR,
    ROLE_DIRECTOR,
    ROLE_IA,
    UnresolvedPolicyError,
    resolve_fund_authority,
    resolve_aa_rules,
    resolve_financial_sanction_rules,
    validate_procurement_eligibility,
)


class TestInstitutionalRules(unittest.TestCase):
    def test_gem_vs_nongem_low_boundary(self):
        fund = resolve_fund_authority("CAPEX (OH-35)")
        # Non-GeM: 1L is Cat A, 1L+1 is Cat B
        self.assertEqual(resolve_aa_rules(100000, "CPPP", fund).category_code, "A")
        self.assertEqual(resolve_aa_rules(100001, "CPPP", fund).category_code, "B")
        # GeM: 1.5L and 2L are Cat A, 2L+1 is Cat B
        self.assertEqual(resolve_aa_rules(150000, "GeM", fund).category_code, "A")
        self.assertEqual(resolve_aa_rules(200000, "GeM", fund).category_code, "A")
        self.assertEqual(resolve_aa_rules(200001, "GeM", fund).category_code, "B")

    def test_student_welfare_5l_boundary(self):
        fund = resolve_fund_authority("Student Welfare (SW)")
        self.assertTrue(fund.is_student_fund)
        self.assertEqual(fund.middle_approver_role, ROLE_DEAN_SW)
        self.assertEqual(resolve_aa_rules(500000, "CPPP", fund).category_code, "B")
        cat_c = resolve_aa_rules(500001, "CPPP", fund)
        self.assertEqual(cat_c.category_code, "C")
        self.assertEqual(cat_c.approver_sequence, [ROLE_HOD, ROLE_DEAN_SW, ROLE_REGISTRAR, ROLE_DIRECTOR])

    def test_fund_specific_authorities(self):
        rnd = resolve_fund_authority("R&C Project", project_code="RND-001")
        self.assertEqual(rnd.middle_approver_role, ROLE_DEAN_RC)
        self.assertEqual(rnd.high_value_recommenders, [ROLE_DEAN_PD, ROLE_DEAN_RC])

        office = resolve_fund_authority("REVEX (OH-31)", nature_of_requirement="Office")
        self.assertEqual(office.middle_approver_role, ROLE_REGISTRAR)
        self.assertEqual(office.high_value_recommenders, [ROLE_DEAN_PD, ROLE_REGISTRAR])

    def test_high_value_bog_fc_and_committees(self):
        fund = resolve_fund_authority("CAPEX (OH-35)")
        cat_d = resolve_aa_rules(3000001, "GeM", fund)
        self.assertEqual(cat_d.category_code, "D")
        self.assertEqual(cat_d.director_nominee_count, 1)
        self.assertFalse(cat_d.require_bog_fc)

        cat_e = resolve_aa_rules(6000001, "GeM", fund)
        self.assertEqual(cat_e.category_code, "E")
        self.assertTrue(cat_e.require_bog_fc)

    def test_financial_sanction_ia_above_2_5l(self):
        fund = resolve_fund_authority("CAPEX (OH-35)")
        self.assertFalse(resolve_financial_sanction_rules(250000, "GeM", fund).requires_ia)
        fs_above = resolve_financial_sanction_rules(250001, "GeM", fund)
        self.assertTrue(fs_above.requires_ia)
        self.assertIn(ROLE_IA, fs_above.approver_sequence)

    def test_capex_research_purpose_routes_to_dean_pd_not_dean_rc(self):
        fund = resolve_fund_authority(
            "CAPEX (OH-35)",
            purchase_type="research",
            nature_of_requirement="Research",
        )
        self.assertEqual(fund.fund_category, "INSTITUTE_PLANNING")
        self.assertEqual(fund.middle_approver_role, "Dean P&D")
        self.assertEqual(fund.high_value_recommenders, ["Dean P&D"])

    def test_unresolved_fund_and_gte_blocked(self):
        with self.assertRaises(UnresolvedPolicyError):
            resolve_fund_authority("Unknown Custom Fund")
        with self.assertRaises(UnresolvedPolicyError):
            validate_procurement_eligibility(500000, "Global Tender Enquiry")
        with self.assertRaises(ValueError):
            validate_procurement_eligibility(25001, "Direct Purchase")


if __name__ == "__main__":
    unittest.main()
