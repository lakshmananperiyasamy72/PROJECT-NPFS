import React, { useEffect, useState } from 'react';
import { X, Search, Users, UserCheck, Loader2, MessageSquarePlus } from 'lucide-react';
import toast from 'react-hot-toast';
import { aaApi, adminApi } from '../../services/api';

interface EligibleMember {
  user_id: number;
  name: string;
  role: string;
  designation?: string;
  department?: string;
  email?: string;
  completed_stage?: string;
}

interface DirectoryMember {
  user_id: number;
  name: string;
  employee_id?: string | null;
  designation?: string;
  role?: string;
  department_id?: number | null;
  department?: string;
  email?: string;
}

interface SeekOpinionModalProps {
  isOpen: boolean;
  aaId: number;
  onClose: () => void;
  onSubmitted: () => void;
}

export const SeekOpinionModal: React.FC<SeekOpinionModalProps> = ({
  isOpen,
  aaId,
  onClose,
  onSubmitted,
}) => {
  const [tab, setTab] = useState<'previous' | 'faculty'>('previous');
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [previousMembers, setPreviousMembers] = useState<EligibleMember[]>([]);
  const [actionConfig, setActionConfig] = useState<any>({});
  const [selectedIds, setSelectedIds] = useState<number[]>([]);

  // Faculty directory state
  const [departments, setDepartments] = useState<Array<{ id: number; name: string }>>([]);
  const [deptFilter, setDeptFilter] = useState<string>('all');
  const [searchTerm, setSearchTerm] = useState('');
  const [page, setPage] = useState(1);
  const [directoryItems, setDirectoryItems] = useState<DirectoryMember[]>([]);
  const [directoryTotal, setDirectoryTotal] = useState(0);
  const [directoryLoading, setDirectoryLoading] = useState(false);

  // Form fields
  const [subject, setSubject] = useState('');
  const [remarks, setRemarks] = useState('');
  const [responsePolicy, setResponsePolicy] = useState<'optional' | 'all_required' | 'min_required'>('optional');
  const [minRequired, setMinRequired] = useState<number>(1);

  useEffect(() => {
    if (!isOpen) return;
    setSelectedIds([]);
    setSubject(`Opinion Requested on REQ-${aaId}`);
    setRemarks('');
    setLoading(true);
    Promise.all([
      aaApi.eligibleOpinionRecipients(aaId),
      adminApi.departments().catch(() => ({ data: [] })),
    ])
      .then(([eligRes, deptRes]) => {
        const data = eligRes.data || {};
        setPreviousMembers(data.previous_members || []);
        const cfg = data.action_config || {};
        setActionConfig(cfg);
        if (cfg.opinion_response_policy) {
          setResponsePolicy(cfg.opinion_response_policy);
        }
        if (cfg.opinion_min_required) {
          setMinRequired(Number(cfg.opinion_min_required) || 1);
        }
        if (cfg.allow_previous_members === false && cfg.allow_other_faculty !== false) {
          setTab('faculty');
        } else {
          setTab('previous');
        }
        setDepartments(Array.isArray(deptRes.data) ? deptRes.data : []);
      })
      .catch((err: any) => {
        toast.error(err?.response?.data?.detail || 'Failed to load eligible opinion recipients.');
      })
      .finally(() => setLoading(false));
  }, [isOpen, aaId]);

  useEffect(() => {
    if (!isOpen || tab !== 'faculty') return;
    setDirectoryLoading(true);
    aaApi
      .facultyDirectory({
        department_id: deptFilter === 'all' ? undefined : Number(deptFilter),
        search: searchTerm.trim() || undefined,
        page,
        page_size: 10,
      })
      .then((res) => {
        setDirectoryItems(res.data?.items || []);
        setDirectoryTotal(res.data?.total || 0);
      })
      .catch(() => {
        setDirectoryItems([]);
      })
      .finally(() => setDirectoryLoading(false));
  }, [isOpen, tab, deptFilter, searchTerm, page]);

  if (!isOpen) return null;

  const isSingleMode = actionConfig?.opinion_recipient_mode === 'single';

  const toggleUser = (uid: number) => {
    if (isSingleMode) {
      setSelectedIds((prev) => (prev.includes(uid) ? [] : [uid]));
      return;
    }
    setSelectedIds((prev) =>
      prev.includes(uid) ? prev.filter((id) => id !== uid) : [...prev, uid]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (selectedIds.length === 0) {
      toast.error('Select at least one recipient for the opinion request.');
      return;
    }
    if (!remarks.trim()) {
      toast.error('Opinion request remarks are mandatory.');
      return;
    }
    setSubmitting(true);
    try {
      await aaApi.seekOpinion(aaId, {
        recipient_user_ids: selectedIds,
        recipient_source: tab === 'previous' ? 'previous_member' : 'other_faculty',
        subject: subject.trim() || undefined,
        remarks: remarks.trim(),
        response_policy: responsePolicy,
        min_required_responses: responsePolicy === 'min_required' ? minRequired : undefined,
      });
      toast.success('Opinion request sent successfully.');
      onSubmitted();
      onClose();
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to send opinion request.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-sm p-4">
      <div className="bg-white rounded-xl shadow-2xl border border-slate-200 w-full max-w-3xl max-h-[90vh] flex flex-col overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 bg-slate-50">
          <div className="flex items-center gap-2">
            <MessageSquarePlus size={18} className="text-[#1a3a6b]" />
            <div>
              <h3 className="text-base font-bold text-slate-900">Seek Opinion</h3>
              <p className="text-xs text-slate-500">
                Preserves current approval stage & ownership. Recipients can submit remarks only.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-200/60"
          >
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-6 space-y-4">
          {/* Recipient Source Tabs */}
          <div className="flex items-center gap-2 border-b border-slate-200 pb-2">
            {actionConfig?.allow_previous_members !== false && (
              <button
                type="button"
                onClick={() => setTab('previous')}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 ${
                  tab === 'previous'
                    ? 'bg-[#1a3a6b] text-white'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                <UserCheck size={14} />
                Option A: Previous Workflow Members ({previousMembers.length})
              </button>
            )}
            {actionConfig?.allow_other_faculty !== false && (
              <button
                type="button"
                onClick={() => {
                  setTab('faculty');
                  setPage(1);
                }}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 ${
                  tab === 'faculty'
                    ? 'bg-[#1a3a6b] text-white'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                <Users size={14} />
                Option B: Other Faculty Directory
              </button>
            )}
            <span className="ml-auto text-[11px] font-medium text-slate-500">
              Selected: <strong className="text-[#1a3a6b]">{selectedIds.length}</strong>{' '}
              {isSingleMode ? '(Single max)' : '(Multiple allowed)'}
            </span>
          </div>

          {loading ? (
            <div className="py-8 flex items-center justify-center text-slate-500 text-sm gap-2">
              <Loader2 size={16} className="animate-spin" /> Loading recipients...
            </div>
          ) : tab === 'previous' ? (
            <div className="space-y-2 max-h-56 overflow-y-auto border border-slate-200 rounded-lg p-2 bg-slate-50/50">
              {previousMembers.length === 0 ? (
                <div className="p-4 text-center text-xs text-slate-500">
                  No previous workflow members available for this file. Use Other Faculty Directory.
                </div>
              ) : (
                previousMembers.map((m) => {
                  const checked = selectedIds.includes(m.user_id);
                  return (
                    <label
                      key={m.user_id}
                      className={`flex items-start gap-3 p-2.5 rounded-lg border cursor-pointer transition-colors ${
                        checked
                          ? 'border-[#1a3a6b] bg-blue-50/60'
                          : 'border-slate-200 bg-white hover:bg-slate-50'
                      }`}
                    >
                      <input
                        type={isSingleMode ? 'radio' : 'checkbox'}
                        checked={checked}
                        onChange={() => toggleUser(m.user_id)}
                        className="mt-1"
                      />
                      <div className="flex-1 text-xs">
                        <div className="font-semibold text-slate-900">
                          {m.name}{' '}
                          <span className="text-slate-500 font-normal">({m.designation || m.role})</span>
                        </div>
                        <div className="text-slate-500">
                          {m.department || '-'} · {m.email || '-'}
                        </div>
                        <div className="text-[11px] text-[#1a3a6b] font-medium mt-0.5">
                          Completed Stage: {m.completed_stage}
                        </div>
                      </div>
                    </label>
                  );
                })
              )}
            </div>
          ) : (
            <div className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <div className="relative">
                  <Search size={14} className="absolute left-3 top-2.5 text-slate-400" />
                  <input
                    type="text"
                    placeholder="Search name, employee ID, designation, email..."
                    value={searchTerm}
                    onChange={(e) => {
                      setSearchTerm(e.target.value);
                      setPage(1);
                    }}
                    className="w-full pl-8 pr-3 py-1.5 border border-slate-300 rounded-lg text-xs"
                  />
                </div>
                <select
                  value={deptFilter}
                  onChange={(e) => {
                    setDeptFilter(e.target.value);
                    setPage(1);
                  }}
                  className="border border-slate-300 rounded-lg px-3 py-1.5 text-xs bg-white"
                >
                  <option value="all">All Departments</option>
                  {departments.map((d) => (
                    <option key={d.id} value={String(d.id)}>
                      {d.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="max-h-52 overflow-y-auto border border-slate-200 rounded-lg divide-y divide-slate-100">
                {directoryLoading ? (
                  <div className="p-4 text-center text-xs text-slate-500">Searching faculty...</div>
                ) : directoryItems.length === 0 ? (
                  <div className="p-4 text-center text-xs text-slate-500">No matching active faculty found.</div>
                ) : (
                  directoryItems.map((u) => {
                    const checked = selectedIds.includes(u.user_id);
                    return (
                      <label
                        key={u.user_id}
                        className={`flex items-center gap-3 p-2.5 cursor-pointer text-xs ${
                          checked ? 'bg-blue-50/70' : 'hover:bg-slate-50'
                        }`}
                      >
                        <input
                          type={isSingleMode ? 'radio' : 'checkbox'}
                          checked={checked}
                          onChange={() => toggleUser(u.user_id)}
                        />
                        <div className="flex-1">
                          <div className="font-semibold text-slate-800">
                            {u.name}{' '}
                            {u.employee_id ? (
                              <span className="text-[11px] font-mono text-slate-500">[{u.employee_id}]</span>
                            ) : null}
                          </div>
                          <div className="text-[11px] text-slate-500">
                            {u.designation || u.role} · {u.department} · {u.email}
                          </div>
                        </div>
                      </label>
                    );
                  })
                )}
              </div>

              {directoryTotal > 10 && (
                <div className="flex items-center justify-between text-xs text-slate-500">
                  <span>
                    Page {page} of {Math.ceil(directoryTotal / 10)} ({directoryTotal} faculty)
                  </span>
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      disabled={page <= 1}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                      className="px-2 py-1 border border-slate-300 rounded disabled:opacity-40"
                    >
                      Prev
                    </button>
                    <button
                      type="button"
                      disabled={page * 10 >= directoryTotal}
                      onClick={() => setPage((p) => p + 1)}
                      className="px-2 py-1 border border-slate-300 rounded disabled:opacity-40"
                    >
                      Next
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Subject</label>
              <input
                type="text"
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
                className="w-full border border-slate-300 rounded-lg px-3 py-1.5 text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Response Requirement
              </label>
              <div className="flex gap-2">
                <select
                  value={responsePolicy}
                  onChange={(e) => setResponsePolicy(e.target.value as any)}
                  className="flex-1 border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs bg-white"
                >
                  <option value="optional">Optional Response</option>
                  <option value="all_required">All Selected Must Respond</option>
                  <option value="min_required">Minimum Required Responses</option>
                </select>
                {responsePolicy === 'min_required' && (
                  <input
                    type="number"
                    min={1}
                    max={Math.max(1, selectedIds.length)}
                    value={minRequired}
                    onChange={(e) => setMinRequired(Math.max(1, Number(e.target.value) || 1))}
                    className="w-16 border border-slate-300 rounded-lg px-2 py-1.5 text-xs"
                  />
                )}
              </div>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Opinion Request / Remarks <span className="text-rose-500">*</span>
            </label>
            <textarea
              rows={3}
              required
              value={remarks}
              onChange={(e) => setRemarks(e.target.value)}
              placeholder="Specify the technical, financial, or procedural question for opinion..."
              className="w-full border border-slate-300 rounded-lg px-3 py-2 text-xs"
            />
          </div>

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-200">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg border border-slate-300 text-slate-700 text-xs font-semibold hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting || selectedIds.length === 0}
              className="px-4 py-2 rounded-lg bg-[#1a3a6b] text-white text-xs font-semibold hover:bg-[#1a3a6b]/95 disabled:opacity-50 flex items-center gap-1.5"
            >
              {submitting ? <Loader2 size={14} className="animate-spin" /> : null}
              Send for Opinion
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
