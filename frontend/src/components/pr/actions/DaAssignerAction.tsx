import React, { useState, useEffect } from 'react';
import { UserPlus } from 'lucide-react';
import { prApi } from '../../../services/api';
import { PurchaseRequest } from '../../../types';
import toast from 'react-hot-toast';

interface DaAssignerActionProps {
  pr: PurchaseRequest;
  refetch: () => void;
  actionLoading: boolean;
  setActionLoading: (loading: boolean) => void;
}

export const DaAssignerAction: React.FC<DaAssignerActionProps> = ({
  pr,
  refetch,
  actionLoading,
  setActionLoading
}) => {
  const [daList, setDaList] = useState<any[]>([]);
  const [selectedDa, setSelectedDa] = useState<number | ''>('');

  useEffect(() => {
    prApi.getDealingAssistants().then(res => setDaList(res.data)).catch(() => {});
  }, []);

  const handleDAAssignment = async () => {
    if (!selectedDa) return;
    setActionLoading(true);
    try {
      await prApi.assignDa(pr.id, Number(selectedDa));
      toast.success('Dealing Assistant assigned successfully');
      refetch();
    } catch (e: any) {
      toast.error(e.response?.data?.detail || 'Failed to assign DA');
    } finally {
      setActionLoading(false);
    }
  };

  return (
    <div className="space-y-4 bg-white p-4 border border-blue-200 rounded text-left animate-fadeIn">
      <h4 className="text-xs font-bold text-slate-700 uppercase tracking-wide flex items-center gap-1">
        <UserPlus size={14} /> Dealing Assistant Assignment Required
      </h4>
      <p className="text-xs text-slate-500">
        Please assign a Dealing Assistant before the workflow can proceed.
      </p>
      <div className="flex gap-4 items-end">
        <div className="flex-1">
          <label className="label text-slate-600 block mb-1 font-semibold text-xs">Select Dealing Assistant</label>
          <select
            value={selectedDa}
            onChange={(e) => setSelectedDa(e.target.value === '' ? '' : Number(e.target.value))}
            className="input-field w-full"
          >
            <option value="">-- Choose DA --</option>
            {daList.map(da => (
              <option key={da.id} value={da.id}>{da.name} ({da.email})</option>
            ))}
          </select>
        </div>
        <button
          onClick={handleDAAssignment}
          disabled={actionLoading || !selectedDa}
          className="btn-primary py-2 px-4 shadow-md text-xs font-semibold h-[38px]"
        >
          Assign &amp; Proceed
        </button>
      </div>
    </div>
  );
};
