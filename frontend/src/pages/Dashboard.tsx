import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  FileText, CheckCircle, Clock, XCircle, TrendingUp, Package,
  AlertTriangle, Wallet, Layers, Plus, ChevronRight, User, ShieldAlert,
  Bell, ArrowRight, Check
} from 'lucide-react';
import { prApi, budgetApi, aaApi, inventoryApi, assetsApi, notificationsApi } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { PR_STATUS_LABELS, PRStatus, PurchaseRequest } from '../types';
import { Link, useNavigate } from 'react-router-dom';
import { formatCurrency, formatStatusLabel } from '../utils/format';
import { queryKeys } from '../config/queryKeys';

interface PendingActionItem {
  id: number;
  number: string;
  title: string;
  type: 'AA' | 'PR' | 'BUDGET';
  badgeText: string;
  badgeColor: string;
  amount: number;
  link: string;
  actionRequired: string;
  department?: string;
  initiator?: string;
  date?: string;
}

const authorityProfile = (user: any) => {
  const role = (user?.role?.value || '').toLowerCase();
  const designation = (user?.designation || '').toLowerCase();
  if (role === 'dean_pd' && designation !== 'dean p&d (budget)') {
    return { key: 'dean_pd', title: 'Dean P&D Dashboard', fundLabel: 'CAPEX and REVEX' };
  }
  if (role === 'dean_rc') {
    return { key: 'dean_rc', title: 'Dean R&C Dashboard', fundLabel: 'Research and Consultancy' };
  }
  if (role === 'dean_sw') {
    return { key: 'dean_sw', title: 'Dean Student Welfare Dashboard', fundLabel: 'Student Welfare' };
  }
  if (role === 'registrar') {
    return { key: 'registrar', title: 'Registrar Dashboard', fundLabel: 'Administrative Units' };
  }
  return null;
};

