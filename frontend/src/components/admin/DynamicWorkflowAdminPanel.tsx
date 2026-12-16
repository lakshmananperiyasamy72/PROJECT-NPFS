import React, { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { adminApi } from '../../services/api';
import toast from 'react-hot-toast';
import { Plus, Trash2, ArrowUp, ArrowDown, Shield, RefreshCw, AlertTriangle } from 'lucide-react';

interface Props {
  roles: any[];
  sourceOfFunds: any[];
  departments: any[];
}

const MODULE_OPTIONS = [
  { key: 'supporting_approval', label: 'Supporting Approvals (PAC / LPC / Nomination / GTE / Specs)' },
  { key: 'bill_passing', label: 'Bill Passing' },
  { key: 'delivery_grn', label: 'Delivery & GRN' },
  { key: 'asset_disposal', label: 'Asset Disposal' },
  { key: 'post_tender', label: 'Post-Tender Forms' },
];

const AUTHORITY_KEYS = [
  { key: 'dean_pd', label: 'Dean P&D' },
  { key: 'dean_budget', label: 'Dean P&D (Budget)' },
  { key: 'dean_rc', label: 'Dean R&C' },
  { key: 'dean_sw', label: 'Dean SW' },
  { key: 'registrar', label: 'Registrar' },
  { key: 'director', label: 'Director' },
];

export const DynamicWorkflowAdminPanel: React.FC<Props> = ({ roles, sourceOfFunds, departments }) => {
  const queryClient = useQueryClient();
  const [selectedModule, setSelectedModule] = useState('supporting_approval');
  const [subType, setSubType] = useState('');
  const [roleId, setRoleId] = useState('');
  const [userGroup, setUserGroup] = useState('');
  const [skipCondition, setSkipCondition] = useState('');

  // Fund Ownership form
  const [foAuthKey, setFoAuthKey] = useState('dean_pd');
  const [foSofId, setFoSofId] = useState('');
  const [foDeptId, setFoDeptId] = useState('');
  const [foCanAllocate, setFoCanAllocate] = useState(true);
  const [foCanReallocate, setFoCanReallocate] = useState(true);
  const [foIsAaAuth, setFoIsAaAuth] = useState(true);

  const { data: fundOwnerships = [] } = useQuery({
    queryKey: ['admin', 'fundOwnerships'],
    queryFn: () => adminApi.fundOwnerships().then(r => r.data),
  });

  const { data: moduleSteps = [] } = useQuery({
    queryKey: ['admin', 'moduleWorkflows', selectedModule],
    queryFn: () => adminApi.moduleWorkflows(selectedModule).then(r => r.data),
  });

  const { data: auditData, refetch: refetchAudit, isFetching: auditLoading } = useQuery({
    queryKey: ['admin', 'workflowAudit'],
    queryFn: () => adminApi.workflowAudit().then(r => r.data),
    enabled: false,
  });

  const handleAddFundOwnership = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!foSofId) return toast.error('Select a Source of Fund');
    try {
      await adminApi.createFundOwnership({
        authority_key: foAuthKey,
        source_of_fund_id: Number(foSofId),
        department_id: foDeptId ? Number(foDeptId) : null,
        can_allocate: foCanAllocate,
        can_reallocate: foCanReallocate,
        is_aa_authority: foIsAaAuth,
      });
      toast.success('Fund ownership saved');
      queryClient.invalidateQueries({ queryKey: ['admin', 'fundOwnerships'] });
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to save fund ownership');
    }
  };

  const handleAddModuleStep = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!roleId && !userGroup.trim()) return toast.error('Select a Role or enter a Group/Label');
    try {
      const selectedRole = roles.find((r: any) => String(r.id) === roleId);
      await adminApi.createModuleWorkflow({
        module_key: selectedModule,
        sub_type: subType.trim() || null,
        role_id: roleId ? Number(roleId) : null,
        user_group: userGroup.trim() || selectedRole?.name || null,
        skip_condition: skipCondition.trim() || null,
      });
      toast.success('Module workflow step added');
      setRoleId('');
      setUserGroup('');
      setSkipCondition('');
      queryClient.invalidateQueries({ queryKey: ['admin', 'moduleWorkflows', selectedModule] });
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'Failed to add step');
    }
  };

  const handleMoveModuleStep = async (stepId: number, dir: 'up' | 'down') => {
    const idx = moduleSteps.findIndex((s: any) => s.id === stepId);
    if (idx === -1) return;
    const targetIdx = dir === 'up' ? idx - 1 : idx + 1;
    if (targetIdx < 0 || targetIdx >= moduleSteps.length) return;
    const reordered = [...moduleSteps];
    [reordered[idx], reordered[targetIdx]] = [reordered[targetIdx], reordered[idx]];
    await adminApi.reorderModuleWorkflows({ step_ids: reordered.map((s: any) => s.id) });
    queryClient.invalidateQueries({ queryKey: ['admin', 'moduleWorkflows', selectedModule] });
  };

  return (
    <div className="space-y-6 mt-8">
      {/* 1. Fund Ownership Configuration */}
      <div className="card p-6 bg-white border border-slate-200">
        <div className="flex items-center gap-2 mb-4">
          <Shield className="w-5 h-5 text-indigo-600" />
          <div>
            <h3 className="text-base font-bold text-slate-800">Fund Ownership & Authority Mapping</h3>
            <p className="text-xs text-slate-500">Map each Source of Fund (and optional Department) to its authoritative Dean / Registrar</p>
          </div>
        </div>
        <form onSubmit={handleAddFundOwnership} className="grid grid-cols-1 md:grid-cols-6 gap-3 mb-4 items-end">
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Authority</label>
            <select value={foAuthKey} onChange={e => setFoAuthKey(e.target.value)} className="w-full border border-slate-300 rounded-lg px-2 py-1.5 text-sm">
              {AUTHORITY_KEYS.map(a => <option key={a.key} value={a.key}>{a.label}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Source of Fund</label>
            <select value={foSofId} onChange={e => setFoSofId(e.target.value)} className="w-full border border-slate-300 rounded-lg px-2 py-1.5 text-sm">
              <option value="">Select Fund...</option>
              {sourceOfFunds.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Department (Optional)</label>
            <select value={foDeptId} onChange={e => setFoDeptId(e.target.value)} className="w-full border border-slate-300 rounded-lg px-2 py-1.5 text-sm">
              <option value="">All Departments</option>
              {departments.map((d: any) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
          </div>
          <div className="flex flex-col gap-1 text-xs text-slate-700">
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={foIsAaAuth} onChange={e => setFoIsAaAuth(e.target.checked)} /> AA Authority</label>
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={foCanAllocate} onChange={e => setFoCanAllocate(e.target.checked)} /> Can Allocate</label>
          </div>
          <div className="flex flex-col gap-1 text-xs text-slate-700">
            <label className="flex items-center gap-1.5"><input type="checkbox" checked={foCanReallocate} onChange={e => setFoCanReallocate(e.target.checked)} /> Can Reallocate</label>
          </div>
          <button type="submit" className="btn-primary text-xs py-2 px-3 flex items-center justify-center gap-1">
            <Plus className="w-3.5 h-3.5" /> Add Mapping
          </button>
        </form>
        {fundOwnerships.length > 0 && (
          <div className="overflow-x-auto border border-slate-200 rounded-lg">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  <th className="p-2">Authority</th>
                  <th className="p-2">Source of Fund</th>
                  <th className="p-2">Department</th>
                  <th className="p-2">Permissions</th>
                  <th className="p-2 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {fundOwnerships.map((fo: any) => (
                  <tr key={fo.id}>
                    <td className="p-2 font-semibold">{fo.authority_key}</td>
                    <td className="p-2">{fo.source_of_fund_name || fo.source_of_fund_id}</td>
                    <td className="p-2">{fo.department_name || 'All'}</td>
                    <td className="p-2">{[fo.is_aa_authority && 'AA', fo.can_allocate && 'Alloc', fo.can_reallocate && 'Realloc'].filter(Boolean).join(', ')}</td>
                    <td className="p-2 text-right">
                      <button type="button" onClick={async () => { await adminApi.deleteFundOwnership(fo.id); queryClient.invalidateQueries({ queryKey: ['admin', 'fundOwnerships'] }); }} className="text-rose-600 hover:text-rose-800">
                        <Trash2 className="w-3.5 h-3.5 inline" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* 2. Configurable Module Workflows */}
      <div className="card p-6 bg-white border border-slate-200">
        <h3 className="text-base font-bold text-slate-800 mb-1">Module Workflows (Supporting Approvals, Bill Passing, GRN, Assets, Post-Tender)</h3>
        <p className="text-xs text-slate-500 mb-4">Configure ordered approval steps, skip conditions, and authorities for any module</p>
        <div className="mb-4">
          <select value={selectedModule} onChange={e => setSelectedModule(e.target.value)} className="border border-slate-300 rounded-lg px-3 py-2 text-sm font-medium">
            {MODULE_OPTIONS.map(m => <option key={m.key} value={m.key}>{m.label}</option>)}
          </select>
        </div>
        <form onSubmit={handleAddModuleStep} className="grid grid-cols-1 md:grid-cols-5 gap-3 mb-4 items-end">
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Sub-Type (Optional)</label>
            <input value={subType} onChange={e => setSubType(e.target.value)} placeholder="e.g. pac, lpc, specifications" className="w-full border border-slate-300 rounded-lg px-2 py-1.5 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Role</label>
            <select value={roleId} onChange={e => setRoleId(e.target.value)} className="w-full border border-slate-300 rounded-lg px-2 py-1.5 text-sm">
              <option value="">Select Role...</option>
              {roles.map((r: any) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Label / Group</label>
            <input value={userGroup} onChange={e => setUserGroup(e.target.value)} placeholder="e.g. HOD, Dean, Director" className="w-full border border-slate-300 rounded-lg px-2 py-1.5 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">Skip Condition</label>
            <input value={skipCondition} onChange={e => setSkipCondition(e.target.value)} placeholder="e.g. amount < 50000" className="w-full border border-slate-300 rounded-lg px-2 py-1.5 text-sm" />
          </div>
          <button type="submit" className="btn-primary text-xs py-2 px-3 flex items-center justify-center gap-1">
            <Plus className="w-3.5 h-3.5" /> Add Step
          </button>
        </form>
        <div className="space-y-2">
          {moduleSteps.map((s: any, idx: number) => (
            <div key={s.id} className={`flex items-center justify-between p-2.5 rounded-lg border text-xs ${s.is_enabled ? 'bg-slate-50 border-slate-200' : 'bg-slate-100 border-slate-200 opacity-60'}`}>
              <div className="flex items-center gap-3">
                <span className="font-bold text-slate-500">#{s.step_order}</span>
                <span className="font-semibold text-slate-800">{s.role_name || s.user_group}</span>
                {s.sub_type && <span className="px-2 py-0.5 bg-indigo-50 text-indigo-700 rounded">sub: {s.sub_type}</span>}
                {s.skip_condition && <span className="px-2 py-0.5 bg-amber-50 text-amber-800 rounded font-mono">skip: {s.skip_condition}</span>}
              </div>
              <div className="flex items-center gap-2">
                <button type="button" onClick={() => handleMoveModuleStep(s.id, 'up')} disabled={idx === 0} className="p-1 text-slate-500 hover:text-slate-800 disabled:opacity-30"><ArrowUp className="w-3.5 h-3.5" /></button>
                <button type="button" onClick={() => handleMoveModuleStep(s.id, 'down')} disabled={idx === moduleSteps.length - 1} className="p-1 text-slate-500 hover:text-slate-800 disabled:opacity-30"><ArrowDown className="w-3.5 h-3.5" /></button>
                <button type="button" onClick={async () => { await adminApi.toggleModuleWorkflow(s.id); queryClient.invalidateQueries({ queryKey: ['admin', 'moduleWorkflows', selectedModule] }); }} className="px-2 py-0.5 rounded border border-slate-300 bg-white">
                  {s.is_enabled ? 'Enabled' : 'Disabled'}
                </button>
                <button type="button" onClick={async () => { await adminApi.deleteModuleWorkflow(s.id); queryClient.invalidateQueries({ queryKey: ['admin', 'moduleWorkflows', selectedModule] }); }} className="text-rose-600 hover:text-rose-800">
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* 3. Pending File Audit & Controlled Reconciliation */}
      <div className="card p-6 bg-white border border-slate-200">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <AlertTriangle className="w-5 h-5 text-amber-600" />
            <div>
              <h3 className="text-base font-bold text-slate-800">Pending File Workflow Audit (Dry-Run)</h3>
              <p className="text-xs text-slate-500">Compare existing in-flight files against published Admin workflows without modifying historical records</p>
            </div>
          </div>
          <button type="button" onClick={() => refetchAudit()} disabled={auditLoading} className="btn-secondary text-xs py-1.5 px-3 flex items-center gap-1.5">
            <RefreshCw className={`w-3.5 h-3.5 ${auditLoading ? 'animate-spin' : ''}`} /> Run Dry-Run Audit
          </button>
        </div>
        {auditData && (
          <div className="text-xs">
            <p className="font-semibold mb-2">Detected Mismatches: {auditData.total_mismatches}</p>
            {auditData.mismatches?.length > 0 && (
              <div className="max-h-60 overflow-y-auto border border-slate-200 rounded-lg">
                <table className="w-full text-left">
                  <thead className="bg-slate-50 sticky top-0">
                    <tr>
                      <th className="p-2">File</th>
                      <th className="p-2">Module</th>
                      <th className="p-2">Current</th>
                      <th className="p-2">Expected</th>
                      <th className="p-2">Mismatch Reason</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {auditData.mismatches.slice(0, 50).map((m: any, i: number) => (
                      <tr key={i}>
                        <td className="p-2 font-semibold">{m.file_id}</td>
                        <td className="p-2">{m.module}</td>
                        <td className="p-2">{m.current_authority}</td>
                        <td className="p-2">{m.expected_authority}</td>
                        <td className="p-2 text-rose-700">{m.mismatch_reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
