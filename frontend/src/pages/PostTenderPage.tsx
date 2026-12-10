import React, { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { FileCheck2, Save, Send, ShieldCheck } from 'lucide-react';
import toast from 'react-hot-toast';
import { postTenderApi, prApi } from '../services/api';

const FORM_TYPES = [
  ['technical_evaluation_minutes', 'Technical Evaluation Minutes'],
  ['technical_comparative', 'Technical Comparative Statement'],
  ['techno_commercial_comparative', 'Single-Bid Techno-Commercial Comparison'],
  ['financial_comparative', 'Financial Comparative Statement'],
  ['financial_approval_single', 'Financial Approval, Single-Bid'],
  ['financial_approval_two', 'Financial Approval, Two-Bid'],
  ['negotiation_approval', 'Negotiation Approval'],
  ['tender_cancellation', 'Tender Cancellation'],
  ['po_cancellation', 'Purchase Order Cancellation'],
  ['ld_waiver', 'LD Waiver'],
  ['delivery_extension', 'Delivery Extension'],
] as const;

const blankPayload = (formType: string) => JSON.stringify({
  bid_system: formType.includes('single') || formType === 'techno_commercial_comparative' ? 'single_bid' : 'two_bid',
  committee: { venue: '', date: '', time: '', members: [] },
  vendors: [],
  remarks: '',
}, null, 2);

export const PostTenderPage: React.FC = () => {
  const [selectedPr, setSelectedPr] = useState('');
  const [formType, setFormType] = useState<string>(FORM_TYPES[0][0]);
  const [payloadText, setPayloadText] = useState(blankPayload(formType));
  const [formId, setFormId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const { data: prsData } = useQuery({ queryKey: ['post-tender-prs'], queryFn: () => prApi.list({ limit: 200 }).then(r => r.data) });
  const prs = prsData?.items || [];
  const { data: context, refetch } = useQuery({
    queryKey: ['post-tender-context', selectedPr],
    queryFn: () => postTenderApi.context(Number(selectedPr)).then(r => r.data),
    enabled: !!selectedPr,
  });
  const selectedForm = useMemo(() => context?.forms?.find((form: any) => form.id === formId), [context, formId]);

  const changeType = (value: string) => { setFormType(value); setFormId(null); setPayloadText(blankPayload(value)); };
  const save = async () => {
    if (!selectedPr) return toast.error('Select a purchase indent first.');
    let payload: object;
    try { payload = JSON.parse(payloadText); } catch { return toast.error('Payload must be valid JSON.'); }
    setBusy(true);
    try {
      const response = await postTenderApi.save(Number(selectedPr), formType, payload);
      setFormId(response.data.id); await refetch(); toast.success('Draft saved.');
    } catch (error: any) { toast.error(error.response?.data?.detail || 'Unable to save draft.'); }
    finally { setBusy(false); }
  };
  const action = async (fn: () => Promise<any>, message: string) => {
    if (!formId) return toast.error('Save a draft first.');
    setBusy(true); try { await fn(); await refetch(); toast.success(message); } catch (error: any) { toast.error(error.response?.data?.detail || 'Action failed.'); } finally { setBusy(false); }
  };

  return <div className="space-y-6">
    <div className="bg-white border border-slate-200 rounded-lg p-6 shadow-sm">
      <div className="flex items-center gap-3 mb-1"><FileCheck2 className="text-[#1a3a6b]" size={22} /><h1 className="text-lg font-extrabold text-[#1a3a6b]">Tender and Post-Tender Workbench</h1></div>
      <p className="text-xs text-slate-500">Institutional forms are versioned, approval-controlled, and linked to the original purchase indent.</p>
    </div>
    <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
      <section className="bg-white border border-slate-200 rounded-lg p-5 space-y-4 xl:col-span-2">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <label className="text-xs font-bold text-slate-600">Purchase Indent
            <select value={selectedPr} onChange={e => { setSelectedPr(e.target.value); setFormId(null); }} className="input-field mt-1 w-full bg-white">
              <option value="">Select a purchase indent</option>{prs.map((pr: any) => <option key={pr.id} value={pr.id}>{pr.icr_number || `#${pr.id}`} — {pr.initiator?.name || 'Purchase Indent'}</option>)}
            </select>
          </label>
          <label className="text-xs font-bold text-slate-600">Institutional Form
            <select value={formType} onChange={e => changeType(e.target.value)} className="input-field mt-1 w-full bg-white">
              {FORM_TYPES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
        </div>
        <label className="text-xs font-bold text-slate-600 block">Structured form payload
          <textarea value={payloadText} onChange={e => setPayloadText(e.target.value)} rows={22} className="font-mono text-xs input-field mt-1 w-full bg-slate-950 text-emerald-100" spellCheck={false} />
        </label>
        <div className="flex flex-wrap gap-2">
          <button onClick={save} disabled={busy} className="btn-primary flex items-center gap-2"><Save size={14} /> Save draft</button>
          <button onClick={() => action(() => postTenderApi.submit(formId!), 'Submitted for approval.')} disabled={busy || !formId} className="px-4 py-2 rounded bg-amber-600 text-white text-xs font-bold flex items-center gap-2"><Send size={14} /> Submit</button>
          <button onClick={() => action(() => postTenderApi.approve(formId!), 'Approved.')} disabled={busy || !formId} className="px-4 py-2 rounded bg-emerald-700 text-white text-xs font-bold flex items-center gap-2"><ShieldCheck size={14} /> Approve</button>
          <button onClick={() => action(() => postTenderApi.apply(formId!), 'Approved decision applied.')} disabled={busy || !formId || selectedForm?.status !== 'approved'} className="px-4 py-2 rounded border border-red-300 text-red-700 text-xs font-bold">Apply approved decision</button>
        </div>
      </section>
      <aside className="bg-white border border-slate-200 rounded-lg p-5 space-y-4">
        <h2 className="text-sm font-extrabold text-slate-800">Document index</h2>
        {!selectedPr ? <p className="text-xs text-slate-500">Select a purchase indent to load the workflow record.</p> : <>
          <div className="text-xs text-slate-600 space-y-1"><div><b>ICR:</b> {context?.source?.icr_number || '—'}</div><div><b>Tender:</b> {context?.source?.tender_reference_number || '—'}</div><div><b>Bid system:</b> {context?.source?.bid_system || '—'}</div></div>
          <div className="border-t pt-3 space-y-2 max-h-[520px] overflow-auto">{(context?.document_index || []).map((item: any) => <div key={`${item.title}-${item.serial_number}`} className="rounded border border-slate-100 p-2"><div className="text-xs font-bold text-slate-700">{item.serial_number}. {item.title}</div><div className="text-[10px] text-slate-500">{item.reference || 'No reference'} · {item.approval_status}</div></div>)}</div>
        </>}
      </aside>
    </div>
  </div>;
};

export default PostTenderPage;
