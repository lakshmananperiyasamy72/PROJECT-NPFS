import React, { useEffect, useState } from 'react';
import { X, RotateCcw, Loader2 } from 'lucide-react';
import toast from 'react-hot-toast';

export interface ReturnMemberOption {
  user_id: number;
  name: string;
  role: string;
  designation?: string;
  department?: string;
  email?: string;
  completed_stage?: string;
  step_order?: number;
}

interface ReturnMemberModalProps {
  isOpen: boolean;
  members: ReturnMemberOption[];
  initialReason?: string;
  loading?: boolean;
  onClose: () => void;
  onConfirm: (targetUserId: number, reason: string) => Promise<void>;
}

export const ReturnMemberModal: React.FC<ReturnMemberModalProps> = ({
  isOpen,
  members,
  initialReason = '',
  loading = false,
  onClose,
  onConfirm,
}) => {
  const [selectedUserId, setSelectedUserId] = useState<number | null>(null);
  const [reason, setReason] = useState(initialReason);

  useEffect(() => {
    if (!isOpen) return;
    setSelectedUserId(members.length > 0 ? members[0].user_id : null);
    setReason(initialReason);
  }, [isOpen, members, initialReason]);

  if (!isOpen) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedUserId) {
      toast.error('Please select a previous workflow member to return this file to.');
      return;
    }
    if (!reason.trim()) {
      toast.error('Reason for Return is mandatory.');
      return;
    }
    await onConfirm(selectedUserId, reason.trim());
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-sm p-4">
      <div className="bg-white rounded-xl shadow-2xl border border-slate-200 w-full max-w-lg overflow-hidden">
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-200 bg-amber-50">
          <div className="flex items-center gap-2">
            <RotateCcw size={18} className="text-amber-700" />
            <div>
              <h3 className="text-base font-bold text-slate-900">Return for Correction</h3>
              <p className="text-xs text-slate-600">
                Select an eligible previous workflow participant for this file.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-amber-100"
          >
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-2">
              Return To <span className="text-rose-500">*</span>
            </label>
            {members.length === 0 ? (
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-500">
                No eligible previous workflow members found.
              </div>
            ) : (
              <div className="space-y-2 max-h-56 overflow-y-auto">
                {members.map((m) => {
                  const checked = selectedUserId === m.user_id;
                  return (
                    <label
                      key={m.user_id}
                      className={`flex items-start gap-3 p-3 rounded-lg border cursor-pointer transition-colors ${
                        checked
                          ? 'border-amber-500 bg-amber-50/70'
                          : 'border-slate-200 bg-white hover:bg-slate-50'
                      }`}
                    >
                      <input
                        type="radio"
                        name="return_to_user_id"
                        checked={checked}
                        onChange={() => setSelectedUserId(m.user_id)}
                        className="mt-1"
                      />
                      <div className="text-xs flex-1">
                        <div className="font-semibold text-slate-900">
                          {m.name}{' '}
                          <span className="ml-1 px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-medium text-[10px]">
                            {m.role}
                          </span>
                        </div>
                        <div className="text-slate-500 mt-0.5">
                          {m.department || '-'} · Stage: {m.completed_stage || m.role}
                        </div>
                      </div>
                    </label>
                  );
                })}
              </div>
            )}
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Reason for Return <span className="text-rose-500">*</span>
            </label>
            <textarea
              rows={3}
              required
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Explain the required corrections or clarifications..."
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
              disabled={loading || !selectedUserId}
              className="px-4 py-2 rounded-lg bg-amber-600 text-white text-xs font-semibold hover:bg-amber-700 disabled:opacity-50 flex items-center gap-1.5"
            >
              {loading ? <Loader2 size={14} className="animate-spin" /> : null}
              Confirm Return
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
