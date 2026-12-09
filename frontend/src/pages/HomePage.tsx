import React from 'react';
import { Link } from 'react-router-dom';
import {
  ShieldCheck,
  ClipboardList,
  Wallet,
  FileText,
  Truck,
  Box,
  ArrowRight,
} from 'lucide-react';

const ABOUT_CARDS = [
  {
    title: 'Procurement Management',
    description:
      'Handles purchase indents through approved modes including Direct Purchase, GeM, LPC, and CPPP, ensuring policy compliance at every stage.',
  },
  {
    title: 'Budget & Financial Control',
    description:
      'Tracks budget heads, commitments, sanctions, and expenditures to support transparent financial planning and utilization.',
  },
  {
    title: 'Inventory & Asset Tracking',
    description:
      'Maintains delivery records, GRN processing, and asset registration with unique identification for institute-owned resources.',
  },
  {
    title: 'Approval Workflow Governance',
    description:
      'Coordinates role-based approvals across departments and administration to ensure timely and accountable decision-making.',
  },
];

const WORKFLOW_STEPS = [
  'Administrative Approval',
  'Tendering / Procurement Mode',
  'Technical Evaluation',
  'Financial Sanction',
  'Purchase Order',
  'GRN / Delivery',
  'Bill Passing & Payment',
];

const QUICK_ACCESS_CARDS = [
  {
    title: 'Purchase Indents',
    description: 'Create and track purchase requests end-to-end.',
    href: '/pr',
    icon: FileText,
  },
  {
    title: 'Budget',
    description: 'Manage allocations, commitments, and utilization.',
    href: '/budget',
    icon: Wallet,
  },
  {
    title: 'Deliveries',
    description: 'Record receipts, GRN, and delivery status.',
    href: '/inventory/deliveries',
    icon: Truck,
  },
  {
    title: 'Assets',
    description: 'Maintain asset registry and inventory records.',
    href: '/assets',
    icon: Box,
  },
];

export const HomePage: React.FC = () => {
  return (
    <div className="space-y-6 text-left">
      {/* Hero Section */}
      <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-6 lg:p-8">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-center">
          <div className="lg:col-span-7 flex flex-col sm:flex-row items-start gap-5">
            <img
              src="/NITLOGO.png"
              alt="NIT Tiruchirappalli Logo"
              className="w-20 h-20 object-contain shrink-0"
            />
            <div>
              <p className="text-[11px] font-bold tracking-widest uppercase text-slate-500">
                NATIONAL INSTITUTE OF TECHNOLOGY, TIRUCHIRAPPALLI
              </p>
              <h1 className="text-2xl sm:text-3xl font-extrabold text-[#1a3a6b] tracking-tight mt-1 leading-tight">
                STORES AND PURCHASE MANAGEMENT
              </h1>
              <p className="text-sm text-slate-600 mt-3 leading-relaxed">
                The Stores and Purchase section manages the institute&apos;s procurement lifecycle with
                transparency, accountability, and compliance. From indent creation to payment closure,
                every stage is tracked through a structured digital workflow aligned with institutional
                procurement rules.
              </p>
            </div>
          </div>

          <div className="lg:col-span-5 bg-slate-50/80 border border-slate-200 rounded-xl p-5">
            <h2 className="text-xs font-extrabold uppercase tracking-wider text-slate-700 mb-3">
              AT A GLANCE
            </h2>
            <ul className="space-y-3 text-xs text-slate-600 font-medium">
              <li className="flex items-start gap-2.5">
                <ShieldCheck size={16} className="text-slate-600 shrink-0 mt-0.5" />
                <span>Rule-based approvals and audit-ready records</span>
              </li>
              <li className="flex items-start gap-2.5">
                <ClipboardList size={16} className="text-slate-600 shrink-0 mt-0.5" />
                <span>End-to-end tracking from request to payment</span>
              </li>
              <li className="flex items-start gap-2.5">
                <Wallet size={16} className="text-slate-600 shrink-0 mt-0.5" />
                <span>Budget visibility across allocation and utilization</span>
              </li>
            </ul>
          </div>
        </div>
      </div>

      {/* About Stores & Purchase */}
      <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-6">
        <div className="mb-4">
          <h2 className="text-base font-bold text-[#1a3a6b]">About Stores &amp; Purchase</h2>
          <p className="text-xs text-slate-500 mt-0.5">Core responsibilities and services</p>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {ABOUT_CARDS.map((card) => (
            <div
              key={card.title}
              className="bg-slate-50/70 border border-slate-200/80 rounded-xl p-4"
            >
              <h3 className="text-sm font-bold text-slate-800">{card.title}</h3>
              <p className="text-xs text-slate-600 mt-1.5 leading-relaxed">{card.description}</p>
            </div>
          ))}
        </div>
      </div>

      {/* Procurement Workflow */}
      <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-6">
        <div className="mb-4">
          <h2 className="text-base font-bold text-[#1a3a6b]">Procurement Workflow</h2>
          <p className="text-xs text-slate-500 mt-0.5">Standard process flow</p>
        </div>
        <div className="divide-y divide-slate-100">
          {WORKFLOW_STEPS.map((step, index) => (
            <div key={step} className="py-3 flex items-center gap-3.5">
              <span className="w-6 h-6 rounded-full bg-[#1a3a6b] text-white text-xs font-bold flex items-center justify-center shrink-0">
                {index + 1}
              </span>
              <span className="text-xs sm:text-sm font-medium text-slate-700">{step}</span>
            </div>
          ))}
        </div>
      </div>

      {/* Quick Access */}
      <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-6">
        <div className="flex items-center justify-between gap-4 mb-4">
          <div>
            <h2 className="text-base font-bold text-[#1a3a6b]">Quick Access</h2>
            <p className="text-xs text-slate-500 mt-0.5">Navigate to key modules</p>
          </div>
          <Link
            to="/dashboard"
            className="inline-flex items-center gap-1.5 text-xs font-bold text-[#1a3a6b] hover:text-[#12294d] hover:underline"
          >
            Open Dashboard
            <ArrowRight size={14} />
          </Link>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {QUICK_ACCESS_CARDS.map((card) => {
            const Icon = card.icon;
            return (
              <Link
                key={card.title}
                to={card.href}
                className="group bg-slate-50/70 hover:bg-slate-100/80 border border-slate-200/80 rounded-xl p-4 transition-colors block"
              >
                <div className="w-8 h-8 rounded-lg bg-blue-50 border border-blue-100 flex items-center justify-center text-[#1a3a6b] mb-3">
                  <Icon size={16} />
                </div>
                <h3 className="text-sm font-bold text-slate-800">{card.title}</h3>
                <p className="text-xs text-slate-500 mt-1">{card.description}</p>
                <span className="inline-flex items-center gap-1 text-xs font-bold text-[#1a3a6b] mt-3 group-hover:underline">
                  Open
                  <ArrowRight size={13} />
                </span>
              </Link>
            );
          })}
        </div>
      </div>
    </div>
  );
};
