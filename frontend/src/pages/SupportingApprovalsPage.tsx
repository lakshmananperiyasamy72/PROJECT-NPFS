import React, { useMemo, useState } from 'react';
import { formatStatusLabel } from '../utils/format';
import { useQuery } from '@tanstack/react-query';
import {
  CheckCircle2,
  Download,
  FileText,
  MessageSquare,
  Plus,
  RotateCcw,
  Save,
  Send,
  ShieldCheck,
  Trash2,
  XCircle,
} from 'lucide-react';
import toast from 'react-hot-toast';
import { budgetApi, supportingApprovalsApi } from '../services/api';
import { useAuth } from '../context/AuthContext';

type FormType = 'lpc' | 'pac' | 'nomination' | 'specifications' | 'gte';

const FORM_OPTIONS: { value: FormType; label: string; defaultMode: string }[] = [
  { value: 'lpc', label: 'LPC Approval (GFR 155)', defaultMode: 'Committee purchase (GFR 155)' },
  { value: 'pac', label: 'PAC Approval & Certificate', defaultMode: 'PAC' },
  { value: 'nomination', label: 'Nomination Approval (GFR 194)', defaultMode: 'Nomination' },
  { value: 'specifications', label: 'Specifications & TSC Approval', defaultMode: 'CPPP' },
  { value: 'gte', label: 'Global Tender Enquiry (GTE)', defaultMode: 'Global Tender Enquiry' },
];

const emptyFormData = (type: FormType): Record<string, any> => ({
  laboratory_office: '',
  project_code: '',
  estimated_amount: 0,
  bog_resolution_number: '',
  fc_resolution_number: '',
  // LPC
  reasons: '',
  gem_non_availability_confirmed: false,
  prospective_vendors: [{ name: '', address: '', contact: '' }],
  // PAC
  make_model: '',
  manufacturer: '',
  authorized_dealers: '',
  pac_dept_attached: false,
  pac_oem_attached: false,
  sole_auth_attached: false,
  finance_concurrence_ref: '',
  clause_6a: false,
  clause_6b: type === 'pac',
  clause_6b_reasons: '',
  clause_6c: false,
  // Nomination
  supplier_name: '',
  reliability_declaration: false,
  price_reasonableness_declaration: false,
  // Specifications
  meeting_venue: '',
  meeting_date: '',
  meeting_time: '',
  nature_of_item: 'Goods',
  category_of_item: 'Asset',
  item_name: '',
  specifications_text: '',
  oem_auth_required: true,
  oem_auth_justification: '',
  pre_bid_required: false,
  pre_bid_details: '',
  installation_required: false,
  site_ready: 'Yes',
  warranty_months: '',
  delivery_weeks: '',
  delivery_location: '',
  performance_security_pct: '5%',
  emd_pct: '2%',
  purpose: 'Research',
  mii_applicable: '',
  generic_declaration: false,
  // GTE
  item_description: '',
  justification_gte: '',
  ministry_approval_reference: '',
});

