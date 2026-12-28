import axios from 'axios';

const api = axios.create({
  baseURL: '/api',
  withCredentials: true,
  headers: { 'Content-Type': 'application/json' },
});

api.interceptors.response.use(
  (r) => r,
  (error) => {
    // Only auto-redirect to login on 401 for non-auth-check requests.
    // /auth/me is used to probe login state — never redirect from it.
    const url = error.config?.url || '';
    if (error.response?.status === 401 && !url.includes('/auth/me') && !url.includes('/auth/login')) {
      if (window.location.pathname && window.location.pathname !== '/login') {
        sessionStorage.setItem('redirect_after_login', window.location.pathname + window.location.search);
      }
      window.location.href = '/login';
    }
    return Promise.reject(error);
  }
);

export default api;

export const documentUrl = (source: string, disposition: 'inline' | 'attachment' = 'inline') => {
  const parsed = new URL(source, window.location.origin);
  if (parsed.pathname.startsWith('/api/')) {
    if (parsed.pathname === '/api/documents/file') {
      parsed.searchParams.set('disposition', disposition);
    } else if (parsed.pathname.endsWith('/print')) {
      parsed.searchParams.set('download', disposition === 'attachment' ? 'true' : 'false');
    }
    return `${parsed.pathname}${parsed.search}`;
  }

  const path = `${parsed.pathname}${parsed.search}`;
  return `/api/documents/file?path=${encodeURIComponent(path)}&disposition=${disposition}`;
};

export const documentsApi = {
  read: (source: string, disposition: 'inline' | 'attachment' = 'inline') => {
    const parsed = new URL(source, window.location.origin);
    if (parsed.pathname.startsWith('/api/')) {
      const params = Object.fromEntries(parsed.searchParams.entries());
      if (parsed.pathname === '/api/documents/file') {
        params.disposition = disposition;
      } else if (parsed.pathname.endsWith('/print')) {
        params.download = disposition === 'attachment' ? 'true' : 'false';
      }
      return api.get(parsed.pathname.slice('/api'.length), {
        params,
        responseType: 'blob',
      });
    }

    return api.get('/documents/file', {
      params: {
        path: parsed.pathname,
        disposition,
      },
      responseType: 'blob',
    });
  },
};

