import React from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  X,
  Loader2,
  FileText,
  CheckCircle2,
  Clock,
  ShieldCheck,
  PackageCheck,
  Receipt,
  GitBranch,
  AlertCircle,
} from 'lucide-react';
import { budgetApi } from '../../services/api';
import { formatStatusLabel } from '../../utils/format';
import { queryKeys } from '../../config/queryKeys';
import { formatCurrency } from '../../utils/format';

interface ReallocationDetailsModalProps {
  budgetId: number | null;
  targetFinancialYearId?: number;
  onClose: () => void;
}

export const ReallocationDetailsModal: React.FC<ReallocationDetailsModalProps> = ({
  budgetId,
  targetFinancialYearId,
  onClose,
}) => {
  const { data, isLoading, isError } = useQuery({
    queryKey: queryKeys.budgets.reallocationDetail(budgetId || 0, targetFinancialYearId),
    queryFn: () =>
      budgetApi
        .reallocationCandidateDetail(budgetId!, {
          ...(targetFinancialYearId ? { target_financial_year_id: targetFinancialYearId } : {}),
        })
        .then((res) => res.data),
    enabled: !!budgetId,
  });

  if (!budgetId) return null;

  const summary = data?.summary;
  const committee = data?.committee;
  const aas: any[] = data?.administrative_approvals || [];
  const prs: any[] = data?.purchase_requests || [];
  const reallocations: any[] = data?.reallocations || [];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Budget File Re-allocation Details"
    >
      <div className="bg-white rounded-xl shadow-2xl border border-slate-200 w-full max-w-4xl max-h-[90vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-6 py-4 bg-[#1a3a6b] text-white flex items-center justify-between">
          <div>
            <h2 className="text-lg font-bold flex items-center gap-2">
              <FileText size={18} />
              Budget File Details & Workflow Traceability
            </h2>
            {summary && (
              <p className="text-xs text-blue-100 mt-0.5 font-mono">
                {summary.original_file_no} • FY {summary.financial_year} • {summary.department_code}
              </p>
            )}
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-blue-100 hover:text-white hover:bg-white/10 transition-colors"
            title="Close modal"
          >
            <X size={20} />
          </button>
        </div>

        {/* Body */}
        <div className="p-6 overflow-y-auto space-y-6 flex-1 bg-slate-50/40">
          {isLoading ? (
            <div className="flex flex-col items-center justify-center py-16 gap-3">
              <Loader2 size={32} className="animate-spin text-[#1a3a6b]" />
              <span className="text-sm text-slate-600 font-medium">Loading linked approvals, PRs, and commitments...</span>
            </div>
          ) : isError || !summary ? (
            <div className="p-6 bg-rose-50 border border-rose-200 rounded-lg text-rose-800 flex items-center gap-3">
              <AlertCircle size={20} />
              <span className="text-sm font-medium">Unable to load candidate details. Please try again.</span>
            </div>
          ) : (
            <>
              {/* Financial Reconciliation Cards */}
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
                <div className="bg-white p-3 rounded-lg border border-slate-200">
                  <div className="text-[11px] uppercase tracking-wider text-slate-500 font-semibold">Original Allocation</div>
                  <div className="text-sm font-bold text-slate-900 mt-1">{formatCurrency(summary.original_allocated_amount)}</div>
                </div>
                <div className="bg-white p-3 rounded-lg border border-slate-200">
                  <div className="text-[11px] uppercase tracking-wider text-slate-500 font-semibold">Settled Utilized</div>
                  <div className="text-sm font-bold text-emerald-700 mt-1">{formatCurrency(summary.utilized_amount)}</div>
                </div>
                <div className="bg-white p-3 rounded-lg border border-slate-200">
                  <div className="text-[11px] uppercase tracking-wider text-slate-500 font-semibold">Pre-PO Locked</div>
                  <div className="text-sm font-bold text-amber-700 mt-1">{formatCurrency(summary.pre_po_committed_amount)}</div>
                </div>
                <div className="bg-white p-3 rounded-lg border border-slate-200">
                  <div className="text-[11px] uppercase tracking-wider text-slate-500 font-semibold">PO Commitments</div>
                  <div className="text-sm font-bold text-indigo-700 mt-1">{formatCurrency(summary.unbilled_po_commitment)}</div>
                </div>
                <div className="bg-white p-3 rounded-lg border border-slate-200">
                  <div className="text-[11px] uppercase tracking-wider text-slate-500 font-semibold">Available Balance</div>
                  <div className="text-sm font-bold text-slate-800 mt-1">{formatCurrency(summary.available_balance)}</div>
                </div>
                <div className="bg-blue-50 p-3 rounded-lg border border-blue-200">
                  <div className="text-[11px] uppercase tracking-wider text-blue-700 font-semibold">Eligible Carry-Fwd</div>
                  <div className="text-sm font-bold text-blue-900 mt-1">{formatCurrency(summary.eligible_reallocation_amount)}</div>
                </div>
              </div>

              {/* Metadata & Committee */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="bg-white rounded-lg border border-slate-200 p-4 space-y-2 text-xs">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700 border-b border-slate-100 pb-2">
                    Budget File Summary
                  </h3>
                  <div className="grid grid-cols-2 gap-y-1.5 gap-x-3">
                    <span className="text-slate-500">Item Description:</span>
                    <span className="font-medium text-slate-900">{summary.item_description}</span>
                    <span className="text-slate-500">Source of Fund:</span>
                    <span className="font-medium text-slate-900">{summary.source_of_fund}</span>
                    <span className="text-slate-500">Category:</span>
                    <span className="font-medium text-slate-900 uppercase">{summary.item_category}</span>
                    <span className="text-slate-500">Workflow Stage:</span>
                    <span className="font-medium text-blue-800">{summary.workflow_stage}</span>
                    <span className="text-slate-500">File Status:</span>
                    <span className="font-medium text-slate-900">{summary.file_status}</span>
                    <span className="text-slate-500">Pending With:</span>
                    <span className="font-medium text-slate-900">{summary.pending_with}</span>
                    <span className="text-slate-500">Proposed Revised No:</span>
                    <span className="font-mono font-semibold text-[#1a3a6b]">
                      {summary.proposed_revised_file_no || '-'}
                    </span>
                  </div>
                </div>

                <div className="bg-white rounded-lg border border-slate-200 p-4 space-y-2 text-xs">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700 border-b border-slate-100 pb-2">
                    Assigned Initiator & Technical Committee
                  </h3>
                  <div className="grid grid-cols-2 gap-y-1.5 gap-x-3">
                    <span className="text-slate-500">Allocated PI / Initiator:</span>
                    <span className="font-medium text-slate-900">{committee?.allocated_initiator || 'Not Assigned'}</span>
                    <span className="text-slate-500">Dept Expert 1:</span>
                    <span className="font-medium text-slate-900">{committee?.expert1 || 'Not Assigned'}</span>
                    <span className="text-slate-500">Dept Expert 2:</span>
                    <span className="font-medium text-slate-900">{committee?.expert2 || 'Not Assigned'}</span>
                    <span className="text-slate-500">Director Nominee:</span>
                    <span className="font-medium text-slate-900">{committee?.director_faculty || 'Not Assigned'}</span>
                    <span className="text-slate-500">Project Code / PI:</span>
                    <span className="font-medium text-slate-900">
                      {summary.project_code || '-'} {summary.principal_investigator ? `/ ${summary.principal_investigator}` : ''}
                    </span>
                  </div>
                  {summary.remarks && (
                    <div className="mt-2 pt-2 border-t border-slate-100 text-slate-600">
                      <span className="font-semibold">Remarks:</span> {summary.remarks}
                    </div>
                  )}
                </div>
              </div>

              {/* Administrative Approvals */}
              <div className="bg-white rounded-lg border border-slate-200 p-4 space-y-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700 flex items-center gap-1.5">
                  <ShieldCheck size={15} className="text-[#1a3a6b]" />
                  Administrative Approvals ({aas.length})
                </h3>
                {aas.length === 0 ? (
                  <p className="text-xs text-slate-500">No Administrative Approval records linked to this file.</p>
                ) : (
                  <div className="space-y-2.5">
                    {aas.map((aa) => (
                      <div key={aa.id} className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="font-mono font-bold text-[#1a3a6b]">{aa.aa_number || `AA #${aa.id}`}</span>
                            <span className="px-2 py-0.5 rounded bg-blue-100 text-blue-800 font-semibold uppercase text-[10px]">
                              {formatStatusLabel(aa.status)}
                            </span>
                          </div>
                          <span className="font-bold text-slate-900">{formatCurrency(aa.total_cost)}</span>
                        </div>
                        <div className="text-slate-600 flex flex-wrap gap-x-4 gap-y-1">
                          <span>PI: <strong>{aa.pi_name || '-'}</strong></span>
                          <span>Mode: <strong>{aa.mode_of_procurement || '-'}</strong></span>
                          <span>Pending With: <strong>{aa.pending_with}</strong></span>
                        </div>
                        {aa.history?.length > 0 && (
                          <div className="pt-2 border-t border-slate-200/80 space-y-1">
                            <div className="text-[10px] font-semibold uppercase text-slate-500">AA Approval Trail</div>
                            {aa.history.map((h: any) => (
                              <div key={h.id} className="flex items-center justify-between text-[11px] text-slate-600">
                                <span>
                                  <CheckCircle2 size={11} className="inline mr-1 text-emerald-600" />
                                  {h.status} — {h.approver_name || h.approver_role}
                                </span>
                                <span className="text-slate-400">{h.acted_at ? new Date(h.acted_at).toLocaleString() : '-'}</span>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Linked Purchase Requests & PO / GRN / Bill Commitments */}
              <div className="bg-white rounded-lg border border-slate-200 p-4 space-y-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700 flex items-center gap-1.5">
                  <GitBranch size={15} className="text-[#1a3a6b]" />
                  Purchase Requests, Commitments & Signature History ({prs.length})
                </h3>
                {prs.length === 0 ? (
                  <p className="text-xs text-slate-500">No Purchase Requests initiated against this budget file yet.</p>
                ) : (
                  <div className="space-y-3">
                    {prs.map((pr) => (
                      <div key={pr.id} className="p-3.5 rounded-lg bg-slate-50 border border-slate-200 text-xs space-y-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="font-mono font-bold text-slate-900">{pr.icr_number || `PR #${pr.id}`}</span>
                            <span className="px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 font-semibold text-[10px] uppercase">
                              {pr.current_status}
                            </span>
                            {pr.phase_name && (
                              <span className="px-2 py-0.5 rounded bg-slate-200 text-slate-700 text-[10px]">
                                {pr.phase_name} (Step {pr.step_order || 1})
                              </span>
                            )}
                          </div>
                          <span className="font-bold text-slate-900">{formatCurrency(pr.budget_file_item_amount || pr.amount)}</span>
                        </div>

                        <div className="flex flex-wrap gap-x-4 gap-y-1 text-slate-600">
                          <span>Initiator: <strong>{pr.initiator_name || '-'}</strong></span>
                          <span>Method: <strong>{pr.procurement_method || '-'}</strong></span>
                          <span>AA Ref: <strong>{pr.aa_number || '-'}</strong></span>
                          <span>Documents: <strong>{pr.documents_count || 0}</strong></span>
                        </div>

                        {/* PO / Delivery / Bill Passing */}
                        {(pr.purchase_order || (pr.deliveries && pr.deliveries.length > 0) || pr.bill_passing) && (
                          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-2 border-t border-slate-200">
                            {pr.purchase_order && (
                              <div className="p-2 rounded bg-white border border-slate-200">
                                <div className="text-[10px] font-bold uppercase text-indigo-700 flex items-center gap-1">
                                  <PackageCheck size={12} /> Purchase Order
                                </div>
                                <div className="font-mono font-semibold mt-0.5">{pr.purchase_order.po_number}</div>
                                <div className="text-slate-600">{pr.purchase_order.vendor_name}</div>
                                <div className="font-semibold text-slate-900">{formatCurrency(pr.purchase_order.po_amount)}</div>
                              </div>
                            )}
                            {pr.deliveries && pr.deliveries.length > 0 && (
                              <div className="p-2 rounded bg-white border border-slate-200">
                                <div className="text-[10px] font-bold uppercase text-amber-700 flex items-center gap-1">
                                  <Clock size={12} /> Deliveries / GRN ({pr.deliveries.length})
                                </div>
                                {pr.deliveries.map((d: any) => (
                                  <div key={d.id} className="mt-0.5 text-[11px]">
                                    <span className="font-mono font-semibold">{d.gin_number || `Del #${d.id}`}</span>
                                    {' • '}
                                    <span className="uppercase">{d.status}</span>
                                  </div>
                                ))}
                              </div>
                            )}
                            {pr.bill_passing && (
                              <div className="p-2 rounded bg-white border border-slate-200">
                                <div className="text-[10px] font-bold uppercase text-emerald-700 flex items-center gap-1">
                                  <Receipt size={12} /> Bill Passing
                                </div>
                                <div className="font-mono font-semibold mt-0.5">{pr.bill_passing.invoice_number}</div>
                                <div className="text-slate-600">{formatCurrency(pr.bill_passing.bill_amount)}</div>
                                <div className="text-[10px] uppercase text-slate-500">{pr.bill_passing.status || 'Submitted'}</div>
                              </div>
                            )}
                          </div>
                        )}

                        {/* Signed History Trail */}
                        {pr.history?.length > 0 && (
                          <div className="pt-2 border-t border-slate-200 space-y-1">
                            <div className="text-[10px] font-semibold uppercase text-slate-500">
                              Preserved Signature & Approval History ({pr.history.length})
                            </div>
                            <div className="max-h-36 overflow-y-auto space-y-1 pr-1">
                              {pr.history.map((h: any) => (
                                <div key={h.id} className="flex items-start justify-between gap-2 text-[11px] bg-white px-2 py-1 rounded border border-slate-100">
                                  <div>
                                    <span className="font-semibold text-slate-800">{h.status}</span>
                                    {h.actor_name && (
                                      <span className="text-slate-600"> — {h.actor_name}{h.designation ? ` (${h.designation})` : ''}</span>
                                    )}
                                    {h.has_signature && (
                                      <span className="ml-1.5 px-1.5 py-0.2 rounded bg-emerald-50 border border-emerald-200 text-emerald-700 text-[9px] font-semibold">
                                        Signed
                                      </span>
                                    )}
                                    {h.remarks && <p className="text-slate-500 mt-0.5">{h.remarks}</p>}
                                  </div>
                                  <span className="text-slate-400 whitespace-nowrap">
                                    {h.acted_at ? new Date(h.acted_at).toLocaleDateString() : '-'}
                                  </span>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Prior Re-allocations */}
              {reallocations.length > 0 && (
                <div className="bg-white rounded-lg border border-slate-200 p-4 space-y-2 text-xs">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700">
                    Prior Re-allocation Records ({reallocations.length})
                  </h3>
                  {reallocations.map((r) => (
                    <div key={r.id} className="flex flex-wrap items-center justify-between gap-2 p-2.5 rounded bg-slate-50 border border-slate-200">
                      <div>
                        <span className="font-mono font-semibold text-[#1a3a6b]">{r.revised_file_no}</span>
                        <span className="text-slate-500 ml-2">→ FY {r.target_financial_year}</span>
                        {r.remarks && <div className="text-slate-500 mt-0.5">{r.remarks}</div>}
                      </div>
                      <div className="text-right">
                        <div className="font-bold text-slate-900">{formatCurrency(r.reallocated_amount)}</div>
                        <div className="text-[10px] text-slate-400">by {r.reallocated_by || '-'}</div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3 bg-white border-t border-slate-200 flex justify-end">
          <button
            onClick={onClose}
            className="btn-secondary px-4 py-2 text-sm font-semibold"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
};
