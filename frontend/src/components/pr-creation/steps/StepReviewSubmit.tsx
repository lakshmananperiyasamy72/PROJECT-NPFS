import React, { useState } from 'react';
import type { BudgetFile } from '../../../types';
import type { PRCommonFormState, PRItemFormState } from '../../../types/prCreation';
import { PR_TERMS } from '../../../config/prCreationQuestions';
import { formatCurrency, formatFileNo } from '../../../utils/format';
import { useAuth } from '../../../context/AuthContext';
import { DocumentActions } from '../../common/DocumentViewer';

interface Props {
  files: BudgetFile[];
  items: Record<number, PRItemFormState>;
  common: PRCommonFormState;
  procurementName: string;
  onUpdateCommon: (patch: Partial<PRCommonFormState>) => void;
  onSubmit: () => void;
  onBack: () => void;
  onCancel: () => void;
  loading: boolean;
}

export const StepReviewSubmit: React.FC<Props> = ({
  files,
  items,
  common,
  procurementName,
  onUpdateCommon,
  onSubmit,
  onBack,
  onCancel,
  loading,
}) => {
  const { user } = useAuth();
  const [confirmText, setConfirmText] = useState('');
  const canSubmit = confirmText.trim().toUpperCase() === 'CONFIRM' && common.termsAccepted.every(Boolean);
  const isPac = procurementName.toLowerCase().includes('proprietary') || procurementName.toLowerCase().includes('pac');

  const toggleTerm = (index: number) => {
    const next = [...common.termsAccepted];
    next[index] = !next[index];
    onUpdateCommon({ termsAccepted: next });
  };

  const grandTotal = files.reduce((sum, f) => {
    const item = items[f.id];
    const qty = item?.quantity !== undefined && item?.quantity !== '' ? Number(item.quantity) : 0;
    return sum + qty * f.unit_cost;
  }, 0);

  const grandTotalWithGST = files.reduce((sum, f) => {
    const item = items[f.id];
    const qty = item?.quantity !== undefined && item?.quantity !== '' ? Number(item.quantity) : 0;
    const gstPercent = item?.charges !== undefined && item?.charges !== '' ? Number(item.charges) : 0;
    return sum + (qty * f.unit_cost * (1 + gstPercent / 100));
  }, 0);

  return (
    <div className="space-y-6">
      <div className="card p-4 bg-slate-50 text-sm space-y-2">
        <p><strong>Files:</strong> {files.length} | <strong>Procurement:</strong> {procurementName} | <strong>Purchase Type:</strong> {common.purchase_type ? (common.purchase_type.charAt(0).toUpperCase() + common.purchase_type.slice(1)) : 'N/A'}</p>
        <ul className="list-disc pl-5 space-y-1">
          {files.map((f) => {
            const item = items[f.id];
            const qty = item?.quantity !== undefined && item?.quantity !== '' ? Number(item.quantity) : 0;
            const gstPercent = item?.charges !== undefined && item?.charges !== '' ? Number(item.charges) : 0;
            const estTotal = qty * f.unit_cost;
            const gstAmt = estTotal * (gstPercent / 100);
            const totalWithGst = estTotal + gstAmt;
            return (
              <li key={f.id}>
                <strong>{formatFileNo(f.file_no, user?.role?.group_key)}</strong> — {f.item_name}{' '}
                <span className="text-slate-600 font-medium">
                  (Qty: {qty} × {formatCurrency(f.unit_cost)} = {formatCurrency(estTotal)} + GST {gstPercent}% [{formatCurrency(gstAmt)}] = {formatCurrency(totalWithGst)})
                </span>
              </li>
            );
          })}
        </ul>
        <div className="border-t border-slate-200 pt-2 font-bold text-slate-800 space-y-1">
          <p>Estimated Grand Total (excl. GST): <span className="text-slate-700">{formatCurrency(grandTotal)}</span></p>
          <p>Estimated Grand Total (incl. GST): <span className="text-[#1a3a6b]">{formatCurrency(grandTotalWithGST)}</span></p>
        </div>
      </div>

      {/* Uploaded Documents Preview Section */}
      <div className="card p-4 bg-slate-50 text-sm space-y-3">
        <h3 className="font-semibold text-[#1a3a6b] border-b border-slate-200 pb-1.5 flex items-center gap-2">
          <span>📂</span> Uploaded Documents Preview
        </h3>
        <div className="grid grid-cols-1 gap-2.5">
          {common.quotation_file ? (
            <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
              <span className="font-medium text-slate-700">📄 Basis of Estimation: {common.quotation_file.name}</span>
              <DocumentActions source={common.quotation_file} name={common.quotation_file.name} compact />
            </div>
          ) : common.replicated_quotation_path ? (
            <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
              <span className="font-medium text-slate-700">📄 Basis of Estimation: [Replicated from Administrative Approval]</span>
              <DocumentActions source={`/static/uploads/${common.replicated_quotation_path}`} name="Basis of Estimation" compact />
            </div>
          ) : null}
          {isPac && (common.dept_pac_file ? (
            <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
              <span className="font-medium text-slate-700">📄 Department PAC: {common.dept_pac_file.name}</span>
              <DocumentActions source={common.dept_pac_file} name={common.dept_pac_file.name} compact />
            </div>
          ) : common.replicated_dept_pac_path ? (
            <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
              <span className="font-medium text-slate-700">📄 Department PAC: [Replicated from Administrative Approval]</span>
              <DocumentActions source={`/static/uploads/${common.replicated_dept_pac_path}`} name="Department PAC Certificate" compact />
            </div>
          ) : null)}
          {isPac && (common.oem_pac_file ? (
            <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
              <span className="font-medium text-slate-700">📄 OEM PAC Certificate: {common.oem_pac_file.name}</span>
              <DocumentActions source={common.oem_pac_file} name={common.oem_pac_file.name} compact />
            </div>
          ) : common.replicated_oem_pac_path ? (
            <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
              <span className="font-medium text-slate-700">📄 OEM PAC Certificate: [Replicated from Administrative Approval]</span>
              <DocumentActions source={`/static/uploads/${common.replicated_oem_pac_path}`} name="OEM PAC Certificate" compact />
            </div>
          ) : null)}
          {isPac && (common.oem_auth_file ? (
            <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
              <span className="font-medium text-slate-700">📄 OEM Authorization Certificate: {common.oem_auth_file.name}</span>
              <DocumentActions source={common.oem_auth_file} name={common.oem_auth_file.name} compact />
            </div>
          ) : common.replicated_oem_auth_path ? (
            <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
              <span className="font-medium text-slate-700">📄 OEM Authorization Certificate: [Replicated from Administrative Approval]</span>
              <DocumentActions source={`/static/uploads/${common.replicated_oem_auth_path}`} name="OEM Authorization Certificate" compact />
            </div>
          ) : null)}
          {files.map((f) => {
            const item = items[f.id];
            if (!item) return null;
            return (
              <React.Fragment key={f.id}>
                {item.tech_specs_file ? (
                  <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
                    <span className="font-medium text-slate-700">📄 {f.item_name} Tech Specs: {item.tech_specs_file.name}</span>
                    <DocumentActions source={item.tech_specs_file} name={item.tech_specs_file.name} compact />
                  </div>
                ) : item.replicated_tech_specs_path ? (
                  <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
                    <span className="font-medium text-slate-700">📄 {f.item_name} Tech Specs: [Replicated from Administrative Approval]</span>
                    <DocumentActions source={`/static/uploads/${item.replicated_tech_specs_path}`} name="Technical Specification" compact />
                  </div>
                ) : null}
                {item.gem_nac_file ? (
                  <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
                    <span className="font-medium text-slate-700">📄 {f.item_name} GeM NAC: {item.gem_nac_file.name}</span>
                    <DocumentActions source={item.gem_nac_file} name={item.gem_nac_file.name} compact />
                  </div>
                ) : item.replicated_gem_nac_path ? (
                  <div className="flex items-center justify-between p-2 bg-white rounded border border-slate-200 hover:shadow-sm transition-all">
                    <span className="font-medium text-slate-700">📄 {f.item_name} GeM NAC: [Replicated from Administrative Approval]</span>
                    <DocumentActions source={`/static/uploads/${item.replicated_gem_nac_path}`} name="GeM Non-Availability Certificate" compact />
                  </div>
                ) : null}
              </React.Fragment>
            );
          })}
        </div>
      </div>

      <div className="p-4 border border-gray-200 rounded-md bg-gray-50 space-y-3">
        <h3 className="font-semibold text-[#1a3a6b]">Terms and conditions *</h3>
        {PR_TERMS.map((text, i) => (
          <label key={i} className="flex items-start gap-3 cursor-pointer">
            <input type="checkbox" checked={common.termsAccepted[i]} onChange={() => toggleTerm(i)}
              className="mt-1 accent-blue-600" />
            <span className="text-sm text-gray-700">{text}</span>
          </label>
        ))}
      </div>

      <div>
        <label className="label">Type CONFIRM to submit</label>
        <input className="input-field max-w-xs" value={confirmText} onChange={(e) => setConfirmText(e.target.value)}
          placeholder="CONFIRM" />
      </div>

      <div className="flex gap-3 pt-6 mt-6 border-t border-slate-200">
        <button type="button" className="btn-secondary" onClick={onBack}>
          Back
        </button>
        <button type="button" disabled={!canSubmit || loading} className="btn-primary ml-auto" onClick={onSubmit}>
          {loading ? 'Submitting…' : 'Submit purchase indent'}
        </button>
        <button type="button" className="btn-secondary" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  );
};
