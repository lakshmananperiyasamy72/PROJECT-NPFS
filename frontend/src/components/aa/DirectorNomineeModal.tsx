import React, { useState, useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { authApi, budgetApi } from '../../services/api';
import { Search, X, ChevronLeft, ChevronRight, UserCheck } from 'lucide-react';

export interface FacultyNomineeOption {
  id: number;
  name: string;
  email: string;
  employee_id?: string | null;
  designation?: string | null;
  department_id?: number | null;
  department_name?: string | null;
  department_code?: string | null;
}

interface DirectorNomineeModalProps {
  isOpen: boolean;
  initialSelectedId?: number | null;
  onClose: () => void;
  onConfirm: (faculty: FacultyNomineeOption) => void;
}

export const DirectorNomineeModal: React.FC<DirectorNomineeModalProps> = ({
  isOpen,
  initialSelectedId,
  onClose,
  onConfirm,
}) => {
  const [search, setSearch] = useState('');
  const [departmentId, setDepartmentId] = useState<string>('');
  const [page, setPage] = useState(1);
  const pageSize = 8;
  const [selected, setSelected] = useState<FacultyNomineeOption | null>(null);

  const { data: departments = [] } = useQuery({
    queryKey: ['auth', 'departments'],
    queryFn: () => authApi.departments().then((r) => r.data),
    enabled: isOpen,
  });

  const { data: facultyPage, isLoading } = useQuery({
    queryKey: ['budget', 'allFaculties', { search, departmentId, page, pageSize }],
    queryFn: () =>
      budgetApi
        .allFaculties({
          search: search.trim() || undefined,
          department_id: departmentId ? Number(departmentId) : undefined,
          page,
          page_size: pageSize,
        })
        .then((r) => r.data),
    enabled: isOpen,
  });

  const items: FacultyNomineeOption[] = Array.isArray(facultyPage)
    ? facultyPage
    : facultyPage?.items || [];
  const total: number = Array.isArray(facultyPage) ? facultyPage.length : facultyPage?.total || 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  useEffect(() => {
    setPage(1);
  }, [search, departmentId]);

  useEffect(() => {
    if (isOpen && initialSelectedId && !selected) {
      const match = items.find((f) => f.id === initialSelectedId);
      if (match) setSelected(match);
    }
  }, [isOpen, initialSelectedId, items, selected]);

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="bg-white rounded-xl shadow-xl border border-slate-200 w-full max-w-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 bg-slate-50">
          <div>
            <h3 className="text-sm font-bold text-slate-800">Select Director Nominee</h3>
            <p className="text-xs text-slate-500">Choose one eligible faculty member for the purchase committee</p>
          </div>
          <button type="button" onClick={onClose} className="p-1 rounded hover:bg-slate-200 text-slate-500">
            <X size={18} />
          </button>
        </div>

        <div className="p-4 space-y-3">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div className="relative">
              <Search size={15} className="absolute left-3 top-2.5 text-slate-400" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search by name, employee ID, or email..."
                className="w-full pl-9 pr-3 py-2 border border-slate-300 rounded-lg text-xs focus:outline-none focus:ring-1 focus:ring-[#1a3a6b]"
              />
            </div>
            <select
              value={departmentId}
              onChange={(e) => setDepartmentId(e.target.value)}
              aria-label="Filter by Department"
              className="w-full px-3 py-2 border border-slate-300 rounded-lg text-xs bg-white focus:outline-none focus:ring-1 focus:ring-[#1a3a6b]"
            >
              <option value="">All Departments</option>
              {departments.map((d: any) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.short_code})
                </option>
              ))}
            </select>
          </div>

          <div className="border border-slate-200 rounded-lg overflow-hidden max-h-72 overflow-y-auto">
            {isLoading ? (
              <div className="p-6 text-center text-xs text-slate-500">Loading faculty directory...</div>
            ) : items.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">No matching faculty members found.</div>
            ) : (
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 text-slate-600 sticky top-0">
                  <tr>
                    <th className="p-2.5 w-8"></th>
                    <th className="p-2.5">Name / Email</th>
                    <th className="p-2.5">Employee ID</th>
                    <th className="p-2.5">Designation</th>
                    <th className="p-2.5">Department</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {items.map((f) => {
                    const isSelected = selected?.id === f.id;
                    return (
                      <tr
                        key={f.id}
                        onClick={() => setSelected(f)}
                        className={`cursor-pointer transition-colors ${isSelected ? 'bg-blue-50' : 'hover:bg-slate-50'}`}
                      >
                        <td className="p-2.5 text-center">
                          <input
                            type="radio"
                            name="director_nominee_radio"
                            checked={isSelected}
                            onChange={() => setSelected(f)}
                          />
                        </td>
                        <td className="p-2.5">
                          <div className="font-semibold text-slate-800">{f.name}</div>
                          <div className="text-[11px] text-slate-500">{f.email}</div>
                        </td>
                        <td className="p-2.5 text-slate-600">{f.employee_id || '—'}</td>
                        <td className="p-2.5 text-slate-600">{f.designation || '—'}</td>
                        <td className="p-2.5 text-slate-600">{f.department_name || f.department_code || '—'}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>

          <div className="flex items-center justify-between text-xs text-slate-600">
            <span>
              Showing {items.length} of {total} faculty member(s) · Page {page} of {totalPages}
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="p-1.5 rounded border border-slate-300 disabled:opacity-40 hover:bg-slate-50"
              >
                <ChevronLeft size={14} />
              </button>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="p-1.5 rounded border border-slate-300 disabled:opacity-40 hover:bg-slate-50"
              >
                <ChevronRight size={14} />
              </button>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 px-5 py-3 border-t border-slate-200 bg-slate-50">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-1.5 rounded border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-100"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={!selected}
            onClick={() => selected && onConfirm(selected)}
            className="px-4 py-1.5 rounded bg-[#1a3a6b] text-white text-xs font-semibold flex items-center gap-1.5 disabled:opacity-40 hover:bg-[#1a3a6b]/95"
          >
            <UserCheck size={14} /> Add Nominee
          </button>
        </div>
      </div>
    </div>
  );
};