// Auth
export const authApi = {
  login: (email: string, password: string) => api.post('/auth/login', { email, password }),
  logout: () => api.post('/auth/logout'),
  me: () => api.get('/auth/me'),
  register: (formData: FormData) =>
    api.post('/auth/register', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  updateProfile: (formData: FormData) =>
    api.post('/auth/profile', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  departments: () => api.get('/auth/departments'),
  roles: () => api.get('/auth/roles'),
  designations: () => api.get('/auth/designations'),
};

// Purchase Requests
export const prApi = {
  list: (params?: { skip?: number; limit?: number }) => api.get('/pr/', { params }),
  get: (id: number) => api.get(`/pr/${id}`),
  create: (data: object) => api.post('/pr/', data),
  createWithFiles: (formData: FormData) =>
    api.post('/pr/', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  advance: (id: number, remarks?: string, extra?: Record<string, any>, faculty1_id?: number, faculty2_id?: number, faculty3_id?: number) => api.post(`/pr/${id}/advance`, { remarks, faculty1_id, faculty2_id, faculty3_id, ...extra }),
  reject: (id: number, reason: string) => api.post(`/pr/${id}/reject`, { reason }),
  sendBack: (id: number, reason: string) => api.post(`/pr/${id}/send-back`, { reason }),
  assignDa: (id: number, da_id: number) => api.post(`/pr/${id}/assign-da`, { da_id }),
  addTechnicalEval: (id: number, formData: FormData) =>
    api.post(`/pr/${id}/technical-eval`, formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  addFinancialBids: (id: number, payload: any) => api.post(`/pr/${id}/financial-bids`, payload),
  saveTeBidderData: (id: number, data: any) => api.post(`/pr/${id}/te-bidder-data`, data),
  saveFaAmounts: (id: number, data: any) => api.post(`/pr/${id}/fa-amounts`, data),
  getSendBackCandidates: (id: number) => api.get(`/pr/${id}/send-back-candidates`),
  addTenderDetails: (id: number, data: any) => {
    if (data instanceof FormData) {
      return api.post(`/pr/${id}/tender-details`, data, {
        headers: { 'Content-Type': 'multipart/form-data' }
      });
    }
    return api.post(`/pr/${id}/tender-details`, data);
  },
  saveTenderDraft: (id: number, data: any) => {
    if (data instanceof FormData) {
      return api.post(`/pr/${id}/tender-details-draft`, data, {
        headers: { 'Content-Type': 'multipart/form-data' }
      });
    }
    return api.post(`/pr/${id}/tender-details-draft`, data);
  },
  scheduleTender: (id: number, data: any) => {
    if (data instanceof FormData) {
      return api.post(`/pr/${id}/tender-schedule`, data, {
        headers: { 'Content-Type': 'multipart/form-data' }
      });
    }
    return api.post(`/pr/${id}/tender-schedule`, data);
  },
  getDealingAssistants: () => api.get('/pr/dealing-assistants'),
  getVendors: () => api.get('/pr/vendors'),
  awardBid: (id: number, vendor_id: number, remarks?: string) => api.post(`/pr/${id}/award-bid`, { vendor_id, remarks }),
  cancelPo: (id: number, reason: string, reinitiationMethod: string, reallocatedAmount: number) =>
    api.post(`/pr/${id}/cancel-po`, { reason, reinitiation_method: reinitiationMethod, reallocated_amount: reallocatedAmount }),
  cancelTender: (id: number, reason: string, reinitiationMethod: string) =>
    api.post(`/pr/${id}/cancel-tender`, { reason, reinitiation_method: reinitiationMethod }),
  reinitiatePr: (id: number) => api.post(`/pr/${id}/reinitiate`),
  billPassing: (id: number, data: any) => api.post(`/pr/${id}/bill-passing`, data),
  eligibleOpinionRecipients: (id: number) =>
    api.get(`/pr/${id}/refer/eligible-recipients`),
  referPr: (id: number, formData: FormData) =>
    api.post(`/pr/${id}/refer`, formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  respondReferral: (id: number, formData: FormData) =>
    api.post(`/pr/${id}/refer/respond`, formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  clarifyPr: (id: number, formData: FormData) =>
    api.post(`/pr/${id}/clarify`, formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  respondClarification: (id: number, clarificationId: number, formData: FormData) =>
    api.post(`/pr/${id}/clarify/${clarificationId}/respond`, formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  allocateBudgetFile: (id: number, data: { file_no?: string; remarks?: string; selected_budget_file_id?: number | null }) =>
    api.post(`/pr/${id}/allocate-budget-file`, data),
  createPurchaseOrder: (id: number, data: object) => api.post(`/pr/${id}/purchase-order`, data),
};

export const postTenderApi = {
  context: (prId: number) => api.get(`/post-tender/pr/${prId}/context`),
  save: (prId: number, formType: string, payload: object) => api.post(`/post-tender/pr/${prId}/forms/${formType}`, payload),
  submit: (formId: number, remarks?: string) => api.post(`/post-tender/forms/${formId}/submit`, { remarks }),
  approve: (formId: number, remarks?: string) => api.post(`/post-tender/forms/${formId}/approve`, { remarks }),
  reject: (formId: number, reason: string) => api.post(`/post-tender/forms/${formId}/reject`, { reason }),
  apply: (formId: number, remarks?: string) => api.post(`/post-tender/forms/${formId}/apply`, { remarks }),
  seekOpinion: (formId: number, data: { referred_to_id: string; query: string }) => api.post(`/post-tender/forms/${formId}/seek-opinion`, data),
};

// Budget
export const budgetApi = {
  files: () => api.get('/budget/files'),
  overview: () => api.get('/budget/overview'),
  financialYears: () => api.get('/budget/financial-years'),
  procurementMethods: () => api.get('/budget/procurement-methods'),
  departmentFaculty: () => api.get('/budget/department-faculty'),
  getDepartmentCommittee: () => api.get('/budget/department-committee'),
  updateDepartmentCommittee: (data: object) => api.post('/budget/department-committee', data),
  directorGetCommittees: () => api.get('/budget/director/committees'),
  directorUpdateCommittee: (data: object) => api.post('/budget/director/committees', data),
  allFaculties: (params?: { search?: string; department_id?: number; page?: number; page_size?: number }) =>
    api.get('/budget/all-faculties', { params }),
  assignCommittee: (
    budgetId: number,
    data: { expert1_id: number | null; expert2_id: number | null; allocated_initiator_id?: number | null; nominee_ids?: number[] }
  ) => api.post(`/budget/files/${budgetId}/committee`, data),
  assignDirectorCommittee: (budgetId: number, data: { director_faculty_id: number | null }) =>
    api.post(`/budget/files/${budgetId}/director-committee`, data),
  allUsers: () => api.get('/budget/users'),
  reallocationCandidates: (params?: Record<string, any>) => api.get('/budget/reallocation-candidates', { params }),
  reallocationCandidateDetail: (budgetId: number | string, params?: Record<string, any>) =>
    api.get(`/budget/reallocation-candidates/${budgetId}`, { params }),
  previewReallocation: (data: any) => api.post('/budget/reallocate/preview', data),
  executeReallocation: (data: any) => api.post('/budget/reallocate', data),
  reallocations: () => api.get('/budget/reallocations'),
};

// Inventory
export const inventoryApi = {
  listDeliveries: () => api.get('/inventory/deliveries'),
  getDelivery: (id: number) => api.get(`/inventory/deliveries/${id}`),
  confirmDelivery: (deliveryId: number, formData: FormData) =>
    api.post(`/inventory/deliveries/${deliveryId}/confirm`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  logDeptReceipt: (deliveryId: number, itemId: number, data: object) =>
    api.post(`/inventory/deliveries/${deliveryId}/items/${itemId}/dept-log`, data),
  logStoresReceipt: (deliveryId: number, itemId: number, data: object) =>
    api.put(`/inventory/deliveries/${deliveryId}/items/${itemId}/stores-log`, data),
  approveStoresLog: (deliveryId: number, itemId: number) =>
    api.post(`/inventory/deliveries/${deliveryId}/items/${itemId}/stores-log/approve`),
  approveAllDeliveries: (deliveryId: number) =>
    api.post(`/inventory/deliveries/${deliveryId}/approve-all`),
  listDiscrepancies: () => api.get('/inventory/discrepancies'),
};

// Assets
export const assetsApi = {
  list: (params?: {
    skip?: number;
    limit?: number;
    search?: string;
    category?: string;
    condition?: string;
    disposal_status?: string;
    fund_source?: string;
    department_id?: number;
    year?: number;
  }) => api.get('/assets/', { params }),
  get: (id: number) => api.get(`/assets/${id}`),
  create: (data: object) => api.post('/assets/', data),
  importCsv: (formData: FormData) =>
    api.post('/assets/import', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  delete: (id: number) => api.delete(`/assets/${id}`),
  publicProfile: (tag: string) => api.get(`/assets/qr/${tag}`),
  updateCondition: (id: number, condition: string) => api.patch(`/assets/${id}/condition`, { condition }),
  move: (id: number, to_building: string, to_room: string, reason?: string) =>
    api.post(`/assets/${id}/move`, { to_building, to_room, reason }),
  flagDisposal: (id: number) => api.post(`/assets/${id}/flag-disposal`),
  confirmDisposal: (id: number) => api.post(`/assets/${id}/confirm-disposal`),
};

// Admin
export const adminApi = {
  users: () => api.get('/admin/users'),
  createUser: (data: object) => api.post('/admin/users', data),
  departments: () => api.get('/admin/departments'),
  roles: () => api.get('/admin/roles'),
  financialYears: () => api.get('/admin/financial-years'),
  createFinancialYear: (data: object) => api.post('/admin/financial-years', data),
  rolloverFinancialYear: (budget_file_ids?: number[]) => api.post('/admin/financial-years/rollover', { budget_file_ids }),
  getRolloverCandidates: () => api.get('/admin/financial-years/rollover-candidates'),
  settings: () => api.get('/admin/settings'),
  updateSetting: (key: string, value: string) => api.put(`/admin/settings/${key}`, { value }),
  budget: (params?: { skip?: number; limit?: number; search?: string; department_id?: number; financial_year_id?: number; is_temporary?: boolean }) => api.get('/admin/budget', { params }),
  createBudget: (data: FormData) => api.post('/admin/budget', data, { headers: { 'Content-Type': 'multipart/form-data' } }),
  updateBudget: (id: number, data: object) => api.put(`/admin/budget/${id}`, data),
  workflows: () => api.get('/admin/workflows'),
  createWorkflow: (data: object) => api.post('/admin/workflows', data),
  updateWorkflow: (id: number, data: object) => api.put(`/admin/workflows/${id}`, data),
  reorderWorkflows: (data: object) => api.post('/admin/workflows/reorder', data),
  createRole: (data: object) => api.post('/admin/roles', data),
  deleteWorkflow: (id: number) => api.delete(`/admin/workflows/${id}`),
  phases: () => api.get('/admin/phases'),
  categories: () => api.get('/admin/categories'),
  createCategory: (data: object) => api.post('/admin/categories', data),
  updateCategory: (id: number, data: object) => api.put(`/admin/categories/${id}`, data),
  deleteCategory: (id: number) => api.delete(`/admin/categories/${id}`),
  updateUser: (id: number, data: object) => api.put(`/admin/users/${id}`, data),
  resetPassword: (id: number) => api.post(`/admin/users/${id}/reset-password`, {}),
  procurementMethods: () => api.get('/admin/procurement-methods'),
  createProcurementMethod: (data: object) => api.post('/admin/procurement-methods', data),
  updateProcurementMethod: (id: number, data: object) => api.put(`/admin/procurement-methods/${id}`, data),
  deleteProcurementMethod: (id: number) => api.delete(`/admin/procurement-methods/${id}`),
  resetWorkflow: (data: object) => api.post('/admin/workflows/reset-defaults', data),
  toggleWorkflow: (id: number) => api.patch(`/admin/workflows/${id}/toggle`, {}),
  getPendingUsers: () => api.get('/admin/users/pending'),
  approveUser: (id: number) => api.post(`/admin/users/${id}/approve`),
  rejectUser: (id: number) => api.post(`/admin/users/${id}/reject`),
  importBudget: (formData: FormData) =>
    api.post('/admin/budget/import', formData, { headers: { 'Content-Type': 'multipart/form-data' } }),
  clearBudgets: () => api.delete('/admin/budget/clear'),
  getBudgetDetail: (id: number) => api.get(`/admin/budget/${id}`),
  getCategories: () => api.get('/admin/budget/categories'),
  addCategory: (data: { type: 'source_of_fund' | 'item'; value: string }) => api.post('/admin/budget/categories', data),
  deleteBudgetCategory: (type: 'source_of_fund' | 'item', value: string) =>
    api.delete('/admin/budget/categories', { params: { type, value } }),
  getNextFileNumber: (params: { department_id: number; source_of_fund: string; financial_year_id: number; is_temporary?: boolean }) =>
    api.get('/admin/budget/next-file-number', { params }),
  forceAdvancePr: (prId: number, remarks: string) =>
    api.post(`/admin/purchase-requests/${prId}/force-advance`, { remarks }),
  addDesignation: (value: string) => api.post('/admin/designations', { value }),
  deleteDesignation: (value: string) => api.delete('/admin/designations', { params: { value } }),
  aaWorkflows: () => api.get('/admin/aa-workflows'),
  createAaWorkflow: (data: object) => api.post('/admin/aa-workflows', data),
  updateAaWorkflow: (id: number, data: object) => api.put(`/admin/aa-workflows/${id}`, data),
  deleteAaWorkflow: (id: number) => api.delete(`/admin/aa-workflows/${id}`),
  toggleAaWorkflow: (id: number) => api.patch(`/admin/aa-workflows/${id}/toggle`, {}),
  reorderAaWorkflows: (data: object) => api.post('/admin/aa-workflows/reorder', data),
  resetAaWorkflow: (data: { category_id: number | null; procurement_id: number | null; purchase_type: string | null; source_of_fund_id?: number | null }) => api.post('/admin/aa-workflows/reset-defaults', data),
  // Source of Funds Master
  sourceOfFunds: () => api.get('/admin/source-of-funds'),
  createSourceOfFund: (data: { name: string; description?: string; is_active?: boolean }) => api.post('/admin/source-of-funds', data),
  updateSourceOfFund: (id: number, data: { name?: string; description?: string; is_active?: boolean }) => api.put(`/admin/source-of-funds/${id}`, data),
  deleteSourceOfFund: (id: number) => api.delete(`/admin/source-of-funds/${id}`),
  toggleSourceOfFund: (id: number) => api.patch(`/admin/source-of-funds/${id}/toggle`, {}),
  // Fund Ownerships
  fundOwnerships: () => api.get('/admin/fund-ownerships'),
  createFundOwnership: (data: object) => api.post('/admin/fund-ownerships', data),
  updateFundOwnership: (id: number, data: object) => api.put(`/admin/fund-ownerships/${id}`, data),
  deleteFundOwnership: (id: number) => api.delete(`/admin/fund-ownerships/${id}`),
  // Generic Module Workflows
  moduleWorkflows: (module_key?: string) => api.get('/admin/module-workflows', { params: module_key ? { module_key } : undefined }),
  createModuleWorkflow: (data: object) => api.post('/admin/module-workflows', data),
  updateModuleWorkflow: (id: number, data: object) => api.put(`/admin/module-workflows/${id}`, data),
  toggleModuleWorkflow: (id: number) => api.patch(`/admin/module-workflows/${id}/toggle`, {}),
  reorderModuleWorkflows: (data: { step_ids: number[] }) => api.post('/admin/module-workflows/reorder', data),
  deleteModuleWorkflow: (id: number) => api.delete(`/admin/module-workflows/${id}`),
  // Workflow Audit & Controlled Reconciliation
  workflowAudit: () => api.get('/admin/workflow-audit'),
  reconcileWorkflows: (data: { apply: boolean; file_ids?: string[] }) => api.post('/admin/workflow-reconcile', data),
  workflowConfigAudits: () => api.get('/admin/workflow-config-audits'),
  previewWorkflow: (data: object) => api.post('/admin/workflows/preview', data),
  publishAaWorkflow: (data: object) => api.post('/admin/aa-workflows/publish', data),
  publishPrWorkflow: (data: object) => api.post('/admin/workflows/publish', data),
  snapshotDiff: () => api.get('/admin/workflows/snapshot-diff'),
  importSnapshot: (data: { overwrite_existing?: boolean; target_indices?: number[] }) => api.post('/admin/workflows/snapshot-import', data),
};

// Administrative Approvals
export const aaApi = {
  list: (params?: { status?: string; source_of_fund?: string; search?: string; sort_by?: string; sort_order?: string }) =>
    api.get('/administrative-approvals', { params }),
  get: (id: number) => api.get(`/administrative-approvals/${id}`),
  create: (data: {
    budget_file_id: number;
    quantity: number;
    item_description: string;
    gst_rate: number;
    total_cost?: number;
    gst_amount?: number;
    mode_of_procurement: string;
    sub_procurement_method?: string | null;
    justification: string;
    item_category: string;
    stock_availability: string;
    present_stock?: string | null;
    prev_file_no?: string | null;
    justification_procurement?: string | null;
    generic_specification_declaration: boolean;
    items?: Array<{ description: string; quantity: number; unit_cost: number; gst_rate: number }>;
    form_details?: Record<string, any>;
    laboratory_office?: string;
    nature_of_item?: string;
    basis_of_estimation?: string;
    estimated_amount?: number;
    bog_resolution_number?: string | null;
    fc_resolution_number?: string | null;
    draft_id?: number;
  }) => api.post('/administrative-approvals', data),
  saveDraft: (data: any, draftId?: number) => draftId
    ? api.put(`/administrative-approvals/${draftId}/draft`, data)
    : api.post('/administrative-approvals/draft', data),
  removeAttachment: (id: number, docType: string) => api.delete(`/administrative-approvals/${id}/attachments/${docType}`),
  action: (id: number, action: 'Approve' | 'Recommend & Forward' | 'Return' | 'Send Back' | 'Reject' | 'Resubmit', remarks: string, extraData?: any) =>
    api.post(`/administrative-approvals/${id}/action`, { action, remarks, ...extraData }),
  eligibleOpinionRecipients: (id: number) =>
    api.get(`/administrative-approvals/${id}/opinion/eligible-recipients`),
  facultyDirectory: (params?: { department_id?: number; search?: string; designation?: string; page?: number; page_size?: number }) =>
    api.get('/administrative-approvals/opinion/faculty-directory', { params }),
  seekOpinion: (id: number, data: {
    recipient_user_ids: number[];
    recipient_source?: string;
    subject?: string;
    remarks: string;
    attachments?: any[];
    response_policy?: 'optional' | 'all_required' | 'min_required';
    min_required_responses?: number;
  }) => api.post(`/administrative-approvals/${id}/opinion`, data),
  respondOpinion: (id: number, data: { opinion_id?: number; remarks: string; attachments?: any[] }) =>
    api.post(`/administrative-approvals/${id}/opinion/respond`, data),
  uploadAttachment: (id: number, file: File, docType?: string) => {
    const formData = new FormData();
    formData.append('file', file);
    const url = docType 
      ? `/administrative-approvals/${id}/attachment?doc_type=${docType}`
      : `/administrative-approvals/${id}/attachment`;
    return api.post(url, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
  },
};

// Notifications
export const notificationsApi = {
  list: () => api.get('/notifications'),
  unreadCount: () => api.get('/notifications/unread-count'),
  readAll: () => api.post('/notifications/read-all'),
  read: (id: number) => api.post(`/notifications/${id}/read`),
};


// Supporting Approvals (LPC, PAC, Nomination, GTE, Specifications)
export const supportingApprovalsApi = {
  list: (aaId?: number) =>
    api.get('/supporting-approvals', { params: aaId !== undefined ? { aa_id: aaId } : undefined }),
  get: (id: number) => api.get(`/supporting-approvals/${id}`),
  create: (data: {
    aa_id?: number;
    budget_file_id: number;
    financial_year?: string;
    procurement_mode: string;
    form_type: string;
    form_data: Record<string, any>;
  }) => api.post('/supporting-approvals', data),
  update: (id: number, formData: Record<string, any>) =>
    api.put(`/supporting-approvals/${id}`, { form_data: formData }),
  submit: (id: number) => api.post(`/supporting-approvals/${id}/submit`),
  act: (id: number, action: 'approve_forward' | 'approve' | 'reject' | 'return', remarks = '') =>
    api.post(`/supporting-approvals/${id}/act`, { action, remarks }),
  downloadPdf: (id: number) =>
    api.get(`/supporting-approvals/${id}/pdf`, { responseType: 'blob' }),
  eligibleOpinionRecipients: (id: number) =>
    api.get(`/supporting-approvals/${id}/eligible-opinion-recipients`),
  seekOpinion: (id: number, data: { referred_to_id: number; query: string; consultation_scope?: 'workflow' | 'all_staff' }) =>
    api.post(`/supporting-approvals/${id}/seek-opinion`, data),
  respondOpinion: (id: number, response: string) =>
    api.post(`/supporting-approvals/${id}/respond-opinion`, { response }),
};
