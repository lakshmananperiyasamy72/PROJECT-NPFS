// All TypeScript interfaces for NIT Inventory

export interface Role {
  group_key: string;
  name: string;
  value?: string;
}

export interface Department {
  id: number;
  name: string;
  short_code: string;
  unit_type?: 'academic' | 'administrative';
}

export interface User {
  id: number;
  title?: string;
  name: string;
  email: string;
  designation: string;
  gender?: string;
  role: Role | null;
  role_id?: number;
  department: Department | null;
  department_id?: number | null;
  signature_path?: string | null;
}

export interface PurchaseCategory {
  id: number;
  title: string;
  min_amount?: number;
  max_amount?: number;
  is_active?: boolean;
  procurement_id?: number;
  requirement_type?: string;
}

export interface ProcurementMethod {
  id: number;
  name: string;
  description?: string;
  max_amount?: number;
  form_schema?: Record<string, any> | null;
}

export interface BudgetFile {
  id: number;
  item_name: string;
  category: string;
  file_no: string;
  total_cost: number;
  total_allocation?: number;
  available_amount: number;
  available_balance?: number;
  unit_cost: number;
  quantity: number;
  source_of_fund?: string;
  fund_code?: string;
  purchase_classification?: string | null;
  project_code?: string;
  principal_investigator?: string;
}

export interface BudgetOverview {
  total: number;
  total_allocation?: number;
  locked: number;
  committed_amount?: number;
  deducted: number;
  utilized_amount?: number;
  available: number;
  available_balance?: number;
}

export interface PRHistory {
  id: number;
  status: string;
  remarks?: string;
  acted_at?: string;
  approver_id?: number;
  frozen_actor_name?: string;
  frozen_designation?: string;
  frozen_department?: string;
  frozen_signature_path?: string;
}

export interface PRFlow {
  phase_id: number;
  phase_name?: string;
  step_order: number;
  rejected: boolean;
  expected_group?: string;
  expected_role_id?: number;
  expected_role_name?: string;
  expected_role_value?: string;
  expected_user_id?: number;
  expected_user_name?: string;
  workflow_step_id?: number;
  /** The user_type of the current step (e.g. 'verifier', 'approver', 'partial_approver') */
  step_type?: string | null;
  tender_vendors_threshold?: number | null;
  tender_vendors_comparison?: string | null;
  condition_field?: string | null;
  condition_operator?: string | null;
  condition_value?: number | null;
  is_last_step_in_phase?: boolean;
  /** Number of committee members required for tech_evaluation steps (1=Cat1, 2=Cat2, 3=Cat3) */
  committee_size?: number | null;
}

export interface CommitteeMember {
  slot: number;
  role_label: string;
  user_id: number | null;
  user_name: string | null;
  user_designation: string | null;
  approved: boolean;
  approved_at: string | null;
}

export interface PRItem {
  id: number;
  item_description: string;
  estimated_total: number;
  quantity?: number;
  charges?: number | null;   // GST percentage (e.g. 8 for 8%)
  requirement_type?: string;
  tech_specs_text?: string;
  installation_required?: boolean;
  warranty?: number;          // months
  delivery_period?: number;   // weeks
  availability?: string;
  site_readiness?: string;
  gem_link?: string | null;
}

export type PRStatus =
  | 'pr_submitted'
  | 'in_progress'
  | 'sent_back'
  | 'rejected'
  | 'po_issued'
  | 'cancelled'
  | 'completed'
  | 'rolled_over'
  | 'budget_file_allocation';

