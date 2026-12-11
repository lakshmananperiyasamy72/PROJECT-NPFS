import React, { useState, useEffect } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Save, Loader2, Plus, Check, Trash2, Paperclip, FileText, X, RefreshCw } from 'lucide-react';
import { adminApi, budgetApi, authApi } from '../../services/api';
import { queryKeys } from '../../config/queryKeys';
import { toast } from 'react-hot-toast';
import { useAuth } from '../../context/AuthContext';
import { BudgetReallocationPanel } from '../../components/budget/BudgetReallocationPanel';

export const BudgetFormPage: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const redirectUrl = searchParams.get('redirect');
  const isEdit = !!id;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { isAdmin, isHod, user, loading: authLoading } = useAuth();
  const isDeanBudget =
    (user?.role?.value || '').toLowerCase() === 'dean_pd' &&
    (user?.designation || '').trim().toLowerCase() === 'dean p&d (budget)';
  const canReallocate = !isEdit && isDeanBudget;
  const [allocationMode, setAllocationMode] = useState<'new' | 'reallocate'>(
    !isEdit && searchParams.get('mode') === 'reallocate' ? 'reallocate' : 'new'
  );
  const isReallocateMode = canReallocate && allocationMode === 'reallocate';

  // Form states
  const [departmentId, setDepartmentId] = useState<number>(0);
  const [financialYearId, setFinancialYearId] = useState<number>(0);
  const [expenditureCategory, setExpenditureCategory] = useState<string>('CAPEX (OH-35)');
  const [purchaseClassification, setPurchaseClassification] = useState<string>('');
  const [category, setCategory] = useState<string>('computer');
  const [itemName, setItemName] = useState<string>('');
  const [unitCost, setUnitCost] = useState<number | string>(0);
  const [quantity, setQuantity] = useState<number | string>(1);
  const [fileNo, setFileNo] = useState<string>('');
  const [isAutoRolling, setIsAutoRolling] = useState<boolean>(!isEdit);
  // isTemporary: HODs always create temporary budget files; Dean/Admin can opt-in
  const [isTemporary, setIsTemporary] = useState<boolean>(false);

  useEffect(() => {
    if (!authLoading && user) {
      if (isEdit && user.designation === 'Dean P&D (Budget)') {
        toast.error('Dean P&D (Budget) is not authorized to modify budgets');
        navigate('/budget');
        return;
      }
      setIsTemporary(isHod());
    }
  }, [authLoading, user, navigate, isEdit]);

  const [remarks, setRemarks] = useState<string>('');
  const [attachmentFile, setAttachmentFile] = useState<File | null>(null);
  const attachmentInputRef = React.useRef<HTMLInputElement>(null);

  // R&C specific fields
  const [projectCode, setProjectCode] = useState<string>('');
  const [principalInvestigator, setPrincipalInvestigator] = useState<string>('');
  const [projectDueDate, setProjectDueDate] = useState<string>('');

  const handleTemporaryToggle = (checked: boolean) => {
    if (isHod()) return;
    setIsTemporary(checked);
    if (isEdit) {
      if (checked) {
        setFileNo(prev => prev.replace(/^NITT\//i, 'TEMP/'));
      } else {
        setFileNo(prev => prev.replace(/^TEMP\//i, 'NITT/'));
      }
    }
  };

  // Modal / Inline states for adding custom categories
  const [newExpVal, setNewExpVal] = useState<string>('');
  const [newItemVal, setNewItemVal] = useState<string>('');
  const [showAddExp, setShowAddExp] = useState<boolean>(false);
  const [showAddItem, setShowAddItem] = useState<boolean>(false);
  const [pendingCatType, setPendingCatType] = useState<'source_of_fund' | 'item' | null>(null);
  const [pendingCatValue, setPendingCatValue] = useState<string>('');

  // Queries
  const { data: depts = [], isLoading: loadingDepts } = useQuery({
    queryKey: queryKeys.admin.departments,
    queryFn: () => authApi.departments().then(res => res.data),
  });

  const { data: fys = [], isLoading: loadingFys } = useQuery({
    queryKey: queryKeys.budgets.financialYears,
    queryFn: () => budgetApi.financialYears().then(res => res.data),
  });

  const { data: cats = { source_of_fund_categories: ['CAPEX', 'OPEX'], expenditure_categories: ['CAPEX', 'OPEX'], item_categories: ['computer', 'lab_equipment', 'software', 'furniture'] }, isLoading: loadingCats } = useQuery({
    queryKey: queryKeys.budgets.categories,
    queryFn: () => adminApi.getCategories().then(res => res.data),
  });

  // Fetch budget detail if editing
  const { data: budgetDetail, isLoading: loadingDetail } = useQuery({
    queryKey: queryKeys.budgets.detail(Number(id)),
    queryFn: () => adminApi.getBudgetDetail(Number(id)).then(res => res.data),
    enabled: isEdit,
  });

  // Populate form if editing
  useEffect(() => {
    if (isEdit && budgetDetail) {
      setDepartmentId(budgetDetail.department_id);
      setFinancialYearId(budgetDetail.financial_year_id);
      setExpenditureCategory(budgetDetail.expenditure_category);
      setPurchaseClassification(budgetDetail.purchase_classification || '');
      setCategory(budgetDetail.category);
      setItemName(budgetDetail.item_name);
      setUnitCost(budgetDetail.unit_cost);
      setQuantity(budgetDetail.quantity);
      setFileNo(budgetDetail.file_no);
      setRemarks(budgetDetail.remarks || '');
      setIsTemporary(budgetDetail.file_no.toUpperCase().startsWith('TEMP/'));
      setProjectCode(budgetDetail.project_code || '');
      setPrincipalInvestigator(budgetDetail.principal_investigator || '');
      setProjectDueDate(budgetDetail.project_due_date || '');
      // For existing files, default auto-rolling to false so we don't accidentally overwrite their file number
      setIsAutoRolling(false);
    }
  }, [isEdit, budgetDetail]);

  const isRegistrarUser = (user?.role?.value || '').toLowerCase() === 'registrar';
  const adminSections = depts.filter((d: any) => d.unit_type === 'administrative');
  const selectableDepts = isRegistrarUser && adminSections.length > 0 ? adminSections : depts;

  // Set initial department — HODs are locked to their own department; Registrar defaults to Administrative Section (never CSE)
  useEffect(() => {
    if (!isEdit && !authLoading && depts.length > 0) {
      if (isHod() && user?.department_id) {
        setDepartmentId(user.department_id);
      } else if (isRegistrarUser) {
        const currentIsAdminSection = adminSections.some((d: any) => d.id === departmentId);
        if (departmentId === 0 || !currentIsAdminSection) {
          const defaultAdminSec = adminSections.find((d: any) => d.short_code === 'ADMINISTRATIVE') || adminSections[0];
          if (defaultAdminSec) {
            setDepartmentId(defaultAdminSec.id);
          }
        }
      } else if (departmentId === 0) {
        setDepartmentId(depts[0].id);
      }
    }
  }, [isEdit, depts, departmentId, user, authLoading, isRegistrarUser, adminSections]);

  useEffect(() => {
    if (!isEdit && fys.length > 0 && financialYearId === 0) {
      const activeFy = fys.find((f: any) => f.is_active) || fys[0];
      if (activeFy) setFinancialYearId(activeFy.id);
    }
  }, [isEdit, fys, financialYearId]);

  // Sync selected source of fund and item category with loaded options if default value is not present
  useEffect(() => {
    if (!isEdit && cats) {
      if (cats.source_of_fund_categories && cats.source_of_fund_categories.length > 0) {
        if (!cats.source_of_fund_categories.includes(expenditureCategory)) {
          setExpenditureCategory(cats.source_of_fund_categories[0]);
        }
      }
      if (cats.item_categories && cats.item_categories.length > 0) {
        if (!cats.item_categories.includes(category)) {
          setCategory(cats.item_categories[0]);
        }
      }
      if ((user?.role?.value || '').toLowerCase() === 'registrar' && !purchaseClassification) {
        setPurchaseClassification('Administrative');
      }
    }
  }, [isEdit, cats, expenditureCategory, category, user, purchaseClassification]);

  // Auto-roll file number; HOD-created files get TEMP/ prefix when isTemporary is on
  useEffect(() => {
    if (!isEdit && departmentId && expenditureCategory && financialYearId) {
      adminApi.getNextFileNumber({
        department_id: departmentId,
        source_of_fund: expenditureCategory,
        financial_year_id: financialYearId,
        is_temporary: isTemporary,
      })
      .then(res => {
        if (res.data && res.data.file_no) {
          setFileNo(res.data.file_no);
        }
      })
      .catch(err => {
        console.error('Error fetching auto-rolled file number:', err);
      });
    }
  }, [isEdit, departmentId, expenditureCategory, financialYearId, isTemporary]);

  // Mutations
  const addCategoryMutation = useMutation({
    mutationFn: (payload: { type: 'source_of_fund' | 'item'; value: string }) => adminApi.addCategory(payload),
    onSuccess: (res) => {
      // res is the full Axios response; extract .data to match how the query caches it
      const updated = res.data;
      toast.success('Category added successfully');
      queryClient.setQueryData(queryKeys.budgets.categories, updated);
      setShowAddExp(false);
      setShowAddItem(false);
      // Select the newly added value using the confirmed stored value
      if (pendingCatType === 'source_of_fund' && pendingCatValue) {
        setExpenditureCategory(pendingCatValue);
      } else if (pendingCatType === 'item' && pendingCatValue) {
        setCategory(pendingCatValue);
      }
      setNewExpVal('');
      setNewItemVal('');
      setPendingCatType(null);
      setPendingCatValue('');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to add category');
      setPendingCatType(null);
      setPendingCatValue('');
    },
  });

  const deleteCategoryMutation = useMutation({
    mutationFn: (payload: { type: 'source_of_fund' | 'item'; value: string }) =>
      adminApi.deleteBudgetCategory(payload.type, payload.value),
    onSuccess: (res) => {
      const updated = res.data;
      toast.success('Category deleted successfully');
      queryClient.setQueryData(queryKeys.budgets.categories, updated);
      
      // Reset selected category to a default if the deleted one was selected
      if (pendingCatType === 'source_of_fund' && pendingCatValue) {
        if (expenditureCategory === pendingCatValue) {
          setExpenditureCategory(updated.source_of_fund_categories?.[0] || 'CAPEX');
        }
      } else if (pendingCatType === 'item' && pendingCatValue) {
        if (category === pendingCatValue) {
          setCategory(updated.item_categories?.[0] || 'computer');
        }
      }
      setPendingCatType(null);
      setPendingCatValue('');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to delete category');
      setPendingCatType(null);
      setPendingCatValue('');
    },
  });

  const handleDeleteCategory = (type: 'source_of_fund' | 'item', value: string) => {
    if (!window.confirm(`Are you sure you want to delete the category "${value}"?`)) return;
    setPendingCatType(type);
    setPendingCatValue(value);
    deleteCategoryMutation.mutate({ type, value });
  };

  const saveMutation = useMutation({
    mutationFn: (data: any) => {
      if (isEdit) {
        return adminApi.updateBudget(Number(id), data);
      }
      return adminApi.createBudget(data);
    },
    onSuccess: () => {
      toast.success(isEdit ? 'Budget file updated successfully' : 'Budget file created successfully');
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.admin() });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.files() });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.overview() });
      if (redirectUrl) {
        navigate(redirectUrl);
      } else {
        navigate('/budget');
      }
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to save budget');
    },
  });

  const handleAddCustomExp = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = newExpVal.trim();
    if (!trimmed) return;
    setPendingCatType('source_of_fund');
    setPendingCatValue(trimmed);
    addCategoryMutation.mutate({ type: 'source_of_fund', value: trimmed });
  };

  const handleAddCustomItem = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = newItemVal.trim();
    if (!trimmed) return;
    setPendingCatType('item');
    setPendingCatValue(trimmed);
    addCategoryMutation.mutate({ type: 'item', value: trimmed });
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!departmentId || !financialYearId || !expenditureCategory || !category || !itemName || !fileNo || !remarks.trim()) {
      toast.error('Please fill in all required fields');
      return;
    }
    if (expenditureCategory === 'R&C') {
      if (!projectCode.trim() || !principalInvestigator.trim() || !projectDueDate) {
        toast.error('Project Code, Principal Investigator, and Project Due Date are required for R&C source of fund');
        return;
      }
    }
    if (!isEdit && !attachmentFile) {
      toast.error('A supporting document attachment is required');
      return;
    }

    if (isEdit) {
      const payload: any = {
        department_id: departmentId,
        financial_year_id: financialYearId,
        source_of_fund: expenditureCategory,
        purchase_classification: purchaseClassification || undefined,
        category,
        item_name: itemName,
        unit_cost: unitCost,
        quantity,
        file_no: fileNo,
        remarks,
      };
      if (expenditureCategory === 'R&C') {
        payload.project_code = projectCode.trim();
        payload.principal_investigator = principalInvestigator.trim();
        payload.project_due_date = projectDueDate;
      }
      saveMutation.mutate(payload);
    } else {
      const formData = new FormData();
      formData.append('department_id', String(departmentId));
      formData.append('financial_year_id', String(financialYearId));
      formData.append('source_of_fund', expenditureCategory);
      if (purchaseClassification) formData.append('purchase_classification', purchaseClassification);
      formData.append('category', category);
      formData.append('item_name', itemName);
      formData.append('unit_cost', String(unitCost));
      formData.append('quantity', String(quantity));
      formData.append('file_no', 'AUTO');
      if (remarks) formData.append('remarks', remarks);
      if (attachmentFile) formData.append('attachment', attachmentFile);
      if (expenditureCategory === 'R&C') {
        formData.append('project_code', projectCode.trim());
        formData.append('principal_investigator', principalInvestigator.trim());
        formData.append('project_due_date', projectDueDate);
      }
      saveMutation.mutate(formData as any);
    }
  };

  const totalCost = Number(unitCost || 0) * Number(quantity || 0);

  if (authLoading || loadingDepts || loadingFys || loadingCats || (isEdit && loadingDetail)) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[400px] gap-3">
        <Loader2 size={36} className="animate-spin text-[#1a3a6b]" />
        <span className="text-slate-600 font-medium">Loading budget form...</span>
      </div>
    );
  }

  return (
    <div className={`space-y-6 mx-auto px-4 py-6 ${isReallocateMode ? 'max-w-7xl' : 'max-w-4xl'}`}>
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200 pb-5">
        <div className="flex items-center gap-3">
          <button
            onClick={() => navigate('/budget')}
            className="p-2 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-lg transition-colors"
            title="Back to budget list"
          >
            <ArrowLeft size={20} />
          </button>
          <div>
            <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
              {isEdit
                ? 'Modify Budget Master File'
                : isReallocateMode
                ? 'Budget Re-allocation (Previous Financial Year Files)'
                : 'Initiate New Budget File'}
            </h1>
            <p className="text-sm text-slate-500 mt-1">
              {isEdit
                ? `Update properties for file: ${fileNo}`
                : isReallocateMode
                ? 'Select incomplete previous financial year files to re-allocate into the active financial year.'
                : 'Provide file criteria, standard expenditure class, and item allocations.'}
            </p>
          </div>
        </div>

        {canReallocate && (
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-1 shrink-0" role="tablist" aria-label="Budget Allocation Mode">
            <button
              type="button"
              role="tab"
              aria-selected={!isReallocateMode}
              onClick={() => {
                setAllocationMode('new');
                if (searchParams.get('mode')) {
                  const next = new URLSearchParams(searchParams);
                  next.delete('mode');
                  setSearchParams(next, { replace: true });
                }
              }}
              className={`px-3.5 py-2 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
                !isReallocateMode
                  ? 'bg-white text-[#1a3a6b] shadow-sm border border-slate-200/80'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <Plus size={14} /> New Allocation
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={isReallocateMode}
              onClick={() => {
                setAllocationMode('reallocate');
                const next = new URLSearchParams(searchParams);
                next.set('mode', 'reallocate');
                setSearchParams(next, { replace: true });
              }}
              className={`group px-3.5 py-2 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
                isReallocateMode
                  ? 'bg-[#1a3a6b] text-white shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <RefreshCw size={14} className={`transition-transform duration-300 ${isReallocateMode ? 'rotate-180' : 'group-hover:rotate-180'}`} /> Re-allocation (Previous Financial Year Files)
            </button>
          </div>
        )}
      </div>

      {isReallocateMode ? (
        <BudgetReallocationPanel />
      ) : (
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {/* Form Column */}
        <div className="md:col-span-2 space-y-6">
          <form onSubmit={handleSubmit} className="card bg-white border border-slate-200 p-6 space-y-5 shadow-sm">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {/* Department / Administrative Section */}
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">
                  {isRegistrarUser ? 'Administrative Section' : 'Department / Section'} <span className="text-rose-500">*</span>
                </label>
                <select
                  value={departmentId}
                  onChange={(e) => setDepartmentId(Number(e.target.value))}
                  disabled={isEdit || isHod()}
                  required
                  className="input-field w-full disabled:bg-slate-50 disabled:text-slate-500"
                >
                  <option value={0}>{isRegistrarUser ? 'Select Administrative Section...' : 'Select Department / Section...'}</option>
                  {selectableDepts.map((d: any) => (
                    <option key={d.id} value={d.id}>
                      {d.short_code} - {d.name}
                    </option>
                  ))}
                </select>
                {isHod() && (
                  <p className="text-[10px] text-slate-400 mt-0.5">Locked to your department</p>
                )}
              </div>

              {/* Financial Year */}
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">
                  Financial Year <span className="text-rose-500">*</span>
                </label>
                <select
                  value={financialYearId}
                  onChange={(e) => setFinancialYearId(Number(e.target.value))}
                  disabled={isEdit}
                  required
                  className="input-field w-full disabled:bg-slate-50 disabled:text-slate-500"
                >
                  <option value={0}>Select Financial Year...</option>
                  {fys.map((f: any) => (
                    <option key={f.id} value={f.id}>
                      {f.label} {f.is_active ? '(Active)' : ''}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {/* Source of Fund */}
              <div>
                <div className="flex justify-between items-center mb-1">
                  <label className="block text-sm font-semibold text-slate-700">
                    Source of Fund <span className="text-rose-500">*</span>
                  </label>
                  <div className="flex gap-2">
                    {isAdmin() && !isEdit && (
                      <button
                        type="button"
                        onClick={() => handleDeleteCategory('source_of_fund', expenditureCategory)}
                        className="text-xs text-rose-600 hover:text-rose-800 font-medium flex items-center gap-0.5"
                        disabled={deleteCategoryMutation.isPending}
                      >
                        <Trash2 size={12} /> Delete Selected
                      </button>
                    )}
                    {isAdmin() && !showAddExp && (
                      <button
                        type="button"
                        onClick={() => setShowAddExp(true)}
                        className="text-xs text-blue-600 hover:text-blue-800 font-medium flex items-center gap-0.5"
                      >
                        <Plus size={12} /> Add New
                      </button>
                    )}
                  </div>
                </div>
                {showAddExp ? (
                  <div className="flex gap-2">
                    <input
                      type="text"
                      placeholder="New source of fund..."
                      value={newExpVal}
                      onChange={(e) => setNewExpVal(e.target.value)}
                      className="input-field flex-1 text-sm py-1"
                    />
                    <button
                      type="button"
                      onClick={handleAddCustomExp}
                      className="btn-primary py-1 px-3 text-xs"
                      disabled={addCategoryMutation.isPending}
                    >
                      Add
                    </button>
                    <button
                      type="button"
                      onClick={() => setShowAddExp(false)}
                      className="btn-secondary py-1 px-3 text-xs"
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <select
                    value={expenditureCategory}
                    onChange={(e) => setExpenditureCategory(e.target.value)}
                    disabled={isEdit}
                    required
                    className="input-field w-full disabled:bg-slate-50"
                  >
                    {cats.source_of_fund_categories?.map((cat: string) => (
                      <option key={cat} value={cat}>
                        {cat}
                      </option>
                    ))}
                  </select>
                )}
              </div>

              {/* Item Category */}
              <div>
                <div className="flex justify-between items-center mb-1">
                  <label className="block text-sm font-semibold text-slate-700">
                    Item Category <span className="text-rose-500">*</span>
                  </label>
                  <div className="flex gap-2">
                    {isAdmin() && !isEdit && (
                      <button
                        type="button"
                        onClick={() => handleDeleteCategory('item', category)}
                        className="text-xs text-rose-600 hover:text-rose-800 font-medium flex items-center gap-0.5"
                        disabled={deleteCategoryMutation.isPending}
                      >
                        <Trash2 size={12} /> Delete Selected
                      </button>
                    )}
                    {isAdmin() && !showAddItem && (
                      <button
                        type="button"
                        onClick={() => setShowAddItem(true)}
                        className="text-xs text-blue-600 hover:text-blue-800 font-medium flex items-center gap-0.5"
                      >
                        <Plus size={12} /> Add New
                      </button>
                    )}
                  </div>
                </div>
                {showAddItem ? (
                  <div className="flex gap-2">
                    <input
                      type="text"
                      placeholder="New category..."
                      value={newItemVal}
                      onChange={(e) => setNewItemVal(e.target.value)}
                      className="input-field flex-1 text-sm py-1"
                    />
                    <button
                      type="button"
                      onClick={handleAddCustomItem}
                      className="btn-primary py-1 px-3 text-xs"
                      disabled={addCategoryMutation.isPending}
                    >
                      Add
                    </button>
                    <button
                      type="button"
                      onClick={() => setShowAddItem(false)}
                      className="btn-secondary py-1 px-3 text-xs"
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <select
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                    required
                    className="input-field w-full"
                  >
                    {cats.item_categories?.map((cat: string) => (
                      <option key={cat} value={cat}>
                        {cat.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            </div>

            {/* Item Name */}
            <div>
              <label className="block text-sm font-semibold text-slate-700 mb-1">
                Item Name / Description <span className="text-rose-500">*</span>
              </label>
              <input
                type="text"
                placeholder="e.g. Server Upgrades, Classroom Desks, Matlab License"
                value={itemName}
                onChange={(e) => setItemName(e.target.value)}
                required
                className="input-field w-full"
              />
            </div>

            {/* Financial Details */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">
                  Unit Cost (₹) <span className="text-rose-500">*</span>
                </label>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={unitCost}
                  onChange={(e) => {
                    const val = e.target.value;
                    setUnitCost(val === '' ? '' : Number(val));
                  }}
                  onWheel={(e) => e.currentTarget.blur()}
                  required
                  className="input-field w-full font-mono text-sm"
                />
              </div>

              <div>
                <label className="block text-sm font-semibold text-slate-700 mb-1">
                  Quantity <span className="text-rose-500">*</span>
                </label>
                <input
                  type="number"
                  min="1"
                  step="1"
                  value={quantity}
                  onChange={(e) => {
                    const val = e.target.value;
                    setQuantity(val === '' ? '' : Number(val));
                  }}
                  onWheel={(e) => e.currentTarget.blur()}
                  required
                  className="input-field w-full font-mono text-sm"
                />
              </div>
            </div>

            {/* Purchase Classification (Independent of Source of Fund) */}
            <div>
              <label className="block text-sm font-semibold text-slate-700 mb-1">
                Purchase Classification
                {(user?.role?.value || '').toLowerCase() === 'registrar' && (
                  <span className="text-rose-500"> *</span>
                )}
              </label>
              <select
                value={purchaseClassification}
                onChange={(e) => setPurchaseClassification(e.target.value)}
                required={(user?.role?.value || '').toLowerCase() === 'registrar'}
                className="input-field w-full"
              >
                {(user?.role?.value || '').toLowerCase() !== 'registrar' && (
                  <option value="">General / Unspecified</option>
                )}
                {(cats.purchase_classifications || ['Academic', 'Research', 'Teaching & Laboratory', 'Administrative', 'Office', 'Student Welfare']).map((cls: string) => (
                  <option key={cls} value={cls}>
                    {cls}
                  </option>
                ))}
              </select>
              <p className="text-xs text-slate-500 mt-1">
                Stored independently from Source of Fund. File numbers always use the Source of Fund master code ({cats.fund_codes?.[expenditureCategory] || expenditureCategory}).
              </p>
            </div>

            {/* File Number and Auto-roll settings */}
            {!isHod() && (
              <div className="bg-slate-50 border border-slate-200 rounded-lg p-4 space-y-3">
                <div className="flex justify-between items-center">
                  <span className="text-sm font-semibold text-slate-800">File Number / Budget Reference</span>
                </div>
   
                <input
                  type="text"
                  placeholder={`${isTemporary ? 'TEMP' : 'NITT'}/F.NO.0000/${cats.fund_codes?.[expenditureCategory] || expenditureCategory || 'FUND'}/${fys.find((f: any) => f.id === financialYearId)?.label || '2026-27'}/${depts.find((d: any) => d.id === departmentId)?.short_code || 'DEPT'}`.toUpperCase()}
                  value={fileNo}
                  disabled
                  required
                  className="input-field w-full font-mono tracking-wider text-sm bg-slate-100 text-slate-600 border-dashed"
                />
   
                <p className="text-xs text-slate-500 flex items-center gap-1">
                  <Check size={12} className="text-emerald-500" /> Assigned atomically on save using format:{' '}
                  <code className="font-mono bg-slate-200 px-1 rounded uppercase">
                    {`${isTemporary ? 'TEMP' : 'NITT'}/F.NO.<SEQ>/${cats.fund_codes?.[expenditureCategory] || expenditureCategory || 'FUND'}/${fys.find((f: any) => f.id === financialYearId)?.label || '2026-27'}/${depts.find((d: any) => d.id === departmentId)?.short_code || 'DEPT'}`}
                  </code>
                </p>
              </div>
            )}

            {/* R&C Specific Fields */}
            {expenditureCategory === 'R&C' && (
              <div className="bg-[#1a3a6b]/5 border border-[#1a3a6b]/15 rounded-xl p-5 space-y-4">
                <h3 className="text-sm font-semibold text-[#1a3a6b] border-b border-[#1a3a6b]/10 pb-2">
                  Research & Consultancy (R&C) Project Details
                </h3>
                
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  {/* Project Code */}
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">
                      Project Code <span className="text-rose-500">*</span>
                    </label>
                    <input
                      type="text"
                      placeholder="e.g. R-C/CSE/PROJ/2026/05"
                      value={projectCode}
                      onChange={(e) => setProjectCode(e.target.value)}
                      required
                      className="input-field w-full bg-white"
                    />
                  </div>

                  {/* Principal Investigator */}
                  <div>
                    <label className="block text-sm font-semibold text-slate-700 mb-1">
                      Principal Investigator <span className="text-rose-500">*</span>
                    </label>
                    <input
                      type="text"
                      placeholder="e.g. Dr. A. Kumar"
                      value={principalInvestigator}
                      onChange={(e) => setPrincipalInvestigator(e.target.value)}
                      required
                      className="input-field w-full bg-white"
                    />
                  </div>
                </div>

                {/* Project Due Date */}
                <div className="w-full sm:w-1/2">
                  <label className="block text-sm font-semibold text-slate-700 mb-1">
                    Project Due Date <span className="text-rose-500">*</span>
                  </label>
                  <input
                    type="date"
                    value={projectDueDate}
                    onChange={(e) => setProjectDueDate(e.target.value)}
                    required
                    className="input-field w-full bg-white"
                  />
                </div>
              </div>
            )}

            {/* Remarks / Details */}
            <div className="space-y-1.5">
              <label className="text-sm font-semibold text-slate-800 flex justify-between items-center" htmlFor="budgetRemarks">
                <span>Remarks / Justification <span className="text-rose-500">*</span></span>
              </label>
              <textarea
                id="budgetRemarks"
                rows={3}
                placeholder="Enter comments or remarks for HODs to view..."
                value={remarks}
                onChange={(e) => setRemarks(e.target.value)}
                required
                className="input-field w-full text-sm resize-none bg-white"
              />
            </div>

            {/* Supporting Document Attachment */}
            {!isEdit && (
              <div className="space-y-2">
                <label className="text-sm font-semibold text-slate-800 flex items-center gap-1.5" htmlFor="budgetAttachment">
                  <Paperclip size={14} className="text-slate-500" />
                  Supporting Document <span className="text-rose-500">*</span>
                  <span className="text-xs text-slate-400 font-normal ml-1">(PDF, PNG, JPG · max 10 MB)</span>
                </label>
                {!attachmentFile ? (
                  <label
                    htmlFor="budgetAttachment"
                    className="flex flex-col items-center justify-center w-full h-28 border-2 border-dashed border-slate-300 rounded-xl cursor-pointer bg-slate-50 hover:bg-blue-50 hover:border-[#1a3a6b] transition-all group"
                  >
                    <div className="flex flex-col items-center gap-2 text-slate-400 group-hover:text-[#1a3a6b]">
                      <Paperclip size={22} />
                      <span className="text-sm font-medium">Click to upload or drag & drop</span>
                      <span className="text-xs">PDF, PNG, JPG or JPEG</span>
                    </div>
                    <input
                      id="budgetAttachment"
                      ref={attachmentInputRef}
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg"
                      className="hidden"
                      onChange={(e) => setAttachmentFile(e.target.files?.[0] || null)}
                    />
                  </label>
                ) : (
                  <div className="flex items-center gap-3 p-3 bg-emerald-50 border border-emerald-200 rounded-xl">
                    <FileText size={20} className="text-emerald-600 flex-shrink-0" />
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-semibold text-emerald-800 truncate">{attachmentFile.name}</p>
                      <p className="text-xs text-emerald-600">{(attachmentFile.size / 1024).toFixed(1)} KB</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setAttachmentFile(null);
                        if (attachmentInputRef.current) attachmentInputRef.current.value = '';
                      }}
                      className="p-1 rounded-full hover:bg-emerald-100 text-emerald-700 hover:text-rose-600 transition-colors"
                      title="Remove file"
                    >
                      <X size={16} />
                    </button>
                  </div>
                )}
              </div>
            )}

            <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
              <button
                type="button"
                onClick={() => navigate('/budget')}
                className="btn-secondary px-5"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saveMutation.isPending}
                className="btn-primary px-6 flex items-center gap-1.5"
              >
                {saveMutation.isPending ? (
                  <>
                    <Loader2 size={16} className="animate-spin" /> Saving...
                  </>
                ) : (
                  <>
                    <Save size={16} /> Save Budget File
                  </>
                )}
              </button>
            </div>
          </form>
        </div>

        {/* Sidebar Summary Column */}
        <div className="space-y-6">
          <div className="card bg-[#1a3a6b] text-white p-6 rounded-xl shadow-md space-y-4">
            <h3 className="text-sm font-semibold tracking-wider text-blue-200 uppercase">Cost Summary</h3>
            <div className="space-y-4">
              <div className="border-b border-blue-500/20 pb-2">
                <span className="block text-xs text-blue-200 font-medium uppercase tracking-wider mb-1">Unit Cost</span>
                <span className="block font-mono text-lg font-semibold break-all">₹ {unitCost.toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
              </div>
              <div className="border-b border-blue-500/20 pb-2">
                <span className="block text-xs text-blue-200 font-medium uppercase tracking-wider mb-1">Quantity</span>
                <span className="block font-mono text-lg font-semibold">× {quantity}</span>
              </div>
              <div className="pt-1">
                <span className="block text-xs text-blue-200 font-bold uppercase tracking-wider mb-1">Total Allocated</span>
                <span className="block font-mono text-xl font-bold text-amber-300 break-all">
                  ₹ {totalCost.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </span>
              </div>
            </div>
          </div>

          <div className="card bg-white border border-slate-200 p-5 rounded-xl text-xs text-slate-500 space-y-2 shadow-sm">
            <h4 className="font-semibold text-slate-800 text-sm">Budget File Rules</h4>
            <p>• File numbers are standardized to prevent duplicate tracking of departmental items.</p>
            <p>• Expenditure source category must be standard (e.g. CAPEX/OPEX) or registered through Dean approval.</p>
            <p>• HODs may create <strong className="text-amber-700">temporary</strong> budget files (prefixed <code className="font-mono bg-amber-50 text-amber-700 px-1 rounded">TEMP/</code>) when the Dean Budget/Finance section has not yet assigned a permanent file number. The PR will auto-pause until allocation is complete.</p>
            <p>• Once a budget is created, HODs or Admin can assign the Technical Committee nominations on the primary budget workspace.</p>
          </div>
        </div>
      </div>
      )}
    </div>
  );
};
