import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { ArrowUp, ArrowDown, Plus, Trash2, Edit, AlertTriangle, UserX, UserCheck, Key, Lock, Calendar, RefreshCw } from 'lucide-react';
import { adminApi, authApi } from '../../services/api';
import { queryKeys } from '../../config/queryKeys';
import { TitleSelect, DesignationSelect } from '../../components/UserFormFields';
import { toast } from 'react-hot-toast';
import { formatCurrency } from '../../utils/format';
import { REQUIREMENT_TYPES } from '../../config/prCreationQuestions';
import { DynamicWorkflowAdminPanel } from '../../components/admin/DynamicWorkflowAdminPanel';

export const SettingsPage: React.FC = () => {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<'workflows' | 'roles' | 'categories' | 'procurement' | 'users' | 'financial_years' | 'source_of_funds'>('workflows');
  
  // Workflows states
  const [selectedCat, setSelectedCat] = useState<number | null>(null);
  const [selectedProc, setSelectedProc] = useState<number | null>(null);
  const [selectedPurchaseType, setSelectedPurchaseType] = useState<'research' | 'others' | 'all'>('research');
  const [isWfModalOpen, setIsWfModalOpen] = useState(false);
  const [wfAssigneeType, setWfAssigneeType] = useState<'role' | 'tag' | 'group'>('role');

  // User tab states
  const [userSearch, setUserSearch] = useState('');
  const [userFilterRole, setUserFilterRole] = useState('');
  const [userFilterDept, setUserFilterDept] = useState('');
  const [isUserModalOpen, setIsUserModalOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<any>(null);

  // Role states
  const [isRoleModalOpen, setIsRoleModalOpen] = useState(false);
  const [isCustomGroupKey, setIsCustomGroupKey] = useState(false);

  // Category CRUD states
  const [isCatModalOpen, setIsCatModalOpen] = useState(false);
  const [editingCat, setEditingCat] = useState<any>(null);

  // Procurement CRUD states
  const [isProcModalOpen, setIsProcModalOpen] = useState(false);
  const [editingProc, setEditingProc] = useState<any>(null);

  // Source of Funds states
  const [isSofModalOpen, setIsSofModalOpen] = useState(false);
  const [editingSof, setEditingSof] = useState<any>(null);
  const [newSofName, setNewSofName] = useState('');
  const [newSofDescription, setNewSofDescription] = useState('');
  // Selected SoF filter for workflow tab: null = "Any Source of Fund" (default fallback)
  const [selectedSofId, setSelectedSofId] = useState<number | null>(null);
  // When true, AA workflow section shows the global default rows (category=null, proc=null)
  const [aaViewGlobal, setAaViewGlobal] = useState(false);

  // AA Workflow Add/Edit modal state
  const [isAaWfModalOpen, setIsAaWfModalOpen] = useState(false);
  const [editingAaWf, setEditingAaWf] = useState<any>(null);
  const [aaWfModalAssigneeType, setAaWfModalAssigneeType] = useState<'role' | 'group'>('group');
  const [aaWfModalGroup, setAaWfModalGroup] = useState('HOD');
  const [aaWfModalRoleId, setAaWfModalRoleId] = useState<number | null>(null);
  const [aaWfModalSkipCondition, setAaWfModalSkipCondition] = useState('');

  // Budget Category states
  const [newBudgetExpVal, setNewBudgetExpVal] = useState('');
  const [newBudgetItemVal, setNewBudgetItemVal] = useState('');
  const [showAddBudgetExp, setShowAddBudgetExp] = useState(false);
  const [showAddBudgetItem, setShowAddBudgetItem] = useState(false);
  const [newDesignationVal, setNewDesignationVal] = useState('');
  const [showAddDesignation, setShowAddDesignation] = useState(false);

  // Financial Year states
  const [isFyModalOpen, setIsFyModalOpen] = useState(false);

  // Workflow Draft / Preview / Publish states
  const [aaDraftSteps, setAaDraftSteps] = useState<any[] | null>(null);
  const [previewModule, setPreviewModule] = useState<'aa' | 'pr'>('aa');
  const [previewDeptId, setPreviewDeptId] = useState<number | ''>('');
  const [previewAmount, setPreviewAmount] = useState<string>('300000');
  const [previewResult, setPreviewResult] = useState<any>(null);
  const [previewLoading, setPreviewLoading] = useState(false);

  // Queries
  const { data: workflows = [] } = useQuery({ queryKey: queryKeys.admin.workflows, queryFn: () => adminApi.workflows().then(res => res.data) });
  const { data: aaWorkflows = [] } = useQuery({ queryKey: queryKeys.admin.aaWorkflows, queryFn: () => adminApi.aaWorkflows().then(res => res.data) });
  const { data: categories = [] } = useQuery({ queryKey: queryKeys.admin.categories, queryFn: () => adminApi.categories().then(res => res.data) });
  const { data: phases = [] } = useQuery({ queryKey: queryKeys.admin.phases, queryFn: () => adminApi.phases().then(res => res.data) });
  const { data: roles = [] } = useQuery({ queryKey: queryKeys.admin.roles, queryFn: () => adminApi.roles().then(res => res.data) });
  const { data: procs = [] } = useQuery({ queryKey: queryKeys.admin.procs, queryFn: () => adminApi.procurementMethods().then(res => res.data) });
  const { data: users = [] } = useQuery({ queryKey: queryKeys.admin.usersList, queryFn: () => adminApi.users().then(res => res.data) });
  const { data: depts = [] } = useQuery({ queryKey: queryKeys.admin.depts, queryFn: () => adminApi.departments().then(res => res.data) });
  const { data: fys = [] } = useQuery({ queryKey: queryKeys.admin.financialYears, queryFn: () => adminApi.financialYears().then(res => res.data) });
  const { data: budgetCats = { source_of_fund_categories: [], expenditure_categories: [], item_categories: [], added_by_dean: { source_of_fund: [], expenditure: [], item: [] } } } = useQuery({
    queryKey: queryKeys.budgets.categories,
    queryFn: () => adminApi.getCategories().then(res => res.data),
  });
  const { data: sourceOfFunds = [] } = useQuery({
    queryKey: queryKeys.admin.sourceOfFunds,
    queryFn: () => adminApi.sourceOfFunds().then(res => res.data),
  });
  const { data: designations = [] } = useQuery({
    queryKey: queryKeys.auth.designations,
    queryFn: () => authApi.designations().then(res => res.data)
  });
  const { data: workflowAudits = [], refetch: refetchAudits } = useQuery({
    queryKey: ['admin', 'workflowConfigAudits'],
    queryFn: () => adminApi.workflowConfigAudits().then(res => res.data),
  });
  const { data: snapshotDiffData, refetch: refetchSnapshotDiff } = useQuery({
    queryKey: ['admin', 'workflowSnapshotDiff'],
    queryFn: () => adminApi.snapshotDiff().then(res => res.data),
  });
  const pendingSnapshotDiffs = (snapshotDiffData?.rules || []).filter((r: any) => r.status !== 'in_sync');

  const filteredWfs = workflows.filter((w: any) => 
    w.category_id === selectedCat && 
    w.procurement_id === selectedProc &&
    w.purchase_type === selectedPurchaseType &&
    w.source_of_fund_id === selectedSofId
  ).sort((a: any, b: any) => a.step_order - b.step_order);

  const filteredAaWfs = aaWorkflows.filter((w: any) => {
    if (aaViewGlobal) {
      return w.category_id === null && w.procurement_id === null && w.source_of_fund_id === null && w.purchase_type === null;
    }
    return (
      w.category_id === selectedCat &&
      w.procurement_id === selectedProc &&
      w.purchase_type === (selectedPurchaseType === 'all' ? null : selectedPurchaseType) &&
      w.source_of_fund_id === selectedSofId
    );
  }).sort((a: any, b: any) => a.step_order - b.step_order);

  React.useEffect(() => {
    if (procs.length > 0 && selectedProc === null) {
      setSelectedProc(procs[0].id);
    }
  }, [procs, selectedProc]);

  React.useEffect(() => {
    if (selectedProc !== null && categories.length > 0) {
      const matchingCats = categories.filter((c: any) => c.procurement_id === selectedProc && c.is_active !== false);
      if (matchingCats.length > 0) {
        if (selectedCat === null || !matchingCats.some((c: any) => c.id === selectedCat)) {
          setSelectedCat(matchingCats[0].id);
        }
      } else {
        setSelectedCat(null);
      }
    }
  }, [selectedProc, categories, selectedCat]);

  // Workflow mutations
  const createWfMutation = useMutation({
    mutationFn: (data: any) => adminApi.createWorkflow(data),
    onSuccess: () => {
      toast.success('Step added');
      setIsWfModalOpen(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows });
    },
  });

  const deleteWfMutation = useMutation({
    mutationFn: (id: number) => adminApi.deleteWorkflow(id),
    onSuccess: () => {
      toast.success('Step removed');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error removing workflow step'),
  });

  const toggleWfMutation = useMutation({
    mutationFn: (id: number) => adminApi.toggleWorkflow(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows }),
  });

  const updateWfMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: any }) => adminApi.updateWorkflow(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error updating workflow step')
  });

  const resetWfMutation = useMutation({
    mutationFn: () => adminApi.resetWorkflow({ category_id: selectedCat, procurement_id: selectedProc, purchase_type: selectedPurchaseType === 'all' ? 'others' : selectedPurchaseType, source_of_fund_id: selectedSofId }),
    onSuccess: () => {
      toast.success('Workflows reset to default');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows });
    },
  });

  // Administrative Approval Workflow mutations
  const createAaWfMutation = useMutation({
    mutationFn: (data: any) => adminApi.createAaWorkflow(data),
    onSuccess: () => {
      toast.success('AA Step added');
      setIsAaWfModalOpen(false);
      setEditingAaWf(null);
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.aaWorkflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error adding AA step')
  });

  const deleteAaWfMutation = useMutation({
    mutationFn: (id: number) => adminApi.deleteAaWorkflow(id),
    onSuccess: () => {
      toast.success('AA Step removed');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.aaWorkflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error removing AA step')
  });

  const toggleAaWfMutation = useMutation({
    mutationFn: (id: number) => adminApi.toggleAaWorkflow(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.aaWorkflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error toggling AA step')
  });

  const updateAaWfMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: any }) => adminApi.updateAaWorkflow(id, data),
    onSuccess: () => {
      if (isAaWfModalOpen) {
        toast.success('AA Step updated');
        setIsAaWfModalOpen(false);
        setEditingAaWf(null);
      }
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.aaWorkflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error updating AA step')
  });

  const resetAaWfMutation = useMutation({
    mutationFn: () => {
      if (!aaViewGlobal && (!selectedCat || !selectedProc || !selectedPurchaseType)) {
        throw new Error('Please select category, procurement method, and purchase type first.');
      }
      return adminApi.resetAaWorkflow(
        aaViewGlobal
          ? { category_id: null, procurement_id: null, purchase_type: null, source_of_fund_id: null }
          : { category_id: selectedCat, procurement_id: selectedProc, purchase_type: selectedPurchaseType === 'all' ? null : selectedPurchaseType, source_of_fund_id: selectedSofId }
      );
    },
    onSuccess: (res: any) => {
      toast.success(res?.data?.message || 'AA Workflow updated');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.aaWorkflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error resetting AA steps')
  });

  // Source of Funds mutations
  const createSofMutation = useMutation({
    mutationFn: (data: any) => adminApi.createSourceOfFund(data),
    onSuccess: () => {
      toast.success('Source of fund created');
      setIsSofModalOpen(false);
      setNewSofName('');
      setNewSofDescription('');
      setEditingSof(null);
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.sourceOfFunds });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.categories });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error creating source of fund')
  });

  const updateSofMutation = useMutation({
    mutationFn: ({ id, data }: { id: number; data: any }) => adminApi.updateSourceOfFund(id, data),
    onSuccess: () => {
      toast.success('Source of fund updated');
      setIsSofModalOpen(false);
      setEditingSof(null);
      setNewSofName('');
      setNewSofDescription('');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.sourceOfFunds });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.categories });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error updating source of fund')
  });

  const toggleSofMutation = useMutation({
    mutationFn: (id: number) => adminApi.toggleSourceOfFund(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.sourceOfFunds });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.categories });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error toggling source of fund')
  });

  const deleteSofMutation = useMutation({
    mutationFn: (id: number) => adminApi.deleteSourceOfFund(id),
    onSuccess: () => {
      toast.success('Source of fund deleted');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.sourceOfFunds });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.categories });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error: ' + (err.response?.data?.detail || 'cannot delete'))
  });

  // Role mutation
  const createRoleMutation = useMutation({
    mutationFn: (data: any) => adminApi.createRole(data),
    onSuccess: () => {
      toast.success('Role added successfully');
      setIsRoleModalOpen(false);
      setIsCustomGroupKey(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.roles });
    },
    onError: (e: any) => {
      toast.error(e.response?.data?.detail || 'Failed to create role');
    }
  });

  const saveUserMutation = useMutation({
    mutationFn: ({ id, data }: { id?: number; data: any }) => 
      id ? adminApi.updateUser(id, data) : adminApi.createUser(data),
    onSuccess: (_, variables) => {
      toast.success(variables.id ? 'User updated successfully' : 'User created successfully');
      setIsUserModalOpen(false);
      setEditingUser(null);
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.usersList });
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows });
      queryClient.invalidateQueries({ queryKey: queryKeys.users.deptFaculty });
      queryClient.invalidateQueries({ queryKey: queryKeys.users.allFaculties });
      queryClient.invalidateQueries({ queryKey: queryKeys.users.allUsers });
      queryClient.invalidateQueries({ queryKey: queryKeys.users.directorNomination });
      queryClient.invalidateQueries({ queryKey: queryKeys.users.consultation });
      queryClient.invalidateQueries({ queryKey: queryKeys.users.rolloverCandidates });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to save user')
  });

  const resetPasswordMutation = useMutation({
    mutationFn: (id: number) => adminApi.resetPassword(id),
    onSuccess: () => toast.success('Password reset to default (Password@123)'),
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Failed to reset password')
  });

  // Category CRUD mutations
  const saveCatMutation = useMutation({
    mutationFn: (data: any) => editingCat 
      ? adminApi.updateCategory(editingCat.id, data) 
      : adminApi.createCategory(data),
    onSuccess: () => {
      toast.success(editingCat ? 'Category updated' : 'Category created');
      setIsCatModalOpen(false);
      setEditingCat(null);
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.categories });
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error saving category')
  });

  const deleteCatMutation = useMutation({
    mutationFn: (id: number) => adminApi.deleteCategory(id),
    onSuccess: () => {
      toast.success('Category and its workflow steps deleted');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.categories });
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Cannot delete category. It is referenced by existing purchase indents.')
  });

  // Procurement CRUD mutations
  const saveProcMutation = useMutation({
    mutationFn: (data: any) => editingProc 
      ? adminApi.updateProcurementMethod(editingProc.id, data) 
      : adminApi.createProcurementMethod(data),
    onSuccess: () => {
      toast.success(editingProc ? 'Procurement method updated' : 'Procurement method created');
      setIsProcModalOpen(false);
      setEditingProc(null);
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.procs });
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error saving procurement method')
  });

  const deleteProcMutation = useMutation({
    mutationFn: (id: number) => adminApi.deleteProcurementMethod(id),
    onSuccess: () => {
      toast.success('Procurement method and its workflow steps deleted');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.procs });
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Cannot delete procurement method. It is referenced by existing purchase indents.')
  });

  // Financial Year mutations
  const createFyMutation = useMutation({
    mutationFn: (data: any) => adminApi.createFinancialYear(data),
    onSuccess: () => {
      toast.success('Financial Year added successfully');
      setIsFyModalOpen(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.financialYears });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.financialYears });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.admin() });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.files() });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.overview() });
    },
    onError: (e: any) => {
      toast.error(e.response?.data?.detail || 'Failed to create financial year');
    }
  });

  const rolloverMutation = useMutation({
    mutationFn: () => adminApi.rolloverFinancialYear(),
    onSuccess: (res: any) => {
      toast.success(res.data?.message || 'Year-end rollover completed successfully');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.financialYears });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.financialYears });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.admin() });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.files() });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.overview() });
      queryClient.invalidateQueries({ queryKey: queryKeys.prs.all });
    },
    onError: (e: any) => {
      toast.error(e.response?.data?.detail || 'Rollover failed');
    }
  });

  const addBudgetCategoryMutation = useMutation({
    mutationFn: (data: { type: 'source_of_fund' | 'item'; value: string }) => adminApi.addCategory(data),
    onSuccess: () => {
      toast.success('Budget category added');
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.categories });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error adding budget category')
  });

  const deleteBudgetCategoryMutation = useMutation({
    mutationFn: ({ type, value }: { type: 'source_of_fund' | 'item'; value: string }) => adminApi.deleteBudgetCategory(type, value),
    onSuccess: () => {
      toast.success('Budget category deleted');
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.categories });
    },
    onError: (err: any) => toast.error(err.response?.data?.detail || 'Error deleting budget category')
  });

  const addDesignationMutation = useMutation({
    mutationFn: (value: string) => adminApi.addDesignation(value),
    onSuccess: () => {
      toast.success('Designation added');
      queryClient.invalidateQueries({ queryKey: queryKeys.auth.designations });
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to add designation');
    }
  });

  const deleteDesignationMutation = useMutation({
    mutationFn: (value: string) => adminApi.deleteDesignation(value),
    onSuccess: () => {
      toast.success('Designation removed');
      queryClient.invalidateQueries({ queryKey: queryKeys.auth.designations });
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to remove designation');
    }
  });

  const handleFyAddSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const formData = new FormData(e.currentTarget);
    const label = formData.get('label') as string;
    const start_date = formData.get('start_date') as string;
    const end_date = formData.get('end_date') as string;
    const is_active = formData.get('is_active') === 'on';
    const is_closed = formData.get('is_closed') === 'on';

    createFyMutation.mutate({
      label,
      start_date,
      end_date,
      is_active,
      is_closed,
    });
  };

  const handleRolloverClick = () => {
    if (window.confirm("WARNING: You are about to execute a Year-End Rollover.\n\n" +
      "This action will:\n" +
      "1. Deactivate and close the current financial year.\n" +
      "2. Activate the next financial year.\n" +
      "3. Automatically rollover all active/in-progress purchase indents to the new financial year.\n" +
      "4. Generate revised PI reference numbers (R-01, R-02, etc.) for the new year.\n" +
      "5. Transfer and lock the budget allocations for these items.\n\n" +
      "This operation is irreversible. Are you sure you want to proceed?")) {
      rolloverMutation.mutate();
    }
  };

  const handleMove = async (stepId: number, direction: 'up' | 'down') => {
    const step = workflows.find((w: any) => w.id === stepId);
    if (!step) return;

    const phaseSteps = [...workflows
      .filter((w: any) =>
        w.category_id === step.category_id &&
        w.procurement_id === step.procurement_id &&
        w.purchase_type === step.purchase_type &&
        w.phase_id === step.phase_id &&
        (w.source_of_fund_id || null) === (step.source_of_fund_id || null)
      )
      .sort((a: any, b: any) => a.step_order - b.step_order)];

    const index = phaseSteps.findIndex((w: any) => w.id === stepId);
    if (index === -1) return;
    if (direction === 'up' && index === 0) return;
    if (direction === 'down' && index === phaseSteps.length - 1) return;

    const targetIdx = direction === 'up' ? index - 1 : index + 1;
    [phaseSteps[index], phaseSteps[targetIdx]] = [phaseSteps[targetIdx], phaseSteps[index]];

    // Send the full ordered list so the backend renumbers 1,2,3... without gaps
    const stepIds = phaseSteps.map((s: any) => s.id);
    try {
      await adminApi.reorderWorkflows({ step_ids: stepIds });
      toast.success('Workflow reordered');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.workflows });
    } catch (e: any) {
      toast.error('Reordering failed');
    }
  };

  const handleMoveAa = async (stepId: number, direction: 'up' | 'down') => {
    const step = filteredAaWfs.find((w: any) => w.id === stepId);
    if (!step) return;

    const sortedSteps = [...filteredAaWfs].sort((a: any, b: any) => a.step_order - b.step_order);
    const index = sortedSteps.findIndex((w: any) => w.id === stepId);
    if (index === -1) return;

    if (direction === 'up' && index === 0) return;
    if (direction === 'down' && index === sortedSteps.length - 1) return;

    const targetIdx = direction === 'up' ? index - 1 : index + 1;
    
    const tempOrder = sortedSteps[index].step_order;
    sortedSteps[index].step_order = sortedSteps[targetIdx].step_order;
    sortedSteps[targetIdx].step_order = tempOrder;

    const stepIds = sortedSteps.sort((a: any, b: any) => a.step_order - b.step_order).map((s: any) => s.id);

    try {
      await adminApi.reorderAaWorkflows({ step_ids: stepIds });
      toast.success('AA Workflow reordered');
      queryClient.invalidateQueries({ queryKey: queryKeys.admin.aaWorkflows });
    } catch (e: any) {
      toast.error('Reordering failed');
    }
  };

  const handleWfAddSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const formData = new FormData(e.currentTarget);
    const data = Object.fromEntries(formData.entries());

    const payload: any = {
      category_id: Number(data.category_id),
      procurement_id: Number(data.procurement_id),
      purchase_type: String(data.purchase_type),
      phase_id: Number(data.phase_id),
      step_order: Number(data.step_order),
      source_of_fund_id: selectedSofId,
    };

    if (wfAssigneeType === 'tag') {
      payload.user_type = String(data.tag_user_type);
    } else {
      payload.user_type = String(data.step_action || 'verifier');
      if (wfAssigneeType === 'group') {
        payload.user_group = String(data.user_group);
      } else {
        payload.role_id = Number(data.role_id);
      }
    }

    payload.condition_field = data.condition_field ? String(data.condition_field) : null;
    if (payload.condition_field && data.condition_value !== undefined && data.condition_value !== '') {
      payload.condition_value = Number(data.condition_value);
      payload.condition_operator = String(data.condition_operator || '<');
    } else {
      payload.condition_value = null;
      payload.condition_operator = null;
    }
    
    payload.skip_condition = data.skip_condition ? String(data.skip_condition) : null;

    createWfMutation.mutate(payload);
  };

  const openAaWfModal = (existing?: any) => {
    if (existing) {
      setEditingAaWf(existing);
      if (existing.role_id) {
        setAaWfModalAssigneeType('role');
        setAaWfModalRoleId(existing.role_id);
        setAaWfModalGroup(existing.user_group || '');
      } else {
        setAaWfModalAssigneeType('group');
        setAaWfModalRoleId(null);
        setAaWfModalGroup(existing.user_group || 'HOD');
      }
      setAaWfModalSkipCondition(existing.skip_condition || '');
    } else {
      setEditingAaWf(null);
      setAaWfModalAssigneeType('group');
      setAaWfModalRoleId(null);
      setAaWfModalGroup('HOD');
      setAaWfModalSkipCondition('');
    }
    setIsAaWfModalOpen(true);
  };

  const handleAaWfModalSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const formData = new FormData(e.currentTarget);

    let roleId: number | null = null;
    let userGroup = '';
    if (aaWfModalAssigneeType === 'role') {
      roleId = Number(formData.get('role_id'));
      const matchingRole = roles.find((r: any) => r.id === roleId);
      userGroup = matchingRole ? matchingRole.name : 'Role';
    } else {
      userGroup = String(formData.get('user_group') || 'HOD');
    }
    const skipCondition = String(formData.get('skip_condition') || '').trim() || null;

    if (editingAaWf) {
      updateAaWfMutation.mutate({
        id: editingAaWf.id,
        data: { role_id: roleId, user_group: userGroup, skip_condition: skipCondition }
      });
    } else {
      const nextOrder = filteredAaWfs.length > 0 ? Math.max(...filteredAaWfs.map((w: any) => w.step_order)) + 1 : 1;
      createAaWfMutation.mutate({
        user_group: userGroup,
        role_id: roleId,
        step_order: nextOrder,
        skip_condition: skipCondition,
        category_id: aaViewGlobal ? null : selectedCat,
        procurement_id: aaViewGlobal ? null : selectedProc,
        purchase_type: aaViewGlobal || selectedPurchaseType === 'all' ? null : selectedPurchaseType,
        source_of_fund_id: aaViewGlobal ? null : selectedSofId
      });
    }
  };

  const handleUserSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const formData = new FormData(e.currentTarget);
    
    const is_active = formData.get('is_active') === 'on';
    const is_approved = formData.get('is_approved') === 'on';

    const data: any = {
      title: String(formData.get('title') || 'Mr.'),
      name: String(formData.get('name')),
      email: String(formData.get('email')),
      designation: String(formData.get('designation') || ''),
      role_id: formData.get('role_id') ? Number(formData.get('role_id')) : null,
      department_id: formData.get('department_id') ? Number(formData.get('department_id')) : null,
      is_active,
      is_approved,
    };
    
    const password = formData.get('password');
    if (password) {
      data.password = String(password);
    }

    if (editingUser) {
      saveUserMutation.mutate({ id: editingUser.id, data });
    } else {
      saveUserMutation.mutate({ data });
    }
  };

  const handleRoleAddSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const formData = new FormData(e.currentTarget);
    const data = Object.fromEntries(formData.entries());
    createRoleMutation.mutate(data);
  };

  const handleCatSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const formData = new FormData(e.currentTarget);
    const data: any = Object.fromEntries(formData.entries());
    data.min_amount = parseFloat(data.min_amount) || 0.0;
    data.max_amount = parseFloat(data.max_amount) || 0.0;
    data.is_active = data.is_active === 'true';
    if (data.procurement_id) {
      data.procurement_id = parseInt(data.procurement_id, 10);
    }
    data.requirement_type = data.requirement_type || null;

    saveCatMutation.mutate(data);
  };

  const handleProcSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const formData = new FormData(e.currentTarget);
    const data: any = Object.fromEntries(formData.entries());
    if (data.max_amount) {
      data.max_amount = parseFloat(data.max_amount);
    } else {
      delete data.max_amount;
    }
    if (data.form_schema && data.form_schema.trim() !== '') {
      try {
        data.form_schema = JSON.parse(data.form_schema);
      } catch (err) {
        toast.error('Invalid Form Schema JSON');
        return;
      }
    } else {
      data.form_schema = null;
    }

    saveProcMutation.mutate(data);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="page-header">System Config & Settings</h1>
          <p className="page-subtitle">Configure workflow steps, categories, procurement methods, and user roles</p>
        </div>
        <div className="flex flex-wrap border border-slate-200 rounded overflow-hidden shadow-sm bg-white self-start">
          <button 
            onClick={() => setActiveTab('workflows')} 
            className={`px-4 py-2 text-sm font-semibold transition ${activeTab === 'workflows' ? 'bg-[#1a3a6b] text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}
          >
            Workflows
          </button>
          <button 
            onClick={() => setActiveTab('categories')} 
            className={`px-4 py-2 text-sm font-semibold transition ${activeTab === 'categories' ? 'bg-[#1a3a6b] text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}
          >
            Categories
          </button>
          <button 
            onClick={() => setActiveTab('procurement')} 
            className={`px-4 py-2 text-sm font-semibold transition ${activeTab === 'procurement' ? 'bg-[#1a3a6b] text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}
          >
            Procurement Modes
          </button>
          <button 
            onClick={() => setActiveTab('users')} 
            className={`px-4 py-2 text-sm font-semibold transition ${activeTab === 'users' ? 'bg-[#1a3a6b] text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}
          >
            Users
          </button>
          <button 
            onClick={() => setActiveTab('roles')} 
            className={`px-4 py-2 text-sm font-semibold transition ${activeTab === 'roles' ? 'bg-[#1a3a6b] text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}
          >
            Roles
          </button>
          <button 
            onClick={() => setActiveTab('financial_years')} 
            className={`px-4 py-2 text-sm font-semibold transition ${activeTab === 'financial_years' ? 'bg-[#1a3a6b] text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}
          >
            Financial Years
          </button>
          <button 
            onClick={() => setActiveTab('source_of_funds')} 
            className={`px-4 py-2 text-sm font-semibold transition ${activeTab === 'source_of_funds' ? 'bg-[#1a3a6b] text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}
          >
            Source of Funds
          </button>
        </div>
      </div>

      {activeTab === 'workflows' && (
        <div className="space-y-6">
          {/* Purchase Constraints Selector */}
          <div className="card p-6 bg-white border border-slate-200 shadow-sm rounded-xl">
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-2">Procurement Method</label>
                <select value={selectedProc || ''} onChange={(e) => setSelectedProc(Number(e.target.value))} className="input-field w-full">
                  {procs.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-2">Purchase Category</label>
                <div className="flex flex-wrap gap-2">
                  {categories.filter((c: any) => c.procurement_id === selectedProc && c.is_active !== false).map((c: any) => (
                    <button key={c.id} onClick={() => setSelectedCat(c.id)} className={`px-3 py-1.5 rounded text-sm font-medium transition-colors ${selectedCat === c.id ? 'bg-[#1a3a6b] text-white' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'}`}>
                      {c.title} {c.requirement_type ? `(${c.requirement_type})` : '(Any Requirement)'}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <label htmlFor="filter-purchase-type" className="block text-sm font-medium text-slate-700 mb-2">Purchase Type</label>
                <select id="filter-purchase-type" value={selectedPurchaseType} onChange={(e) => setSelectedPurchaseType(e.target.value as 'research' | 'others' | 'all')} className="input-field w-full">
                  <option value="research">Research</option>
                  <option value="others">Others</option>
                  <option value="all">Any Purchase Type (AA Default)</option>
                </select>
              </div>
              <div>
                <label htmlFor="filter-source-of-fund" className="block text-sm font-medium text-slate-700 mb-2">Source of Fund</label>
                <select
                  id="filter-source-of-fund"
                  value={selectedSofId === null ? '' : String(selectedSofId)}
                  onChange={(e) => setSelectedSofId(e.target.value === '' ? null : Number(e.target.value))}
                  className="input-field w-full"
                >
                  <option value="">Any Source of Fund (Default)</option>
                  {(sourceOfFunds as any[]).map((f: any) => (
                    <option key={f.id} value={f.id}>{f.name}{!f.is_active ? ' (Inactive)' : ''}</option>
                  ))}
                </select>
              </div>
            </div>
          </div>

          {/* Standalone Administrative Approval Workflow */}
          <div className="card p-6 bg-white border border-slate-200 shadow-sm rounded-xl animate-fadeIn">
            <div className="flex justify-between items-center mb-4">
              <div>
                <h3 className="text-lg font-bold text-slate-800">1. Administrative Approval Workflow</h3>
                <p className="text-slate-500 text-xs mt-0.5">
                  {aaViewGlobal
                    ? 'Editing global defaults — these steps apply to ALL combinations that have no specific override.'
                    : 'Editing override for selected combination. Leave empty to use Global Default steps.'}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={async () => {
                    setPreviewModule('aa');
                    setPreviewLoading(true);
                    try {
                      const activeList = aaDraftSteps ?? filteredAaWfs;
                      const res = await adminApi.previewWorkflow({
                        module: 'aa',
                        procurement_id: selectedProc,
                        category_id: selectedCat,
                        purchase_type: selectedPurchaseType === 'all' ? 'others' : selectedPurchaseType,
                        source_of_fund_id: selectedSofId,
                        department_id: previewDeptId || (depts[0]?.id ?? null),
                        amount: Number(previewAmount) || 300000,
                        draft_steps: aaDraftSteps ? activeList : undefined,
                      });
                      setPreviewResult(res.data);
                    } catch (err: any) {
                      toast.error(err?.response?.data?.detail || 'Preview failed');
                    } finally {
                      setPreviewLoading(false);
                    }
                  }}
                  className="btn-secondary flex items-center gap-1 text-xs py-1.5 px-3 font-semibold"
                >
                  {previewLoading ? 'Previewing...' : 'Preview Sample File'}
                </button>
                {!aaViewGlobal && (
                  <button
                    type="button"
                    onClick={() => {
                      const globals = aaWorkflows
                        .filter((w: any) => w.category_id === null && w.procurement_id === null && w.purchase_type === null && w.source_of_fund_id === null)
                        .sort((a: any, b: any) => a.step_order - b.step_order)
                        .map((w: any, i: number) => ({ ...w, step_order: i + 1 }));
                      if (globals.length === 0) return toast.error('No global default steps to copy');
                      setAaDraftSteps(globals);
                      toast.success('Copied Global Default into draft. Review/Preview and click Publish Rule.');
                    }}
                    className="btn-secondary flex items-center gap-1 text-xs py-1.5 px-3 font-semibold"
                  >
                    Copy Global Rule
                  </button>
                )}
                {aaDraftSteps ? (
                  <>
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          const res = await adminApi.publishAaWorkflow({
                            category_id: aaViewGlobal ? null : selectedCat,
                            procurement_id: aaViewGlobal ? null : selectedProc,
                            purchase_type: aaViewGlobal ? null : (selectedPurchaseType === 'all' ? null : selectedPurchaseType),
                            source_of_fund_id: aaViewGlobal ? null : selectedSofId,
                            steps: aaDraftSteps.map((s: any) => ({
                              role_id: s.role_id || null,
                              user_group: s.user_group,
                              is_enabled: s.is_enabled !== false,
                              skip_condition: s.skip_condition || null,
                              action_config: s.action_config || null,
                            })),
                          });
                          setAaDraftSteps(null);
                          await queryClient.invalidateQueries({ queryKey: queryKeys.admin.aaWorkflows });
                          refetchAudits();
                          const pvRes = await adminApi.previewWorkflow({
                            module: 'aa',
                            procurement_id: selectedProc,
                            category_id: selectedCat,
                            purchase_type: selectedPurchaseType === 'all' ? 'others' : selectedPurchaseType,
                            source_of_fund_id: selectedSofId,
                            department_id: previewDeptId || (depts[0]?.id ?? null),
                            amount: Number(previewAmount) || 300000,
                          });
                          setPreviewResult(pvRes.data);
                          toast.success(`Published AA rule #${res.data?.rule_id || ''} v${res.data?.version || ''} by ${res.data?.published_by || 'Admin'}`);
                        } catch (err: any) {
                          toast.error(err?.response?.data?.detail || 'Publish failed');
                        }
                      }}
                      className="btn-primary flex items-center gap-1 text-xs py-1.5 px-3 font-semibold bg-emerald-600 hover:bg-emerald-700"
                    >
                      Publish Rule
                    </button>
                    <button
                      type="button"
                      onClick={() => setAaDraftSteps(null)}
                      className="btn-secondary text-xs py-1.5 px-3 font-semibold text-rose-600"
                    >
                      Discard Draft
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        const res = await adminApi.publishAaWorkflow({
                          category_id: aaViewGlobal ? null : selectedCat,
                          procurement_id: aaViewGlobal ? null : selectedProc,
                          purchase_type: aaViewGlobal ? null : (selectedPurchaseType === 'all' ? null : selectedPurchaseType),
                          source_of_fund_id: aaViewGlobal ? null : selectedSofId,
                          steps: [...filteredAaWfs]
                            .sort((a: any, b: any) => a.step_order - b.step_order)
                            .map((s: any) => ({
                              role_id: s.role_id || null,
                              user_group: s.user_group,
                              is_enabled: s.is_enabled !== false,
                              skip_condition: s.skip_condition || null,
                              action_config: s.action_config || null,
                            })),
                        });
                        await queryClient.invalidateQueries({ queryKey: queryKeys.admin.aaWorkflows });
                        refetchAudits();
                        const pvRes = await adminApi.previewWorkflow({
                          module: 'aa',
                          procurement_id: selectedProc,
                          category_id: selectedCat,
                          purchase_type: selectedPurchaseType === 'all' ? 'others' : selectedPurchaseType,
                          source_of_fund_id: selectedSofId,
                          department_id: previewDeptId || (depts[0]?.id ?? null),
                          amount: Number(previewAmount) || 300000,
                        });
                        setPreviewResult(pvRes.data);
                        toast.success(`Published AA snapshot #${res.data?.rule_id || ''} v${res.data?.version || ''}`);
                      } catch (err: any) {
                        toast.error(err?.response?.data?.detail || 'Publish failed');
                      }
                    }}
                    className="btn-secondary flex items-center gap-1 text-xs py-1.5 px-3 font-semibold text-emerald-700 border-emerald-300 bg-emerald-50 hover:bg-emerald-100"
                  >
                    Publish Snapshot
                  </button>
                )}
                <button
                  onClick={() => setAaViewGlobal(v => !v)}
                  className={`flex items-center gap-1 text-xs py-1.5 px-3 font-semibold rounded border transition-colors ${aaViewGlobal ? 'bg-amber-50 border-amber-400 text-amber-700' : 'bg-slate-50 border-slate-300 text-slate-600 hover:bg-slate-100'}`}
                >
                  {aaViewGlobal ? '← Back to Specific' : 'Edit Global Default'}
                </button>
                <button
                  onClick={() => {
                    const msg = aaViewGlobal
                      ? 'Reset global defaults to HOD → ADPD → Dean?'
                      : 'Remove override for this combination? It will fall back to Global Default steps.';
                    if (confirm(msg)) resetAaWfMutation.mutate();
                  }}
                  className="btn-secondary flex items-center gap-1 text-xs py-1.5 px-3 font-semibold"
                >
                  {aaViewGlobal ? 'Reset Global Defaults' : 'Remove Override'}
                </button>
                <button
                  onClick={() => openAaWfModal()}
                  className="btn-primary flex items-center gap-1.5 text-xs py-1.5 px-3 font-semibold"
                >
                  <Plus size={14} /> Add Step
                </button>
              </div>
            </div>

            <div className="space-y-3 mt-6">
              {filteredAaWfs.length === 0 ? (
                <p className="text-slate-500 italic p-4 text-center border border-dashed border-slate-300 rounded">
                  {aaViewGlobal
                    ? 'No global default steps found. Click "Reset Global Defaults" to restore HOD → ADPD → Dean, or "Add Step" to configure manually.'
                    : 'No override configured for this combination — Global Default steps will apply. Click "Add Step" to create a combination-specific override.'}
                </p>
              ) : (
                [...filteredAaWfs].sort((a: any, b: any) => a.step_order - b.step_order).map((wf: any, idx: number) => (
                  <div key={wf.id} className="flex items-center justify-between p-3 bg-slate-50 border border-slate-200 rounded-lg shadow-xs hover:shadow-sm transition-all duration-200">
                    <div className="flex items-center gap-4 flex-1">
                      <span className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold shrink-0 ${wf.is_enabled ? 'bg-[#1a3a6b] text-white' : 'bg-slate-300 text-slate-600'}`}>
                        {idx + 1}
                      </span>
                      <div className="flex-1 min-w-[200px]">
                        <select
                          aria-label={`AA step ${idx + 1} role or group`}
                          value={wf.role_id ? `role:${wf.role_id}` : `group:${wf.user_group}`}
                          onChange={(e) => {
                            const val = e.target.value;
                            if (val.startsWith('role:')) {
                              const roleId = Number(val.substring(5));
                              const matchingRole = roles.find((r: any) => r.id === roleId);
                              updateAaWfMutation.mutate({
                                id: wf.id,
                                data: { role_id: roleId, user_group: matchingRole ? matchingRole.name : 'Role' }
                              });
                            } else if (val.startsWith('group:')) {
                              const groupKey = val.substring(6);
                              updateAaWfMutation.mutate({
                                id: wf.id,
                                data: { role_id: null, user_group: groupKey }
                              });
                            }
                          }}
                          className={`font-semibold bg-transparent border-b border-dashed border-slate-300 hover:border-slate-500 focus:border-[#1a3a6b] focus:outline-none pr-6 py-0.5 max-w-full text-sm cursor-pointer ${wf.is_enabled ? 'text-slate-800' : 'text-slate-400 line-through'}`}
                        >
                          <optgroup label="Roles">
                            {roles.map((r: any) => (
                              <option key={r.id} value={`role:${r.id}`}>
                                {r.name}
                              </option>
                            ))}
                          </optgroup>
                          <optgroup label="User Groups">
                            <option value="group:faculty">Faculty Group</option>
                            <option value="group:hod">HOD Group</option>
                            <option value="group:verifier_da">Dealing Assistant Group</option>
                            <option value="group:verifier_sp">Superintendent / AR Group</option>
                            <option value="group:verifier_general">Associate Dean Group</option>
                            <option value="group:dean_approver">Dean Approver Group</option>
                            <option value="group:apex_approver">Apex Approver Group</option>
                            <option value="group:PI">PI</option>
                            <option value="group:Dean">Dean</option>
                            <option value="group:Director">Director</option>
                            <option value="group:HOD">HOD</option>
                            <option value="group:ADPD">ADPD</option>
                          </optgroup>
                        </select>
                        <p className="text-xs text-slate-500 mt-1">
                          Role/Group: <span className="font-semibold">{wf.user_group}</span>
                          {!wf.is_enabled && <span className="text-rose-500 font-bold ml-2">(Disabled)</span>}
                        </p>
                        <div className="mt-2 flex items-center gap-2 max-w-xs sm:max-w-md">
                          <span className="text-[10px] font-bold text-slate-450 uppercase shrink-0">Skip If:</span>
                          <input
                            type="text"
                            aria-label={`AA step ${idx + 1} skip condition`}
                            placeholder="e.g. aa.total_cost < 25000"
                            defaultValue={wf.skip_condition || ''}
                            onBlur={(e) => {
                              if (e.target.value !== (wf.skip_condition || '')) {
                                updateAaWfMutation.mutate({
                                  id: wf.id,
                                  data: { skip_condition: e.target.value.trim() || null }
                                });
                              }
                            }}
                            className="w-full text-xs bg-white border border-slate-200 rounded px-2 py-0.5 focus:outline-none focus:border-[#1a3a6b] font-mono text-slate-700"
                          />
                        </div>
                        <details className="mt-2 text-[11px] text-slate-600">
                          <summary className="cursor-pointer font-semibold text-[#1a3a6b] hover:underline">
                            Action Permissions &amp; Policies (Seek Opinion / Return / Resubmit)
                          </summary>
                          <div className="mt-2 p-2.5 bg-white border border-slate-200 rounded-lg grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
                            <label className="flex items-center gap-1.5">
                              <input
                                type="checkbox"
                                checked={wf.action_config?.seek_opinion_enabled !== false}
                                onChange={(e) =>
                                  updateAaWfMutation.mutate({
                                    id: wf.id,
                                    data: { action_config: { ...(wf.action_config || {}), seek_opinion_enabled: e.target.checked } },
                                  })
                                }
                              />
                              Enable Seek Opinion
                            </label>
                            <label className="flex items-center gap-1.5">
                              <input
                                type="checkbox"
                                checked={wf.action_config?.allow_previous_members !== false}
                                onChange={(e) =>
                                  updateAaWfMutation.mutate({
                                    id: wf.id,
                                    data: { action_config: { ...(wf.action_config || {}), allow_previous_members: e.target.checked } },
                                  })
                                }
                              />
                              Allow Previous Members
                            </label>
                            <label className="flex items-center gap-1.5">
                              <input
                                type="checkbox"
                                checked={wf.action_config?.allow_other_faculty !== false}
                                onChange={(e) =>
                                  updateAaWfMutation.mutate({
                                    id: wf.id,
                                    data: { action_config: { ...(wf.action_config || {}), allow_other_faculty: e.target.checked } },
                                  })
                                }
                              />
                              Allow Other Faculty
                            </label>
                            <label className="flex items-center gap-1.5">
                              <input
                                type="checkbox"
                                checked={wf.action_config?.return_enabled !== false}
                                onChange={(e) =>
                                  updateAaWfMutation.mutate({
                                    id: wf.id,
                                    data: { action_config: { ...(wf.action_config || {}), return_enabled: e.target.checked } },
                                  })
                                }
                              />
                              Enable Return
                            </label>
                            <select
                              value={wf.action_config?.opinion_response_policy || 'optional'}
                              onChange={(e) =>
                                updateAaWfMutation.mutate({
                                  id: wf.id,
                                  data: { action_config: { ...(wf.action_config || {}), opinion_response_policy: e.target.value } },
                                })
                              }
                              className="border border-slate-200 rounded px-1.5 py-0.5 bg-white text-[11px]"
                            >
                              <option value="optional">Opinion: Optional</option>
                              <option value="all_required">Opinion: All Required</option>
                              <option value="min_required">Opinion: Min Required</option>
                            </select>
                            <select
                              value={wf.action_config?.return_scope || 'any_previous'}
                              onChange={(e) =>
                                updateAaWfMutation.mutate({
                                  id: wf.id,
                                  data: { action_config: { ...(wf.action_config || {}), return_scope: e.target.value } },
                                })
                              }
                              className="border border-slate-200 rounded px-1.5 py-0.5 bg-white text-[11px]"
                            >
                              <option value="any_previous">Return: Any Previous Member</option>
                              <option value="immediate_previous">Return: Immediate Previous</option>
                            </select>
                            <select
                              value={wf.action_config?.resubmission_policy || 'reapprove_workflow'}
                              onChange={(e) =>
                                updateAaWfMutation.mutate({
                                  id: wf.id,
                                  data: { action_config: { ...(wf.action_config || {}), resubmission_policy: e.target.value } },
                                })
                              }
                              className="border border-slate-200 rounded px-1.5 py-0.5 bg-white text-[11px]"
                            >
                              <option value="reapprove_workflow">Resubmit: Full Workflow</option>
                              <option value="direct_to_returner">Resubmit: Direct to Returner</option>
                            </select>
                            <select
                              value={wf.action_config?.opinion_recipient_mode || 'multiple'}
                              onChange={(e) =>
                                updateAaWfMutation.mutate({
                                  id: wf.id,
                                  data: { action_config: { ...(wf.action_config || {}), opinion_recipient_mode: e.target.value } },
                                })
                              }
                              className="border border-slate-200 rounded px-1.5 py-0.5 bg-white text-[11px]"
                            >
                              <option value="multiple">Recipients: Multiple</option>
                              <option value="single">Recipients: Single</option>
                            </select>
                            <label className="flex items-center gap-1.5">
                              <input
                                type="checkbox"
                                checked={wf.action_config?.material_change_reapproval !== false}
                                onChange={(e) =>
                                  updateAaWfMutation.mutate({
                                    id: wf.id,
                                    data: { action_config: { ...(wf.action_config || {}), material_change_reapproval: e.target.checked } },
                                  })
                                }
                              />
                              Reapprove on Material Change
                            </label>
                          </div>
                        </details>
                      </div>
                    </div>

                    <div className="flex items-center gap-3">
                      <label className="flex items-center gap-1 text-xs text-slate-600 cursor-pointer font-medium">
                        <input
                          type="checkbox"
                          checked={wf.is_enabled}
                          onChange={() => toggleAaWfMutation.mutate(wf.id)}
                          className="rounded text-[#1a3a6b] focus:ring-[#1a3a6b] h-3.5 w-3.5"
                        />
                        Enabled
                      </label>
                      <div className="flex gap-1 border-l border-slate-200 pl-3">
                        <button
                          onClick={() => handleMoveAa(wf.id, 'up')}
                          disabled={idx === 0}
                          className="p-1 text-slate-400 hover:text-slate-800 disabled:opacity-30 disabled:hover:text-slate-400"
                          title="Move Up"
                        >
                          <ArrowUp size={16} />
                        </button>
                        <button
                          onClick={() => handleMoveAa(wf.id, 'down')}
                          disabled={idx === filteredAaWfs.length - 1}
                          className="p-1 text-slate-400 hover:text-slate-800 disabled:opacity-30 disabled:hover:text-slate-400"
                          title="Move Down"
                        >
                          <ArrowDown size={16} />
                        </button>
                        <button
                          onClick={() => openAaWfModal(wf)}
                          className="p-1 text-slate-400 hover:text-[#1a3a6b]"
                          title="Edit Step"
                        >
                          <Edit size={16} />
                        </button>
                        <button
                          onClick={() => {
                            if (confirm(`Remove this step from the Administrative Approval workflow?`)) {
                              deleteAaWfMutation.mutate(wf.id);
                            }
                          }}
                          className="p-1 text-slate-400 hover:text-rose-600"
                          title="Delete Step"
                        >
                          <Trash2 size={16} />
                        </button>
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="card p-6 bg-white border border-slate-200 shadow-sm rounded-xl">
            {/* Approval Steps - full width */}
            <div className="space-y-4">
              <div className="flex justify-between items-center mb-2">
                <h3 className="text-lg font-bold text-slate-800">Approval Steps</h3>
                <div className="flex gap-2">
                  <button onClick={() => { if(confirm('Reset all steps for this combination to default?')) resetWfMutation.mutate(); }} className="btn-secondary flex items-center gap-1.5 text-sm py-1.5 px-3">
                    Reset to Default
                  </button>
                  <button onClick={() => { setWfAssigneeType('role'); setIsWfModalOpen(true); }} className="btn-primary flex items-center gap-1.5 text-sm py-1.5 px-3">
                    <Plus size={16} /> Add Step
                  </button>
                </div>
              </div>

              <div className="space-y-4">
                  {filteredWfs.length === 0 ? (
                    <p className="text-slate-500 italic p-4 text-center border border-dashed border-slate-300 rounded">No workflow defined for this combination.</p>
                  ) : (
                    phases.map((phase: any) => {
                      const stepsInPhase = filteredWfs.filter((wf: any) => wf.phase_id === phase.id);
                      if (stepsInPhase.length === 0) return null;
                      return (
                        <div key={phase.id} className="space-y-2 border border-slate-100 bg-slate-50/50 p-3 rounded">
                          <h4 className="text-xs font-bold text-slate-500 uppercase tracking-wider flex items-center gap-1.5 pl-1">
                            <span className="w-1.5 h-1.5 rounded-full bg-[#1a3a6b]"></span>
                            {phase.phase_name}
                          </h4>
                          <div className="space-y-2">
                            {stepsInPhase.map((wf: any, phaseIdx: number) => {
                              return (
                                <div key={wf.id} className="flex items-center justify-between p-3 bg-white border border-slate-200 rounded shadow-xs">
                                  <div className="flex items-center gap-4 flex-1">
                                    <span className="w-6 h-6 rounded-full bg-[#1a3a6b] text-white flex items-center justify-center text-xs font-bold shrink-0">{phaseIdx + 1}</span>
                                    <div className="flex-1 min-w-[200px]">
                                      <select
                                        aria-label={`Step ${phaseIdx + 1} assignee in ${phase.phase_name}`}
                                        value={
                                          wf.user_type === 'purchase_initiator' ? 'tag:purchase_initiator' :
                                          wf.user_type === 'da_assigner' ? 'tag:da_assigner' :
                                          wf.user_type === 'verifier_da' ? 'tag:verifier_da' :
                                          wf.user_type === 'tech_evaluation' ? 'tag:tech_evaluation' :
                                          wf.user_type === 'user' ? `user:${wf.user_id}` :
                                          wf.role_id ? `role:${wf.role_id}` :
                                          wf.user_group ? `group:${wf.user_group}` : ''
                                        }
                                        onChange={(e) => {
                                          const val = e.target.value;
                                          const currentAction = ['verifier', 'approver'].includes(wf.user_type) ? wf.user_type : 'verifier';
                                          if (val.startsWith('tag:')) {
                                            const tag = val.substring(4);
                                            updateWfMutation.mutate({ id: wf.id, data: { user_type: tag } });
                                          } else if (val.startsWith('role:')) {
                                            const roleId = Number(val.substring(5));
                                            updateWfMutation.mutate({ id: wf.id, data: { role_id: roleId, user_type: currentAction } });
                                          } else if (val.startsWith('group:')) {
                                            const groupKey = val.substring(6);
                                            updateWfMutation.mutate({ id: wf.id, data: { user_group: groupKey, user_type: currentAction } });
                                          }
                                        }}
                                        className="font-semibold text-slate-800 bg-transparent border-b border-dashed border-slate-300 hover:border-slate-500 focus:border-[#1a3a6b] focus:outline-none pr-6 py-0.5 max-w-full text-sm cursor-pointer"
                                      >
                                        <optgroup label="Special Workflow Roles">
                                          <option value="tag:purchase_initiator">Purchase Initiator (Faculty)</option>
                                          <option value="tag:da_assigner">Superintendent (DA Assigner)</option>
                                          <option value="tag:verifier_da">Dealing Assistant (verifier_da)</option>
                                          <option value="tag:tech_evaluation">Committee (tech_evaluation)</option>
                                        </optgroup>
                                        <optgroup label="Roles">
                                          {roles.map((r: any) => (
                                            <option key={r.id} value={`role:${r.id}`}>
                                              {r.name}
                                            </option>
                                          ))}
                                        </optgroup>
                                        <optgroup label="User Groups">
                                          <option value="group:faculty">Faculty Group</option>
                                          <option value="group:hod">HOD Group</option>
                                          <option value="group:verifier_da">Dealing Assistant Group</option>
                                          <option value="group:verifier_sp">Superintendent / AR Group</option>
                                          <option value="group:verifier_general">Associate Dean Group</option>
                                          <option value="group:dean_approver">Dean Approver Group</option>
                                          <option value="group:apex_approver">Apex Approver Group</option>
                                        </optgroup>
                                      </select>
                                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1">
                                        <p className="text-xs text-slate-500 flex items-center gap-1.5">
                                          Order: {wf.step_order} | Action:
                                          {wf.user_type === 'approver' ? (
                                            <span className="px-1.5 py-0.5 bg-purple-100 text-purple-700 rounded text-[10px] font-bold uppercase tracking-wider">
                                              {wf.tender_vendors_threshold !== null && wf.tender_vendors_threshold !== undefined 
                                                ? `Approver (if bids ${wf.tender_vendors_comparison || '<='} ${wf.tender_vendors_threshold})` 
                                                : 'Approver (Ends Phase)'}
                                            </span>
                                          ) : wf.user_type === 'partial_approver' ? (
                                            <span className="px-1.5 py-0.5 bg-amber-100 text-amber-700 rounded text-[10px] font-bold uppercase tracking-wider">
                                              Partial Approver
                                            </span>
                                          ) : ['purchase_initiator', 'da_assigner', 'verifier_da', 'tech_evaluation'].includes(wf.user_type) ? (
                                            <span className="px-1.5 py-0.5 bg-amber-100 text-amber-700 rounded text-[10px] font-bold uppercase tracking-wider">
                                              {wf.user_type === 'purchase_initiator' ? 'Special: Purchase Initiator' :
                                               wf.user_type === 'verifier_da' ? 'Special: Dealing Assistant' :
                                               wf.user_type === 'da_assigner' ? 'Special: DA Assigner' :
                                               wf.user_type === 'tech_evaluation' ? 'Special: Tech Evaluation' :
                                               `Special: ${wf.user_type}`}
                                            </span>
                                          ) : (
                                            <span className="px-1.5 py-0.5 bg-blue-100 text-blue-700 rounded text-[10px] font-bold uppercase tracking-wider">
                                              {wf.tender_vendors_threshold !== null && wf.tender_vendors_threshold !== undefined 
                                                ? `Verifier (if bids ${wf.tender_vendors_comparison || '<='} ${wf.tender_vendors_threshold})` 
                                                : 'Verifier'}
                                            </span>
                                          )}
                                        </p>
                                        
                                        <div className="flex items-center gap-1 border-l border-slate-200 pl-3">
                                          <span className="text-[10px] font-bold text-slate-400 uppercase">Skip If:</span>
                                          <input
                                            type="text"
                                            aria-label={`Step ${phaseIdx + 1} skip condition in ${phase.phase_name}`}
                                            placeholder="e.g. pr.amount < 100000"
                                            value={wf.skip_condition || ''}
                                            onChange={(e) => {
                                              const cond = e.target.value;
                                              updateWfMutation.mutate({ id: wf.id, data: { skip_condition: cond || null } });
                                            }}
                                            className="w-40 text-[11px] bg-slate-50 border border-slate-200 rounded px-1.5 py-0.5 text-slate-600 focus:outline-none focus:border-[#1a3a6b]"
                                          />
                                        </div>
                                        
                                        {/* Committee size selector — only for tech_evaluation steps */}
                                        {wf.user_type === 'tech_evaluation' && (
                                          <div className="flex items-center gap-2 border-t border-slate-100 pt-2">
                                            <span className="text-[10px] font-bold text-slate-500 uppercase">Required Committee Members:</span>
                                            <select
                                              aria-label="Required committee members"
                                              value={wf.committee_size ?? ''}
                                              onChange={(e) => {
                                                const val = e.target.value;
                                                updateWfMutation.mutate({ id: wf.id, data: { committee_size: val ? Number(val) : null } });
                                              }}
                                              className="text-[11px] font-semibold bg-amber-50 border border-amber-300 rounded px-1.5 py-0.5 text-amber-800 cursor-pointer focus:outline-none focus:border-amber-500"
                                            >
                                              <option value="">Auto (all configured)</option>
                                              <option value="1">1 — Technical Expert 1 (HOD Nominee) — Cat 1</option>
                                              <option value="2">2 — Technical Expert 1 + 2 (HOD Nominees) — Cat 2</option>
                                              <option value="3">3 — HOD Nominees + Director Nominee — Cat 3</option>
                                            </select>
                                            {wf.committee_size && (
                                              <span className="text-[10px] text-amber-700 bg-amber-50 border border-amber-200 rounded px-1.5 py-0.5 font-semibold">
                                                {wf.committee_size === 1 ? '1 HOD Expert' : wf.committee_size === 2 ? '2 HOD Experts' : '2 HOD + 1 Director'}
                                              </span>
                                            )}
                                          </div>
                                        )}

                                        {!['purchase_initiator', 'da_assigner', 'verifier_da', 'tech_evaluation'].includes(wf.user_type) && (
                                          <div className="flex items-center gap-3">
                                            <div className="flex items-center gap-1">
                                              <span className="text-[10px] font-bold text-slate-400 uppercase">Action Type:</span>
                                              <select
                                                aria-label={`Step ${phaseIdx + 1} action type in ${phase.phase_name}`}
                                                value={wf.user_type}
                                                onChange={(e) => {
                                                  const newAction = e.target.value;
                                                  updateWfMutation.mutate({ id: wf.id, data: { user_type: newAction } });
                                                }}
                                                className="text-[11px] font-semibold bg-slate-50 border border-slate-200 rounded px-1.5 py-0.5 text-slate-600 cursor-pointer focus:outline-none focus:border-[#1a3a6b] hover:border-slate-300 transition-colors"
                                              >
                                                <option value="verifier">Verifier</option>
                                                <option value="approver">Approver</option>
                                                <option value="partial_approver">Partial Approver</option>
                                              </select>
                                            </div>

                                              <div className="flex items-center gap-2 border-l border-slate-200 pl-3">
                                                <div className="flex items-center gap-1">
                                                  <span className="text-[10px] font-bold text-slate-400 uppercase">Field:</span>
                                                  <select
                                                    aria-label={`Step ${phaseIdx + 1} condition field in ${phase.phase_name}`}
                                                    value={wf.condition_field || ''}
                                                    onChange={(e) => {
                                                      const val = e.target.value;
                                                      updateWfMutation.mutate({ id: wf.id, data: { condition_field: val || null } });
                                                    }}
                                                    className="text-[11px] font-semibold bg-slate-50 border border-slate-200 rounded px-1.5 py-0.5 text-slate-600 focus:outline-none focus:border-[#1a3a6b]"
                                                  >
                                                    <option value="">None</option>
                                                    <option value="qualified_vendor_count">Qualified Vendors</option>
                                                  </select>
                                                </div>
                                                {wf.condition_field && (
                                                  <>
                                                    <div className="flex items-center gap-1">
                                                      <span className="text-[10px] font-bold text-slate-400 uppercase">Op:</span>
                                                      <select
                                                        aria-label={`Step ${phaseIdx + 1} condition operator in ${phase.phase_name}`}
                                                        value={wf.condition_operator || '<'}
                                                        onChange={(e) => {
                                                          const op = e.target.value;
                                                          updateWfMutation.mutate({ id: wf.id, data: { condition_operator: op } });
                                                        }}
                                                        className="text-[11px] font-semibold bg-slate-50 border border-slate-200 rounded px-1.5 py-0.5 text-slate-600 focus:outline-none focus:border-[#1a3a6b]"
                                                      >
                                                        <option value="<">&lt;</option>
                                                        <option value="<=">&lt;=</option>
                                                        <option value=">">&gt;</option>
                                                        <option value=">=">&gt;=</option>
                                                        <option value="==">==</option>
                                                        <option value="!=">!=</option>
                                                      </select>
                                                    </div>
                                                    <div className="flex items-center gap-1">
                                                      <span className="text-[10px] font-bold text-slate-400 uppercase">Val:</span>
                                                      <input
                                                        type="number"
                                                        min="0"
                                                        placeholder="Value"
                                                        aria-label={`Step ${phaseIdx + 1} condition value in ${phase.phase_name}`}
                                                        value={wf.condition_value !== null && wf.condition_value !== undefined ? wf.condition_value : ''}
                                                        onChange={(e) => {
                                                          const val = e.target.value;
                                                          const value = val === '' ? null : parseInt(val);
                                                          updateWfMutation.mutate({ id: wf.id, data: { condition_value: value } });
                                                        }}
                                                        className="w-12 text-center text-[11px] font-semibold bg-slate-50 border border-slate-200 rounded px-1.5 py-0.5 text-slate-600 focus:outline-none focus:border-[#1a3a6b]"
                                                      />
                                                    </div>
                                                  </>
                                                )}
                                              </div>
                                          </div>
                                        )}
                                      </div>
                                    </div>
                                  </div>
                                  <div className="flex items-center gap-2">
                                    <button onClick={() => toggleWfMutation.mutate(wf.id)} className={`px-2 py-1 text-xs rounded font-medium ${wf.is_enabled ? 'bg-green-100 text-green-700 hover:bg-green-200' : 'bg-slate-200 text-slate-600 hover:bg-slate-300'}`}>
                                      {wf.is_enabled ? 'Enabled' : 'Disabled'}
                                    </button>
                                    <div className="w-px h-6 bg-slate-200 mx-1"></div>
                                    <button onClick={() => handleMove(wf.id, 'up')} disabled={phaseIdx === 0} className="p-1.5 text-slate-400 hover:text-slate-700 disabled:opacity-30 disabled:hover:text-slate-400">
                                      <ArrowUp size={18} />
                                    </button>
                                    <button onClick={() => handleMove(wf.id, 'down')} disabled={phaseIdx === stepsInPhase.length - 1} className="p-1.5 text-slate-400 hover:text-slate-700 disabled:opacity-30 disabled:hover:text-slate-400">
                                      <ArrowDown size={18} />
                                    </button>
                                    <div className="w-px h-6 bg-slate-200 mx-1"></div>
                                    <button
                                      onClick={() => {
                                        if (confirm('Remove this approval step? This cannot be undone. Active purchase indents at this step will be blocked.')) {
                                          deleteWfMutation.mutate(wf.id);
                                        }
                                      }}
                                      className="p-1.5 text-red-400 hover:text-red-600"
                                    >
                                      <Trash2 size={18} />
                                    </button>
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            </div>
            <DynamicWorkflowAdminPanel
              roles={roles}
              sourceOfFunds={sourceOfFunds}
              departments={depts}
            />

            {/* Sample File Preview & Publish History */}
            <div className="card p-6 bg-white border border-slate-200 shadow-sm rounded-xl space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h3 className="text-lg font-bold text-slate-800">Sample File Workflow Preview</h3>
                  <p className="text-xs text-slate-500">Test the matching rule, ordered steps, and resolved assignees before or after publishing.</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    aria-label="Preview module"
                    value={previewModule}
                    onChange={(e) => setPreviewModule(e.target.value as 'aa' | 'pr')}
                    className="input-field text-xs py-1.5"
                  >
                    <option value="aa">Administrative Approval</option>
                    <option value="pr">Purchase Request (Indent → PO)</option>
                    <option value="supporting_approval">Supporting Approvals</option>
                    <option value="delivery_grn">Delivery / GRN</option>
                    <option value="bill_passing">Bill Processing</option>
                  </select>
                  <select
                    aria-label="Preview department"
                    value={previewDeptId}
                    onChange={(e) => setPreviewDeptId(e.target.value ? Number(e.target.value) : '')}
                    className="input-field text-xs py-1.5"
                  >
                    <option value="">Select Department...</option>
                    {depts.map((d: any) => (
                      <option key={d.id} value={d.id}>{d.short_code} — {d.name}</option>
                    ))}
                  </select>
                  <input
                    type="number"
                    aria-label="Preview amount"
                    value={previewAmount}
                    onChange={(e) => setPreviewAmount(e.target.value)}
                    className="input-field text-xs py-1.5 w-28"
                    placeholder="Amount"
                  />
                  <button
                    type="button"
                    onClick={async () => {
                      setPreviewLoading(true);
                      try {
                        const res = await adminApi.previewWorkflow({
                          module: previewModule,
                          procurement_id: selectedProc,
                          category_id: selectedCat,
                          purchase_type: selectedPurchaseType === 'all' ? 'others' : selectedPurchaseType,
                          source_of_fund_id: selectedSofId,
                          department_id: previewDeptId || (depts[0]?.id ?? null),
                          amount: Number(previewAmount) || 300000,
                        });
                        setPreviewResult(res.data);
                      } catch (err: any) {
                        toast.error(err?.response?.data?.detail || 'Preview failed');
                      } finally {
                        setPreviewLoading(false);
                      }
                    }}
                    className="btn-primary text-xs py-1.5 px-3"
                  >
                    {previewLoading ? 'Running...' : 'Run Preview'}
                  </button>
                </div>
              </div>

              {previewResult && (
                <div className="bg-slate-50 border border-slate-200 rounded-lg p-4 space-y-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase ${previewResult.matched_scope?.source === 'draft' ? 'bg-amber-100 text-amber-800' : 'bg-blue-100 text-[#1a3a6b]'}`}>
                        {previewResult.matched_scope?.source === 'draft' ? 'Draft Preview' : 'Published Preview'}
                      </span>
                      <span className="font-semibold text-slate-700">
                        {previewResult.matched_scope?.module?.toUpperCase()} · {previewResult.matched_scope?.procurement_name || 'Proc'} · ₹{Number(previewResult.matched_scope?.amount || 0).toLocaleString('en-IN')} · v{previewResult.matched_scope?.version ?? 1}
                        {previewResult.matched_scope?.rule_id && ` · Rule: ${previewResult.matched_scope.rule_id}`}
                        {previewResult.matched_scope?.rule_ids?.length > 0 && ` (IDs: ${previewResult.matched_scope.rule_ids.join(', ')})`}
                      </span>
                      {previewResult.matched_scope?.apex_role && (
                        <span className="px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 font-bold text-[10px] uppercase">
                          Apex: {previewResult.matched_scope.apex_role}
                        </span>
                      )}
                    </div>
                    <span className={`px-2 py-0.5 rounded-full font-bold ${previewResult.valid ? 'bg-emerald-100 text-emerald-700' : 'bg-amber-100 text-amber-800'}`}>
                      {previewResult.valid ? 'Valid & Resolvable' : 'Warnings Found'}
                    </span>
                  </div>
                  {previewResult.warnings?.length > 0 && (
                    <div className="bg-amber-50 border border-amber-200 text-amber-800 p-2.5 rounded space-y-1">
                      {previewResult.warnings.map((w: string, i: number) => <div key={i}>• {w}</div>)}
                    </div>
                  )}
                  <div className="space-y-1.5">
                    {(previewResult.steps || []).map((s: any, i: number) => (
                      <div key={i} className="flex flex-wrap items-center justify-between gap-2 bg-white border border-slate-200 rounded px-3 py-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-bold text-[#1a3a6b]">{s.phase_name} #{s.step_order}</span>
                          <span className="font-semibold text-slate-800">{s.user_group}</span>
                          {s.is_apex ? (
                            <span className="px-1.5 py-0.5 rounded bg-indigo-100 text-indigo-800 text-[10px] font-bold uppercase">
                              Apex Authority
                            </span>
                          ) : Array.isArray(s.available_actions) && s.available_actions.length > 0 ? (
                            <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 text-[10px] font-semibold">
                              Intermediate
                            </span>
                          ) : null}
                          {Array.isArray(s.available_actions) && s.available_actions.length > 0 && (
                            <span className="text-[10px] text-slate-500">
                              [{s.available_actions.join(', ')}]
                            </span>
                          )}
                        </div>
                        <div className="text-slate-600">
                          {s.assignees?.length > 0
                            ? s.assignees.map((a: any) => `${a.name} (${a.email})`).join(', ')
                            : <span className="text-amber-700">{s.warning || 'Unresolved'}</span>}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="card p-6 bg-white border border-slate-200 shadow-sm rounded-xl space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-base font-bold text-slate-800">Workflow Publish &amp; Configuration Audit Log</h3>
                {pendingSnapshotDiffs.length > 0 && (
                  <button
                    type="button"
                    onClick={async () => {
                      if (!confirm(`Bundled snapshot differs on ${pendingSnapshotDiffs.length} rule(s). Apply bundled snapshot rules to local DB?`)) return;
                      const res = await adminApi.importSnapshot({ overwrite_existing: true });
                      await queryClient.invalidateQueries({ queryKey: queryKeys.admin.aaWorkflows });
                      refetchAudits();
                      refetchSnapshotDiff();
                      toast.success(`Imported ${res.data?.imported_count || 0} bundled workflow rule(s).`);
                    }}
                    className="btn-secondary text-xs py-1 px-2.5 border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100"
                  >
                    Apply Bundled Snapshot ({pendingSnapshotDiffs.length} diff)
                  </button>
                )}
              </div>
              {workflowAudits.length === 0 ? (
                <p className="text-xs text-slate-500">No workflow configuration changes recorded yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 text-slate-600 uppercase">
                      <tr>
                        <th className="px-3 py-2">Version</th>
                        <th className="px-3 py-2">Type</th>
                        <th className="px-3 py-2">Action</th>
                        <th className="px-3 py-2">Published By</th>
                        <th className="px-3 py-2">When</th>
                      </tr>
                    </thead>
                    <tbody>
                      {workflowAudits.slice(0, 15).map((a: any) => (
                        <tr key={a.id} className="border-t border-slate-100">
                          <td className="px-3 py-2 font-mono">v{a.version}</td>
                          <td className="px-3 py-2 uppercase">{a.workflow_type}</td>
                          <td className="px-3 py-2 font-semibold">{a.action}</td>
                          <td className="px-3 py-2">{a.changed_by_name}</td>
                          <td className="px-3 py-2 text-slate-500">{a.created_at ? new Date(a.created_at).toLocaleString('en-IN') : '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
      )}

      {activeTab === 'categories' && (
        <div className="space-y-6">
          <div className="card p-6 bg-white border border-slate-200">
            <div className="flex justify-between items-center mb-6">
              <div>
                <h3 className="text-lg font-bold text-slate-800">Purchase Categories</h3>
                <p className="text-sm text-slate-500 font-medium mt-0.5">Define purchase category bounds for validation</p>
              </div>
              <button 
                onClick={() => { setEditingCat(null); setIsCatModalOpen(true); }} 
                className="btn-primary flex items-center gap-1.5 text-sm py-1.5 px-3 font-semibold"
              >
                <Plus size={16} /> Add Category
              </button>
            </div>

            <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-xs text-amber-700 flex items-start gap-2 mb-6">
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
              <div>
                <span className="font-bold">Cascade Deletion Warning:</span> Deleting a Purchase Category will immediately cascade and delete all associated workflow steps in the settings. If a category is already referenced by submitted purchase indents, deletion will be blocked by the server database.
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left text-slate-700">
                <thead>
                  <tr className="bg-slate-50 text-slate-500 text-xs uppercase border-b border-slate-200">
                    <th className="px-6 py-3 font-bold">Category Title</th>
                    <th className="px-6 py-3 font-bold">Procurement Method</th>
                    <th className="px-6 py-3 font-bold">Nature of Requirement</th>
                    <th className="px-6 py-3 font-bold">Min Bound</th>
                    <th className="px-6 py-3 font-bold">Max Bound</th>
                    <th className="px-6 py-3 font-bold">Status</th>
                    <th className="px-6 py-3 font-bold">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {categories.map((c: any) => {
                    const procName = procs.find((p: any) => p.id === c.procurement_id)?.name || 'Unknown';
                    return (
                      <tr key={c.id} className="hover:bg-slate-50">
                        <td className="px-6 py-4 font-bold text-slate-800">{c.title}</td>
                        <td className="px-6 py-4 font-semibold text-slate-600">{procName}</td>
                        <td className="px-6 py-4 text-slate-600 font-medium">{c.requirement_type || 'Any Requirement'}</td>
                        <td className="px-6 py-4 font-semibold text-slate-600">{formatCurrency(c.min_amount)}</td>
                        <td className="px-6 py-4 font-semibold text-slate-600">
                          {c.max_amount >= 99999999 ? 'No Limit' : formatCurrency(c.max_amount)}
                        </td>
                        <td className="px-6 py-4">
                          <span className={`px-2 py-0.5 rounded text-xs font-bold ${c.is_active ? 'bg-green-100 text-green-700' : 'bg-slate-100 text-slate-500'}`}>
                            {c.is_active ? 'Active' : 'Inactive'}
                          </span>
                        </td>
                        <td className="px-6 py-4 flex gap-2">
                          <button 
                            onClick={() => { setEditingCat(c); setIsCatModalOpen(true); }} 
                            className="p-1 text-slate-400 hover:text-blue-600"
                            title="Edit"
                          >
                            <Edit size={16} />
                          </button>
                          <button 
                            onClick={() => {
                              if (confirm(`Are you sure you want to delete category "${c.title}"? This will delete all workflow steps linked to this category.`)) {
                                deleteCatMutation.mutate(c.id);
                              }
                            }}
                            className="p-1 text-slate-400 hover:text-rose-600"
                            title="Delete"
                          >
                            <Trash2 size={16} />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {/* Budget Categories Section */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {/* Sources of Fund Card */}
            <div className="card p-6 bg-white border border-slate-200">
              <div className="flex justify-between items-center mb-4">
                <div>
                  <h3 className="text-lg font-bold text-slate-800">Sources of Fund</h3>
                  <p className="text-xs text-slate-500 font-medium mt-0.5">Budget allocation sources (e.g. CAPEX, OPEX)</p>
                </div>
                {!showAddBudgetExp ? (
                  <button
                    onClick={() => setShowAddBudgetExp(true)}
                    className="btn-primary flex items-center gap-1 text-xs py-1.5 px-3 font-semibold"
                  >
                    <Plus size={14} /> Add
                  </button>
                ) : null}
              </div>

              {showAddBudgetExp && (
                <div className="flex gap-2 mb-4 p-3 bg-slate-50 border border-slate-200 rounded-md">
                  <input
                    type="text"
                    placeholder="Enter category name..."
                    value={newBudgetExpVal}
                    onChange={(e) => setNewBudgetExpVal(e.target.value)}
                    className="input-field flex-1 text-xs py-1"
                  />
                  <button
                    onClick={() => {
                      if (!newBudgetExpVal.trim()) return;
                      addBudgetCategoryMutation.mutate({ type: 'source_of_fund', value: newBudgetExpVal.trim() });
                      setNewBudgetExpVal('');
                      setShowAddBudgetExp(false);
                    }}
                    className="btn-primary py-1 px-3 text-xs"
                    disabled={addBudgetCategoryMutation.isPending}
                  >
                    Save
                  </button>
                  <button
                    onClick={() => {
                      setShowAddBudgetExp(false);
                      setNewBudgetExpVal('');
                    }}
                    className="btn-secondary py-1 px-3 text-xs"
                  >
                    Cancel
                  </button>
                </div>
              )}

              <div className="divide-y divide-slate-100 max-h-80 overflow-y-auto border border-slate-200 rounded-md">
                {budgetCats.source_of_fund_categories?.map((cat: string) => {
                  return (
                    <div key={cat} className="flex justify-between items-center px-4 py-2.5 hover:bg-slate-50 transition-colors">
                      <span className="font-semibold text-sm text-slate-800">{cat}</span>
                      <button
                        onClick={() => {
                          if (confirm(`Are you sure you want to delete fund source category "${cat}"?`)) {
                            deleteBudgetCategoryMutation.mutate({ type: 'source_of_fund', value: cat });
                          }
                        }}
                        className="text-slate-400 hover:text-rose-600 p-1"
                        title="Delete"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Item Categories Card */}
            <div className="card p-6 bg-white border border-slate-200">
              <div className="flex justify-between items-center mb-4">
                <div>
                  <h3 className="text-lg font-bold text-slate-800">Item Categories</h3>
                  <p className="text-xs text-slate-500 font-medium mt-0.5">Asset classification types (e.g. computer, software)</p>
                </div>
                {!showAddBudgetItem ? (
                  <button
                    onClick={() => setShowAddBudgetItem(true)}
                    className="btn-primary flex items-center gap-1 text-xs py-1.5 px-3 font-semibold"
                  >
                    <Plus size={14} /> Add
                  </button>
                ) : null}
              </div>

              {showAddBudgetItem && (
                <div className="flex gap-2 mb-4 p-3 bg-slate-50 border border-slate-200 rounded-md">
                  <input
                    type="text"
                    placeholder="Enter category name..."
                    value={newBudgetItemVal}
                    onChange={(e) => setNewBudgetItemVal(e.target.value)}
                    className="input-field flex-1 text-xs py-1"
                  />
                  <button
                    onClick={() => {
                      if (!newBudgetItemVal.trim()) return;
                      addBudgetCategoryMutation.mutate({ type: 'item', value: newBudgetItemVal.trim() });
                      setNewBudgetItemVal('');
                      setShowAddBudgetItem(false);
                    }}
                    className="btn-primary py-1 px-3 text-xs"
                    disabled={addBudgetCategoryMutation.isPending}
                  >
                    Save
                  </button>
                  <button
                    onClick={() => {
                      setShowAddBudgetItem(false);
                      setNewBudgetItemVal('');
                    }}
                    className="btn-secondary py-1 px-3 text-xs"
                  >
                    Cancel
                  </button>
                </div>
              )}

              <div className="divide-y divide-slate-100 max-h-80 overflow-y-auto border border-slate-200 rounded-md">
                {budgetCats.item_categories?.map((cat: string) => {
                  return (
                    <div key={cat} className="flex justify-between items-center px-4 py-2.5 hover:bg-slate-50 transition-colors">
                      <span className="font-semibold text-sm text-slate-800">{cat}</span>
                      <button
                        onClick={() => {
                          if (confirm(`Are you sure you want to delete item category "${cat}"?`)) {
                            deleteBudgetCategoryMutation.mutate({ type: 'item', value: cat });
                          }
                        }}
                        className="text-slate-400 hover:text-rose-600 p-1"
                        title="Delete"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Designations Management Section */}
          <div className="mt-8 border-t border-slate-200 pt-8">
            <div className="max-w-md card p-6 bg-white border border-slate-200">
              <div className="flex justify-between items-center mb-4">
                <div>
                  <h3 className="text-lg font-bold text-slate-800">User Designations</h3>
                  <p className="text-xs text-slate-500 font-medium mt-0.5">Manage professional roles used for user onboarding and approval verification</p>
                </div>
                {!showAddDesignation ? (
                  <button
                    onClick={() => setShowAddDesignation(true)}
                    className="btn-primary flex items-center gap-1 text-xs py-1.5 px-3 font-semibold"
                  >
                    <Plus size={14} /> Add
                  </button>
                ) : null}
              </div>

              {showAddDesignation && (
                <div className="flex gap-2 mb-4 p-3 bg-slate-50 border border-slate-200 rounded-md">
                  <input
                    type="text"
                    placeholder="Enter designation name..."
                    value={newDesignationVal}
                    onChange={(e) => setNewDesignationVal(e.target.value)}
                    className="input-field flex-1 text-xs py-1"
                  />
                  <button
                    onClick={() => {
                      if (!newDesignationVal.trim()) return;
                      addDesignationMutation.mutate(newDesignationVal.trim());
                      setNewDesignationVal('');
                      setShowAddDesignation(false);
                    }}
                    className="btn-primary py-1 px-3 text-xs"
                    disabled={addDesignationMutation.isPending}
                  >
                    Save
                  </button>
                  <button
                    onClick={() => {
                      setShowAddDesignation(false);
                      setNewDesignationVal('');
                    }}
                    className="btn-secondary py-1 px-3 text-xs"
                  >
                    Cancel
                  </button>
                </div>
              )}

              <div className="divide-y divide-slate-100 max-h-80 overflow-y-auto border border-slate-200 rounded-md">
                {designations.map((desig: string) => {
                  return (
                    <div key={desig} className="flex justify-between items-center px-4 py-2.5 hover:bg-slate-50 transition-colors">
                      <span className="font-semibold text-sm text-slate-800">{desig}</span>
                      <button
                        onClick={() => {
                          if (confirm(`Are you sure you want to delete designation "${desig}"?`)) {
                            deleteDesignationMutation.mutate(desig);
                          }
                        }}
                        className="text-slate-400 hover:text-rose-600 p-1"
                        title="Delete"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'procurement' && (
        <div className="space-y-6">
          <div className="card p-6 bg-white border border-slate-200">
            <div className="flex justify-between items-center mb-6">
              <div>
                <h3 className="text-lg font-bold text-slate-800">Procurement Modes</h3>
                <p className="text-sm text-slate-500 font-medium mt-0.5">Manage purchasing channels and max limits</p>
              </div>
              <button 
                onClick={() => { setEditingProc(null); setIsProcModalOpen(true); }} 
                className="btn-primary flex items-center gap-1.5 text-sm py-1.5 px-3 font-semibold"
              >
                <Plus size={16} /> Add Procurement Mode
              </button>
            </div>

            <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-xs text-amber-700 flex items-start gap-2 mb-6">
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
              <div>
                <span className="font-bold">Cascade Deletion Warning:</span> Deleting a Procurement Mode will immediately cascade and delete all associated workflow steps in the settings. If a mode is already referenced by submitted purchase indents, deletion will be blocked by the server database.
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left text-slate-700">
                <thead>
                  <tr className="bg-slate-50 text-slate-500 text-xs uppercase border-b border-slate-200">
                    <th className="px-6 py-3 font-bold">Mode Name</th>
                    <th className="px-6 py-3 font-bold">Description</th>
                    <th className="px-6 py-3 font-bold">Maximum Limit</th>
                    <th className="px-6 py-3 font-bold">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {procs.map((p: any) => (
                    <tr key={p.id} className="hover:bg-slate-50">
                      <td className="px-6 py-4 font-bold text-slate-800">{p.name}</td>
                      <td className="px-6 py-4 text-slate-500 text-xs">{p.description || '-'}</td>
                      <td className="px-6 py-4 font-semibold text-slate-600">
                        {p.max_amount !== null && p.max_amount !== undefined ? formatCurrency(p.max_amount) : 'No Limit'}
                      </td>
                      <td className="px-6 py-4 flex gap-2">
                        <button 
                          onClick={() => { setEditingProc(p); setIsProcModalOpen(true); }} 
                          className="p-1 text-slate-400 hover:text-blue-600"
                          title="Edit"
                        >
                          <Edit size={16} />
                        </button>
                        <button 
                          onClick={() => {
                            if (confirm(`Are you sure you want to delete procurement mode "${p.name}"? This will delete all workflow steps linked to this mode.`)) {
                              deleteProcMutation.mutate(p.id);
                            }
                          }}
                          className="p-1 text-slate-400 hover:text-rose-600"
                          title="Delete"
                        >
                          <Trash2 size={16} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'users' && (
        <div className="space-y-6">
          <div className="card p-6 bg-white border border-slate-200">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-6">
              <div>
                <h3 className="text-lg font-bold text-slate-800">User Directory</h3>
                <p className="text-sm text-slate-500 font-medium mt-0.5">Manage user profiles, departments, and roles. Determins authorization and visibility scopes.</p>
              </div>
              <button 
                onClick={() => { setEditingUser(null); setIsUserModalOpen(true); }} 
                className="btn-primary flex items-center gap-1.5 text-sm py-1.5 px-3 font-semibold"
              >
                <Plus size={16} /> Add User
              </button>
            </div>

            {/* Search & Filter Bar */}
            <div className="flex flex-wrap gap-3 mb-5 p-3 bg-slate-50 border border-slate-200 rounded-lg">
              <input
                type="text"
                placeholder="Search by name or email..."
                value={userSearch}
                onChange={(e) => setUserSearch(e.target.value)}
                className="input-field flex-1 min-w-[200px] text-sm"
              />
              <select
                value={userFilterDept}
                onChange={(e) => setUserFilterDept(e.target.value)}
                className="input-field min-w-[160px] text-sm"
              >
                <option value="">All Departments</option>
                {depts.map((d: any) => (
                  <option key={d.id} value={d.id}>{d.short_code} — {d.name}</option>
                ))}
              </select>
              <select
                value={userFilterRole}
                onChange={(e) => setUserFilterRole(e.target.value)}
                className="input-field min-w-[160px] text-sm"
              >
                <option value="">All Roles</option>
                {roles.map((r: any) => (
                  <option key={r.id} value={r.id}>{r.name}</option>
                ))}
              </select>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left text-slate-700">
                <thead>
                  <tr className="bg-slate-50 text-slate-500 text-xs uppercase border-b border-slate-200">
                    <th className="px-5 py-3 font-bold">Name</th>
                    <th className="px-5 py-3 font-bold">Email</th>
                    <th className="px-5 py-3 font-bold">Department</th>
                    <th className="px-5 py-3 font-bold">Role Assignment</th>
                    <th className="px-5 py-3 font-bold">Status</th>
                    <th className="px-5 py-3 font-bold w-32">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {users
                    .filter((u: any) => {
                      if (userSearch && !u.name.toLowerCase().includes(userSearch.toLowerCase()) && !u.email.toLowerCase().includes(userSearch.toLowerCase())) return false;
                      if (userFilterRole && u.role_id !== Number(userFilterRole)) return false;
                      if (userFilterDept && u.department_id !== Number(userFilterDept)) return false;
                      return true;
                    })
                    .map((u: any) => {
                      const dept = depts.find((d: any) => d.id === u.department_id);
                      const currentRole = roles.find((r: any) => r.id === u.role_id);
                      return (
                        <tr key={u.id} className="hover:bg-slate-50 transition-colors">
                          <td className="px-5 py-3">
                            <div className="font-bold text-slate-800">{u.title ? `${u.title} ` : ''}{u.name}</div>
                            {u.is_approved ? null : (
                              <span className="text-[10px] font-bold text-amber-600 bg-amber-50 px-1.5 py-0.5 rounded">Pending Approval</span>
                            )}
                          </td>
                          <td className="px-5 py-3 text-xs font-mono text-slate-500">{u.email}</td>
                          <td className="px-5 py-3">
                            {dept ? (
                              <span className="bg-slate-100 text-slate-700 px-2 py-0.5 rounded text-xs font-bold">
                                {dept.short_code}
                              </span>
                            ) : (
                              <span className="text-slate-400 text-xs">—</span>
                            )}
                          </td>
                          <td className="px-5 py-3">
                            <div className="flex items-center gap-2">
                              {currentRole && (
                                <span className={`shrink-0 w-2 h-2 rounded-full ${
                                  currentRole.group_key === 'admin' ? 'bg-red-400' :
                                  currentRole.group_key === 'apex_approver' ? 'bg-purple-400' :
                                  currentRole.group_key === 'dean_approver' ? 'bg-indigo-400' :
                                  currentRole.group_key === 'hod' ? 'bg-blue-400' :
                                  currentRole.group_key === 'faculty' ? 'bg-green-400' :
                                  'bg-slate-300'
                                }`} />
                              )}
                              <select
                                value={u.role_id || ''}
                                onChange={(e) => {
                                  const newRoleId = Number(e.target.value);
                                  saveUserMutation.mutate({ id: u.id, data: { role_id: newRoleId } });
                                }}
                                className="bg-white border border-slate-200 rounded px-2 py-1.5 text-xs font-semibold text-slate-700 focus:outline-none focus:border-[#1a3a6b] w-full cursor-pointer hover:border-slate-400 transition-colors"
                              >
                                <option value="">— No Role —</option>
                                {roles.map((r: any) => (
                                  <option key={r.id} value={r.id}>
                                    {r.name} [{r.group_key}]
                                  </option>
                                ))}
                              </select>
                            </div>
                          </td>
                          <td className="px-5 py-3">
                            <span className={`px-2 py-0.5 rounded text-xs font-bold ${u.is_active ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'}`}>
                              {u.is_active ? 'Active' : 'Inactive'}
                            </span>
                          </td>
                          <td className="px-5 py-3">
                            <div className="flex items-center gap-2">
                              <button
                                onClick={() => {
                                  setEditingUser(u);
                                  setIsUserModalOpen(true);
                                }}
                                className="p-1 text-slate-400 hover:text-[#1a3a6b] transition-colors"
                                title="Edit Details"
                              >
                                <Edit size={16} />
                              </button>
                              <button
                                onClick={() => saveUserMutation.mutate({ id: u.id, data: { is_active: !u.is_active } })}
                                className={`p-1 transition-colors ${u.is_active ? 'text-slate-400 hover:text-red-600' : 'text-red-400 hover:text-green-600'}`}
                                title={u.is_active ? "Deactivate" : "Activate"}
                              >
                                {u.is_active ? <UserX size={16} /> : <UserCheck size={16} />}
                              </button>
                              <button
                                onClick={() => {
                                  if (confirm('Reset password to Password@123?')) {
                                    resetPasswordMutation.mutate(u.id);
                                  }
                                }}
                                className="p-1 text-slate-400 hover:text-amber-600 transition-colors"
                                title="Reset Password"
                              >
                                <Key size={16} />
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
              {users.filter((u: any) => {
                if (userSearch && !u.name.toLowerCase().includes(userSearch.toLowerCase()) && !u.email.toLowerCase().includes(userSearch.toLowerCase())) return false;
                if (userFilterRole && u.role_id !== Number(userFilterRole)) return false;
                if (userFilterDept && u.department_id !== Number(userFilterDept)) return false;
                return true;
              }).length === 0 && (
                <p className="text-center text-slate-400 py-10 text-sm italic">No users match the current filters.</p>
              )}
            </div>
          </div>
        </div>
      )}

      {activeTab === 'roles' && (
        <div className="space-y-6">
          <div className="card p-6 bg-white border border-slate-200">
            <div className="flex justify-between items-center mb-6">
              <div>
                <h3 className="text-lg font-bold text-slate-800">System Roles Configuration</h3>
                <p className="text-sm text-slate-500 font-medium">Configure approval action scopes — define role names and their permission group keys. Assign roles to users in the Users tab.</p>
              </div>
              <button onClick={() => setIsRoleModalOpen(true)} className="btn-primary flex items-center gap-1.5 text-sm py-1.5 px-3 font-semibold">
                <Plus size={16} /> Add Role
              </button>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left text-slate-700">
                <thead>
                  <tr className="bg-slate-50 text-slate-500 text-xs uppercase border-b border-slate-200">
                    <th className="px-6 py-3 font-bold">ID</th>
                    <th className="px-6 py-3 font-bold">Role Name</th>
                    <th className="px-6 py-3 font-bold">Value</th>
                    <th className="px-6 py-3 font-bold">Group Key</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {roles.map((r: any) => (
                    <tr key={r.id} className="hover:bg-slate-50">
                      <td className="px-6 py-3.5 font-medium text-slate-500">{r.id}</td>
                      <td className="px-6 py-3.5 font-bold text-slate-800">{r.name}</td>
                      <td className="px-6 py-3.5 font-mono text-xs text-blue-950">{r.value}</td>
                      <td className="px-6 py-3.5">
                        <span className="px-2 py-0.5 rounded text-xs font-semibold bg-slate-100 text-slate-700">
                          {r.group_key}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'financial_years' && (
        <div className="space-y-6">
          <div className="card p-6 bg-white border border-slate-200">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-6">
              <div>
                <h3 className="text-lg font-bold text-slate-800">Financial Years Management</h3>
                <p className="text-sm text-slate-500 font-medium mt-0.5">Define accounting years, start/end boundaries, and manage the year-end rollover procedure.</p>
              </div>
              <div className="flex gap-2">
                <button
                  onClick={handleRolloverClick}
                  disabled={rolloverMutation.isPending}
                  className="btn-secondary flex items-center gap-1.5 text-sm py-1.5 px-3 border-amber-300 text-amber-800 bg-amber-50 hover:bg-amber-100 font-semibold transition"
                >
                  <RefreshCw size={16} className={rolloverMutation.isPending ? 'animate-spin' : ''} />
                  {rolloverMutation.isPending ? 'Processing Rollover...' : 'Year-End Rollover'}
                </button>
                <button
                  onClick={() => setIsFyModalOpen(true)}
                  className="btn-primary flex items-center gap-1.5 text-sm py-1.5 px-3 font-semibold"
                >
                  <Plus size={16} /> Add Financial Year
                </button>
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left text-slate-700">
                <thead>
                  <tr className="bg-slate-50 text-slate-500 text-xs uppercase border-b border-slate-200">
                    <th className="px-6 py-3 font-bold">ID</th>
                    <th className="px-6 py-3 font-bold">Label</th>
                    <th className="px-6 py-3 font-bold">Start Date</th>
                    <th className="px-6 py-3 font-bold">End Date</th>
                    <th className="px-6 py-3 font-bold">Status</th>
                    <th className="px-6 py-3 font-bold">Safe Lock</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {fys.map((f: any) => (
                    <tr key={f.id} className="hover:bg-slate-50">
                      <td className="px-6 py-3.5 font-medium text-slate-500">{f.id}</td>
                      <td className="px-6 py-3.5 font-bold text-slate-800">{f.label}</td>
                      <td className="px-6 py-3.5 font-mono text-xs text-slate-600">{new Date(f.start_date).toLocaleDateString()}</td>
                      <td className="px-6 py-3.5 font-mono text-xs text-slate-600">{new Date(f.end_date).toLocaleDateString()}</td>
                      <td className="px-6 py-3.5">
                        {f.is_active ? (
                          <span className="px-2 py-0.5 rounded-full text-[11px] font-bold bg-green-100 text-green-800 border border-green-200">
                            Active
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-500 border border-slate-200">
                            Inactive
                          </span>
                        )}
                      </td>
                      <td className="px-6 py-3.5">
                        {f.is_closed ? (
                          <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-red-100 text-red-800 border border-red-200 flex items-center gap-1 w-fit">
                            <Lock size={12} /> Closed (Read-Only)
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded text-[11px] font-semibold bg-blue-100 text-blue-800 border border-blue-200 flex items-center gap-1 w-fit">
                            Open
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Add Workflow Step Modal */}
      {isWfModalOpen && (() => {
        const getNextStepOrder = () => {
          const steps = workflows.filter((w: any) => 
            w.category_id === selectedCat && 
            w.procurement_id === selectedProc &&
            w.purchase_type === selectedPurchaseType
          );
          return steps.length > 0 ? Math.max(...steps.map((w: any) => w.step_order)) + 1 : 1;
        };
        const defaultStepOrder = getNextStepOrder();

        return (
          <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 animate-fadeIn">
            <div className="bg-white rounded-lg shadow-xl w-full max-w-md overflow-hidden">
              <div className="px-6 py-4 border-b border-slate-200 bg-[#1a3a6b] text-white">
                <h2 className="text-lg font-bold">Add Workflow Step</h2>
              </div>
              <form onSubmit={handleWfAddSubmit} className="p-6 space-y-4 max-h-[80vh] overflow-y-auto">
                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">Procurement Method</label>
                    <select name="procurement_id" required className="input-field w-full text-xs" defaultValue={selectedProc ?? ''}>
                      {procs.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">Purchase Type</label>
                    <select name="purchase_type" required className="input-field w-full text-xs" defaultValue={selectedPurchaseType}>
                      <option value="research">Research</option>
                      <option value="others">Others</option>
                    </select>
                  </div>
                </div>

                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1">Purchase Category</label>
                  <select name="category_id" required className="input-field w-full text-xs" defaultValue={selectedCat ?? ''}>
                    {categories.map((c: any) => (
                      <option key={c.id} value={c.id}>
                        {c.title} {c.requirement_type ? `(${c.requirement_type})` : '(Any Requirement)'}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="grid grid-cols-3 gap-4">
                  <div className="col-span-2">
                    <label className="block text-sm font-semibold text-slate-700 mb-1">Phase</label>
                    <select name="phase_id" required className="input-field w-full text-xs">
                      {phases.map((p: any) => <option key={p.id} value={p.id}>{p.phase_name}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">Position</label>
                    <input name="step_order" type="number" required min="1" className="input-field w-full text-xs" defaultValue={defaultStepOrder} />
                  </div>
                </div>

                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1.5">Assignee Type</label>
                  <div className="flex flex-wrap gap-4 mb-2">
                    <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                      <input
                        type="radio"
                        name="assignee_type"
                        value="role"
                        checked={wfAssigneeType === 'role'}
                        onChange={() => setWfAssigneeType('role')}
                        className="text-[#1a3a6b]"
                      />
                      Role
                    </label>
                    <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                      <input
                        type="radio"
                        name="assignee_type"
                        value="group"
                        checked={wfAssigneeType === 'group'}
                        onChange={() => setWfAssigneeType('group')}
                        className="text-[#1a3a6b]"
                      />
                      User Group
                    </label>
                    <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                      <input
                        type="radio"
                        name="assignee_type"
                        value="tag"
                        checked={wfAssigneeType === 'tag'}
                        onChange={() => setWfAssigneeType('tag')}
                        className="text-[#1a3a6b]"
                      />
                      Special Role
                    </label>
                  </div>
                  <p className="text-xs text-slate-400 mt-1 italic">Workflow steps reference roles only — not specific individuals. Individual role assignments are managed in the Users tab.</p>
                </div>
                {wfAssigneeType === 'role' && (
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">Assigned Role</label>
                    <select name="role_id" required className="input-field w-full">
                      {roles.map((r: any) => (
                        <option key={r.id} value={r.id}>
                          {r.name} ({r.group_key})
                        </option>
                      ))}
                    </select>
                  </div>
                )}
                {wfAssigneeType === 'group' && (
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">Assigned User Group</label>
                    <select name="user_group" required className="input-field w-full">
                      <option value="faculty">Faculty Group</option>
                      <option value="hod">HOD Group</option>
                      <option value="verifier_da">Dealing Assistant Group</option>
                      <option value="verifier_sp">Superintendent / AR Group</option>
                      <option value="verifier_general">Associate Dean Group</option>
                      <option value="dean_approver">Dean Approver Group</option>
                      <option value="apex_approver">Apex Approver Group</option>
                    </select>
                  </div>
                )}
                {wfAssigneeType === 'tag' && (
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">Assigned Special Role (Functional Tag)</label>
                    <select name="tag_user_type" required className="input-field w-full">
                      <option value="purchase_initiator">Purchase Initiator (Faculty)</option>
                      <option value="da_assigner">Superintendent (DA Assigner)</option>
                      <option value="verifier_da">Dealing Assistant (verifier_da)</option>
                      <option value="tech_evaluation">Committee Nominees (tech_evaluation)</option>
                    </select>
                  </div>
                )}
                {wfAssigneeType !== 'tag' && (
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1.5">Action Type</label>
                    <div className="flex flex-wrap gap-4 p-2 bg-slate-50 border border-slate-200 rounded-lg">
                      <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer font-semibold">
                        <input
                          type="radio"
                          name="step_action"
                          value="verifier"
                          defaultChecked
                          className="text-[#1a3a6b]"
                        />
                        Verifier
                      </label>
                      <label className="flex items-center gap-2 text-sm text-[#1a3a6b] font-bold cursor-pointer">
                        <input
                          type="radio"
                          name="step_action"
                          value="approver"
                          className="text-[#1a3a6b]"
                        />
                        Approver (Ends Phase)
                      </label>
                      <label className="flex items-center gap-2 text-sm text-amber-700 font-bold cursor-pointer">
                        <input
                          type="radio"
                          name="step_action"
                          value="partial_approver"
                          className="text-amber-600"
                        />
                        Partial Approver
                      </label>
                    </div>
                  </div>
                )}
                <div className="grid grid-cols-3 gap-3">
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">Condition Field</label>
                    <select
                      name="condition_field"
                      className="input-field w-full text-xs"
                    >
                      <option value="">None</option>
                      <option value="qualified_vendor_count">Qualified Vendors</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">Operator</label>
                    <select
                      name="condition_operator"
                      className="input-field w-full text-xs"
                    >
                      <option value="<">&lt; (Less than)</option>
                      <option value="<=">&lt;= (Less than or equal)</option>
                      <option value=">">&gt; (Greater than)</option>
                      <option value=">=">&gt;= (Greater than or equal)</option>
                      <option value="==">== (Equal)</option>
                      <option value="!=">!= (Not equal)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">Value</label>
                    <input
                      name="condition_value"
                      type="number"
                      min="0"
                      placeholder="e.g. 3"
                      className="input-field w-full text-xs"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1">Skip Condition Expression (Optional)</label>
                  <input
                    name="skip_condition"
                    type="text"
                    placeholder="e.g. pr.amount < 100000"
                    className="input-field w-full text-xs"
                  />
                  <p className="text-[10px] text-slate-400 mt-0.5">Python expression evaluating variables like `pr.amount` or `pr.purchase_type` (fail-secure if invalid).</p>
                </div>
                <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                  <button type="button" onClick={() => setIsWfModalOpen(false)} className="btn-secondary">Cancel</button>
                  <button type="submit" disabled={createWfMutation.isPending} className="btn-primary">
                    {createWfMutation.isPending ? 'Adding...' : 'Add Step'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        );
      })()}

      {/* AA Workflow Add/Edit Step Modal */}
      {isAaWfModalOpen && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 animate-fadeIn">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-md overflow-hidden">
            <div className="px-6 py-4 border-b border-slate-200 bg-[#1a3a6b] text-white">
              <h2 className="text-lg font-bold">{editingAaWf ? 'Edit AA Workflow Step' : 'Add AA Workflow Step'}</h2>
              <p className="text-xs text-blue-200 mt-0.5">
                {aaViewGlobal ? 'Global Default' : `${categories.find((c: any) => c.id === selectedCat)?.title || ''} / ${procs.find((p: any) => p.id === selectedProc)?.name || ''} / ${selectedPurchaseType}`}
              </p>
            </div>
            <form onSubmit={handleAaWfModalSubmit} className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1.5">Assignee Type</label>
                <div className="flex gap-6 mb-3">
                  <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer font-medium">
                    <input
                      type="radio"
                      checked={aaWfModalAssigneeType === 'group'}
                      onChange={() => setAaWfModalAssigneeType('group')}
                      className="text-[#1a3a6b]"
                    />
                    User Group
                  </label>
                  <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer font-medium">
                    <input
                      type="radio"
                      checked={aaWfModalAssigneeType === 'role'}
                      onChange={() => setAaWfModalAssigneeType('role')}
                      className="text-[#1a3a6b]"
                    />
                    Specific Role
                  </label>
                </div>
                {aaWfModalAssigneeType === 'group' ? (
                  <div>
                    <label htmlFor="aa-modal-user-group" className="block text-xs font-semibold text-slate-600 mb-1">User Group</label>
                    <select
                      id="aa-modal-user-group"
                      name="user_group"
                      value={aaWfModalGroup}
                      onChange={(e) => setAaWfModalGroup(e.target.value)}
                      required
                      className="input-field w-full"
                    >
                      <option value="HOD">HOD</option>
                      <option value="ADPD">ADPD</option>
                      <option value="Dean">Dean</option>
                      <option value="Director">Director</option>
                      <option value="faculty">Faculty Group</option>
                      <option value="hod">HOD Group</option>
                      <option value="verifier_da">Dealing Assistant Group</option>
                      <option value="verifier_sp">Superintendent / AR Group</option>
                      <option value="verifier_general">Associate Dean Group</option>
                      <option value="dean_approver">Dean Approver Group</option>
                      <option value="apex_approver">Apex Approver Group</option>
                    </select>
                  </div>
                ) : (
                  <div>
                    <label htmlFor="aa-modal-role-id" className="block text-xs font-semibold text-slate-600 mb-1">Assigned Role</label>
                    <select
                      id="aa-modal-role-id"
                      name="role_id"
                      value={aaWfModalRoleId ?? ''}
                      onChange={(e) => setAaWfModalRoleId(Number(e.target.value))}
                      required
                      className="input-field w-full"
                    >
                      <option value="">Select a role…</option>
                      {roles.map((r: any) => (
                        <option key={r.id} value={r.id}>{r.name} ({r.group_key})</option>
                      ))}
                    </select>
                  </div>
                )}
              </div>
              <div>
                <label htmlFor="aa-modal-skip-condition" className="block text-sm font-semibold text-slate-700 mb-1">Skip Condition (Optional)</label>
                <input
                  id="aa-modal-skip-condition"
                  name="skip_condition"
                  type="text"
                  placeholder="e.g. aa.total_cost < 25000"
                  value={aaWfModalSkipCondition}
                  onChange={(e) => setAaWfModalSkipCondition(e.target.value)}
                  className="input-field w-full text-xs"
                />
                <p className="text-[10px] text-slate-400 mt-0.5">Python expression; step is skipped if this evaluates to true (fail-secure).</p>
              </div>
              <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => { setIsAaWfModalOpen(false); setEditingAaWf(null); }}
                  className="btn-secondary"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={createAaWfMutation.isPending || updateAaWfMutation.isPending}
                  className="btn-primary"
                >
                  {(createAaWfMutation.isPending || updateAaWfMutation.isPending) ? 'Saving…' : editingAaWf ? 'Save Changes' : 'Add Step'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Add/Edit Category Modal */}
      {isCatModalOpen && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 animate-fadeIn">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-md overflow-hidden">
            <div className="px-6 py-4 border-b border-slate-200 bg-[#1a3a6b] text-white">
              <h2 className="text-lg font-bold">{editingCat ? 'Edit Purchase Category' : 'Create Purchase Category'}</h2>
            </div>
            <form onSubmit={handleCatSubmit} className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Procurement Method</label>
                <select 
                  name="procurement_id" 
                  required 
                  defaultValue={editingCat?.procurement_id ?? selectedProc ?? ''} 
                  className="input-field w-full"
                >
                  {procs.map((p: any) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Category Title</label>
                <input 
                  name="title" 
                  type="text" 
                  required 
                  defaultValue={editingCat?.title}
                  placeholder="e.g. Upto 1,00,000 or 1,00,000 to 10,00,000" 
                  className="input-field w-full" 
                />
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1">Minimum Amount (₹)</label>
                  <input 
                    name="min_amount" 
                    type="number" 
                    required 
                    step="0.01"
                    defaultValue={editingCat?.min_amount ?? 0.0}
                    className="input-field w-full" 
                  />
                </div>
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1">Maximum Amount (₹)</label>
                  <input 
                    name="max_amount" 
                    type="number" 
                    required 
                    step="0.01"
                    defaultValue={editingCat?.max_amount ?? 0.0}
                    className="input-field w-full" 
                  />
                </div>
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Active Status</label>
                <select name="is_active" defaultValue={editingCat?.is_active ? 'true' : 'false'} className="input-field w-full">
                  <option value="true">Active (Enabled in PI creation)</option>
                  <option value="false">Inactive (Disabled)</option>
                </select>
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Nature of Requirement</label>
                <select 
                  name="requirement_type" 
                  defaultValue={editingCat?.requirement_type ?? ''} 
                  className="input-field w-full"
                >
                  <option value="">Any Requirement (General Fallback)</option>
                  {REQUIREMENT_TYPES.map((o) => (
                    <option key={o} value={o}>{o}</option>
                  ))}
                </select>
              </div>
              <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                <button type="button" onClick={() => { setIsCatModalOpen(false); setEditingCat(null); }} className="btn-secondary">Cancel</button>
                <button type="submit" disabled={saveCatMutation.isPending} className="btn-primary">
                  {saveCatMutation.isPending ? 'Saving...' : 'Save Category'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Add/Edit Procurement Modal */}
      {isProcModalOpen && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 animate-fadeIn">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-md overflow-hidden">
            <div className="px-6 py-4 border-b border-slate-200 bg-[#1a3a6b] text-white">
              <h2 className="text-lg font-bold">{editingProc ? 'Edit Procurement Mode' : 'Create Procurement Mode'}</h2>
            </div>
            <form onSubmit={handleProcSubmit} className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Mode Name</label>
                <input 
                  name="name" 
                  type="text" 
                  required 
                  defaultValue={editingProc?.name}
                  placeholder="e.g. GeM Direct Purchase" 
                  className="input-field w-full" 
                />
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Description</label>
                <textarea 
                  name="description" 
                  defaultValue={editingProc?.description}
                  placeholder="Rules or GFR codes mapping..." 
                  className="input-field w-full h-20 resize-none" 
                />
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Maximum Allowed Cost Limit (₹) - Optional</label>
                <input 
                  name="max_amount" 
                  type="number" 
                  step="0.01"
                  defaultValue={editingProc?.max_amount ?? ''}
                  placeholder="Leave empty for unlimited"
                  className="input-field w-full" 
                />
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Form Schema (JSON) - Optional</label>
                <textarea 
                  name="form_schema" 
                  defaultValue={editingProc?.form_schema ? JSON.stringify(editingProc.form_schema, null, 2) : ''}
                  placeholder='e.g. { "type": "object", "properties": { "field": { "type": "string" } } }' 
                  className="input-field w-full h-32 font-mono text-xs" 
                />
              </div>
              <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                <button type="button" onClick={() => { setIsProcModalOpen(false); setEditingProc(null); }} className="btn-secondary">Cancel</button>
                <button type="submit" disabled={saveProcMutation.isPending} className="btn-primary">
                  {saveProcMutation.isPending ? 'Saving...' : 'Save Mode'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Add Role Modal */}
      {isRoleModalOpen && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 animate-fadeIn">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-md overflow-hidden">
            <div className="px-6 py-4 border-b border-slate-200 bg-[#1a3a6b] text-white">
              <h2 className="text-lg font-bold">Create New System Role</h2>
            </div>
            <form onSubmit={handleRoleAddSubmit} className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Role Name</label>
                <input name="name" type="text" required placeholder="e.g. Associate Dean P&D" className="input-field w-full" />
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Role Value (Unique Identifier)</label>
                <input name="value" type="text" required placeholder="e.g. associate_dean_pd" className="input-field w-full font-mono text-sm" />
              </div>
              <div>
                <div className="flex justify-between items-center mb-1">
                  <label className="block text-sm font-semibold text-slate-700">Action Group Category (Permission scope)</label>
                  <label className="flex items-center gap-1 text-xs text-[#1a3a6b] font-semibold cursor-pointer select-none">
                    <input 
                      type="checkbox" 
                      checked={isCustomGroupKey} 
                      onChange={(e) => setIsCustomGroupKey(e.target.checked)} 
                      className="rounded text-[#1a3a6b] border-slate-300 focus:ring-[#1a3a6b]" 
                    />
                    Use Custom Key
                  </label>
                </div>
                {isCustomGroupKey ? (
                  <input 
                    name="group_key" 
                    type="text" 
                    required 
                    placeholder="e.g. dean_approver" 
                    className="input-field w-full font-mono text-sm" 
                  />
                ) : (
                  <select name="group_key" required className="input-field w-full">
                    <option value="faculty">Faculty (Submitters)</option>
                    <option value="hod">Head of Department (HOD)</option>
                    <option value="verifier_da">Dealing Assistant (Tendering/TE/FS entry)</option>
                    <option value="verifier_sp">Superintendent (Verifier)</option>
                    <option value="verifier_general">General Verifier (AR/DR/AD/Dean/Registrar)</option>
                    <option value="apex_approver">Apex Approver (Director)</option>
                    <option value="admin">System Admin</option>
                  </select>
                )}
              </div>
              <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                <button type="button" onClick={() => setIsRoleModalOpen(false)} className="btn-secondary">Cancel</button>
                <button type="submit" disabled={createRoleMutation.isPending} className="btn-primary">
                  {createRoleMutation.isPending ? 'Creating...' : 'Create Role'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Add Financial Year Modal */}
      {isFyModalOpen && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 animate-fadeIn">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-md overflow-hidden">
            <div className="px-6 py-4 border-b border-slate-200 bg-[#1a3a6b] text-white">
              <h2 className="text-lg font-bold">Create New Financial Year</h2>
            </div>
            <form onSubmit={handleFyAddSubmit} className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">FY Label</label>
                <input name="label" type="text" required placeholder="e.g. 2027-28" className="input-field w-full" />
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Start Date</label>
                <input name="start_date" type="date" required className="input-field w-full" />
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">End Date</label>
                <input name="end_date" type="date" required className="input-field w-full" />
              </div>
              <div className="flex gap-6 pt-2">
                <label className="flex items-center gap-2 text-sm text-slate-700 font-semibold cursor-pointer select-none">
                  <input 
                    type="checkbox" 
                    name="is_active"
                    className="rounded text-[#1a3a6b] border-slate-300 focus:ring-[#1a3a6b]" 
                  />
                  Mark Active
                </label>
                <label className="flex items-center gap-2 text-sm text-slate-700 font-semibold cursor-pointer select-none">
                  <input 
                    type="checkbox" 
                    name="is_closed"
                    className="rounded text-[#1a3a6b] border-slate-300 focus:ring-[#1a3a6b]" 
                  />
                  Mark Closed (Read-Only)
                </label>
              </div>
              <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                <button type="button" onClick={() => setIsFyModalOpen(false)} className="btn-secondary">Cancel</button>
                <button type="submit" disabled={createFyMutation.isPending} className="btn-primary">
                  {createFyMutation.isPending ? 'Creating...' : 'Create Year'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Year-End Rollover Progress Backdrop */}
      {rolloverMutation.isPending && (
        <div className="fixed inset-0 bg-black/70 flex flex-col items-center justify-center z-[100] animate-fadeIn text-white space-y-4">
          <RefreshCw className="animate-spin text-amber-400" size={48} />
          <h2 className="text-xl font-bold Outfit">Year-End Rollover in Progress</h2>
          <p className="text-sm text-slate-300 max-w-sm text-center">
            Cloning active purchase indents, transferring locked budgets, and updating reference numbers. Please do not close or refresh this page.
          </p>
        </div>
      )}

      {/* Add/Edit User Modal */}
      {isUserModalOpen && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 animate-fadeIn">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-md overflow-hidden">
            <div className="px-6 py-4 border-b border-slate-200 bg-[#1a3a6b] text-white">
              <h2 className="text-lg font-bold">{editingUser ? 'Edit User Details' : 'Create New User'}</h2>
            </div>
            <form onSubmit={handleUserSubmit} className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Full Name</label>
                <div className="flex gap-2">
                  <TitleSelect
                    name="title"
                    defaultValue={editingUser?.title || 'Mr.'}
                  />
                  <input name="name" type="text" required defaultValue={editingUser?.name} placeholder="John Doe" className="input-field flex-1" />
                </div>
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">Email Address</label>
                <input name="email" type="email" required defaultValue={editingUser?.email} placeholder="e.g. john.doe@nitt.edu" className="input-field w-full font-mono text-sm animate-fadeIn" />
              </div>
              {!editingUser && (
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1">Password</label>
                  <input name="password" type="text" required placeholder="Temporary password" defaultValue="Password@123" className="input-field w-full font-mono text-sm" />
                </div>
              )}
              {editingUser && (
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1">Change Password (Optional)</label>
                  <input name="password" type="text" placeholder="Leave blank to keep current password" className="input-field w-full font-mono text-sm" />
                </div>
              )}
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1">Department</label>
                  <select name="department_id" defaultValue={editingUser?.department_id ?? ''} className="input-field w-full">
                    <option value="">None / Center / All</option>
                    {depts.map((d: any) => (
                      <option key={d.id} value={d.id}>{d.short_code} — {d.name}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-semibold text-slate-700 mb-1">Designation</label>
                  <DesignationSelect
                    name="designation"
                    defaultValue={editingUser?.designation || ''}
                    designations={designations}
                    className="input-field w-full"
                  />
                </div>
              </div>
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">System Role</label>
                <select name="role_id" defaultValue={editingUser?.role_id ?? ''} className="input-field w-full">
                  <option value="">— No Role —</option>
                  {roles.map((r: any) => (
                    <option key={r.id} value={r.id}>
                      {r.name} ({r.group_key})
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex gap-6 pt-2">
                <label className="flex items-center gap-2 text-sm text-slate-700 font-semibold cursor-pointer select-none">
                  <input 
                    type="checkbox" 
                    name="is_active"
                    defaultChecked={editingUser ? editingUser.is_active : true} 
                    className="rounded text-[#1a3a6b] border-slate-300 focus:ring-[#1a3a6b]" 
                  />
                  Active Account
                </label>
                <label className="flex items-center gap-2 text-sm text-slate-700 font-semibold cursor-pointer select-none">
                  <input 
                    type="checkbox" 
                    name="is_approved"
                    defaultChecked={editingUser ? editingUser.is_approved : true} 
                    className="rounded text-[#1a3a6b] border-slate-300 focus:ring-[#1a3a6b]" 
                  />
                  Onboarding Approved
                </label>
              </div>
              <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                <button type="button" onClick={() => { setIsUserModalOpen(false); setEditingUser(null); }} className="btn-secondary">Cancel</button>
                <button type="submit" disabled={saveUserMutation.isPending} className="btn-primary">
                  {saveUserMutation.isPending ? 'Saving...' : editingUser ? 'Save Changes' : 'Create User'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ───────────── SOURCE OF FUNDS TAB ───────────── */}
      {activeTab === 'source_of_funds' && (
        <div className="space-y-6">
          <div className="card p-6 bg-white border border-slate-200 shadow-sm rounded-xl">
            <div className="flex justify-between items-center mb-6">
              <div>
                <h3 className="text-lg font-bold text-slate-800">Source of Funds Master</h3>
                <p className="text-slate-500 text-xs mt-0.5">
                  Manage funding sources used in budget files and as workflow routing dimensions.
                  <span className="ml-1 text-amber-600 font-medium">
                    Active funds appear in budget creation forms.
                  </span>
                </p>
              </div>
              <button
                onClick={() => { setEditingSof(null); setNewSofName(''); setNewSofDescription(''); setIsSofModalOpen(true); }}
                className="btn-primary flex items-center gap-1.5 text-sm py-2 px-4"
              >
                <Plus size={16} /> Add Fund
              </button>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50">
                    <th className="text-left py-3 px-4 font-semibold text-slate-600">Name</th>
                    <th className="text-left py-3 px-4 font-semibold text-slate-600">Description</th>
                    <th className="text-center py-3 px-4 font-semibold text-slate-600">Status</th>
                    <th className="text-right py-3 px-4 font-semibold text-slate-600">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {(sourceOfFunds as any[]).map((f: any) => (
                    <tr key={f.id} className="border-b border-slate-100 hover:bg-slate-50 transition-colors">
                      <td className="py-3 px-4 font-semibold text-slate-800">{f.name}</td>
                      <td className="py-3 px-4 text-slate-500">{f.description || '—'}</td>
                      <td className="py-3 px-4 text-center">
                        <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold ${f.is_active ? 'bg-green-100 text-green-700' : 'bg-slate-100 text-slate-500'}`}>
                          {f.is_active ? 'Active' : 'Inactive'}
                        </span>
                      </td>
                      <td className="py-3 px-4">
                        <div className="flex justify-end items-center gap-2">
                          <button
                            onClick={() => {
                              setEditingSof(f);
                              setNewSofName(f.name);
                              setNewSofDescription(f.description || '');
                              setIsSofModalOpen(true);
                            }}
                            className="btn-secondary text-xs py-1 px-2.5 flex items-center gap-1"
                            title="Edit"
                          >
                            <Edit size={13} /> Edit
                          </button>
                          <button
                            onClick={() => toggleSofMutation.mutate(f.id)}
                            className={`text-xs py-1 px-2.5 rounded border font-semibold transition-colors ${f.is_active ? 'border-amber-300 text-amber-700 bg-amber-50 hover:bg-amber-100' : 'border-green-300 text-green-700 bg-green-50 hover:bg-green-100'}`}
                            title={f.is_active ? 'Deactivate' : 'Activate'}
                          >
                            {f.is_active ? <UserX size={13} className="inline mr-1" /> : <UserCheck size={13} className="inline mr-1" />}
                            {f.is_active ? 'Deactivate' : 'Activate'}
                          </button>
                          <button
                            onClick={() => {
                              if (window.confirm(`Delete "${f.name}"? This will fail if it is referenced by any budget file, workflow, or AA workflow.`)) {
                                deleteSofMutation.mutate(f.id);
                              }
                            }}
                            className="btn-danger text-xs py-1 px-2.5 flex items-center gap-1"
                            title="Delete"
                          >
                            <Trash2 size={13} /> Delete
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                  {(sourceOfFunds as any[]).length === 0 && (
                    <tr>
                      <td colSpan={4} className="py-10 text-center text-slate-400 text-sm">
                        No source of funds configured yet. Click "Add Fund" to get started.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card p-5 bg-blue-50 border border-blue-200 rounded-xl">
            <h4 className="text-sm font-bold text-blue-800 mb-1.5">ℹ️ How Source of Funds Works</h4>
            <ul className="text-xs text-blue-700 space-y-1 list-disc list-inside">
              <li>Active funds appear in the budget file creation form.</li>
              <li>In the <strong>Workflows</strong> tab, select a fund to view or configure fund-specific workflow routing.</li>
              <li>If no fund-specific workflow is configured, the system falls back to the <em>Any Source of Fund (Default)</em> workflow.</li>
              <li>Deactivate a fund to hide it from new budget entries without breaking existing data.</li>
              <li>A fund cannot be deleted if it is referenced by budget files, PR workflows, or AA workflows.</li>
            </ul>
          </div>
        </div>
      )}

      {/* ───────────── SOURCE OF FUNDS MODAL ───────────── */}
      {isSofModalOpen && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl shadow-2xl max-w-md w-full p-6 animate-fadeIn">
            <h3 className="text-lg font-bold text-slate-800 mb-5">
              {editingSof ? 'Edit Source of Fund' : 'Add Source of Fund'}
            </h3>
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1.5">Fund Name <span className="text-red-500">*</span></label>
                <input
                  type="text"
                  value={newSofName}
                  onChange={(e) => setNewSofName(e.target.value)}
                  placeholder="e.g. CAPEX (OH-35)"
                  className="input-field w-full"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1.5">Description</label>
                <input
                  type="text"
                  value={newSofDescription}
                  onChange={(e) => setNewSofDescription(e.target.value)}
                  placeholder="Optional description"
                  className="input-field w-full"
                />
              </div>
            </div>
            <div className="flex justify-end gap-3 mt-6 pt-4 border-t border-slate-100">
              <button
                onClick={() => { setIsSofModalOpen(false); setEditingSof(null); setNewSofName(''); setNewSofDescription(''); }}
                className="btn-secondary"
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  if (!newSofName.trim()) { toast.error('Name is required'); return; }
                  if (editingSof) {
                    updateSofMutation.mutate({ id: editingSof.id, data: { name: newSofName.trim(), description: newSofDescription.trim() || undefined } });
                  } else {
                    createSofMutation.mutate({ name: newSofName.trim(), description: newSofDescription.trim() || undefined });
                  }
                }}
                disabled={createSofMutation.isPending || updateSofMutation.isPending}
                className="btn-primary"
              >
                {(createSofMutation.isPending || updateSofMutation.isPending) ? 'Saving...' : editingSof ? 'Save Changes' : 'Create Fund'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