const DashboardNotificationsPanel: React.FC = () => {
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const { data: notifications = [] } = useQuery({
    queryKey: ['notifications-list'],
    queryFn: () => notificationsApi.list().then((res) => res.data),
    refetchInterval: 30000,
  });

  const readSingleMutation = useMutation({
    mutationFn: (id: number) => notificationsApi.read(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notifications-list'] });
      queryClient.invalidateQueries({ queryKey: ['notifications', 'unread-count'] });
    },
  });

  const readAllMutation = useMutation({
    mutationFn: () => notificationsApi.readAll(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['notifications-list'] });
      queryClient.invalidateQueries({ queryKey: ['notifications', 'unread-count'] });
    },
  });

  const unreadCount = notifications.filter((n: any) => !n.is_read).length;

  if (notifications.length === 0) return null;

  return (
    <div className="bg-white border border-slate-200 rounded-xl shadow-sm overflow-hidden text-left">
      <div className="px-5 py-3.5 border-b border-slate-200 bg-slate-50/80 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Bell size={16} className="text-[#1a3a6b]" />
          <h3 className="text-xs font-extrabold text-slate-800 uppercase tracking-wider">
            Notifications &amp; Action Alerts
          </h3>
          {unreadCount > 0 && (
            <span className="text-[10px] font-bold bg-rose-100 text-rose-700 border border-rose-200 px-2 py-0.5 rounded-full">
              {unreadCount} Unread
            </span>
          )}
        </div>
        {unreadCount > 0 && (
          <button
            onClick={() => readAllMutation.mutate()}
            className="inline-flex items-center gap-1 text-[11px] font-bold text-[#1a3a6b] hover:underline"
          >
            <Check size={12} />
            Mark all as read
          </button>
        )}
      </div>
      <div className="divide-y divide-slate-100 max-h-72 overflow-y-auto">
        {notifications.slice(0, 6).map((n: any) => (
          <div
            key={n.id}
            onClick={() => {
              if (!n.is_read) {
                readSingleMutation.mutate(n.id);
              }
              if (n.link) {
                navigate(n.link);
              }
            }}
            className={`px-5 py-3.5 flex items-center justify-between gap-4 transition-colors cursor-pointer ${
              n.is_read ? 'bg-white hover:bg-slate-50' : 'bg-blue-50/40 hover:bg-blue-50/70'
            }`}
          >
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                {!n.is_read && <span className="w-2 h-2 rounded-full bg-blue-600 shrink-0" />}
                <span className="text-xs font-bold text-slate-800 truncate">{n.title}</span>
                {n.created_at && (
                  <span className="text-[10px] text-slate-400 font-mono shrink-0">
                    {new Date(n.created_at).toLocaleDateString()}
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-600 mt-0.5 line-clamp-2">{n.message}</p>
            </div>
            {n.link && (
              <span className="inline-flex items-center gap-1 text-[11px] font-bold text-[#1a3a6b] bg-slate-100 hover:bg-slate-200 px-3 py-1.5 rounded-lg border border-slate-200 shrink-0">
                Open
                <ArrowRight size={12} />
              </span>
            )}
          </div>
        ))}
      </div>
    </div>
  );
};

const AuthorityDashboard: React.FC<{
  profile: { key: string; title: string; fundLabel: string };
  budget: any;
  budgetFiles: any[];
  aas: any[];
}> = ({ profile, budget, budgetFiles, aas }) => {
  const approved = aas.filter(a => a.status === 'Administrative Approval Granted');
  const returned = aas.filter(a => String(a.status || '').toLowerCase().includes('return'));
  const rejected = aas.filter(a => a.status === 'Rejected');
  const pendingMyAction = aas.filter(a => Boolean(a.can_act) || Boolean(a.my_pending_opinion_id));
  const opinionRequested = aas.filter(a => Boolean(a.my_pending_opinion_id));
  const awaitingOpinion = aas.filter(a => Array.isArray(a.pending_opinions) && a.pending_opinions.length > 0);
  const pending = aas.filter(a =>
    !['Administrative Approval Granted', 'Rejected', 'Cancelled'].includes(a.status)
  );
  const safeBudget = {
    total: budget?.total_allocation || budget?.total || 0,
    utilized: budget?.utilized_amount || budget?.deducted || 0,
    committed: budget?.committed_amount || budget?.locked || 0,
    available: budget?.available_balance || budget?.available || 0,
  };

  const cards = [
    ['Total Allocated Budget', safeBudget.total, Wallet],
    ['Utilized Amount', safeBudget.utilized, TrendingUp],
    ['Outstanding Commitments', safeBudget.committed, AlertTriangle],
    ['Available Balance', safeBudget.available, Layers],
    ['Pending Approvals', pending.length, Clock],
    ['Pending My Action', pendingMyAction.length, Clock],
    ['Opinion Requested', opinionRequested.length, AlertTriangle],
    ['Awaiting Opinion', awaitingOpinion.length, Clock],
    ['Approved Requests', approved.length, CheckCircle],
    ['Returned Requests', returned.length, XCircle],
    ['Rejected Requests', rejected.length, ShieldAlert],
  ] as const;

  return (
    <div className="p-6 space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">{profile.title}</h1>
        <p className="text-sm text-slate-600">Authorized fund scope: {profile.fundLabel}</p>
      </div>

      <DashboardNotificationsPanel />

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        {cards.map(([label, value, Icon]) => (
          <div key={label} className="bg-white border border-slate-200 rounded-lg p-4">
            <div className="flex items-center justify-between text-slate-500">
              <span className="text-xs font-semibold uppercase">{label}</span>
              <Icon size={18} />
            </div>
            <div className="mt-2 text-xl font-bold text-slate-900">
              {label.includes('Amount') || label.includes('Budget') || label.includes('Balance') || label.includes('Commitments')
                ? formatCurrency(Number(value))
                : value}
            </div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
        <section className="bg-white border border-slate-200 rounded-lg p-4">
          <h2 className="font-semibold text-slate-900 mb-3">Pending Administrative Approvals</h2>
          {pending.length === 0 ? (
            <p className="text-sm text-slate-500">No pending requests.</p>
          ) : pending.slice(0, 8).map((aa: any) => (
            <Link key={aa.id} to={`/administrative-approvals/${aa.id}`} className="block border-t py-3">
              <div className="font-medium text-slate-800">{aa.aa_number || `AA-${aa.id}`}</div>
              <div className="text-xs text-slate-500">{aa.pending_with} · {formatCurrency(aa.total_cost || 0)}</div>
            </Link>
          ))}
        </section>

        <section className="bg-white border border-slate-200 rounded-lg p-4">
          <h2 className="font-semibold text-slate-900 mb-3">Authorized Budget Files</h2>
          {budgetFiles.length === 0 ? (
            <p className="text-sm text-slate-500">No authorized budget files.</p>
          ) : budgetFiles.slice(0, 8).map((bf: any) => (
            <Link key={bf.id} to={`/budget/edit/${bf.id}`} className="block border-t py-3">
              <div className="font-medium text-slate-800">{bf.file_no}</div>
              <div className="text-xs text-slate-500">
                {bf.source_of_fund} · {bf.item_name} · {formatCurrency(bf.available_balance || 0)} available
              </div>
            </Link>
          ))}
        </section>
      </div>

      <div className="flex gap-3">
        <Link to="/budget" className="px-4 py-2 bg-[#1a3a6b] text-white rounded-md">Budget Allocation</Link>
        <Link to="/budget?reallocation=1" className="px-4 py-2 border border-slate-300 rounded-md">Budget Reallocation</Link>
        <Link to="/administrative-approvals" className="px-4 py-2 border border-slate-300 rounded-md">Administrative Approvals</Link>
      </div>
    </div>
  );
};

export const DashboardPage: React.FC = () => {
  const { user, isRole } = useAuth();
  const profile = authorityProfile(user);

  // State for stage-wise work queue filtering
  const [selectedStage, setSelectedStage] = useState<string | null>(null);

  // Queries
  const { data: prsData } = useQuery({
    queryKey: queryKeys.prs.dashboard(),
    queryFn: () => prApi.list({ limit: 200 }).then(r => r.data),
    refetchOnMount: 'always',
  });
  const prs = prsData?.items || [];

  const { data: aasData } = useQuery({
    queryKey: ['dashboard-aas'],
    queryFn: () => aaApi.list().then(r => r.data),
  });
  const aas = aasData || [];

  const { data: deliveriesData = [] } = useQuery({
    queryKey: queryKeys.inventory.deliveries,
    queryFn: () => inventoryApi.listDeliveries().then(r => r.data),
  });

  const { data: assetsData } = useQuery({
    queryKey: ['assets-dashboard'],
    queryFn: () => assetsApi.list({ limit: 1000 }).then(r => r.data),
  });
  const assets = assetsData?.items || [];

  const { data: budget } = useQuery({
    queryKey: queryKeys.budgets.overview(),
    queryFn: () => budgetApi.overview().then(r => r.data),
    enabled: isRole('faculty', 'hod', 'admin', 'dean_approver', 'apex_approver', 'verifier_general') || !!profile,
  });

  const { data: discrepancies = [] } = useQuery({
    queryKey: queryKeys.inventory.discrepancies,
    queryFn: () => inventoryApi.listDiscrepancies().then(r => r.data),
    enabled: isRole('admin', 'verifier_sp', 'apex_approver'),
  });

  const { data: budgetFiles = [] } = useQuery({
    queryKey: queryKeys.budgets.files(),
    queryFn: () => budgetApi.files().then(r => r.data),
    enabled: isRole('hod', 'faculty') || !!profile,
  });

  const safeBudget = {
    total: budget?.total || 0,
    available: budget?.available || 0,
    deducted: budget?.deducted || 0,
    locked: budget?.locked || 0
  };

  const showBudgetOverview = !!budget && (isRole('faculty', 'hod', 'admin', 'dean_approver', 'apex_approver', 'verifier_general') || !!profile);

  if (profile) {
    return <AuthorityDashboard profile={profile} budget={budget} budgetFiles={budgetFiles} aas={aas} />;
  }

  // Bypass client-side filtering: Backend already scopes lists correctly
  const scopedAAs = aas;
  const scopedPRs = prs;

  // Categorize a request into one of the 8 stages of the procurement lifecycle
  const getRequestStage = (item: any): string | null => {
    if ('current_status' in item) {
      // It's a PR
      const status = item.current_status;
      if (['completed', 'rejected', 'cancelled'].includes(status)) {
        return 'asset';
      }
      if (status === 'budget_file_allocation') {
        return 'indent_specs';
      }
      const phase = item.flow?.phase_name;
      if (phase === 'Indent and Detailed Tech Specification' || phase === 'Administrative Approval') {
        return 'indent_specs';
      }
      if (phase === 'Tendering') {
        return 'tendering';
      }
      if (phase === 'Technical Evaluation') {
        return 'tech_eval';
      }
      if (phase === 'Financial Sanction' || phase === 'Financial Evaluation') {
        return 'fin_eval';
      }
      if (phase === 'Purchase Order') {
        return 'approver';
      }
      if (status === 'po_issued' || status === 'po_draft' || status === 'po_approved') {
        return 'po_issued';
      }
      return 'indent_specs';
    } else if ('gate_pass_no' in item || 'delivery_date' in item || 'gin_number' in item) {
      // It's a Delivery
      return item.status === 'completed' || item.status === 'verified' ? 'asset' : 'po_issued';
    } else if ('asset_tag' in item) {
      // It's an Asset
      return 'asset';
    } else {
      // It's an AA
      if (['Administrative Approval Granted', 'Rejected', 'Cancelled'].includes(item.status)) {
        const hasPR = prs.some((pr: any) => pr.administrative_approval_id === item.id || pr.administrative_approval?.id === item.id);
        return hasPR ? 'asset' : 'indent_specs';
      }
      return 'admin_approval';
    }
  };

  // Helper to format ISO dates nicely
  const formatDate = (dateStr?: string) => {
    if (!dateStr) return '—';
    try {
      return new Date(dateStr).toLocaleDateString('en-IN', {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
      });
    } catch {
      return '—';
    }
  };

  // Compile items in each stage
  const getStageItems = (stageKey: string) => {
    const items: any[] = [];

    // PO issued Stage
    if (stageKey === 'po_issued') {
      deliveriesData.forEach((d: any) => {
        if (d.status === 'pending' || d.status === 'under_inspection' || d.status === 'discrepancy') {
          const hasUnapprovedLogs = d.items?.some((i: any) => i.stores_log && !i.stores_log.is_approved);
          items.push({
            id: d.id,
            number: d.gin_number || d.gate_pass_no || `#DEL-${d.id}`,
            department: d.purchase_request?.initiator?.department?.name || 'Central Office',
            description: d.purchase_request?.category?.title || 'Delivery Receipt/Inspection',
            pendingWith: d.status === 'pending'
              ? (d.purchase_request?.initiator_name || 'Faculty (Initiator)')
              : hasUnapprovedLogs ? 'Apex Approver' : 'HOD / Stores',
            status: d.status === 'pending' ? 'AWAITING GIN CONFIRMATION' : d.status.toUpperCase().replace('_', ' '),
            type: 'DEL',
            amount: d.purchase_request?.amount || 0,
            currentStage: 'PO issued',
            pendingSince: formatDate(d.updated_at || d.created_at),
            link: `/inventory/deliveries/${d.id}`
          });
        }
      });

      // Show PRs with status po_issued that don't have deliveries yet
      scopedPRs.forEach((pr: any) => {
        if (pr.current_status === 'po_issued') {
          const hasDel = deliveriesData.some((d: any) => d.purchase_request_id === pr.id || d.purchase_request?.id === pr.id);
          if (!hasDel) {
            items.push({
              id: pr.id,
              number: pr.icr_number || `#PR-${pr.id}`,
              department: pr.initiator?.department?.name || 'Central Office',
              description: pr.category?.title || 'Purchase Request (PO Issued)',
              pendingWith: 'Faculty (Awaiting Delivery)',
              status: 'PO ISSUED',
              type: 'PR',
              amount: pr.amount,
              currentStage: 'PO issued',
              pendingSince: formatDate(pr.updated_at),
              link: `/pr/${pr.id}`
            });
          }
        }
      });

      return items;
    }

    // Asset Stage
    if (stageKey === 'asset') {
      // Assets
      assets.forEach((ast: any) => {
        items.push({
          id: ast.id,
          number: ast.asset_tag || `#AST-${ast.id}`,
          department: ast.department?.name || 'Central Office',
          description: ast.asset_name || 'Asset Registry',
          pendingWith: 'None (Completed)',
          status: 'COMPLETED',
          type: 'AST',
          amount: ast.cost || 0,
          currentStage: 'Asset Registry',
          pendingSince: formatDate(ast.created_at),
          link: `/assets/${ast.id}`
        });
      });
      // Completed Deliveries
      deliveriesData.forEach((d: any) => {
        if (d.status === 'completed' || d.status === 'verified') {
          items.push({
            id: d.id,
            number: d.gin_number || d.gate_pass_no || `#DEL-${d.id}`,
            department: d.purchase_request?.initiator?.department?.name || 'Central Office',
            description: d.purchase_request?.category?.title || 'Delivery Completed',
            pendingWith: 'None (Completed)',
            status: 'COMPLETED',
            type: 'DEL',
            amount: d.purchase_request?.amount || 0,
            currentStage: 'Delivery Completed',
            pendingSince: formatDate(d.updated_at || d.created_at),
            link: `/inventory/deliveries/${d.id}`
          });
        }
      });
      // Completed/Rejected/Cancelled PRs
      prs.forEach((pr: any) => {
        if (['completed', 'rejected', 'cancelled'].includes(pr.current_status)) {
          items.push({
            id: pr.id,
            number: pr.icr_number || `#PR-${pr.id}`,
            department: pr.initiator?.department?.name || 'Central Office',
            description: pr.category?.title || 'Purchase Request',
            pendingWith: 'None',
            status: pr.current_status.toUpperCase(),
            type: 'PR',
            amount: pr.amount,
            currentStage: 'Completed',
            pendingSince: formatDate(pr.updated_at),
            link: `/pr/${pr.id}`
          });
        }
      });
      return items;
    }

    // Administrative Approval Stage
    scopedAAs.forEach((aa: any) => {
      // Avoid duplicate entries when the AA is in 'indent_specs' stage
      if (getRequestStage(aa) === stageKey && stageKey !== 'indent_specs') {
        items.push({
          id: aa.id,
          number: aa.aa_number !== '-' ? aa.aa_number : `#AA-${aa.id}`,
          department: aa.pi_department_name || aa.pi_department?.name || 'Central Office',
          description: aa.item_name || 'Administrative Approval Request',
          pendingWith: aa.pending_with || 'HOD/Dean/Director',
          status: aa.status || 'Pending Approval',
          type: 'AA',
          amount: aa.total_cost,
          currentStage: 'Administrative Approval',
          pendingSince: formatDate(aa.updated_at || aa.created_at),
          link: `/administrative-approvals/${aa.id}`
        });
      }
    });

    if (stageKey === 'admin_approval' && Array.isArray(budgetFiles)) {
      budgetFiles.forEach((bf: any) => {
        if (bf.allocated_initiator_id && !aas.some((aa: any) => Number(aa.budget_file_id) === Number(bf.id))) {
          const isAssignedToMe = Number(bf.allocated_initiator_id) === Number(user?.id);
          if (isAssignedToMe || isRole('hod', 'admin', 'dean_approver', 'director')) {
            items.push({
              id: bf.id,
              number: bf.file_no || `#BUDGET-${bf.id}`,
              department: bf.department?.name || bf.department || user?.department?.name || 'Central Office',
              description: bf.item_name || 'Budget File Assigned (Initiate AA)',
              pendingWith: isAssignedToMe ? (user?.name || 'You (Purchase Initiator)') : (bf.allocated_initiator_name || 'Purchase Initiator'),
              status: 'AWAITING AA INITIATION',
              type: 'BUDGET',
              amount: bf.total_allocation || 0,
              currentStage: 'Administrative Approval',
              pendingSince: formatDate(bf.updated_at || bf.created_at),
              link: `/administrative-approvals/create?budget_id=${bf.id}`
            });
          }
        }
      });
    }

    // Indent and Detailed Tech specifications Stage
    if (stageKey === 'indent_specs') {
      const approvedAAsWithNoPR = scopedAAs.filter((aa: any) => {
        const fileNo = aa.budget_info?.file_no || aa.budget_file?.file_no || aa.file_no || '';
        const isTemp = fileNo.toUpperCase().startsWith('TEMP');
        if (isTemp || aa.status !== 'Administrative Approval Granted') return false;
        const hasPR = scopedPRs.some((pr: any) => pr.administrative_approval_id === aa.id || pr.administrative_approval?.id === aa.id);
        return !hasPR;
      });
      approvedAAsWithNoPR.forEach((aa: any) => {
        items.push({
          id: aa.id,
          number: aa.aa_number !== '-' ? aa.aa_number : `#AA-${aa.id}`,
          department: aa.pi_department_name || aa.pi_department?.name || 'Central Office',
          description: aa.item_name || 'Administrative Approval Request',
          pendingWith: aa.pi_name || 'Faculty (PI)',
          status: 'AWAITING INDENT',
          type: 'AA',
          amount: aa.total_cost,
          currentStage: 'Indent & Specs (Pending)',
          pendingSince: formatDate(aa.updated_at || aa.created_at),
          link: `/pr/create?aa_id=${aa.id}`
        });
      });

      // Budget committee setup actions:
      if (isRole('hod') && Array.isArray(budgetFiles)) {
        budgetFiles.forEach((bf: any) => {
          const needsInitiator = !bf.allocated_initiator_id;
          const needsCommittee = !bf.expert1_id || !bf.expert2_id;
          if (needsInitiator || needsCommittee) {
            items.push({
              id: bf.id,
              number: bf.file_no || `#BUDGET-${bf.id}`,
              department: bf.department?.name || user?.department?.name || 'Department',
              description: `Setup Committee: ${bf.item_name || 'Budget File'}`,
              pendingWith: bf.hod_name || 'HOD',
              status: 'COMMITTEE SETUP',
              type: 'BUDGET',
              amount: bf.total_allocation,
              currentStage: 'Budget Setup',
              pendingSince: formatDate(bf.updated_at || bf.created_at),
              link: `/budget?setup_committee_id=${bf.id}`
            });
          }
        });
      }
    }

    // PRs matching the current stage
    scopedPRs.forEach((pr: any) => {
      if (getRequestStage(pr) === stageKey) {
        items.push({
          id: pr.id,
          number: pr.icr_number || `#PR-${pr.id}`,
          department: pr.initiator?.department?.name || 'Central Office',
          description: pr.category?.title || 'Purchase Request',
          pendingWith: pr.flow?.expected_user?.name
            ? `${pr.flow.expected_user.name} (${pr.flow.expected_role_name || pr.flow.expected_group || 'User'})`
            : pr.flow?.expected_role_name || pr.flow?.expected_group || 'System',
          status: PR_STATUS_LABELS[pr.current_status as PRStatus] || pr.current_status,
          type: 'PR',
          amount: pr.amount,
          currentStage: pr.flow?.phase_name || 'Indent Process',
          pendingSince: formatDate(pr.flow?.created_at || pr.updated_at),
          link: `/pr/${pr.id}`
        });
      }
    });

    return items;
  };

  // 8 Lifecycle stages definition
  const LIFECYCLE_STAGES = [
    { key: 'admin_approval', label: 'Administrative Approval', desc: 'Admin approvals and internal technical committee nominee reviews.' },
    { key: 'indent_specs', label: 'Specifications', desc: 'Purchase Initiator creates purchase request form and uploads specifications.' },
    { key: 'tendering', label: 'Tendering', desc: 'Procurement section publishes tender or processes local purchase selection.' },
    { key: 'tech_eval', label: 'Technical Evaluation', desc: 'Expert committee reviews submitted technical bids and signs evaluation report.' },
    { key: 'fin_eval', label: 'Financial Sanctions', desc: 'Dean/Director reviews financial comparative sheets and grants sanction.' },
    { key: 'approver', label: 'Approver', desc: 'Dean/Director final approval and purchase order verification.' },
    { key: 'po_issued', label: 'PO issued', desc: 'Official purchase order generation, delivery logging, and final billing.' },
    { key: 'asset', label: 'Asset', desc: 'Completed purchases and asset tagging.' }
  ];

  const getLatestAssignment = (pr: PurchaseRequest) => {
    if (!pr.assignments || pr.assignments.length === 0) return null;
    return pr.assignments[pr.assignments.length - 1];
  };

  const isStoresRoutedStep = (flow?: PurchaseRequest['flow']): boolean => {
    if (!flow) return false;
    return (
      flow.expected_group === 'verifier_sp' ||
      flow.expected_group === 'verifier_da' ||
      ['superintendent', 'consultant_sp', 'assistant_registrar', 'deputy_registrar', 'dealing_assistant'].includes(
        flow.expected_role_value || ''
      )
    );
  };

  const isFlowRoutedToCurrentUser = (pr: PurchaseRequest): boolean => {
    const flow = pr.flow;
    if (!flow || !user) return false;

    if (flow.step_type === 'tech_evaluation') {
      if (flow.expected_user_id != null) {
        return Number(flow.expected_user_id) === Number(user.id);
      }
      const pendingIds = (flow as any).pending_committee_member_ids;
      if (Array.isArray(pendingIds)) {
        return pendingIds.some((id: any) => Number(id) === Number(user.id));
      }
      return false;
    }
    if (flow.expected_user_id != null) {
      return Number(flow.expected_user_id) === Number(user.id);
    }
    if (flow.expected_group === 'hod') {
      return isRole('hod') && Number(pr.initiator?.department?.id) === Number(user.department_id);
    }
    if (flow.expected_group === 'faculty' || flow.step_type === 'purchase_initiator') {
      return Number(pr.initiator?.id) === Number(user.id);
    }

    if (flow.expected_role_value) {
      if (user.role?.value !== flow.expected_role_value) return false;
    } else if (flow.expected_role_id != null && user.role_id != null) {
      if (Number(user.role_id) !== Number(flow.expected_role_id)) return false;
    } else if (flow.expected_group) {
      if (!isRole(flow.expected_group)) return false;
    } else {
      return false;
    }

    if (flow.expected_group === 'verifier_da' || flow.expected_role_value === 'dealing_assistant') {
      const latestAssignment = getLatestAssignment(pr);
      if (latestAssignment && Number(latestAssignment.assigned_da_id) !== Number(user.id)) {
        return false;
      }
    }

    return true;
  };

  // Aggregated Action-Oriented Pending Queue
  const getMyPendingActions = (): PendingActionItem[] => {
    const actions: PendingActionItem[] = [];

    // Generic AA pending actions (prefer backend-resolved aa.can_act):
    aas.forEach((aa: any) => {
      if (['Administrative Approval Granted', 'Rejected', 'Cancelled', 'Draft'].includes(aa.status)) {
        return;
      }

      if (typeof aa.can_act === 'boolean') {
        if (!aa.can_act) return;
        const isPendingPI = aa.status === 'Returned to PI' || aa.pending_with?.toUpperCase() === 'PI';
        const badgeText = isPendingPI ? 'AA Returned' : `AA ${aa.pending_with || 'Review'}`;
        const badgeColor = isPendingPI
          ? 'bg-amber-100 text-amber-800 border border-amber-200'
          : 'bg-blue-100 text-blue-800 border border-blue-200';
        const actionRequired = isPendingPI
          ? 'Revise specifications and resubmit request.'
          : `Pending your action (${aa.pending_with || 'AA Review'}).`;

        actions.push({
          id: aa.id,
          number: aa.aa_number !== '-' ? aa.aa_number : `#AA-${aa.id}`,
          title: aa.item_name || 'Administrative Approval Request',
          type: 'AA',
          badgeText,
          badgeColor,
          amount: aa.total_cost,
          link: `/administrative-approvals/${aa.id}`,
          actionRequired,
          department: aa.pi_department_name || aa.pi_department?.name || 'Central Office',
          initiator: aa.pi_name || 'Purchase Initiator',
          date: formatDate(aa.updated_at || aa.created_at)
        });
        return;
      }

      const aaDeptId = aa.budget_department_id ?? aa.budget_info?.department_id ?? aa.pi_department_id;
      const isPendingHOD = (aa.pending_with === 'HOD' && isRole('hod') && aaDeptId === user?.department_id) || (aa.pending_with === 'HOD' && isRole('admin'));
      const isPendingADPD = aa.pending_with === 'ADPD' && (isRole('verifier_general') || user?.role?.value === 'adpd' || isRole('admin'));
      const isPendingDean = aa.pending_with === 'Dean' && (isRole('dean_approver') || user?.role?.value === 'dean_pd' || isRole('admin'));
      const isPendingIA = (aa.pending_with === 'IA' || aa.pending_with?.toLowerCase().includes('audit')) && (user?.role?.value === 'ia' || user?.role?.value === 'internal_auditor' || user?.role?.group_key === 'internal_audit' || user?.role?.group_key === 'auditor' || isRole('admin'));
      const isPendingDirector = aa.pending_with === 'Director' && (isRole('apex_approver') || user?.role?.value === 'director' || isRole('admin'));
      const isPendingPI = (aa.pending_with === 'PI' || aa.status === 'Returned' || aa.status?.toLowerCase().includes('returned')) && aa.pi_id === user?.id;

      // Only match nominee when AA is explicitly routed to that nominee step
      const isNomineePending = Boolean(
        aa.pending_with?.toLowerCase().startsWith('nominee') &&
        aa.nominees &&
        Array.isArray(aa.nominees) &&
        aa.nominees.some((nom: any) => nom.nominee_id === user?.id && nom.status === 'Pending')
      );

      if (isPendingHOD || isPendingADPD || isPendingDean || isPendingIA || isPendingDirector || isPendingPI || isNomineePending) {
        let badgeText = 'AA Review';
        let badgeColor = 'bg-blue-100 text-blue-800 border border-blue-200';
        let actionRequired = 'Verify and approve administrative approval request.';

        if (isPendingPI) {
          badgeText = 'AA Returned';
          badgeColor = 'bg-amber-100 text-amber-800 border border-amber-200';
          actionRequired = 'Revise specifications and resubmit request.';
        } else if (isNomineePending) {
          badgeText = 'Nominee Review';
          badgeColor = 'bg-purple-100 text-purple-800 border border-purple-200';
          actionRequired = 'Review specifications and submit evaluation report.';
        } else if (isPendingADPD) {
          badgeText = 'AA ADPD Signoff';
          badgeColor = 'bg-cyan-100 text-cyan-800 border border-cyan-200';
          actionRequired = 'Verify and recommend approval to the Dean.';
        } else if (isPendingDean) {
          badgeText = 'AA Dean Signoff';
          badgeColor = 'bg-teal-100 text-teal-800 border border-teal-200';
          actionRequired = 'Verify and recommend approval to the Director.';
        } else if (isPendingIA) {
          badgeText = 'AA IA Scrutiny';
          badgeColor = 'bg-indigo-100 text-indigo-850 border border-indigo-200';
          actionRequired = 'Scrutinize and sign the administrative approval file.';
        } else if (isPendingDirector) {
          badgeText = 'AA Director Approval';
          badgeColor = 'bg-emerald-100 text-emerald-800 border border-emerald-200';
          actionRequired = 'Sanction administrative approval.';
        }

        actions.push({
          id: aa.id,
          number: aa.aa_number !== '-' ? aa.aa_number : `#AA-${aa.id}`,
          title: aa.item_name || 'Administrative Approval Request',
          type: 'AA',
          badgeText,
          badgeColor,
          amount: aa.total_cost,
          link: `/administrative-approvals/${aa.id}`,
          actionRequired,
          department: aa.pi_department_name || aa.pi_department?.name || 'Central Office',
          initiator: aa.pi_name || 'Purchase Initiator',
          date: formatDate(aa.updated_at || aa.created_at)
        });
      }
    });

    // Generic PR pending actions:
    prs.forEach((pr: any) => {
      if (['po_issued', 'rejected', 'cancelled', 'completed', 'rolled_over', 'budget_file_allocation'].includes(pr.current_status)) {
        return;
      }

      const isExpectedGroup = pr.flow?.expected_group && isRole(pr.flow.expected_group);
      const isHODDeptMatch = pr.flow?.expected_group === 'hod' && pr.initiator?.department_id === user?.department_id;
      const isReturned = pr.current_status === 'returned' || pr.current_status?.includes('returned');

      const isAwaitingAction = isFlowRoutedToCurrentUser(pr) || isRole('admin');

      if (isAwaitingAction) {
        let badgeText = isReturned ? 'PR Returned' : `Pending ${pr.flow?.phase_name || 'Action'}`;
        let badgeColor = isReturned ? 'bg-rose-100 text-rose-800 border border-rose-200' : 'bg-indigo-100 text-indigo-800 border border-indigo-200';
        let actionRequired = isReturned ? 'Revise indent specifications.' : `Process ${pr.flow?.phase_name || 'request'} in workflow.`;

        if (isHODDeptMatch) {
          badgeText = 'PR HOD Review';
          badgeColor = 'bg-indigo-100 text-indigo-800 border border-indigo-200';
          actionRequired = 'Approve indent and verify specs.';
        } else if (isExpectedGroup && pr.flow?.expected_group === 'verifier_general') {
          badgeText = 'PR ADPD Signoff';
          badgeColor = 'bg-teal-100 text-teal-800 border border-teal-200';
          actionRequired = 'Verify financial bounds and compliance.';
        } else if (isExpectedGroup && pr.flow?.expected_group === 'apex_approver') {
          badgeText = 'PR Director Sanction';
          badgeColor = 'bg-emerald-50 text-emerald-700 border border-emerald-150';
          actionRequired = 'Sanction purchase order and funding.';
        }

        actions.push({
          id: pr.id,
          number: pr.icr_number || `#PR-${pr.id}`,
          title: pr.category?.title || 'Purchase Request',
          type: 'PR',
          badgeText,
          badgeColor,
          amount: pr.amount,
          link: `/pr/${pr.id}`,
          actionRequired,
          department: pr.initiator?.department?.name || 'Central Office',
          initiator: pr.initiator?.name || 'Faculty',
          date: formatDate(pr.updated_at || pr.created_at)
        });
      }
    });

    // General Referrals (All Roles)
    prs.forEach((pr: any) => {
      const activeReferral = pr.referrals?.find(
        (ref: any) => ref.referred_to?.id === user?.id && ref.status === 'pending'
      );
      if (activeReferral) {
        actions.push({
          id: pr.id,
          number: pr.icr_number || `#PR-${pr.id}`,
          title: pr.category?.title || 'Purchase Request',
          type: 'PR',
          badgeText: 'Query Referral',
          badgeColor: 'bg-orange-100 text-orange-850 border border-orange-200',
          amount: pr.amount,
          link: `/pr/${pr.id}`,
          actionRequired: `Referral Query: "${activeReferral.query_text || 'Awaiting response'}"`,
          department: pr.initiator?.department?.name || 'Central Office',
          initiator: pr.initiator?.name || 'Faculty',
          date: formatDate(activeReferral.created_at || pr.updated_at)
        });
      }
    });

    // HOD Budget Committee Setup pending actions:
    if (isRole('hod') && Array.isArray(budgetFiles)) {
      budgetFiles.forEach((bf: any) => {
        const needsInitiator = !bf.allocated_initiator_id;
        const needsCommittee = !bf.expert1_id || !bf.expert2_id;
        if (needsInitiator || needsCommittee) {
          actions.push({
            id: bf.id,
            number: bf.file_no || `#BUDGET-${bf.id}`,
            title: `Setup Committee: ${bf.item_name || 'Budget File'}`,
            type: 'BUDGET',
            badgeText: 'Committee Setup',
            badgeColor: 'bg-amber-100 text-amber-800 border border-amber-250',
            amount: bf.total_allocation,
            link: `/budget?setup_committee_id=${bf.id}`,
            actionRequired: needsInitiator && needsCommittee
              ? 'Assign a Purchase Initiator and Technical Committee nominees.'
              : needsInitiator
                ? 'Assign a Purchase Initiator.'
                : 'Assign Technical Committee nominees.',
            department: bf.department?.name || user?.department?.name || 'Department',
            initiator: bf.hod_name || 'HOD',
            date: formatDate(bf.updated_at || bf.created_at)
          });
        }
      });
    }

    // Faculty Pending Administrative Approvals actions:
    if (isRole('faculty') && Array.isArray(budgetFiles)) {
      budgetFiles.forEach((bf: any) => {
        if (Number(bf.allocated_initiator_id) === Number(user?.id)) {
          const hasAA = aas.some((aa: any) => Number(aa.budget_file_id) === Number(bf.id));
          if (!hasAA) {
            actions.push({
              id: bf.id,
              number: bf.file_no || `#BUDGET-${bf.id}`,
              title: `Initiate Admin Approval: ${bf.item_name || 'Budget File'}`,
              type: 'BUDGET',
              badgeText: 'AA Action Needed',
              badgeColor: 'bg-emerald-100 text-emerald-800 border border-emerald-250',
              amount: bf.total_allocation,
              link: `/administrative-approvals/create?budget_id=${bf.id}`,
              actionRequired: 'Please initiate the Administrative Approval request for this budget.',
              department: bf.department || user?.department?.name || 'Department',
              initiator: 'System',
              date: formatDate(bf.updated_at || bf.created_at)
            });
          }
        }
      });
    }

    // Deduplicate
    const seen = new Set();
    return actions.filter((act) => {
      const key = `${act.type}-${act.id}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  };

  const myPendingActionsList = getMyPendingActions();

  const isActionRequiredForUser = (item: any): boolean => {
    // 1. Check against myPendingActionsList for AA, PR, BUDGET
    const inPendingList = myPendingActionsList.some(
      (act) => act.type === item.type && act.id === item.id
    );
    if (inPendingList) return true;

    // 2. Check for GIN/GRN (DEL pending or under inspection)
    if (item.type === 'DEL') {
      const delRecord = deliveriesData.find((d: any) => d.id === item.id);
      if (delRecord) {
        if (delRecord.status === 'pending') {
          const isInitiator = user && delRecord.purchase_request?.initiator_id === user.id;
          return !!isInitiator;
        }
        if (delRecord.status === 'under_inspection' || delRecord.status === 'discrepancy') {
          const hasUnapprovedLogs = delRecord.items?.some((i: any) => i.stores_log && !i.stores_log.is_approved);
          const isHod = user?.role?.group_key === 'hod';
          const isStores = user?.role?.group_key === 'verifier_sp';
          const isApex = user?.role?.group_key === 'apex_approver';
          const isAdmin = user?.role?.group_key === 'admin';

          if (hasUnapprovedLogs && isApex) return true;
          if (!hasUnapprovedLogs && (isHod || isStores || isAdmin)) return true;
        }
      }
    }

    // 3. Check for AAs awaiting indent
    if (item.type === 'AA' && item.status === 'AWAITING INDENT') {
      const aaRecord = aas.find((a: any) => a.id === item.id);
      if (aaRecord && aaRecord.pi_id === user?.id) {
        return true;
      }
    }

    // 4. Check for Budget Files assigned to this user awaiting AA initiation
    if (item.type === 'BUDGET') {
      const bfRecord = budgetFiles.find((b: any) => Number(b.id) === Number(item.id));
      if (bfRecord && Number(bfRecord.allocated_initiator_id) === Number(user?.id)) {
        return true;
      }
    }

    return false;
  };

  const activeStageItemsList = selectedStage
    ? getStageItems(selectedStage).sort((a, b) => {
      const aReq = isActionRequiredForUser(a) ? 1 : 0;
      const bReq = isActionRequiredForUser(b) ? 1 : 0;
      return bReq - aReq;
    })
    : [];

  // Stores-only Received Orders: purchase indents currently routed to this Stores authority/DA
  const isStoresUser =
    isRole('verifier_sp', 'verifier_da') ||
    ['superintendent', 'consultant_sp', 'assistant_registrar', 'deputy_registrar', 'dealing_assistant'].includes(
      user?.role?.value || ''
    );
  const receivedOrdersMap = new Map<number, PurchaseRequest>();
  if (isStoresUser) {
    scopedPRs.forEach((pr: PurchaseRequest) => {
      if (
        !['completed', 'rejected', 'cancelled', 'rolled_over', 'budget_file_allocation', 'po_issued'].includes(pr.current_status) &&
        isStoresRoutedStep(pr.flow) &&
        isFlowRoutedToCurrentUser(pr)
      ) {
        if (!receivedOrdersMap.has(pr.id)) {
          receivedOrdersMap.set(pr.id, pr);
        }
      }
    });
  }
  const receivedOrders = Array.from(receivedOrdersMap.values());

  return (
    <div className="space-y-6">
      {/* Welcome Banner */}
      <div className="bg-white p-6 border border-slate-200 rounded-xl shadow-sm flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
        <div>
          <h1 className="text-xl font-bold text-[#1a3a6b]">Workflow Dashboard</h1>
          <p className="text-sm text-slate-650 font-semibold mt-1">
            Welcome back, {user?.name}
          </p>
          <p className="text-xs text-slate-400 font-medium mt-0.5">
            Designation: {user?.designation} | Department: {user?.department?.name || 'Central Office'}
          </p>
        </div>
        <div className="flex gap-2">
          {isRole('faculty') && (
            <Link
              to="/pr/create"
              className="inline-flex items-center justify-center gap-2 bg-[#1a3a6b] hover:bg-[#244b8f] text-white font-bold px-4 py-2 rounded-lg text-xs shadow-sm hover:shadow transition"
            >
              <Plus size={14} />
              Initiate Purchase Indent
            </Link>
          )}
          {isRole('hod', 'dean_approver', 'admin') && (
            <Link
              to="/budget"
              className="inline-flex items-center justify-center gap-2 bg-slate-100 hover:bg-slate-200 border border-slate-200 text-slate-700 font-bold px-4 py-2 rounded-lg text-xs shadow-sm transition"
            >
              <Wallet size={14} />
              Manage Budgets
            </Link>
          )}
        </div>
      </div>

      {/* Stores-only Received Orders */}
      {!selectedStage && <DashboardNotificationsPanel />}
      {isStoresUser && !selectedStage && (
        <div className="bg-white border border-slate-200 rounded-xl shadow-sm text-left overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 bg-slate-50/80 flex items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-bold text-slate-800 uppercase tracking-wider">Received Orders</h3>
              <p className="text-xs text-slate-500 font-medium mt-0.5">
                Purchase indents currently routed to Stores &amp; Purchase.
              </p>
            </div>
            <span className="text-[10px] text-slate-600 font-bold bg-slate-200/70 px-2.5 py-1 rounded-full whitespace-nowrap">
              {receivedOrders.length} {receivedOrders.length === 1 ? 'Order' : 'Orders'}
            </span>
          </div>

          {receivedOrders.length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-500 font-medium">
              No purchase indents currently routed to your Stores queue.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50/50 text-[10px] font-extrabold text-slate-500 uppercase tracking-wider">
                    <th className="py-2.5 px-3">PR ID / ICR Number</th>
                    <th className="py-2.5 px-3">Department</th>
                    <th className="py-2.5 px-3">Amount</th>
                    <th className="py-2.5 px-3">Phase, Step &amp; Authority</th>
                    <th className="py-2.5 px-3">Assigned DA / Pending With</th>
                    <th className="py-2.5 px-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-xs">
                  {receivedOrders.map((pr: PurchaseRequest) => {
                    const isPendingMyAction = isFlowRoutedToCurrentUser(pr);
                    const latestAssignment = getLatestAssignment(pr);

                    return (
                      <tr
                        key={pr.id}
                        className={isPendingMyAction ? 'bg-rose-50/40 hover:bg-rose-50/70 transition-colors' : 'hover:bg-slate-50/80 transition-colors'}
                      >
                        <td className="py-2.5 px-3 font-bold text-slate-800">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span>{pr.icr_number || `#PR-${pr.id}`}</span>
                            {isPendingMyAction && (
                              <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[9px] font-extrabold uppercase tracking-wider bg-rose-100 text-rose-700 border border-rose-200">
                                Pending My Action
                              </span>
                            )}
                          </div>
                          <div className="text-[10px] text-slate-400 font-mono mt-0.5">PR #{pr.id}</div>
                        </td>
                        <td className="py-2.5 px-3 text-slate-600 font-medium">
                          {pr.initiator?.department?.name || 'Central Office'}
                        </td>
                        <td className="py-2.5 px-3 font-bold text-slate-800 whitespace-nowrap">
                          {formatCurrency(pr.amount)}
                        </td>
                        <td className="py-2.5 px-3 text-slate-700 font-medium">
                          <div>
                            {pr.flow?.phase_name || pr.current_status}
                            {pr.flow?.step_order ? ` (Step ${pr.flow.step_order})` : ''}
                          </div>
                          <div className="text-[10px] text-slate-400 font-mono mt-0.5">
                            {pr.flow?.expected_role_value || pr.flow?.expected_group || '-'}
                            {pr.flow?.expected_role_id ? ` · Role #${pr.flow.expected_role_id}` : ''}
                            {pr.flow?.expected_group ? ` · ${pr.flow.expected_group}` : ''}
                            {pr.flow?.expected_user_id ? ` · User #${pr.flow.expected_user_id}` : ''}
                          </div>
                        </td>
                        <td className="py-2.5 px-3 text-slate-600">
                          <div className="font-semibold text-slate-700">
                            {pr.flow?.expected_user_name || pr.flow?.expected_role_name || 'Stores & Purchase'}
                          </div>
                          <div className="text-[10px] mt-0.5">
                            {latestAssignment?.assigned_da_name ? (
                              <span className="inline-flex items-center px-1.5 py-0.2 rounded bg-indigo-50 text-indigo-700 border border-indigo-200 font-semibold">
                                DA: {latestAssignment.assigned_da_name}
                              </span>
                            ) : (
                              <span className="text-slate-400 italic">DA: Unassigned</span>
                            )}
                          </div>
                        </td>
                        <td className="py-2.5 px-3 text-right whitespace-nowrap">
                          <Link
                            to={`/pr/${pr.id}`}
                            className="inline-flex items-center gap-1 text-xs font-bold text-[#1a3a6b] hover:text-[#12294d] hover:underline"
                          >
                            Open Request
                            <ChevronRight size={14} />
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {!selectedStage ? (
        <div className="space-y-4 text-left">
          <div>
            <h3 className="text-sm font-bold text-slate-800 uppercase tracking-wider">Procurement Lifecycle Tracking</h3>
            <p className="text-xs text-slate-500 font-medium mt-0.5">Click on a stage card to view the work queue of active requests in that phase.</p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
            {LIFECYCLE_STAGES.map((stage) => {
              const stageItems = getStageItems(stage.key);
              const totalCount = stageItems.length;

              // Determine status and pending counts
              const pendingUserItems = stageItems.filter(isActionRequiredForUser);
              const pendingUserCount = pendingUserItems.length;

              // Under review items are items in progress that are not requiring current user action
              const underReviewCount = stageItems.filter(item => {
                if (isActionRequiredForUser(item)) return false;
                if (item.status === 'COMPLETED' || item.status === 'REJECTED' || item.status === 'CANCELLED' || item.status === 'GOOD') return false;
                return true;
              }).length;

              let textColor = 'text-emerald-600';
              let statusText = 'No Action Required';
              let borderStyle = 'border-slate-200';

              if (pendingUserCount > 0) {
                textColor = 'text-rose-600';
                statusText = `${pendingUserCount} Pending for Approval`;
                borderStyle = 'border-rose-350 ring-1 ring-rose-50/50';
              } else if (underReviewCount > 0) {
                textColor = 'text-amber-600';
                statusText = `${underReviewCount} Under Review`;
                borderStyle = 'border-slate-250';
              }

              return (
                <button
                  key={stage.key}
                  onClick={() => setSelectedStage(stage.key)}
                  className={`flex flex-col text-left p-5 bg-white border rounded-xl shadow-sm transition-all focus:outline-none min-h-[140px] hover:border-slate-350 hover:shadow ${borderStyle}`}
                >
                  <div className="flex justify-between items-start w-full gap-2">
                    <h4 className="text-xs font-extrabold text-slate-800 tracking-tight uppercase">{stage.label}</h4>
                    <span className="text-[10px] text-slate-500 font-bold bg-slate-100 px-2.5 py-0.5 rounded-full whitespace-nowrap">
                      {totalCount} {totalCount === 1 ? 'Record' : 'Records'}
                    </span>
                  </div>

                  <p className="text-xs text-slate-400 font-medium mt-1.5 flex-grow line-clamp-2">
                    {stage.desc}
                  </p>

                  <div className={`w-full mt-4 pt-2.5 border-t border-slate-100 flex items-center`}>
                    <span className={`text-[10px] font-extrabold tracking-wider uppercase ${textColor}`}>
                      {statusText}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      ) : (
        /* Stage-Wise Work Queue Table */
        <div className="bg-white border border-slate-200 rounded-xl shadow-sm text-left overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 bg-slate-50/80 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-center gap-4">
              <button
                onClick={() => setSelectedStage(null)}
                className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-600 hover:text-[#1a3a6b] bg-slate-100 hover:bg-slate-200/80 px-3 py-1.5 rounded-lg border border-slate-200 shadow-sm transition"
              >
                ← Back to Dashboard
              </button>
              <div>
                <span className="text-[10px] font-bold text-slate-400 uppercase tracking-widest block">Active Work Queue</span>
                <h3 className="text-xs font-extrabold text-slate-800 uppercase mt-0.5">
                  Stage: {LIFECYCLE_STAGES.find(s => s.key === selectedStage)?.label} ({activeStageItemsList.length} Item(s))
                </h3>
              </div>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead>
                <tr className="text-[10px] text-slate-450 border-b border-slate-200 bg-slate-50/30 uppercase tracking-wider font-bold">
                  <th className="px-5 py-3.5">Reference No</th>
                  <th className="px-5 py-3.5">Department</th>
                  <th className="px-5 py-3.5">Description</th>
                  <th className="px-5 py-3.5">Amount</th>
                  <th className="px-5 py-3.5">Pending With User/Role</th>
                  <th className="px-5 py-3.5">Pending Since</th>
                  <th className="px-5 py-3.5">Status</th>
                  <th className="px-5 py-3.5 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {activeStageItemsList.map((item) => {
                  const requiresAction = isActionRequiredForUser(item);
                  return (
                    <tr
                      key={`${item.type}-${item.id}`}
                      className={`transition-colors ${requiresAction
                        ? 'bg-rose-50/25 hover:bg-rose-50/40 border-l-2 border-l-rose-500'
                        : 'hover:bg-slate-50/50'
                        }`}
                    >
                      <td className="px-5 py-4 font-bold text-slate-800">
                        <span className="font-mono text-slate-700 bg-slate-100 px-2 py-0.5 rounded border border-slate-200 text-[10px] font-bold mr-1.5">
                          {item.type}
                        </span>
                        {item.number}
                      </td>
                      <td className="px-5 py-4 text-slate-600 font-semibold">{item.department}</td>
                      <td className="px-5 py-4 text-slate-700 font-medium max-w-xs truncate" title={item.description}>{item.description}</td>
                      <td className="px-5 py-4 font-bold text-slate-700 font-mono">{formatCurrency(item.amount)}</td>
                      <td className="px-5 py-4 text-slate-550 font-semibold">{item.pendingWith}</td>
                      <td className="px-5 py-4 text-slate-500 font-mono font-medium">{item.pendingSince}</td>
                      <td className="px-5 py-4">
                        <span className={`font-bold text-[9px] px-2 py-0.5 rounded border uppercase tracking-wider ${requiresAction
                          ? 'bg-rose-100 text-rose-800 border-rose-200'
                          : 'bg-slate-100 text-slate-700 border-slate-200'
                          }`}>
                          {requiresAction ? 'Pending for Approval' : formatStatusLabel(item.status)}
                        </span>
                      </td>
                      <td className="px-5 py-4 text-right">
                        <div className="flex items-center justify-end gap-3">
                          {item.type === 'AA' && item.status === 'AWAITING INDENT' && (
                            <Link
                              to={`/administrative-approvals/${item.id}`}
                              className="text-slate-500 hover:text-slate-700 font-semibold hover:underline flex items-center gap-0.5"
                            >
                              View Request <ChevronRight size={13} />
                            </Link>
                          )}
                          <Link
                            to={item.link}
                            className={`inline-flex items-center gap-1 font-extrabold hover:underline ${requiresAction ? 'text-rose-600 hover:text-rose-700' : 'text-[#1a3a6b] hover:text-[#244b8f]'
                              }`}
                          >
                            {item.type === 'AA' && item.status === 'AWAITING INDENT' ? 'Initiate Indent' : requiresAction ? 'Take Action' : 'View Request'} <ChevronRight size={13} />
                          </Link>
                        </div>
                      </td>
                    </tr>
                  );
                })}
                {activeStageItemsList.length === 0 && (
                  <tr>
                    <td colSpan={8} className="px-5 py-10 text-center text-slate-400 font-medium italic">
                      No active requests in this procurement stage.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