export interface PurchaseRequest {
  id: number;
  icr_number?: string;
  financial_year_id?: number;
  current_status: PRStatus;
  amount: number;
  purchase_type: string;
  created_at: string;
  is_potential_split?: boolean;
  initiator?: { id: number; name: string; email: string; department?: { id: number; name: string; short_code: string } };
  parent_pr_id?: number | null;
  parent_pr?: { id: number; icr_number?: string } | null;
  child_prs?: Array<{ id: number; icr_number?: string }>;
  category?: PurchaseCategory;
  procurement?: ProcurementMethod;
  form_data?: Record<string, any> | null;
  emd?: number;
  performance_security?: number;
  is_item_split?: boolean;
  item_split_justification?: string;
  is_quantity_split?: boolean;
  quantity_split_details?: string;
  exemption?: boolean;
  exemption_remarks?: string;
  is_training_required?: boolean;
  tender_reference_number?: string;
  tender_scheduling_done?: boolean;
  vendor_list_link?: string;
  date_of_tender?: string;
  date_of_tech_bid_opening?: string;
  date_of_financial_bid_opening?: string;
  delivery_location?: string;
  delivery_mode?: string;
  basis_of_estimate?: string;
  history?: PRHistory[];
  items?: PRItem[];
  flow?: PRFlow;
  commercial_evaluations?: {
    id: number;
    vendor_name: string;
    vendor_email?: string | null;
    quoted_amount?: number | null;
    is_qualified: boolean;
    remarks?: string | null;
    emd_status?: string | null;
    msme_status?: string | null;
    oem_status?: string | null;
    mii_class?: string | null;
    land_border_status?: string | null;
    tech_status?: string | null;
  }[];
  technical_evaluations?: any[];
  financial_evaluations?: {
    id: number;
    vendor_name: string;
    quoted_amount: number;
    ranking: string;
    is_awarded: boolean;
    remarks?: string;
    unit_price?: number | null;
    taxes?: number;
    delivery_period?: number | null;
    warranty?: number | null;
  }[];
  assignments?: Array<{
    id: number;
    assigned_by_id: number;
    assigned_da_id: number;
    assigned_da_name?: string;
    status: string;
  }>;
  documents?: any[];
  administrative_approval_id?: number | null;
  committee_nominee_ids?: number[] | null;
  administrative_approval?: {
    id: number;
    aa_number?: string | null;
    status: string;
    attachment_path?: string | null;
    attachment_url?: string | null;
    basis_of_estimation_path?: string | null;
    basis_of_estimation_url?: string | null;
    gem_non_availability_path?: string | null;
    gem_non_availability_url?: string | null;
    authority_approval_path?: string | null;
    authority_approval_url?: string | null;
    pac_dept_cert_path?: string | null;
    pac_dept_cert_url?: string | null;
    pac_vendor_cert_path?: string | null;
    pac_vendor_cert_url?: string | null;
  } | null;
  lpc_remarks?: string | null;
  lpc_committee_members?: string | null;
  lpc_minutes_reference?: string | null;
  single_bid_justification?: string | null;
  bill_passing?: {
    id: number;
    invoice_number: string;
    invoice_date: string;
    challan_number?: string;
    challan_date?: string;
    bill_amount: number;
    gst_amount: number;
    payment_terms?: string;
    passed_by_id: number;
    remarks?: string;
    extra_info?: Record<string, any> | null;
  } | null;
  deliveries?: {
    id: number;
    status: string;
    challan_number?: string;
    invoice_number?: string;
    received_date?: string;
    created_at: string;
    items?: {
      id: number;
      name: string;
      challan_quantity: number;
      unit_price: number;
    }[];
  }[];
  faculty1_id?: number;
  faculty2_id?: number;
  faculty3_id?: number;
  initiator_id?: number;
  aa_approver_id?: number;
  faculty1?: { id: number; name: string; email: string };
  faculty2?: { id: number; name: string; email: string };
  faculty3?: { id: number; name: string; email: string };
  aa_approver?: { id: number; name: string; email: string };
  te_initiated_at?: string;
  fs_initiated_at?: string;
  hod_id?: number;
  expert1_id?: number;
  expert2_id?: number;
  director_faculty_id?: number;
  hod?: { id: number; name: string; email: string };
  expert1?: { id: number; name: string; email: string };
  expert2?: { id: number; name: string; email: string };
  director_faculty?: { id: number; name: string; email: string };
  committee_tracker?: CommitteeMember[];
  referrals?: PRReferral[];
  file_no?: string | null;
  budget_file_nos?: string[];
  budget_file?: any;
  purchase_order?: PurchaseOrder | null;
}

export interface PurchaseOrder {
  id: number;
  purchase_request_id: number;
  po_number: string;
  vendor_name: string;
  vendor_address?: string | null;
  vendor_gst?: string | null;
  vendor_bank_account?: string | null;
  vendor_bank_name?: string | null;
  vendor_ifsc?: string | null;
  po_amount: number;
  delivery_due_date?: string | null;
  ps_amount?: number | null;
  ps_mode?: string | null;
  ps_validity?: string | null;
  emd_amount?: number | null;
  ld_applicable: boolean;
  issued_by_id: number;
  issued_at?: string | null;
  remarks?: string | null;
}

export interface PRReferral {
  id: number;
  referred_by: { id: number; name: string; email: string } | null;
  referred_to: { id: number; name: string; email: string } | null;
  query: string;
  query_document_path: string | null;
  response: string | null;
  response_document_path: string | null;
  status: string;
  referral_type: string; // 'consultation' | 'clarification'
  created_at: string | null;
  responded_at: string | null;
}