export const SupportingApprovalsPage: React.FC = () => {
  const { user } = useAuth();
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [formType, setFormType] = useState<FormType>('lpc');
  const [budgetFileId, setBudgetFileId] = useState<string>('');
  const [procurementMode, setProcurementMode] = useState<string>('Committee purchase (GFR 155)');
  const [formData, setFormData] = useState<Record<string, any>>(emptyFormData('lpc'));
  const [remarks, setRemarks] = useState('');
  const [opinionQuery, setOpinionQuery] = useState('');
  const [opinionRecipientId, setOpinionRecipientId] = useState<string>('');
  const [opinionScope, setOpinionScope] = useState<'workflow' | 'all_staff'>('workflow');
  const [opinionResponse, setOpinionResponse] = useState('');
  const [busy, setBusy] = useState(false);

  const { data: listData = [], refetch: refetchList } = useQuery({
    queryKey: ['supporting-approvals'],
    queryFn: () => supportingApprovalsApi.list().then((r) => r.data),
  });

  const { data: budgetFiles = [] } = useQuery({
    queryKey: ['sa-budget-files'],
    queryFn: () => budgetApi.files().then((r) => r.data?.items || r.data || []),
  });

  const { data: selectedRecord, refetch: refetchDetail } = useQuery({
    queryKey: ['supporting-approval-detail', selectedId],
    queryFn: () => supportingApprovalsApi.get(selectedId!).then((r) => r.data),
    enabled: selectedId !== null,
  });

  const { data: eligibleRecipients = [] } = useQuery({
    queryKey: ['sa-eligible-recipients', selectedId],
    queryFn: () => supportingApprovalsApi.eligibleOpinionRecipients(selectedId!).then((r) => r.data),
    enabled: selectedId !== null && selectedRecord?.status === 'pending_approval',
  });

  const { data: allStaff = [] } = useQuery({
    queryKey: ['sa-all-staff'],
    queryFn: () => budgetApi.allUsers().then((r: any) => r.data || []),
    enabled: opinionScope === 'all_staff',
  });

  const loadRecord = (rec: any) => {
    setSelectedId(rec.id);
    setFormType(rec.form_type);
    setBudgetFileId(String(rec.budget_file_id));
    setProcurementMode(rec.procurement_mode);
    setFormData({ ...emptyFormData(rec.form_type), ...(rec.form_data || {}) });
    setRemarks('');
  };

  const resetNew = (nextType: FormType) => {
    const opt = FORM_OPTIONS.find((o) => o.value === nextType);
    setSelectedId(null);
    setFormType(nextType);
    setProcurementMode(opt?.defaultMode || 'CPPP');
    setFormData(emptyFormData(nextType));
    setRemarks('');
  };

  const setField = (key: string, val: any) => setFormData((prev) => ({ ...prev, [key]: val }));
  const estAmount = Number(formData.estimated_amount || 0);
  const canEdit =
    !selectedRecord ||
    (!selectedRecord.is_frozen &&
      ['draft', 'returned'].includes(selectedRecord.status) &&
      selectedRecord.initiator_id === user?.id);

  const pendingReferral = useMemo(
    () => (selectedRecord?.referrals || []).find((r: any) => r.status === 'pending'),
    [selectedRecord]
  );

  const workflowSteps: { role: string }[] = selectedRecord?.workflow_steps || [];
  const isFinalStep =
    workflowSteps.length === 0 || (selectedRecord?.current_step_order || 1) >= workflowSteps.length;

  const handleSave = async () => {
    if (!budgetFileId) return toast.error('Select a budget file first.');
    setBusy(true);
    try {
      if (selectedId) {
        await supportingApprovalsApi.update(selectedId, formData);
        await refetchDetail();
        await refetchList();
        toast.success('Draft updated.');
      } else {
        const res = await supportingApprovalsApi.create({
          budget_file_id: Number(budgetFileId),
          procurement_mode: procurementMode,
          form_type: formType,
          form_data: formData,
        });
        setSelectedId(res.data.id);
        await refetchList();
        toast.success('Supporting approval draft created.');
      }
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to save draft.');
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = async () => {
    if (!selectedId) return toast.error('Save the draft before submitting.');
    setBusy(true);
    try {
      await supportingApprovalsApi.update(selectedId, formData);
      await supportingApprovalsApi.submit(selectedId);
      await refetchDetail();
      await refetchList();
      toast.success('Submitted for approval.');
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Submission validation failed.');
    } finally {
      setBusy(false);
    }
  };

  const handleAction = async (action: 'approve_forward' | 'approve' | 'return' | 'reject') => {
    if (!selectedId) return;
    if ((action === 'return' || action === 'reject') && !remarks.trim()) {
      return toast.error('Remarks are required for Return or Reject.');
    }
    setBusy(true);
    try {
      await supportingApprovalsApi.act(selectedId, action, remarks);
      setRemarks('');
      await refetchDetail();
      await refetchList();
      toast.success(`Action '${action}' recorded.`);
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Action failed.');
    } finally {
      setBusy(false);
    }
  };

  const handleSeekOpinion = async () => {
    if (!selectedId || !opinionRecipientId || !opinionQuery.trim()) {
      return toast.error('Select a recipient and enter your query.');
    }
    setBusy(true);
    try {
      await supportingApprovalsApi.seekOpinion(selectedId, {
        referred_to_id: Number(opinionRecipientId),
        query: opinionQuery,
        consultation_scope: opinionScope,
      });
      setOpinionQuery('');
      await refetchDetail();
      toast.success('Opinion request sent.');
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to seek opinion.');
    } finally {
      setBusy(false);
    }
  };

  const handleRespondOpinion = async () => {
    if (!selectedId || !opinionResponse.trim()) return toast.error('Enter your opinion response.');
    setBusy(true);
    try {
      await supportingApprovalsApi.respondOpinion(selectedId, opinionResponse);
      setOpinionResponse('');
      await refetchDetail();
      toast.success('Opinion submitted; control returned to referring authority.');
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to submit opinion.');
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadPdf = async () => {
    if (!selectedId) return;
    try {
      const res = await supportingApprovalsApi.downloadPdf(selectedId);
      const url = window.URL.createObjectURL(new Blob([res.data], { type: 'application/pdf' }));
      const a = document.createElement('a');
      a.href = url;
      a.download = `supporting_approval_${selectedId}.pdf`;
      a.click();
      window.URL.revokeObjectURL(url);
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Unable to download PDF.');
    }
  };

  return (
    <div className="space-y-6">
      <div className="bg-white border border-slate-200 rounded-lg p-5 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-lg font-extrabold text-[#1a3a6b] flex items-center gap-2">
            <FileText size={20} /> Pre-Tender Supporting Approvals &amp; Specifications
          </h1>
          <p className="text-xs text-slate-500">
            Institutional forms for LPC (GFR 155), PAC, Nomination (GFR 194), Specifications (TSC), and Global Tender Enquiry.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {FORM_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => resetNew(opt.value)}
              className={`px-3 py-1.5 rounded text-xs font-bold border ${
                !selectedId && formType === opt.value
                  ? 'bg-[#1a3a6b] text-white border-[#1a3a6b]'
                  : 'bg-white text-slate-700 border-slate-300 hover:bg-slate-50'
              }`}
            >
              <Plus size={12} className="inline mr-1" />
              {opt.value.toUpperCase()}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        <aside className="bg-white border border-slate-200 rounded-lg p-4 space-y-3">
          <h2 className="text-sm font-extrabold text-slate-800">Supporting Approval Records</h2>
          <div className="space-y-2 max-h-[650px] overflow-auto">
            {listData.length === 0 ? (
              <p className="text-xs text-slate-500">No supporting approval records found.</p>
            ) : (
              listData.map((rec: any) => (
                <button
                  key={rec.id}
                  type="button"
                  onClick={() => loadRecord(rec)}
                  className={`w-full text-left p-3 rounded border transition ${
                    selectedId === rec.id
                      ? 'border-[#1a3a6b] bg-blue-50/50'
                      : 'border-slate-200 hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-center justify-between text-xs font-bold text-[#1a3a6b]">
                    <span>#SA-{rec.id} · {rec.form_type.toUpperCase()}</span>
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-[10px] uppercase text-slate-700">
                      {formatStatusLabel(rec.status)}
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-600 mt-1">
                    {rec.budget_file_no || `Budget #${rec.budget_file_id}`} · {rec.procurement_mode}
                  </div>
                  {rec.pending_with && (
                    <div className="text-[10px] text-amber-700 font-semibold mt-0.5">
                      Pending with: {rec.pending_with}
                    </div>
                  )}
                </button>
              ))
            )}
          </div>
        </aside>

        <section className="bg-white border border-slate-200 rounded-lg p-5 space-y-4 xl:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-3">
            <div>
              <h2 className="text-sm font-extrabold text-slate-800">
                {selectedRecord ? `SA-${selectedRecord.id} — ` : 'New '}
                {FORM_OPTIONS.find((o) => o.value === formType)?.label}
              </h2>
              {selectedRecord && (
                <p className="text-xs text-slate-500">
                  Status: <b>{formatStatusLabel(selectedRecord.status)}</b>
                  {selectedRecord.pending_with ? ` · Pending with: ${selectedRecord.pending_with}` : ''}
                  {selectedRecord.is_frozen ? ' · Frozen (Signed Record)' : ''}
                </p>
              )}
            </div>
            {selectedId && (
              <button
                type="button"
                onClick={handleDownloadPdf}
                className="px-3 py-1.5 rounded border border-slate-300 text-xs font-bold flex items-center gap-1.5 hover:bg-slate-50"
              >
                <Download size={14} /> Institutional PDF
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <label className="text-xs font-bold text-slate-600">
              Budget File
              <select
                disabled={!canEdit || !!selectedId}
                value={budgetFileId}
                onChange={(e) => setBudgetFileId(e.target.value)}
                className="input-field mt-1 w-full bg-white"
              >
                <option value="">Select budget file</option>
                {budgetFiles.map((bf: any) => (
                  <option key={bf.id} value={bf.id}>
                    {bf.file_no || bf.item_name} ({bf.source_of_fund})
                  </option>
                ))}
              </select>
            </label>
            <label className="text-xs font-bold text-slate-600">
              Procurement Mode
              <input
                disabled={!canEdit || !!selectedId}
                value={procurementMode}
                onChange={(e) => setProcurementMode(e.target.value)}
                className="input-field mt-1 w-full"
              />
            </label>
            <label className="text-xs font-bold text-slate-600">
              Estimated Amount (incl. GST, Rs.)
              <input
                type="number"
                min={0}
                disabled={!canEdit}
                value={formData.estimated_amount ?? 0}
                onChange={(e) => setField('estimated_amount', Number(e.target.value))}
                className="input-field mt-1 w-full"
              />
            </label>
            <label className="text-xs font-bold text-slate-600">
              Laboratory / Office
              <input
                disabled={!canEdit}
                value={formData.laboratory_office || ''}
                onChange={(e) => setField('laboratory_office', e.target.value)}
                className="input-field mt-1 w-full"
              />
            </label>
            <label className="text-xs font-bold text-slate-600">
              Project Code (if R&amp;C)
              <input
                disabled={!canEdit}
                value={formData.project_code || ''}
                onChange={(e) => setField('project_code', e.target.value)}
                className="input-field mt-1 w-full"
              />
            </label>
          </div>

          {estAmount > 6000000 && (formType === 'pac' || formType === 'specifications') && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 p-3 bg-amber-50 border border-amber-200 rounded">
              <label className="text-xs font-bold text-amber-900">
                BoG Resolution No. (Mandatory &gt; Rs. 60 Lakhs)
                <input
                  disabled={!canEdit}
                  value={formData.bog_resolution_number || ''}
                  onChange={(e) => setField('bog_resolution_number', e.target.value)}
                  className="input-field mt-1 w-full bg-white"
                />
              </label>
              <label className="text-xs font-bold text-amber-900">
                FC Resolution No. (Mandatory &gt; Rs. 60 Lakhs)
                <input
                  disabled={!canEdit}
                  value={formData.fc_resolution_number || ''}
                  onChange={(e) => setField('fc_resolution_number', e.target.value)}
                  className="input-field mt-1 w-full bg-white"
                />
              </label>
            </div>
          )}

          {formType === 'lpc' && (
            <div className="space-y-3 border-t pt-3">
              <label className="text-xs font-bold text-slate-600 block">
                Reasons for Local Purchase Committee (GFR 155)
                <textarea
                  disabled={!canEdit}
                  rows={3}
                  value={formData.reasons || ''}
                  onChange={(e) => setField('reasons', e.target.value)}
                  className="input-field mt-1 w-full"
                />
              </label>
              <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
                <input
                  type="checkbox"
                  disabled={!canEdit}
                  checked={!!formData.gem_non_availability_confirmed}
                  onChange={(e) => setField('gem_non_availability_confirmed', e.target.checked)}
                />
                Confirmed that indented item(s) are not available on the GeM portal.
              </label>
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-slate-700">Prospective Vendors</span>
                  {canEdit && (
                    <button
                      type="button"
                      onClick={() =>
                        setField('prospective_vendors', [
                          ...(formData.prospective_vendors || []),
                          { name: '', address: '', contact: '' },
                        ])
                      }
                      className="text-xs font-bold text-[#1a3a6b] flex items-center gap-1"
                    >
                      <Plus size={12} /> Add Vendor
                    </button>
                  )}
                </div>
                {(formData.prospective_vendors || []).map((v: any, idx: number) => (
                  <div key={idx} className="grid grid-cols-1 md:grid-cols-4 gap-2 items-center">
                    <input
                      disabled={!canEdit}
                      placeholder="Firm Name"
                      value={v.name || ''}
                      onChange={(e) => {
                        const next = [...(formData.prospective_vendors || [])];
                        next[idx] = { ...next[idx], name: e.target.value };
                        setField('prospective_vendors', next);
                      }}
                      className="input-field text-xs"
                    />
                    <input
                      disabled={!canEdit}
                      placeholder="Address"
                      value={v.address || ''}
                      onChange={(e) => {
                        const next = [...(formData.prospective_vendors || [])];
                        next[idx] = { ...next[idx], address: e.target.value };
                        setField('prospective_vendors', next);
                      }}
                      className="input-field text-xs"
                    />
                    <input
                      disabled={!canEdit}
                      placeholder="Contact"
                      value={v.contact || ''}
                      onChange={(e) => {
                        const next = [...(formData.prospective_vendors || [])];
                        next[idx] = { ...next[idx], contact: e.target.value };
                        setField('prospective_vendors', next);
                      }}
                      className="input-field text-xs"
                    />
                    {canEdit && (
                      <button
                        type="button"
                        onClick={() =>
                          setField(
                            'prospective_vendors',
                            (formData.prospective_vendors || []).filter((_: any, i: number) => i !== idx)
                          )
                        }
                        className="text-rose-600 text-xs flex items-center gap-1"
                      >
                        <Trash2 size={12} /> Remove
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {formType === 'pac' && (
            <div className="space-y-3 border-t pt-3">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <label className="text-xs font-bold text-slate-600">
                  Make &amp; Model
                  <input
                    disabled={!canEdit}
                    value={formData.make_model || ''}
                    onChange={(e) => setField('make_model', e.target.value)}
                    className="input-field mt-1 w-full"
                  />
                </label>
                <label className="text-xs font-bold text-slate-600">
                  Manufacturer / OEM
                  <input
                    disabled={!canEdit}
                    value={formData.manufacturer || ''}
                    onChange={(e) => setField('manufacturer', e.target.value)}
                    className="input-field mt-1 w-full"
                  />
                </label>
                <label className="text-xs font-bold text-slate-600">
                  Authorised Dealers / Stockists
                  <input
                    disabled={!canEdit}
                    value={formData.authorized_dealers || ''}
                    onChange={(e) => setField('authorized_dealers', e.target.value)}
                    className="input-field mt-1 w-full"
                  />
                </label>
                <label className="text-xs font-bold text-slate-600">
                  Finance Wing Concurrence Reference
                  <input
                    disabled={!canEdit}
                    value={formData.finance_concurrence_ref || ''}
                    onChange={(e) => setField('finance_concurrence_ref', e.target.value)}
                    className="input-field mt-1 w-full"
                  />
                </label>
              </div>
              <div className="space-y-2 p-3 bg-slate-50 border rounded text-xs">
                <label className="flex items-center gap-2 font-semibold">
                  <input
                    type="checkbox"
                    disabled={!canEdit}
                    checked={!!formData.clause_6a}
                    onChange={(e) => setField('clause_6a', e.target.checked)}
                  />
                  Clause 6(a) [Mandatory]: This is the only firm that manufactures/stocks this item.
                </label>
                <label className="flex items-center gap-2 font-semibold">
                  <input
                    type="radio"
                    name="pac_clause_6bc"
                    disabled={!canEdit}
                    checked={!!formData.clause_6b}
                    onChange={() => {
                      setField('clause_6b', true);
                      setField('clause_6c', false);
                    }}
                  />
                  Clause 6(b): No other make or model is acceptable (OEM/warranty spares).
                </label>
                <label className="flex items-center gap-2 font-semibold">
                  <input
                    type="radio"
                    name="pac_clause_6bc"
                    disabled={!canEdit}
                    checked={!!formData.clause_6c}
                    onChange={() => {
                      setField('clause_6b', false);
                      setField('clause_6c', true);
                    }}
                  />
                  Clause 6(c): A similar article is not manufactured/sold by any other firm in lieu.
                </label>
              </div>
            </div>
          )}

          {formType === 'nomination' && (
            <div className="space-y-3 border-t pt-3">
              <label className="text-xs font-bold text-slate-600 block">
                Proposed Supplier Name &amp; Address
                <input
                  disabled={!canEdit}
                  value={formData.supplier_name || ''}
                  onChange={(e) => setField('supplier_name', e.target.value)}
                  className="input-field mt-1 w-full"
                />
              </label>
              <label className="text-xs font-bold text-slate-600 block">
                Reasons for Single Source Selection (GFR 194)
                <textarea
                  disabled={!canEdit}
                  rows={3}
                  value={formData.reasons || ''}
                  onChange={(e) => setField('reasons', e.target.value)}
                  className="input-field mt-1 w-full"
                />
              </label>
              <label className="flex items-center gap-2 text-xs font-semibold">
                <input
                  type="checkbox"
                  disabled={!canEdit}
                  checked={!!formData.reliability_declaration}
                  onChange={(e) => setField('reliability_declaration', e.target.checked)}
                />
                Certified that supplier is reliable and competent to supply the above items.
              </label>
              <label className="flex items-center gap-2 text-xs font-semibold">
                <input
                  type="checkbox"
                  disabled={!canEdit}
                  checked={!!formData.price_reasonableness_declaration}
                  onChange={(e) => setField('price_reasonableness_declaration', e.target.checked)}
                />
                Certified that proposed prices are reasonable and quality/specifications are requisite.
              </label>
            </div>
          )}

          {formType === 'specifications' && (
            <div className="space-y-3 border-t pt-3">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <label className="text-xs font-bold text-slate-600">
                  TSC Meeting Venue
                  <input disabled={!canEdit} value={formData.meeting_venue || ''} onChange={(e) => setField('meeting_venue', e.target.value)} className="input-field mt-1 w-full" />
                </label>
                <label className="text-xs font-bold text-slate-600">
                  TSC Meeting Date
                  <input type="date" disabled={!canEdit} value={formData.meeting_date || ''} onChange={(e) => setField('meeting_date', e.target.value)} className="input-field mt-1 w-full" />
                </label>
                <label className="text-xs font-bold text-slate-600">
                  TSC Meeting Time
                  <input disabled={!canEdit} value={formData.meeting_time || ''} onChange={(e) => setField('meeting_time', e.target.value)} className="input-field mt-1 w-full" />
                </label>
                <label className="text-xs font-bold text-slate-600">
                  Nature of Item
                  <select disabled={!canEdit} value={formData.nature_of_item || 'Goods'} onChange={(e) => setField('nature_of_item', e.target.value)} className="input-field mt-1 w-full bg-white">
                    <option value="Goods">Goods</option>
                    <option value="Services">Services</option>
                  </select>
                </label>
                <label className="text-xs font-bold text-slate-600">
                  Category of Item
                  <select disabled={!canEdit} value={formData.category_of_item || 'Asset'} onChange={(e) => setField('category_of_item', e.target.value)} className="input-field mt-1 w-full bg-white">
                    <option value="Asset">Asset</option>
                    <option value="Consumable">Consumable</option>
                  </select>
                </label>
                <label className="text-xs font-bold text-slate-600">
                  Purpose
                  <select disabled={!canEdit} value={formData.purpose || 'Research'} onChange={(e) => setField('purpose', e.target.value)} className="input-field mt-1 w-full bg-white">
                    <option value="Research">Research</option>
                    <option value="Academic">Academic</option>
                    <option value="Office">Office</option>
                    <option value="Teaching & Laboratory">Teaching &amp; Laboratory</option>
                  </select>
                </label>
                <label className="text-xs font-bold text-slate-600">
                  Item Name
                  <input disabled={!canEdit} value={formData.item_name || ''} onChange={(e) => setField('item_name', e.target.value)} className="input-field mt-1 w-full" />
                </label>
                <label className="text-xs font-bold text-slate-600">
                  Warranty (Months)
                  <input disabled={!canEdit} value={formData.warranty_months || ''} onChange={(e) => setField('warranty_months', e.target.value)} className="input-field mt-1 w-full" />
                </label>
                <label className="text-xs font-bold text-slate-600">
                  Delivery Period (Weeks)
                  <input disabled={!canEdit} value={formData.delivery_weeks || ''} onChange={(e) => setField('delivery_weeks', e.target.value)} className="input-field mt-1 w-full" />
                </label>
                <label className="text-xs font-bold text-slate-600 md:col-span-2">
                  Delivery Location
                  <input disabled={!canEdit} value={formData.delivery_location || ''} onChange={(e) => setField('delivery_location', e.target.value)} className="input-field mt-1 w-full" />
                </label>
                {estAmount > 500000 && (
                  <label className="text-xs font-bold text-slate-600">
                    MII Local Content (&gt; Rs. 5L)
                    <select disabled={!canEdit} value={formData.mii_applicable || ''} onChange={(e) => setField('mii_applicable', e.target.value)} className="input-field mt-1 w-full bg-white">
                      <option value="">Select MII status</option>
                      <option value="Applicable">Applicable</option>
                      <option value="Not Applicable (Scientific equipment/consumable)">Not Applicable (Scientific equipment)</option>
                    </select>
                  </label>
                )}
              </div>
              <label className="text-xs font-bold text-slate-600 block">
                Finalized Technical Specifications
                <textarea disabled={!canEdit} rows={4} value={formData.specifications_text || ''} onChange={(e) => setField('specifications_text', e.target.value)} className="input-field mt-1 w-full" />
              </label>
              <label className="flex items-center gap-2 text-xs font-semibold">
                <input type="checkbox" disabled={!canEdit} checked={!!formData.generic_declaration} onChange={(e) => setField('generic_declaration', e.target.checked)} />
                GFR 144 Declaration: Specifications are generic/broad-based and demand is not split into piecemeal purchases.
              </label>
            </div>
          )}

          {formType === 'gte' && (
            <div className="space-y-3 border-t pt-3">
              <label className="text-xs font-bold text-slate-600 block">
                Item Description
                <input disabled={!canEdit} value={formData.item_description || ''} onChange={(e) => setField('item_description', e.target.value)} className="input-field mt-1 w-full" />
              </label>
              <label className="text-xs font-bold text-slate-600 block">
                Justification for Global Tender Enquiry (GTE)
                <textarea disabled={!canEdit} rows={3} value={formData.justification_gte || ''} onChange={(e) => setField('justification_gte', e.target.value)} className="input-field mt-1 w-full" />
              </label>
              <label className="text-xs font-bold text-slate-600 block">
                Ministry / Competent Authority Exemption Reference (if applicable)
                <input disabled={!canEdit} value={formData.ministry_approval_reference || ''} onChange={(e) => setField('ministry_approval_reference', e.target.value)} className="input-field mt-1 w-full" />
              </label>
              <label className="flex items-center gap-2 text-xs font-semibold">
                <input type="checkbox" disabled={!canEdit} checked={!!formData.gem_non_availability_confirmed} onChange={(e) => setField('gem_non_availability_confirmed', e.target.checked)} />
                Confirmed that item is not available on GeM / domestic market.
              </label>
            </div>
          )}

          {canEdit && (
            <div className="flex flex-wrap gap-2 pt-2 border-t">
              <button type="button" onClick={handleSave} disabled={busy} className="btn-primary flex items-center gap-1.5 text-xs">
                <Save size={14} /> {selectedId ? 'Update Draft' : 'Save Draft'}
              </button>
              {selectedId && (
                <button type="button" onClick={handleSubmit} disabled={busy} className="px-4 py-2 rounded bg-amber-600 text-white text-xs font-bold flex items-center gap-1.5">
                  <Send size={14} /> Submit for Approval
                </button>
              )}
            </div>
          )}

          {selectedRecord?.status === 'pending_approval' && !pendingReferral && (
            <div className="p-4 bg-slate-50 border rounded space-y-3">
              <h3 className="text-xs font-extrabold text-slate-800">Authority Decision ({selectedRecord.pending_with})</h3>
              <input
                placeholder="Remarks (mandatory for Return or Reject)"
                value={remarks}
                onChange={(e) => setRemarks(e.target.value)}
                className="input-field w-full text-xs bg-white"
              />
              <div className="flex flex-wrap gap-2">
                {!isFinalStep && (
                  <button type="button" onClick={() => handleAction('approve_forward')} disabled={busy} className="px-3 py-1.5 rounded bg-blue-700 text-white text-xs font-bold flex items-center gap-1">
                    <CheckCircle2 size={14} /> Approve &amp; Forward
                  </button>
                )}
                {isFinalStep && (
                  <button type="button" onClick={() => handleAction('approve')} disabled={busy} className="px-3 py-1.5 rounded bg-emerald-700 text-white text-xs font-bold flex items-center gap-1">
                    <ShieldCheck size={14} /> Final Approve
                  </button>
                )}
                <button type="button" onClick={() => handleAction('return')} disabled={busy} className="px-3 py-1.5 rounded bg-amber-600 text-white text-xs font-bold flex items-center gap-1">
                  <RotateCcw size={14} /> Return
                </button>
                <button type="button" onClick={() => handleAction('reject')} disabled={busy} className="px-3 py-1.5 rounded bg-rose-700 text-white text-xs font-bold flex items-center gap-1">
                  <XCircle size={14} /> Reject
                </button>
              </div>

              <div className="border-t pt-3 space-y-2">
                <div className="text-xs font-bold text-slate-700 flex items-center gap-1">
                  <MessageSquare size={13} /> Seek Opinion
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                  <select value={opinionScope} onChange={(e) => setOpinionScope(e.target.value as any)} className="input-field text-xs bg-white">
                    <option value="workflow">Previous Workflow Participants</option>
                    <option value="all_staff">All Institute Staff</option>
                  </select>
                  <select value={opinionRecipientId} onChange={(e) => setOpinionRecipientId(e.target.value)} className="input-field text-xs bg-white md:col-span-2">
                    <option value="">Select recipient</option>
                    {(opinionScope === 'workflow' ? eligibleRecipients : allStaff).map((u: any) => (
                      <option key={u.user_id || u.id} value={u.user_id || u.id}>
                        {u.name} ({u.designation || u.role})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex gap-2">
                  <input
                    placeholder="Enter consultation query..."
                    value={opinionQuery}
                    onChange={(e) => setOpinionQuery(e.target.value)}
                    className="input-field text-xs bg-white flex-1"
                  />
                  <button type="button" onClick={handleSeekOpinion} disabled={busy} className="px-3 py-1.5 rounded bg-slate-800 text-white text-xs font-bold">
                    Send Query
                  </button>
                </div>
              </div>
            </div>
          )}

          {pendingReferral && (
            <div className="p-4 bg-amber-50 border border-amber-200 rounded space-y-2">
              <div className="text-xs font-bold text-amber-900">
                Pending Opinion: {pendingReferral.referred_by_name} → {pendingReferral.referred_to_name}
              </div>
              <div className="text-xs text-slate-700">Query: {pendingReferral.query}</div>
              {pendingReferral.referred_to_id === user?.id && (
                <div className="flex gap-2 pt-1">
                  <input
                    placeholder="Enter your opinion response..."
                    value={opinionResponse}
                    onChange={(e) => setOpinionResponse(e.target.value)}
                    className="input-field text-xs bg-white flex-1"
                  />
                  <button type="button" onClick={handleRespondOpinion} disabled={busy} className="px-3 py-1.5 rounded bg-[#1a3a6b] text-white text-xs font-bold">
                    Submit Opinion
                  </button>
                </div>
              )}
            </div>
          )}

          {selectedRecord?.history?.length > 0 && (
            <div className="border-t pt-3 space-y-2">
              <h3 className="text-xs font-extrabold text-slate-700">Immutable Audit &amp; Signature History</h3>
              <div className="space-y-1.5">
                {selectedRecord.history.map((h: any) => (
                  <div key={h.id} className="text-xs border border-slate-100 rounded p-2 bg-slate-50/70 flex justify-between">
                    <div>
                      <b>{h.actor_name}</b> ({h.designation || h.department}) — <span className="uppercase font-semibold">{h.action}</span>
                      {h.remarks && <div className="text-slate-600">{h.remarks}</div>}
                    </div>
                    <span className="text-[10px] text-slate-400">{h.acted_at}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
};

export default SupportingApprovalsPage;
