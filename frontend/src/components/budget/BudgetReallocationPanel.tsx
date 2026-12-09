import React, { useMemo, useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Search,
  Filter,
  RotateCcw,
  Eraser,
  Eye,
  ArrowRight,
  CheckCircle2,
  AlertTriangle,
  Loader2,
  ShieldCheck,
  CheckSquare,
  RefreshCw,
  FileCheck2,
  Info,
} from 'lucide-react';
import { toast } from 'react-hot-toast';
import { budgetApi } from '../../services/api';
import { queryKeys } from '../../config/queryKeys';
import { formatCurrency } from '../../utils/format';
import { ReallocationCandidate, ReallocationPreviewItem } from '../../types';
import { ReallocationDetailsModal } from './ReallocationDetailsModal';

interface EditablePreviewItem extends ReallocationPreviewItem {
  proposedAmountInput: string;
  revisedFileNoInput: string;
  remarksInput: string;
}

const DEFAULT_FILTERS = {
  financial_year_id: '',
  department_id: '',
  source_of_fund: '',
  item_category: '',
  procurement_id: '',
  workflow_stage: '',
  file_status: '',
  search: '',
  include_excluded: false,
};

export const BudgetReallocationPanel: React.FC = () => {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [filters, setFilters] = useState(DEFAULT_FILTERS);
  const [searchInput, setSearchInput] = useState('');
  const [targetFyId, setTargetFyId] = useState<number | undefined>(undefined);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [detailBudgetId, setDetailBudgetId] = useState<number | null>(null);

  // Preview / Confirmation / Result workflow state
  const [step, setStep] = useState<'select' | 'preview' | 'completed'>('select');
  const [previewItems, setPreviewItems] = useState<EditablePreviewItem[]>([]);
  const [previewTargetFy, setPreviewTargetFy] = useState<{ id: number; label: string } | null>(null);
  const [batchRemarks, setBatchRemarks] = useState('');
  const [isConfirmStage, setIsConfirmStage] = useState(false);
  const [confirmChecked, setConfirmChecked] = useState(false);
  const [executionResult, setExecutionResult] = useState<any | null>(null);

  // Debounce search text cleanly
  useEffect(() => {
    const timer = setTimeout(() => {
      setFilters((prev) => (prev.search === searchInput ? prev : { ...prev, search: searchInput }));
    }, 250);
    return () => clearTimeout(timer);
  }, [searchInput]);

  const queryParams = useMemo(() => {
    const params: Record<string, any> = {};
    if (targetFyId) params.target_financial_year_id = targetFyId;
    if (filters.financial_year_id) params.financial_year_id = Number(filters.financial_year_id);
    if (filters.department_id) params.department_id = Number(filters.department_id);
    if (filters.source_of_fund) params.source_of_fund = filters.source_of_fund;
    if (filters.item_category) params.item_category = filters.item_category;
    if (filters.procurement_id) params.procurement_id = Number(filters.procurement_id);
    if (filters.workflow_stage) params.workflow_stage = filters.workflow_stage;
    if (filters.file_status) params.file_status = filters.file_status;
    if (filters.search.trim()) params.search = filters.search.trim();
    if (filters.include_excluded) params.include_excluded = true;
    return params;
  }, [filters, targetFyId]);

  const { data: fysData = [] } = useQuery({
    queryKey: queryKeys.budgets.financialYears,
    queryFn: () => budgetApi.financialYears().then((res) => res.data || []),
  });

  const targetFyOptions = useMemo(
    () => (Array.isArray(fysData) ? fysData.filter((fy: any) => !fy.is_closed) : []),
    [fysData]
  );

  const { data, isLoading, isFetching, refetch } = useQuery({
    queryKey: queryKeys.budgets.reallocationCandidates(queryParams),
    queryFn: () => budgetApi.reallocationCandidates(queryParams).then((res) => res.data),
  });

  const candidates: ReallocationCandidate[] = data?.items || [];
  const eligibleCandidates = useMemo(() => candidates.filter((c) => c.is_eligible), [candidates]);
  const filterOptions = data?.filter_options || {
    financial_years: [],
    departments: [],
    source_of_funds: [],
    item_categories: [],
    procurement_methods: [],
    workflow_stages: [],
    file_statuses: [],
  };
  const summary = data?.summary || {
    eligible_count: 0,
    excluded_count: 0,
    total_original_allocation: 0,
    total_utilized: 0,
    total_committed: 0,
    total_available: 0,
    total_eligible_amount: 0,
  };
  const targetFy = data?.target_financial_year;

  // Keep selections pruned to eligible rows currently visible if filter changed? No, preserve eligible selected rows across filters.
  const selectedCount = selectedIds.size;

  const selectedTotals = useMemo(() => {
    const selectedRows = eligibleCandidates.filter((c) => selectedIds.has(c.id));
    return {
      count: selectedIds.size,
      visibleMatched: selectedRows.length,
      totalEligibleAmount: selectedRows.reduce((acc, r) => acc + (r.eligible_reallocation_amount || 0), 0),
    };
  }, [eligibleCandidates, selectedIds]);

  const allVisibleEligibleSelected =
    eligibleCandidates.length > 0 && eligibleCandidates.every((c) => selectedIds.has(c.id));

  const toggleSelectAll = () => {
    if (allVisibleEligibleSelected) {
      const next = new Set(selectedIds);
      eligibleCandidates.forEach((c) => next.delete(c.id));
      setSelectedIds(next);
    } else {
      const next = new Set(selectedIds);
      eligibleCandidates.forEach((c) => next.add(c.id));
      setSelectedIds(next);
    }
  };

  const toggleSelectOne = (row: ReallocationCandidate) => {
    if (!row.is_eligible) return;
    const next = new Set(selectedIds);
    if (next.has(row.id)) {
      next.delete(row.id);
    } else {
      next.add(row.id);
    }
    setSelectedIds(next);
  };

  const handleClearFilters = () => {
    setSearchInput('');
    setFilters(DEFAULT_FILTERS);
  };

  const handleResetAll = () => {
    setSearchInput('');
    setFilters(DEFAULT_FILTERS);
    setSelectedIds(new Set());
    setPreviewItems([]);
    setPreviewTargetFy(null);
    setBatchRemarks('');
    setIsConfirmStage(false);
    setConfirmChecked(false);
    setExecutionResult(null);
    setStep('select');
  };

  const previewMutation = useMutation({
    mutationFn: (payload: any) => budgetApi.previewReallocation(payload).then((res) => res.data),
    onSuccess: (res) => {
      const prevRemarksById = new Map<number, string>();
      previewItems.forEach((it) => {
        if (it.remarksInput) prevRemarksById.set(it.id, it.remarksInput);
      });

      const mapped: EditablePreviewItem[] = (res.items || []).map((it: ReallocationPreviewItem) => ({
        ...it,
        proposedAmountInput: String(it.proposed_reallocation_amount ?? it.eligible_reallocation_amount),
        revisedFileNoInput: it.proposed_revised_file_no || '',
        remarksInput: prevRemarksById.get(it.id) || it.remarks || batchRemarks || '',
      }));
      setPreviewItems(mapped);
      setPreviewTargetFy(res.target_financial_year);
      setIsConfirmStage(false);
      setConfirmChecked(false);
      setStep('preview');
    },
    onError: (err: any) => {
      const detail = err?.response?.data?.detail;
      toast.error(typeof detail === 'string' ? detail : 'Failed to generate reallocation preview');
    },
  });

  const executeMutation = useMutation({
    mutationFn: (payload: any) => budgetApi.executeReallocation(payload).then((res) => res.data),
    onSuccess: (res) => {
      toast.success(res.message || 'Budget re-allocation completed successfully');
      setExecutionResult(res);
      setSelectedIds(new Set());
      setPreviewItems([]);
      setIsConfirmStage(false);
      setConfirmChecked(false);
      setStep('completed');
      queryClient.invalidateQueries({ queryKey: ['budget_reallocation_candidates'] });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.reallocations });
      queryClient.invalidateQueries({ queryKey: ['admin_budgets'] });
      queryClient.invalidateQueries({ queryKey: ['permanentBudgets'] });
      queryClient.invalidateQueries({ queryKey: queryKeys.budgets.financialYears });
    },
    onError: (err: any) => {
      const detail = err?.response?.data?.detail;
      toast.error(typeof detail === 'string' ? detail : 'Re-allocation failed due to validation or conflict error');
    },
  });

  const handleOpenPreview = () => {
    if (selectedIds.size === 0) {
      toast.error('Select at least one previous financial year file before previewing.');
      return;
    }
    previewMutation.mutate({
      target_financial_year_id: targetFyId || targetFy?.id,
      items: Array.from(selectedIds).map((id) => ({ budget_file_id: id })),
    });
  };

  const handleRevalidatePreview = () => {
    if (previewItems.length === 0) return;
    previewMutation.mutate({
      target_financial_year_id: previewTargetFy?.id || targetFyId || targetFy?.id,
      items: previewItems.map((it) => ({
        budget_file_id: it.id,
        proposed_amount: Number(it.proposedAmountInput),
        revised_file_no: it.revisedFileNoInput.trim() || undefined,
        remarks: it.remarksInput.trim(),
      })),
    });
  };

  const updatePreviewField = (
    budgetId: number,
    field: 'proposedAmountInput' | 'revisedFileNoInput' | 'remarksInput',
    value: string
  ) => {
    setPreviewItems((prev) =>
      prev.map((item) => (item.id === budgetId ? { ...item, [field]: value } : item))
    );
  };

  const applyBatchRemarks = () => {
    const trimmed = batchRemarks.trim();
    if (!trimmed) {
      toast.error('Enter batch remarks / justification text first.');
      return;
    }
    setPreviewItems((prev) => prev.map((it) => ({ ...it, remarksInput: trimmed })));
    toast.success('Applied remarks to all selected files');
  };

  const previewClientValidation = useMemo(() => {
    const seenRevised = new Set<string>();
    const rowErrors: Record<number, string[]> = {};
    let hasError = false;
    let totalProposed = 0;

    previewItems.forEach((item) => {
      const errs: string[] = [];
      const amt = Number(item.proposedAmountInput);
      if (isNaN(amt) || amt <= 0) {
        errs.push('Proposed amount must be greater than zero.');
      } else {
        if (amt > item.eligible_reallocation_amount + 0.01) {
          errs.push(`Exceeds eligible balance (${formatCurrency(item.eligible_reallocation_amount)}).`);
        }
        if (amt < item.minimum_reallocation_amount - 0.01) {
          errs.push(`Below carried commitments (${formatCurrency(item.minimum_reallocation_amount)}).`);
        }
        totalProposed += amt;
      }

      const rev = item.revisedFileNoInput.trim().toUpperCase();
      if (!rev) {
        errs.push('Revised file number is required.');
      } else if (rev.startsWith('TEMP/')) {
        errs.push('Revised file number cannot use TEMP/ prefix.');
      } else if (seenRevised.has(rev)) {
        errs.push('Duplicate revised file number in this selection.');
      } else {
        seenRevised.add(rev);
      }

      if (!item.remarksInput.trim()) {
        errs.push('Remarks / justification is required.');
      }

      if (item.validation_errors?.length) {
        item.validation_errors.forEach((se) => {
          if (!errs.includes(se)) errs.push(se);
        });
      }

      if (errs.length > 0) hasError = true;
      rowErrors[item.id] = errs;
    });

    return { rowErrors, hasError, totalProposed };
  }, [previewItems]);

  const handleProceedToConfirm = () => {
    if (previewItems.length === 0) {
      toast.error('No files selected for re-allocation.');
      return;
    }
    if (previewClientValidation.hasError) {
      toast.error('Please fix validation errors and enter remarks for all selected files.');
      return;
    }
    setIsConfirmStage(true);
    setConfirmChecked(false);
  };

  const handleExecuteReallocation = () => {
    if (!confirmChecked || previewItems.length === 0) return;
    executeMutation.mutate({
      target_financial_year_id: previewTargetFy?.id || targetFyId || targetFy?.id,
      items: previewItems.map((it) => ({
        budget_file_id: it.id,
        proposed_amount: Number(it.proposedAmountInput),
        revised_file_no: it.revisedFileNoInput.trim().toUpperCase(),
        remarks: it.remarksInput.trim(),
      })),
    });
  };

  return (
    <div className="space-y-5">
      {/* Top Info & Policy Banner */}
      <div className="bg-blue-50/80 border border-blue-200 rounded-xl p-4 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="p-2 rounded-lg bg-[#1a3a6b] text-white mt-0.5 shrink-0">
            <ShieldCheck size={18} />
          </div>
          <div className="text-xs text-slate-700 space-y-1">
            <div className="font-bold text-slate-900 text-sm flex flex-wrap items-center gap-2">
              <span>Previous Financial Year Budget Re-allocation</span>
              {targetFy && (
                <span className="px-2 py-0.5 rounded-full bg-emerald-100 border border-emerald-300 text-emerald-800 text-[11px] font-semibold">
                  Target FY: {targetFy.label}
                </span>
              )}
            </div>
            <p>
              Carry-forward policy: Eligible unspent balances, pending AA/PR workflows, and unbilled PO commitments are
              transferred into <strong>{targetFy?.label || 'the active FY'}</strong> with unique{' '}
              <code className="px-1 py-0.5 bg-white border border-blue-200 rounded text-[11px]">R</code> revised file numbers.
              Original approval signatures, documents, AA/PR references, and pending workflow steps remain preserved.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <label className="text-xs font-semibold text-slate-700 whitespace-nowrap">Target FY:</label>
          <select
            value={targetFyId ?? targetFy?.id ?? ''}
            onChange={(e) => {
              const val = e.target.value ? Number(e.target.value) : undefined;
              setTargetFyId(val);
              setStep('select');
              setIsConfirmStage(false);
            }}
            disabled={step !== 'select'}
            className="input-field py-1.5 px-2.5 text-xs bg-white min-w-[130px]"
          >
            {targetFyOptions.map((fy: any) => (
              <option key={fy.id} value={fy.id}>
                {fy.label} {fy.is_active ? '(Active)' : '(Open)'}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* COMPLETED RECONCILIATION VIEW */}
      {step === 'completed' && executionResult && (
        <div className="card bg-white border border-emerald-300 shadow-sm p-6 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-emerald-100 pb-4">
            <div className="flex items-start gap-3">
              <div className="p-2.5 rounded-full bg-emerald-100 text-emerald-700 shrink-0">
                <FileCheck2 size={22} />
              </div>
              <div>
                <h2 className="text-lg font-bold text-slate-900">Budget Re-allocation Completed</h2>
                <p className="text-xs text-slate-600 mt-0.5">
                  {executionResult.message} Total transferred:{' '}
                  <strong className="text-emerald-800">{formatCurrency(executionResult.total_reallocated_amount)}</strong>
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleResetAll}
                className="btn-secondary px-3.5 py-2 text-xs font-semibold flex items-center gap-1.5"
              >
                <RefreshCw size={14} /> Re-allocate More Files
              </button>
              <button
                type="button"
                onClick={() => navigate('/budget')}
                className="btn-primary px-4 py-2 text-xs font-semibold"
              >
                View All Budget Files
              </button>
            </div>
          </div>

          <div className="overflow-x-auto border border-slate-200 rounded-lg">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase tracking-wider text-[10px]">
                  <th className="p-3 font-semibold">Original File No</th>
                  <th className="p-3 font-semibold">Revised File No (FY {executionResult.target_financial_year?.label})</th>
                  <th className="p-3 font-semibold text-right">Original Alloc.</th>
                  <th className="p-3 font-semibold text-right">Already Utilized</th>
                  <th className="p-3 font-semibold text-right">Transferred Amount</th>
                  <th className="p-3 font-semibold text-right">New Locked / Utilized</th>
                  <th className="p-3 font-semibold text-right">New Available</th>
                  <th className="p-3 font-semibold">Workflow & Refs Preserved</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(executionResult.reallocated_files || []).map((rf: any) => (
                  <tr key={rf.reallocated_budget_id} className="hover:bg-slate-50/70">
                    <td className="p-3 font-mono font-medium text-slate-700">
                      <div>{rf.original_file_no}</div>
                      <div className="text-[10px] text-slate-400">FY {rf.previous_financial_year}</div>
                    </td>
                    <td className="p-3 font-mono font-bold text-[#1a3a6b]">{rf.revised_file_no}</td>
                    <td className="p-3 text-right font-medium">{formatCurrency(rf.original_allocation)}</td>
                    <td className="p-3 text-right text-slate-600">{formatCurrency(rf.amount_already_utilized)}</td>
                    <td className="p-3 text-right font-bold text-emerald-700">{formatCurrency(rf.reallocated_amount)}</td>
                    <td className="p-3 text-right text-slate-700">
                      <div>Lock: {formatCurrency(rf.new_committed_amount)}</div>
                      {rf.new_utilized_amount > 0 && (
                        <div className="text-[10px] text-indigo-700">PO Util: {formatCurrency(rf.new_utilized_amount)}</div>
                      )}
                    </td>
                    <td className="p-3 text-right font-semibold text-slate-900">{formatCurrency(rf.new_available_balance)}</td>
                    <td className="p-3">
                      <div className="font-medium text-slate-800">{rf.workflow_stage}</div>
                      {rf.carried_prs?.length > 0 && (
                        <div className="text-[10px] text-indigo-700 font-mono mt-0.5">
                          {rf.carried_prs.map((p: any) => `${p.old_icr_number || `PR#${p.old_pr_id}`} → ${p.new_icr_number}`).join(', ')}
                        </div>
                      )}
                      {rf.carried_aa_ids?.length > 0 && !rf.carried_prs?.length && (
                        <div className="text-[10px] text-blue-700 mt-0.5">
                          Carried {rf.carried_aa_ids.length} AA record(s)
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* PREVIEW & CONFIRMATION VIEW */}
      {step === 'preview' && (
        <div className="card bg-white border border-slate-200 shadow-sm p-5 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-slate-200 pb-4">
            <div>
              <h2 className="text-lg font-bold text-slate-900">
                Re-allocation Preview & Confirmation ({previewItems.length} file{previewItems.length === 1 ? '' : 's'})
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Verify original utilization, commitments, revised file numbers, and enter justification remarks before saving.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setIsConfirmStage(false);
                  setStep('select');
                }}
                className="btn-secondary px-3 py-1.5 text-xs font-semibold"
              >
                Back to Selection
              </button>
              <button
                type="button"
                onClick={handleRevalidatePreview}
                disabled={previewMutation.isPending}
                className="btn-secondary px-3 py-1.5 text-xs font-semibold flex items-center gap-1.5"
              >
                {previewMutation.isPending ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />}
                Re-validate
              </button>
            </div>
          </div>

          {/* Batch Remarks Helper */}
          <div className="bg-slate-50 border border-slate-200 rounded-lg p-3 flex flex-col sm:flex-row sm:items-center gap-3">
            <span className="text-xs font-semibold text-slate-700 whitespace-nowrap">Batch Remarks Helper:</span>
            <input
              type="text"
              value={batchRemarks}
              onChange={(e) => setBatchRemarks(e.target.value)}
              placeholder="e.g., Carry forward approved FY budget file to continue procurement in FY 2026-27"
              className="input-field py-1.5 text-xs flex-1"
            />
            <button
              type="button"
              onClick={applyBatchRemarks}
              className="btn-secondary px-3 py-1.5 text-xs font-semibold whitespace-nowrap"
            >
              Apply to All Selected
            </button>
          </div>

          {/* Preview Table with all 10 required fields */}
          <div className="overflow-x-auto border border-slate-200 rounded-lg">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase tracking-wider text-[10px]">
                  <th className="p-2.5 font-semibold">Original File Number</th>
                  <th className="p-2.5 font-semibold">Prev FY → Target FY</th>
                  <th className="p-2.5 font-semibold text-right">Original Alloc.</th>
                  <th className="p-2.5 font-semibold text-right">Amount Already Utilized</th>
                  <th className="p-2.5 font-semibold text-right">Outstanding Commitments</th>
                  <th className="p-2.5 font-semibold text-right">Eligible Re-alloc. Amount</th>
                  <th className="p-2.5 font-semibold min-w-[140px]">Proposed Re-alloc. Amount (₹)</th>
                  <th className="p-2.5 font-semibold min-w-[210px]">Proposed Revised File No</th>
                  <th className="p-2.5 font-semibold min-w-[210px]">Remarks / Justification *</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {previewItems.map((item) => {
                  const errs = previewClientValidation.rowErrors[item.id] || [];
                  return (
                    <tr key={item.id} className={errs.length > 0 ? 'bg-rose-50/40' : 'hover:bg-slate-50/50'}>
                      <td className="p-2.5 align-top">
                        <div className="font-mono font-semibold text-slate-900">{item.original_file_no}</div>
                        <div className="text-[11px] text-slate-500 mt-0.5">{item.department_code} • {item.item_name}</div>
                        <div className="text-[10px] text-indigo-700 mt-0.5">{item.workflow_stage}</div>
                      </td>
                      <td className="p-2.5 align-top whitespace-nowrap">
                        <span className="font-medium text-slate-700">{item.financial_year}</span>
                        <ArrowRight size={11} className="inline mx-1 text-slate-400" />
                        <span className="font-bold text-[#1a3a6b]">{previewTargetFy?.label || item.target_financial_year}</span>
                      </td>
                      <td className="p-2.5 align-top text-right font-medium text-slate-800">
                        {formatCurrency(item.original_allocated_amount)}
                      </td>
                      <td className="p-2.5 align-top text-right text-slate-700">
                        {formatCurrency(item.utilized_amount)}
                      </td>
                      <td className="p-2.5 align-top text-right">
                        <div className="font-semibold text-amber-700">{formatCurrency(item.committed_amount)}</div>
                        {item.has_po_commitment && (
                          <div className="text-[10px] text-indigo-700">PO: {formatCurrency(item.unbilled_po_commitment)}</div>
                        )}
                      </td>
                      <td className="p-2.5 align-top text-right font-bold text-blue-900">
                        {formatCurrency(item.eligible_reallocation_amount)}
                        {item.minimum_reallocation_amount > 0 && (
                          <div className="text-[10px] font-normal text-slate-500">
                            Min: {formatCurrency(item.minimum_reallocation_amount)}
                          </div>
                        )}
                      </td>
                      <td className="p-2.5 align-top">
                        <input
                          type="number"
                          step="0.01"
                          min={item.minimum_reallocation_amount || 0.01}
                          max={item.eligible_reallocation_amount}
                          value={item.proposedAmountInput}
                          disabled={isConfirmStage}
                          onChange={(e) => updatePreviewField(item.id, 'proposedAmountInput', e.target.value)}
                          className="input-field py-1 px-2 text-xs text-right font-semibold w-full disabled:bg-slate-100"
                        />
                      </td>
                      <td className="p-2.5 align-top">
                        <input
                          type="text"
                          value={item.revisedFileNoInput}
                          disabled={isConfirmStage}
                          onChange={(e) => updatePreviewField(item.id, 'revisedFileNoInput', e.target.value)}
                          className="input-field py-1 px-2 text-xs font-mono uppercase w-full disabled:bg-slate-100"
                        />
                      </td>
                      <td className="p-2.5 align-top">
                        <input
                          type="text"
                          value={item.remarksInput}
                          disabled={isConfirmStage}
                          onChange={(e) => updatePreviewField(item.id, 'remarksInput', e.target.value)}
                          placeholder="Reason for re-allocation..."
                          className="input-field py-1 px-2 text-xs w-full disabled:bg-slate-100"
                        />
                        {errs.length > 0 && (
                          <div className="mt-1 space-y-0.5 text-[10px] text-rose-600 font-medium">
                            {errs.map((er, idx) => (
                              <div key={idx} className="flex items-center gap-1">
                                <AlertTriangle size={10} className="shrink-0" /> {er}
                              </div>
                            ))}
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                <tr className="bg-slate-100/80 border-t border-slate-300 font-bold text-slate-900">
                  <td colSpan={2} className="p-2.5">
                    Totals ({previewItems.length} file{previewItems.length === 1 ? '' : 's'})
                  </td>
                  <td className="p-2.5 text-right">
                    {formatCurrency(previewItems.reduce((s, i) => s + i.original_allocated_amount, 0))}
                  </td>
                  <td className="p-2.5 text-right">
                    {formatCurrency(previewItems.reduce((s, i) => s + i.utilized_amount, 0))}
                  </td>
                  <td className="p-2.5 text-right">
                    {formatCurrency(previewItems.reduce((s, i) => s + i.committed_amount, 0))}
                  </td>
                  <td className="p-2.5 text-right">
                    {formatCurrency(previewItems.reduce((s, i) => s + i.eligible_reallocation_amount, 0))}
                  </td>
                  <td className="p-2.5 text-right text-[#1a3a6b]">
                    {formatCurrency(previewClientValidation.totalProposed)}
                  </td>
                  <td colSpan={2} className="p-2.5 text-xs font-normal text-slate-600">
                    No duplicate file numbers or over-allocation allowed.
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>

          {/* Confirmation Step before Saving */}
          {!isConfirmStage ? (
            <div className="flex items-center justify-between pt-2">
              <div className="text-xs text-slate-500 flex items-center gap-1.5">
                <Info size={14} className="text-blue-600" />
                Next step asks you to review & confirm before committing changes to the database.
              </div>
              <button
                type="button"
                onClick={handleProceedToConfirm}
                disabled={previewClientValidation.hasError || previewItems.length === 0}
                className="btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2 disabled:opacity-50"
              >
                <CheckSquare size={16} /> Proceed to Confirmation
              </button>
            </div>
          ) : (
            <div className="bg-amber-50 border border-amber-300 rounded-xl p-4 space-y-3">
              <div className="flex items-start gap-2.5">
                <AlertTriangle size={18} className="text-amber-700 mt-0.5 shrink-0" />
                <div className="text-xs text-amber-900 space-y-1">
                  <div className="font-bold text-sm">Final Confirmation Required</div>
                  <p>
                    You are about to re-allocate <strong>{previewItems.length}</strong> budget file(s) totaling{' '}
                    <strong>{formatCurrency(previewClientValidation.totalProposed)}</strong> into Financial Year{' '}
                    <strong>{previewTargetFy?.label || targetFy?.label}</strong>. Linked active PRs, PO commitments,
                    Administrative Approvals, committees, documents, and signature histories will be carried forward cleanly.
                  </p>
                </div>
              </div>

              <label className="flex items-center gap-2.5 cursor-pointer select-none bg-white border border-amber-200 rounded-lg p-3 text-xs font-semibold text-slate-800">
                <input
                  type="checkbox"
                  checked={confirmChecked}
                  onChange={(e) => setConfirmChecked(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-[#1a3a6b]"
                />
                I have verified the transferred amounts, revised file numbers, and justification remarks and confirm this re-allocation.
              </label>

              <div className="flex items-center justify-end gap-3">
                <button
                  type="button"
                  onClick={() => {
                    setIsConfirmStage(false);
                    setConfirmChecked(false);
                  }}
                  disabled={executeMutation.isPending}
                  className="btn-secondary px-4 py-2 text-xs font-semibold"
                >
                  Edit Preview
                </button>
                <button
                  type="button"
                  onClick={handleExecuteReallocation}
                  disabled={!confirmChecked || executeMutation.isPending}
                  className="btn-primary px-5 py-2 text-xs font-bold flex items-center gap-2 disabled:opacity-50"
                >
                  {executeMutation.isPending ? (
                    <Loader2 size={14} className="animate-spin" />
                  ) : (
                    <CheckCircle2 size={15} />
                  )}
                  Confirm & Save Re-allocation
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* SELECTION & FILTER TABLE VIEW */}
      {step === 'select' && (
        <>
          {/* Summary KPI Cards */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            <div className="card bg-white border border-slate-200 p-3.5 shadow-sm">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Eligible Files</div>
              <div className="text-xl font-bold text-[#1a3a6b] mt-1">{summary.eligible_count}</div>
              <div className="text-[10px] text-slate-400 mt-0.5">{summary.excluded_count} excluded (completed/rejected/closed)</div>
            </div>
            <div className="card bg-white border border-slate-200 p-3.5 shadow-sm">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Original Allocated</div>
              <div className="text-lg font-bold text-slate-900 mt-1">{formatCurrency(summary.total_original_allocation)}</div>
            </div>
            <div className="card bg-white border border-slate-200 p-3.5 shadow-sm">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Settled Utilized</div>
              <div className="text-lg font-bold text-emerald-700 mt-1">{formatCurrency(summary.total_utilized)}</div>
            </div>
            <div className="card bg-white border border-slate-200 p-3.5 shadow-sm">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Outstanding Commitments</div>
              <div className="text-lg font-bold text-amber-700 mt-1">{formatCurrency(summary.total_committed)}</div>
            </div>
            <div className="card bg-blue-50 border border-blue-200 p-3.5 shadow-sm">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-blue-700">Total Eligible Re-allocation</div>
              <div className="text-lg font-bold text-blue-900 mt-1">{formatCurrency(summary.total_eligible_amount)}</div>
            </div>
          </div>

          {/* 8 Database Master Filters + Search + Clear / Reset */}
          <div className="card bg-white border border-slate-200 p-4 shadow-sm space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2.5">
              <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-700">
                <Filter size={14} className="text-[#1a3a6b]" />
                Filter Previous Financial Year Files
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer mr-2">
                  <input
                    type="checkbox"
                    checked={filters.include_excluded}
                    onChange={(e) => setFilters((p) => ({ ...p, include_excluded: e.target.checked }))}
                    className="h-3.5 w-3.5 rounded border-slate-300 text-[#1a3a6b]"
                  />
                  Show Completed / Excluded Files
                </label>
                <button
                  type="button"
                  onClick={handleClearFilters}
                  className="btn-secondary px-2.5 py-1 text-xs font-semibold flex items-center gap-1"
                  title="Clear all filter criteria"
                >
                  <Eraser size={13} /> Clear Filters
                </button>
                <button
                  type="button"
                  onClick={handleResetAll}
                  className="btn-secondary px-2.5 py-1 text-xs font-semibold flex items-center gap-1"
                  title="Reset filters and clear selections"
                >
                  <RotateCcw size={13} /> Reset
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {/* 1. Financial Year */}
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Financial Year</label>
                <select
                  aria-label="Filter by Financial Year"
                  value={filters.financial_year_id}
                  onChange={(e) => setFilters((p) => ({ ...p, financial_year_id: e.target.value }))}
                  className="input-field py-1.5 px-2.5 text-xs w-full"
                >
                  <option value="">All Previous Years</option>
                  {(filterOptions.financial_years || []).map((fy: any) => (
                    <option key={fy.id} value={fy.id}>
                      {fy.label} {fy.is_closed ? '(Closed)' : '(Prev Open)'}
                    </option>
                  ))}
                </select>
              </div>

              {/* 2. Department */}
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Department</label>
                <select
                  aria-label="Filter by Department"
                  value={filters.department_id}
                  onChange={(e) => setFilters((p) => ({ ...p, department_id: e.target.value }))}
                  className="input-field py-1.5 px-2.5 text-xs w-full"
                >
                  <option value="">All Departments</option>
                  {(filterOptions.departments || []).map((d: any) => (
                    <option key={d.id} value={d.id}>
                      {d.short_code} - {d.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* 3. Source of Fund */}
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Source of Fund</label>
                <select
                  aria-label="Filter by Source of Fund"
                  value={filters.source_of_fund}
                  onChange={(e) => setFilters((p) => ({ ...p, source_of_fund: e.target.value }))}
                  className="input-field py-1.5 px-2.5 text-xs w-full"
                >
                  <option value="">All Sources of Fund</option>
                  {(filterOptions.source_of_funds || []).map((s: string) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>

              {/* 4. Item Category */}
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Item Category</label>
                <select
                  aria-label="Filter by Item Category"
                  value={filters.item_category}
                  onChange={(e) => setFilters((p) => ({ ...p, item_category: e.target.value }))}
                  className="input-field py-1.5 px-2.5 text-xs w-full"
                >
                  <option value="">All Categories</option>
                  {(filterOptions.item_categories || []).map((c: string) => (
                    <option key={c} value={c}>
                      {c.replace(/_/g, ' ').toUpperCase()}
                    </option>
                  ))}
                </select>
              </div>

              {/* 5. Procurement Method */}
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Procurement Method</label>
                <select
                  aria-label="Filter by Procurement Method"
                  value={filters.procurement_id}
                  onChange={(e) => setFilters((p) => ({ ...p, procurement_id: e.target.value }))}
                  className="input-field py-1.5 px-2.5 text-xs w-full"
                >
                  <option value="">All Procurement Methods</option>
                  {(filterOptions.procurement_methods || []).map((pm: any) => (
                    <option key={pm.id} value={pm.id}>
                      {pm.name}
                    </option>
                  ))}
                </select>
              </div>

              {/* 6. Current Workflow Stage */}
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Current Workflow Stage</label>
                <select
                  aria-label="Filter by Current Workflow Stage"
                  value={filters.workflow_stage}
                  onChange={(e) => setFilters((p) => ({ ...p, workflow_stage: e.target.value }))}
                  className="input-field py-1.5 px-2.5 text-xs w-full"
                >
                  <option value="">All Workflow Stages</option>
                  {(filterOptions.workflow_stages || []).map((ws: string) => (
                    <option key={ws} value={ws}>
                      {ws}
                    </option>
                  ))}
                </select>
              </div>

              {/* 7. File Status */}
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">File Status</label>
                <select
                  aria-label="Filter by File Status"
                  value={filters.file_status}
                  onChange={(e) => setFilters((p) => ({ ...p, file_status: e.target.value }))}
                  className="input-field py-1.5 px-2.5 text-xs w-full"
                >
                  <option value="">All File Statuses</option>
                  {(filterOptions.file_statuses || []).map((fs: string) => (
                    <option key={fs} value={fs}>
                      {fs}
                    </option>
                  ))}
                </select>
              </div>

              {/* 8. Search */}
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                  Search (File No, Item, AA No, ICR No)
                </label>
                <div className="relative">
                  <Search size={14} className="absolute left-2.5 top-2.5 text-slate-400" />
                  <input
                    type="text"
                    aria-label="Search reallocation files"
                    value={searchInput}
                    onChange={(e) => setSearchInput(e.target.value)}
                    placeholder="e.g. F.NO.0001, Server, AA/, PR/..."
                    className="input-field py-1.5 pl-8 pr-2.5 text-xs w-full"
                  />
                </div>
              </div>
            </div>
          </div>

          {/* Selection Action Bar */}
          <div className="bg-slate-900 text-white rounded-xl px-4 py-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 shadow-sm">
            <div className="text-xs flex flex-wrap items-center gap-3">
              <span className="font-semibold">
                Selected Files:{' '}
                <span className="px-2 py-0.5 rounded bg-blue-500/30 text-blue-100 font-bold ml-1">
                  {selectedCount}
                </span>
              </span>
              {selectedTotals.visibleMatched > 0 && (
                <span className="text-slate-300">
                  Selected Eligible Transfer Total:{' '}
                  <strong className="text-emerald-300">{formatCurrency(selectedTotals.totalEligibleAmount)}</strong>
                </span>
              )}
              {selectedCount === 0 && (
                <span className="text-slate-400">
                  Select one or more incomplete files below to preview and confirm re-allocation.
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => refetch()}
                className="group px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-200 flex items-center gap-1.5"
              >
                <RefreshCw size={13} className={`transition-transform duration-300 ${isFetching ? 'rotate-180' : 'group-hover:rotate-180'}`} /> Refresh
              </button>
              <button
                type="button"
                onClick={handleOpenPreview}
                disabled={selectedCount === 0 || previewMutation.isPending}
                className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:bg-slate-700 disabled:text-slate-400 text-xs font-bold text-white flex items-center gap-1.5 transition-colors"
              >
                {previewMutation.isPending ? (
                  <Loader2 size={14} className="animate-spin" />
                ) : (
                  <ArrowRight size={14} />
                )}
                Preview Re-allocation ({selectedCount})
              </button>
            </div>
          </div>

          {/* 14-Column Reallocation Table */}
          <div className="card bg-white border border-slate-200 shadow-sm overflow-hidden">
            {isLoading ? (
              <div className="flex flex-col items-center justify-center py-16 gap-3">
                <Loader2 size={32} className="animate-spin text-[#1a3a6b]" />
                <span className="text-xs font-medium text-slate-500">
                  Loading incomplete files across previous financial years...
                </span>
              </div>
            ) : candidates.length === 0 ? (
              <div className="py-14 px-6 text-center space-y-2">
                <p className="text-sm font-semibold text-slate-700">No matching previous financial year files found</p>
                <p className="text-xs text-slate-500">
                  Try clearing filters or toggling &quot;Show Completed / Excluded Files&quot; to inspect excluded files.
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase tracking-wider text-[10px]">
                      <th className="p-2.5 w-10 text-center">
                        <input
                          type="checkbox"
                          aria-label="Select all eligible files"
                          checked={allVisibleEligibleSelected}
                          onChange={toggleSelectAll}
                          disabled={eligibleCandidates.length === 0}
                          className="h-4 w-4 rounded border-slate-300 text-[#1a3a6b] cursor-pointer"
                        />
                      </th>
                      <th className="p-2.5 font-semibold min-w-[190px]">Original File Number</th>
                      <th className="p-2.5 font-semibold whitespace-nowrap">Financial Year</th>
                      <th className="p-2.5 font-semibold">Department</th>
                      <th className="p-2.5 font-semibold">Source of Fund</th>
                      <th className="p-2.5 font-semibold min-w-[170px]">Item Description</th>
                      <th className="p-2.5 font-semibold text-right whitespace-nowrap">Original Allocated</th>
                      <th className="p-2.5 font-semibold text-right whitespace-nowrap">Utilized Amount</th>
                      <th className="p-2.5 font-semibold text-right whitespace-nowrap">Committed / Locked</th>
                      <th className="p-2.5 font-semibold text-right whitespace-nowrap">Available Balance</th>
                      <th className="p-2.5 font-semibold min-w-[140px]">Current Workflow Stage</th>
                      <th className="p-2.5 font-semibold min-w-[130px]">Pending With</th>
                      <th className="p-2.5 font-semibold min-w-[130px]">Re-allocation Status</th>
                      <th className="p-2.5 font-semibold text-center whitespace-nowrap">View Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {candidates.map((row) => {
                      const isChecked = selectedIds.has(row.id);
                      return (
                        <tr
                          key={row.id}
                          className={`transition-colors ${
                            !row.is_eligible
                              ? 'bg-slate-50/70 opacity-75'
                              : isChecked
                              ? 'bg-blue-50/60'
                              : 'hover:bg-slate-50'
                          }`}
                        >
                          {/* 1. Checkbox */}
                          <td className="p-2.5 text-center align-top">
                            <input
                              type="checkbox"
                              aria-label={`Select file ${row.original_file_no}`}
                              checked={isChecked}
                              disabled={!row.is_eligible}
                              onChange={() => toggleSelectOne(row)}
                              title={row.exclusion_reason || 'Select for re-allocation'}
                              className="h-4 w-4 rounded border-slate-300 text-[#1a3a6b] cursor-pointer disabled:cursor-not-allowed"
                            />
                          </td>

                          {/* 2. Original File Number */}
                          <td className="p-2.5 align-top">
                            <div className="font-mono font-semibold text-slate-900">{row.original_file_no}</div>
                            <div className="flex flex-wrap gap-1 mt-1">
                              {row.aa_numbers?.map((aa) => (
                                <span key={aa} className="px-1.5 py-0.2 rounded bg-blue-50 border border-blue-200 text-blue-700 text-[9px] font-mono">
                                  {aa}
                                </span>
                              ))}
                              {row.icr_numbers?.map((icr) => (
                                <span key={icr} className="px-1.5 py-0.2 rounded bg-indigo-50 border border-indigo-200 text-indigo-700 text-[9px] font-mono">
                                  {icr}
                                </span>
                              ))}
                              {row.po_numbers?.map((po) => (
                                <span key={po} className="px-1.5 py-0.2 rounded bg-amber-50 border border-amber-200 text-amber-800 text-[9px] font-mono">
                                  PO:{po}
                                </span>
                              ))}
                            </div>
                          </td>

                          {/* 3. Financial Year */}
                          <td className="p-2.5 align-top whitespace-nowrap">
                            <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200 text-slate-700 font-semibold text-[11px]">
                              {row.financial_year}
                            </span>
                          </td>

                          {/* 4. Department */}
                          <td className="p-2.5 align-top whitespace-nowrap">
                            <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200 text-slate-800 font-semibold text-[11px]">
                              {row.department_code}
                            </span>
                          </td>

                          {/* 5. Source of Fund */}
                          <td className="p-2.5 align-top font-medium text-slate-700">{row.source_of_fund}</td>

                          {/* 6. Item Description */}
                          <td className="p-2.5 align-top">
                            <div className="font-medium text-slate-900 line-clamp-2" title={row.item_description}>
                              {row.item_description}
                            </div>
                            <div className="text-[10px] text-slate-400 uppercase mt-0.5">{row.item_category}</div>
                          </td>

                          {/* 7. Original Allocated Amount */}
                          <td className="p-2.5 align-top text-right font-semibold text-slate-900 whitespace-nowrap">
                            {formatCurrency(row.original_allocated_amount)}
                          </td>

                          {/* 8. Utilized Amount */}
                          <td className="p-2.5 align-top text-right font-medium text-emerald-700 whitespace-nowrap">
                            {formatCurrency(row.utilized_amount)}
                          </td>

                          {/* 9. Committed / Locked Amount */}
                          <td className="p-2.5 align-top text-right whitespace-nowrap">
                            <div className="font-semibold text-amber-700">{formatCurrency(row.committed_amount)}</div>
                            {row.has_po_commitment && (
                              <div className="text-[10px] text-indigo-700 font-medium">
                                Unbilled PO: {formatCurrency(row.unbilled_po_commitment)}
                              </div>
                            )}
                          </td>

                          {/* 10. Available Balance */}
                          <td className="p-2.5 align-top text-right font-semibold text-slate-800 whitespace-nowrap">
                            <div>{formatCurrency(row.available_balance)}</div>
                            {row.eligible_reallocation_amount !== row.available_balance && row.is_eligible && (
                              <div className="text-[10px] text-blue-700 font-semibold">
                                Elig: {formatCurrency(row.eligible_reallocation_amount)}
                              </div>
                            )}
                          </td>

                          {/* 11. Current Workflow Stage */}
                          <td className="p-2.5 align-top">
                            <div className="font-semibold text-slate-800">{row.workflow_stage}</div>
                            <div className="text-[10px] text-slate-500 mt-0.5">{row.file_status}</div>
                          </td>

                          {/* 12. Pending With */}
                          <td className="p-2.5 align-top text-slate-700 font-medium">{row.pending_with}</td>

                          {/* 13. Re-allocation Status */}
                          <td className="p-2.5 align-top">
                            <span
                              className={`inline-block px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                                row.reallocation_status === 'Eligible (Not Reallocated)'
                                  ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
                                  : row.reallocation_status === 'Partially Reallocated'
                                  ? 'bg-blue-50 border-blue-200 text-blue-700'
                                  : 'bg-slate-100 border-slate-200 text-slate-600'
                              }`}
                            >
                              {row.reallocation_status}
                            </span>
                            {row.exclusion_reason && (
                              <div className="text-[10px] text-rose-600 mt-0.5">{row.exclusion_reason}</div>
                            )}
                          </td>

                          {/* 14. View Details */}
                          <td className="p-2.5 align-top text-center">
                            <button
                              type="button"
                              onClick={() => setDetailBudgetId(row.id)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 font-semibold text-[11px] transition-colors whitespace-nowrap"
                            >
                              <Eye size={13} className="text-[#1a3a6b]" />
                              View Details
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}

      {/* Details Modal */}
      <ReallocationDetailsModal
        budgetId={detailBudgetId}
        targetFinancialYearId={targetFyId || targetFy?.id}
        onClose={() => setDetailBudgetId(null)}
      />
    </div>
  );
};