export interface DeliveryItem {
  id: number;
  name: string;
  category: string;
  challan_quantity: number;
  unit_price: number;
}

export interface Delivery {
  id: number;
  po_id: number;
  po_number?: string | null;
  icr_number?: string | null;
  file_no?: string | null;
  budget_file_nos?: string[];
  status: string;
  challan_number?: string;
  invoice_number?: string;
  received_date?: string;
  created_at: string;
  items?: DeliveryItem[];
}

export interface Discrepancy {
  id: number;
  delivery_item_id: number;
  challan_qty: number;
  dept_qty: number;
  stores_qty: number;
  status: string;
  created_at: string;
}

export interface Asset {
  id: number;
  asset_tag: string;
  legacy_asset_tag?: string;
  name: string;
  category: string;
  condition: string;
  disposal_status: string;
  department_id?: number;
  fund_source?: string;
  budget_file_no?: string | null;
  file_no?: string | null;
  building?: string;
  room?: string;
  custodian?: string;
  serial_number?: string;
  unit_cost?: number;
  purchase_date?: string;
  warranty_expiry?: string;
  qr_code_url?: string;
  remarks?: string;
  is_verified?: boolean;
  verified_at?: string;
  asset_source?: string;
  supplier_name?: string;
  supplier_address?: string;
  bill_number?: string;
  bill_date?: string;
  stock_register_volume?: string;
  stock_register_page?: string;
  delivery_date?: string;
  movements?: { from_room?: string; to_room: string; moved_at: string; reason?: string }[];
  logs?: { action: string; performed_at: string; old_value?: object; new_value?: object }[];
}

export const PR_STATUS_LABELS: Record<PRStatus, string> = {
  pr_submitted: 'Purchase Indent Submitted',
  in_progress: 'In Progress',
  sent_back: 'Sent Back',
  rejected: 'Rejected',
  po_issued: 'PO Issued',
  cancelled: 'Cancelled',
  completed: 'Completed',
  rolled_over: 'Rolled Over',
  budget_file_allocation: 'Awaiting Budget File Allocation',
};

export const PR_STATUS_COLORS: Record<PRStatus, string> = {
  pr_submitted: 'bg-blue-500/20 text-blue-300 border-blue-500/30',
  in_progress: 'bg-yellow-500/20 text-yellow-300 border-yellow-500/30',
  sent_back: 'bg-orange-500/20 text-orange-300 border-orange-500/30',
  rejected: 'bg-red-500/20 text-red-300 border-red-500/30',
  po_issued: 'bg-green-500/20 text-green-300 border-green-500/30',
  cancelled: 'bg-slate-500/20 text-slate-300 border-slate-500/30',
  completed: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/30',
  rolled_over: 'bg-purple-500/20 text-purple-300 border-purple-500/30',
  budget_file_allocation: 'bg-amber-500/20 text-amber-300 border-amber-500/30',
};

export interface FinancialYear {
  id: number;
  label: string;
  start_date: string;
  end_date: string;
  is_active: boolean;
  is_closed: boolean;
}

export interface ReallocationCandidate {
  id: number;
  original_budget_id: number;
  original_file_no: string;
  file_no: string;
  is_temporary: boolean;
  is_revision: boolean;
  financial_year_id: number;
  financial_year: string;
  target_financial_year_id: number;
  target_financial_year: string;
  department_id: number;
  department_code: string;
  department_name: string;
  source_of_fund: string;
  item_category: string;
  item_name: string;
  item_description: string;
  unit_cost?: number | null;
  quantity?: number | null;
  original_allocated_amount: number;
  utilized_amount: number;
  raw_db_utilized_amount: number;
  pre_po_committed_amount: number;
  unbilled_po_commitment: number;
  committed_amount: number;
  available_balance: number;
  already_reallocated_amount: number;
  eligible_reallocation_amount: number;
  minimum_reallocation_amount: number;
  proposed_reallocation_amount: number;
  proposed_revised_file_no: string | null;
  workflow_stage: string;
  file_status: string;
  is_partially_utilized: boolean;
  pending_with: string;
  reallocation_status: string;
  is_eligible: boolean;
  exclusion_reason: string | null;
  procurement_id: number | null;
  procurement_method: string | null;
  aa_numbers: string[];
  icr_numbers: string[];
  po_numbers: string[];
  has_po_commitment: boolean;
  carried_aa_ids: number[];
  carried_pr_ids: number[];
  remarks?: string | null;
  project_code?: string | null;
  principal_investigator?: string | null;
  created_at?: string | null;
}

export interface ReallocationPreviewItem extends ReallocationCandidate {
  remarks: string;
  validation_errors: string[];
}
