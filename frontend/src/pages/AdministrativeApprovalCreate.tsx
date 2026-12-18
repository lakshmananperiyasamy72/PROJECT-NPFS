import React, { useState, useMemo, useEffect, useRef } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import toast from 'react-hot-toast';
import { ArrowLeft, Loader2, Info } from 'lucide-react';
import { budgetApi, aaApi } from '../services/api';
import { formatCurrency } from '../utils/format';
import { useAuth } from '../context/AuthContext';

const numberToWordsINR = (num: number): string => {
  const a = ['', 'one ', 'two ', 'three ', 'four ', 'five ', 'six ', 'seven ', 'eight ', 'nine ', 'ten ', 'eleven ', 'twelve ', 'thirteen ', 'fourteen ', 'fifteen ', 'sixteen ', 'seventeen ', 'eighteen ', 'nineteen '];
  const b = ['', '', 'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety'];
  const numToWords = (n: number): string => {
    if (n < 20) return a[n];
    const d = n % 10;
    return b[Math.floor(n / 10)] + (d ? '-' + a[d] : '');
  };
  const convert = (n: number): string => {
    if (n === 0) return 'zero';
    let s = '';
    const cr = Math.floor(n / 10000000); n %= 10000000;
    if (cr > 0) s += numToWords(cr) + ' crore ';
    const lk = Math.floor(n / 100000); n %= 100000;
    if (lk > 0) s += numToWords(lk) + ' lakh ';
    const th = Math.floor(n / 1000); n %= 1000;
    if (th > 0) s += numToWords(th) + ' thousand ';
    const hu = Math.floor(n / 100); n %= 100;
    if (hu > 0) s += numToWords(hu) + ' hundred ';
    if (n > 0) { if (s) s += 'and '; s += numToWords(n) + ' '; }
    return s.trim();
  };
  const intPart = Math.floor(num);
  const dec = Math.round((num - intPart) * 100);
  let result = convert(intPart) + ' rupees';
  if (dec > 0) result += ' and ' + convert(dec) + ' paise';
  return result.replace(/\s+/g, ' ').trim() + ' only';
};

export const AdministrativeApprovalCreatePage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const queryBudgetId = searchParams.get('budget_id');
  const queryDraftId = searchParams.get('draft_id');
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const [submitting, setSubmitting] = useState(false);
  const [draftId, setDraftId] = useState<number | undefined>(queryDraftId ? Number(queryDraftId) : undefined);
  const [draftHydrated, setDraftHydrated] = useState(false);

  // Form states
  const [selectedBudgetId, setSelectedBudgetId] = useState<number | ''>(
    queryBudgetId ? Number(queryBudgetId) : ''
  );

  useEffect(() => {
    if (queryBudgetId) {
      setSelectedBudgetId(Number(queryBudgetId));
    }
  }, [queryBudgetId]);
  interface ItemDetail {
    id: string;
    description: string;
    qty: number;
    unitCost: number;
    gstRate: number;
  }

  const [itemsList, setItemsList] = useState<ItemDetail[]>([
    { id: Date.now().toString(), description: '', qty: 1, unitCost: 0, gstRate: 0 }
  ]);
  const [modeOfProcurement, setModeOfProcurement] = useState('GeM');
  const [justification, setJustification] = useState('');
  const [laboratoryOffice, setLaboratoryOffice] = useState('');
  const [natureOfItem, setNatureOfItem] = useState<'Goods' | 'Services' | ''>('');
const BASIS_OPTIONS = ['Budgetary Quote', 'Previous Purchase', 'Market Survey', 'Others'] as const;

const parseBasisList = (raw: string | string[] | null | undefined): string[] => {
  if (!raw) return [];
  const tokens = Array.isArray(raw)
    ? raw.map((item) => String(item).trim())
    : String(raw).split(',').map((item) => item.trim());
  return BASIS_OPTIONS.filter((opt) => tokens.includes(opt));
};

  const [basisOfEstimation, setBasisOfEstimation] = useState<string[]>([]);
  const [estimatedAmount, setEstimatedAmount] = useState('');
  const [bogResolutionNumber, setBogResolutionNumber] = useState('');
  const [fcResolutionNumber, setFcResolutionNumber] = useState('');
  const [stockEntryDetails, setStockEntryDetails] = useState('');
  const [formDetails, setFormDetails] = useState<Record<string, any>>({});
  const [attachmentFile, setAttachmentFile] = useState<File | null>(null);

  // Compliance states
  const [itemCategory, setItemCategory] = useState<'Assets' | 'Consumables'>('Assets');
  const [stockAvailable, setStockAvailable] = useState<'Yes' | 'No'>('No');
  const [presentStock, setPresentStock] = useState('');
  const [prevFileNo, setPrevFileNo] = useState('');
  const [justificationProcurement, setJustificationProcurement] = useState('');
  
  // Files
  const [basisOfEstimationFile, setBasisOfEstimationFile] = useState<File | null>(null);
  const [basisError, setBasisError] = useState<string>('');
  const [basisFileError, setBasisFileError] = useState<string>('');
  const basisSelectRef = useRef<HTMLDivElement | null>(null);
  const basisFileRef = useRef<HTMLInputElement | null>(null);
  const [existingDocuments, setExistingDocuments] = useState<Record<string, boolean>>({});
  const [gemNonAvailabilityFile, setGemNonAvailabilityFile] = useState<File | null>(null);
  const [authorityApprovalFile, setAuthorityApprovalFile] = useState<File | null>(null);
  const [pacDeptCertFile, setPacDeptCertFile] = useState<File | null>(null);
  const [pacVendorCertFile, setPacVendorCertFile] = useState<File | null>(null);

  // Declarations (NIT-style)
  const [declEligibility, setDeclEligibility] = useState(false);
  const [declDemandDivision, setDeclDemandDivision] = useState(false);

  // Sub-procurement method: applies to modes that can be done via GeM, outside GeM, or via CPPP
  const [subProcurementMethod, setSubProcurementMethod] = useState<'gem' | 'outside_gem' | 'cppp'>('outside_gem');

  // Fetch PI budget allocations
  const { data: budgetFiles = [], isLoading: loadingBudgets } = useQuery({
    queryKey: ['pi-budget-files'],
    queryFn: () => budgetApi.files().then((r) => r.data),
    refetchOnMount: 'always',
  });
  const { data: draftResponse } = useQuery({
    queryKey: ['aa-draft', queryDraftId],
    queryFn: () => aaApi.get(Number(queryDraftId)).then(r => r.data),
    enabled: !!queryDraftId,
  });
  const draftData = draftResponse;

  useEffect(() => {
    if (!selectedBudgetId && !queryDraftId && budgetFiles.length > 0) {
      setSelectedBudgetId(budgetFiles[0].id);
    }
  }, [budgetFiles, selectedBudgetId, queryDraftId]);

  const selectedBudget = useMemo(() => {
    return budgetFiles.find((f: any) => f.id === selectedBudgetId);
  }, [budgetFiles, selectedBudgetId]);

  // Sync initial item from selected budget file
  useEffect(() => {
    if (selectedBudget && itemsList.length === 1 && !itemsList[0].description) {
      setItemsList([{
        id: Date.now().toString(),
        description: selectedBudget.item_name || '',
        qty: selectedBudget.quantity || 1,
        unitCost: selectedBudget.unit_cost || 0,
        gstRate: 0
      }]);
    }
  }, [selectedBudget]);

  useEffect(() => {
    if (!draftData || draftHydrated) return;
    setSelectedBudgetId(draftData.budget_file_id || '');
    setDraftId(draftData.id);
    setLaboratoryOffice(draftData.laboratory_office || draftData.form_details?.laboratory_office || '');
    setNatureOfItem(draftData.nature_of_item || '');
    setBasisOfEstimation(parseBasisList(draftData.basis_of_estimation));
    setEstimatedAmount(draftData.estimated_amount != null ? String(draftData.estimated_amount) : '');
    setBogResolutionNumber(draftData.bog_resolution_number || '');
    setFcResolutionNumber(draftData.fc_resolution_number || '');
    setFormDetails(draftData.form_details || {});
    setModeOfProcurement(draftData.mode_of_procurement || 'GeM');
    setJustification(draftData.justification === 'Draft' ? '' : draftData.justification || '');
    setItemCategory(draftData.item_category || 'Assets');
    setStockAvailable(draftData.stock_availability || 'No');
    setPresentStock(draftData.present_stock || '');
    setPrevFileNo(draftData.prev_file_no || '');
    setJustificationProcurement(draftData.justification_procurement || '');
    setStockEntryDetails(draftData.form_details?.stock_entry_details || '');
    setExistingDocuments({
      basis_of_estimation: !!draftData.basis_of_estimation_path,
      gem_non_availability: !!draftData.gem_non_availability_path,
      authority_approval: !!draftData.authority_approval_path,
      pac_dept_cert: !!draftData.pac_dept_cert_path,
      pac_vendor_cert: !!draftData.pac_vendor_cert_path,
    });
    if (draftData.items?.length) setItemsList(draftData.items.map((item: any, index: number) => ({
      id: `${draftData.id}-${index}`, description: item.description || '', qty: Number(item.quantity || 1), unitCost: Number(item.unit_cost || 0), gstRate: Number(item.gst_rate || 0),
    })));
    setDraftHydrated(true);
  }, [draftData, draftHydrated]);

  // System Calculations
  const calculatedValues = useMemo(() => {
    let baseCost = 0;
    let gstAmount = 0;
    itemsList.forEach(item => {
      const itemBase = Math.round(item.qty * item.unitCost * 100) / 100;
      baseCost += itemBase;
      gstAmount += Math.round(itemBase * item.gstRate) / 100;
    });
    baseCost = Math.round(baseCost * 100) / 100;
    gstAmount = Math.round(gstAmount * 100) / 100;
    const totalCost = Math.round((baseCost + gstAmount) * 100) / 100;
    return { gstAmount, totalCost, baseCost };
  }, [itemsList]);

  useEffect(() => {
    if (!estimatedAmount || Number(estimatedAmount) === 0) setEstimatedAmount(calculatedValues.totalCost.toFixed(2));
  }, [calculatedValues.totalCost]);

  useEffect(() => {
    if (!basisOfEstimation.length) return;
    const updates: Record<string, string> = {};
    for (const basis of basisOfEstimation) {
      const estimateKey = basisFields[basis]?.find(label => label.includes('Estimated Amount Including GST'));
      if (estimateKey) {
        const key = `basis_${estimateKey.toLowerCase().replace(/[^a-z0-9]+/g, '_')}`;
        updates[key] = estimatedAmount || calculatedValues.totalCost.toFixed(2);
      }
    }
    if (Object.keys(updates).length > 0) {
      setFormDetails(current => ({ ...current, ...updates }));
    }
  }, [basisOfEstimation, calculatedValues.totalCost, estimatedAmount]);

  // Validate preconditions
  const availableBalance = useMemo(() => {
    if (!selectedBudget) return 0;
    return Number(selectedBudget.available_balance ?? selectedBudget.available_amount ?? 0);
  }, [selectedBudget]);

  const budgetIsSufficient = useMemo(() => {
    if (!selectedBudget) return true;
    return Math.round(calculatedValues.totalCost * 100) <= Math.round(availableBalance * 100);
  }, [selectedBudget, calculatedValues.totalCost, availableBalance]);

  // Modes that need a sub-method question (GeM / Outside GeM / CPPP)
  const SUB_METHOD_MODES = ['PAC', 'Limited Tender Enquiry', 'Nomination', 'Global Tender Enquiry', 'Direct Purchase (GFR 154)', 'Committee purchase (GFR 155)'];
  const needsSubMethod = SUB_METHOD_MODES.includes(modeOfProcurement);
  const isPureGem = modeOfProcurement === 'GeM';
  const basisFields: Record<string, string[]> = {
    'Budgetary Quote': [],
    'Previous Purchase': ['Previous File Number / Purchase Order Reference', 'Supplier Name', 'Previous Purchase Amount', 'Current Estimated Amount Including GST'],
    'Market Survey': ['Market Survey Reference', 'Estimated Amount Including GST'],
    Others: ['Specify Basis of Estimation', 'Reference Details', 'Estimated Amount Including GST'],
  };

  const sanitizeFormDetails = (details: Record<string, any>, selectedBases: string[]) => {
    const cleaned = { ...details };
    if (selectedBases.length === 1 && selectedBases[0] === 'Budgetary Quote') {
      delete cleaned.basis_quotation_reference_number;
      delete cleaned.basis_supplier_name;
      delete cleaned.basis_quoted_amount_including_gst;
    }
    return cleaned;
  };

  // Document requirement flags derived from (mode × sub_method)
  const showGemNonAvail = needsSubMethod
    ? subProcurementMethod === 'outside_gem'
    : !isPureGem; // CPPP standalone → true; GeM standalone → false

  const showAuthorityApproval = needsSubMethod
    ? (subProcurementMethod === 'cppp' ||
       (subProcurementMethod === 'outside_gem' && ['PAC', 'Nomination', 'Committee purchase (GFR 155)', 'Direct Purchase (GFR 154)', 'Global Tender Enquiry'].includes(modeOfProcurement)) ||
       (subProcurementMethod === 'gem' && ['PAC', 'Nomination'].includes(modeOfProcurement)))
    : ['PAC', 'Nomination', 'Committee purchase (GFR 155)', 'Direct Purchase (GFR 154)'].includes(modeOfProcurement);

  const showPacCerts = modeOfProcurement === 'PAC' && (!needsSubMethod || subProcurementMethod === 'outside_gem');

  const handleSaveDraft = async () => {
    if (!selectedBudgetId) { toast.error('Select a budget allocation before saving a draft.'); return; }
    setSubmitting(true);
    try {
      const draftPayload = {
        budget_file_id: selectedBudgetId,
        items: itemsList.map(i => ({ description: i.description, quantity: i.qty, unit_cost: i.unitCost, gst_rate: i.gstRate })),
        laboratory_office: laboratoryOffice,
        nature_of_item: natureOfItem,
        basis_of_estimation: basisOfEstimation.join(', '),
        nature_of_requirement: formDetails.nature_of_requirement || '',
        estimated_amount: Number(estimatedAmount || 0),
        bog_resolution_number: calculatedValues.totalCost > 6000000 ? (bogResolutionNumber || null) : null,
        fc_resolution_number: calculatedValues.totalCost > 6000000 ? (fcResolutionNumber || null) : null,
        form_details: { ...sanitizeFormDetails(formDetails, basisOfEstimation), laboratory_office: laboratoryOffice, stock_entry_details: stockEntryDetails },
        mode_of_procurement: modeOfProcurement,
        sub_procurement_method: needsSubMethod ? subProcurementMethod : null,
        justification,
        item_category: itemCategory,
        stock_availability: stockAvailable,
        present_stock: presentStock,
        prev_file_no: prevFileNo,
        justification_procurement: justificationProcurement,
      };
      const saved = await aaApi.saveDraft(draftPayload, draftId);
      setDraftId(saved.data.id);
      if (attachmentFile) await aaApi.uploadAttachment(saved.data.id, attachmentFile);
      if (basisOfEstimationFile) await aaApi.uploadAttachment(saved.data.id, basisOfEstimationFile, 'basis_of_estimation');
      if (gemNonAvailabilityFile) await aaApi.uploadAttachment(saved.data.id, gemNonAvailabilityFile, 'gem_non_availability');
      if (authorityApprovalFile) await aaApi.uploadAttachment(saved.data.id, authorityApprovalFile, 'authority_approval');
      if (pacDeptCertFile) await aaApi.uploadAttachment(saved.data.id, pacDeptCertFile, 'pac_dept_cert');
      if (pacVendorCertFile) await aaApi.uploadAttachment(saved.data.id, pacVendorCertFile, 'pac_vendor_cert');
      if (basisOfEstimationFile || gemNonAvailabilityFile || authorityApprovalFile || pacDeptCertFile || pacVendorCertFile) setExistingDocuments({
        basis_of_estimation: !!basisOfEstimationFile || existingDocuments.basis_of_estimation,
        gem_non_availability: !!gemNonAvailabilityFile || existingDocuments.gem_non_availability,
        authority_approval: !!authorityApprovalFile || existingDocuments.authority_approval,
        pac_dept_cert: !!pacDeptCertFile || existingDocuments.pac_dept_cert,
        pac_vendor_cert: !!pacVendorCertFile || existingDocuments.pac_vendor_cert,
      });
      if (!draftId) navigate(`/administrative-approvals/create?draft_id=${saved.data.id}`, { replace: true });
      toast.success('Draft saved.');
      queryClient.invalidateQueries({ queryKey: ['administrative-approvals'] });
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to save draft.');
    } finally { setSubmitting(false); }
  };

  const removeAttachment = async (docType: string) => {
    if (!draftId) return;
    try {
      await aaApi.removeAttachment(draftId, docType);
      setExistingDocuments({ ...existingDocuments, [docType]: false });
      toast.success('Supporting document removed from draft.');
    } catch (err: any) { toast.error(err.response?.data?.detail || 'Could not remove the supporting document.'); }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (!selectedBudgetId) {
      toast.error('Please select a Budget Allocation.');
      return;
    }
    if (itemsList.length === 0) {
      toast.error('At least one item is required.');
      return;
    }
    const hasInvalidItem = itemsList.some(i => !i.description.trim() || i.qty <= 0 || i.unitCost < 0 || i.gstRate < 0);
    if (hasInvalidItem) {
      toast.error('Please fill all item details correctly.');
      return;
    }
    if (!modeOfProcurement.trim()) {
      toast.error('Mode of Procurement is mandatory.');
      return;
    }
    if (!justification.trim()) {
      toast.error('Justification for Purchase is mandatory.');
      return;
    }

    // Compliance validation
    if (stockAvailable === 'Yes') {
      if (!presentStock.trim()) {
        toast.error('Present stock quantity is mandatory.');
        return;
      }
      if (!prevFileNo.trim()) {
        toast.error('Reference of previous file number is mandatory.');
        return;
      }
      if (!stockEntryDetails.trim()) {
        toast.error('Stock entry details are mandatory when stock is available.');
        return;
      }
      if (!justificationProcurement.trim()) {
        toast.error('Justification for present procurement is mandatory.');
        return;
      }
    }

    if (!laboratoryOffice.trim() || !natureOfItem) {
      toast.error('Laboratory/office and nature of item are required.');
      return;
    }
    if (calculatedValues.totalCost > 6000000 && (!bogResolutionNumber.trim() || !fcResolutionNumber.trim())) {
      toast.error('BoG and FC resolution numbers are required above Rs. 60,00,000.');
      return;
    }

    // Basis of Estimation validation (separate inline errors + focus)
    setBasisError('');
    setBasisFileError('');
    if (basisOfEstimation.length === 0) {
      const msg = 'Select at least one Estimation Basis.';
      setBasisError(msg);
      toast.error(msg);
      basisSelectRef.current?.focus();
      return;
    }
    for (const basis of basisOfEstimation) {
      const requiredBasisLabels = basisFields[basis] || [];
      for (const label of requiredBasisLabels) {
        const key = `basis_${label.toLowerCase().replace(/[^a-z0-9]+/g, '_')}`;
        const val = label.includes('Estimated Amount Including GST') ? estimatedAmount : formDetails[key];
        if (!String(val || '').trim()) {
          toast.error(`Please enter ${label} (${basis}).`);
          return;
        }
      }
    }
    if (!basisOfEstimationFile && !existingDocuments.basis_of_estimation) {
      const msg = 'Supporting document for Basis of Estimation must be attached.';
      setBasisFileError(msg);
      toast.error(msg);
      basisFileRef.current?.focus();
      return;
    }
    if (showGemNonAvail && !gemNonAvailabilityFile && !existingDocuments.gem_non_availability) {
      toast.error('GeM Non-Availability report is required for procurement outside GeM.');
      return;
    }
    if (showAuthorityApproval && !authorityApprovalFile && !existingDocuments.authority_approval) {
      toast.error(subProcurementMethod === 'cppp' ? 'CPPP NIT document must be attached.' : 'Basic approval from competent authority must be attached.');
      return;
    }
    if (showPacCerts) {
      if ((!pacDeptCertFile && !existingDocuments.pac_dept_cert) || (!pacVendorCertFile && !existingDocuments.pac_vendor_cert)) {
        toast.error('Both department and vendor PAC certificates must be attached.');
        return;
      }
    }

    // Declarations validation
    if (!declEligibility || !declDemandDivision) {
      toast.error('You must certify both compliance declarations before submitting.');
      return;
    }

    if (!budgetIsSufficient) {
      toast.error(`Estimated Total ${formatCurrency(calculatedValues.totalCost)} exceeds Available Budget Balance ${formatCurrency(availableBalance)}.`);
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        budget_file_id: selectedBudgetId as number,
        quantity: itemsList.reduce((acc, i) => acc + i.qty, 0),
        item_description: itemsList.map(i => `${i.description} (Qty: ${i.qty}, Cost: ${i.unitCost}, GST: ${i.gstRate}%)`).join('\n'),
        gst_rate: itemsList[0]?.gstRate || 18,
        total_cost: calculatedValues.totalCost,
        gst_amount: calculatedValues.gstAmount,
        estimated_amount: Number(estimatedAmount),
        items: itemsList.map(i => ({ description: i.description, quantity: i.qty, unit_cost: i.unitCost, gst_rate: i.gstRate })),
        laboratory_office: laboratoryOffice,
        nature_of_item: natureOfItem,
        basis_of_estimation: basisOfEstimation.join(', '),
        nature_of_requirement: formDetails.nature_of_requirement || '',
        bog_resolution_number: bogResolutionNumber || null,
        fc_resolution_number: fcResolutionNumber || null,
        form_details: { ...sanitizeFormDetails(formDetails, basisOfEstimation), laboratory_office: laboratoryOffice, stock_entry_details: stockAvailable === 'Yes' ? stockEntryDetails : '' },
        mode_of_procurement: modeOfProcurement,
        sub_procurement_method: needsSubMethod ? subProcurementMethod : null,
        justification,
        item_category: itemCategory,
        stock_availability: stockAvailable,
        present_stock: stockAvailable === 'Yes' ? presentStock : null,
        prev_file_no: stockAvailable === 'Yes' ? prevFileNo : null,
        justification_procurement: stockAvailable === 'Yes' ? justificationProcurement : null,
        generic_specification_declaration: declEligibility && declDemandDivision,
      };
      const draftResponse = await aaApi.saveDraft(payload, draftId);
      const activeDraftId = draftResponse.data.id;
      setDraftId(activeDraftId);
      if (attachmentFile) await aaApi.uploadAttachment(activeDraftId, attachmentFile);
      if (basisOfEstimationFile) await aaApi.uploadAttachment(activeDraftId, basisOfEstimationFile, 'basis_of_estimation');
      if (gemNonAvailabilityFile) await aaApi.uploadAttachment(activeDraftId, gemNonAvailabilityFile, 'gem_non_availability');
      if (authorityApprovalFile) await aaApi.uploadAttachment(activeDraftId, authorityApprovalFile, 'authority_approval');
      if (pacDeptCertFile) await aaApi.uploadAttachment(activeDraftId, pacDeptCertFile, 'pac_dept_cert');
      if (pacVendorCertFile) await aaApi.uploadAttachment(activeDraftId, pacVendorCertFile, 'pac_vendor_cert');
      setExistingDocuments({ basis_of_estimation: true, gem_non_availability: !!gemNonAvailabilityFile || existingDocuments.gem_non_availability, authority_approval: !!authorityApprovalFile || existingDocuments.authority_approval, pac_dept_cert: !!pacDeptCertFile || existingDocuments.pac_dept_cert, pac_vendor_cert: !!pacVendorCertFile || existingDocuments.pac_vendor_cert });
      if (!draftId) navigate(`/administrative-approvals/create?draft_id=${activeDraftId}`, { replace: true });
      await aaApi.create({ ...payload, draft_id: activeDraftId });
      toast.success('Administrative Approval request submitted successfully.');
      queryClient.invalidateQueries({ queryKey: ['administrative-approvals'] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-aas'] });
      queryClient.invalidateQueries({ queryKey: ['pi-budget-files'] });
      navigate('/administrative-approvals');
    } catch (err: any) {
      const detail = err.response?.data?.detail;
      toast.error(detail || 'Failed to submit request.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div className="flex items-center gap-3">
        <button
          onClick={() => navigate('/administrative-approvals')}
          className="p-1.5 hover:bg-slate-100 rounded-lg text-slate-600 transition-colors"
        >
          <ArrowLeft size={20} />
        </button>
        <div>
          <h1 className="text-2xl font-bold text-slate-800">Administrative and Committee Approval for the Purchase Indent</h1>
          <p className="text-slate-500 text-sm">Create a preliminary approval request for procurement.</p>
        </div>
      </div>

      <form onSubmit={handleSubmit} noValidate className="space-y-6">
        {loadingBudgets && !selectedBudget && (
          <div className="card p-6 bg-white shadow rounded-lg border border-slate-200 text-slate-500 text-sm flex items-center gap-2">
            <Loader2 size={16} className="animate-spin" /> Loading your budget allocations...
          </div>
        )}

        {selectedBudget && (
          <>
            {/* Warnings/Checks */}
            {!budgetIsSufficient && (
              <div className="flex items-start gap-3 bg-rose-50 border border-rose-300 rounded-lg p-4 text-sm text-rose-800">
                <Info size={18} className="text-rose-500 shrink-0 mt-0.5" />
                <div>
                  <p className="font-bold">Insufficient Budget Balance</p>
                  <p className="text-xs text-rose-700 mt-1">
                    Estimated Total {formatCurrency(calculatedValues.totalCost)} exceeds the Available Budget Balance {formatCurrency(availableBalance)}. Please review your budget allocations.
                  </p>
                </div>
              </div>
            )}

            {/* Section 1 - Budget Information (Traditional bordered table) */}
            <div style={{ background: '#fff', border: '1px solid #888', padding: '14px 16px', fontFamily: 'Times New Roman, Times, serif' }}>
              <div style={{ fontWeight: 'bold', fontSize: '13px', textTransform: 'uppercase', letterSpacing: '0.5px', borderBottom: '1px solid #000', paddingBottom: '5px', marginBottom: '8px', color: '#000' }}>
                Section 1 – Budget Information (Retrieved)
              </div>
              <div style={{ fontSize: '12.5px', fontWeight: 'bold', marginBottom: '6px', color: '#000' }}>
                File No: <span style={{ fontWeight: 'normal' }}>{selectedBudget.file_no || '—'}</span>
              </div>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '12.5px', color: '#000' }}>
                <tbody>
                  <tr>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', width: '38%', background: '#f7f7f7' }}>Name of the Department</td>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', width: '62%' }}>{selectedBudget.department || '—'}</td>
                  </tr>
                  <tr>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', background: '#f7f7f7', verticalAlign: 'top' }}>Details of the Purchase Indentor</td>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', lineHeight: '1.5' }}>
                      <div>Employee ID: {formDetails.employee_id || '—'}</div>
                      <div>Name: {selectedBudget.allocated_initiator?.name || user?.name || '—'}</div>
                      <div>Designation: {user?.designation || '—'}</div>
                      <div>Contact: {formDetails.contact_number || '—'} &nbsp;&nbsp;&nbsp;&nbsp; Email: {user?.email || '—'}</div>
                    </td>
                  </tr>
                  <tr>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', background: '#f7f7f7' }}>Name of the laboratory/office for which they intended good/services required</td>
                    <td style={{ border: '1px solid #000', padding: '5px 8px' }}>{laboratoryOffice || '—'}</td>
                  </tr>
                  <tr>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', background: '#f7f7f7', verticalAlign: 'top' }}>Source of fund</td>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', lineHeight: '1.5' }}>
                      <div>{selectedBudget.source_of_fund || '—'}</div>
                      {selectedBudget.project_code && <div>Project code: {selectedBudget.project_code}</div>}
                    </td>
                  </tr>
                  <tr>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', background: '#f7f7f7' }}>Allocated Budget</td>
                    <td style={{ border: '1px solid #000', padding: '5px 8px' }}>{formatCurrency(selectedBudget.total_allocation)}</td>
                  </tr>
                  <tr>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', background: '#f7f7f7' }}>Available Balance</td>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', color: !budgetIsSufficient ? '#c00' : '#000' }}>
                      {formatCurrency(availableBalance)}
                    </td>
                  </tr>
                  <tr>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', background: '#f7f7f7' }}>Estimated amount (incl.GST)</td>
                    <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', color: !budgetIsSufficient ? '#c00' : '#000' }}>
                      {formatCurrency(calculatedValues.totalCost)}
                    </td>
                  </tr>
                  {calculatedValues.totalCost > 6000000 && (
                    <>
                      <tr>
                        <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', background: '#f7f7f7' }}>BoG details (Resolution No.)</td>
                        <td style={{ border: '1px solid #000', padding: '5px 8px' }}>{bogResolutionNumber || 'Required'}</td>
                      </tr>
                      <tr>
                        <td style={{ border: '1px solid #000', padding: '5px 8px', fontWeight: 'bold', background: '#f7f7f7' }}>FC details (Resolution No.)</td>
                        <td style={{ border: '1px solid #000', padding: '5px 8px' }}>{fcResolutionNumber || 'Required'}</td>
                      </tr>
                    </>
                  )}
                </tbody>
              </table>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mt-4 font-sans">
                <label className="text-xs font-semibold text-slate-700">Laboratory / Office <span className="text-rose-500">*</span>
                  <input value={laboratoryOffice} onChange={e => setLaboratoryOffice(e.target.value)} className="mt-1 w-full border border-slate-300 rounded-lg py-2 px-3 text-sm" required />
                </label>
                <label className="text-xs font-semibold text-slate-700">Employee ID
                  <input value={formDetails.employee_id || ''} onChange={e => setFormDetails({ ...formDetails, employee_id: e.target.value })} className="mt-1 w-full border border-slate-300 rounded-lg py-2 px-3 text-sm" placeholder="Enter if unavailable in profile" />
                </label>
                <label className="text-xs font-semibold text-slate-700">Contact Number
                  <input value={formDetails.contact_number || ''} onChange={e => setFormDetails({ ...formDetails, contact_number: e.target.value })} className="mt-1 w-full border border-slate-300 rounded-lg py-2 px-3 text-sm" placeholder="Enter contact number" />
                </label>
                <label className="text-xs font-semibold text-slate-700">Nature of Requirement <span className="text-rose-500">*</span>
                  <select value={formDetails.nature_of_requirement || ''} onChange={e => setFormDetails({ ...formDetails, nature_of_requirement: e.target.value })} className="mt-1 w-full border border-slate-300 rounded-lg py-2 px-3 text-sm bg-white" required>
                    <option value="">Select requirement</option><option>Research</option><option>Teaching &amp; Laboratory</option><option>Academic</option><option>Office</option>
                  </select>
                </label>
              </div>
              {calculatedValues.totalCost > 6000000 && <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-4 font-sans">
                <label className="text-xs font-semibold text-slate-700">BoG Resolution Number <span className="text-rose-500">*</span><input value={bogResolutionNumber} onChange={e => setBogResolutionNumber(e.target.value)} className="mt-1 w-full border border-slate-300 rounded-lg py-2 px-3 text-sm" required /></label>
                <label className="text-xs font-semibold text-slate-700">FC Resolution Number <span className="text-rose-500">*</span><input value={fcResolutionNumber} onChange={e => setFcResolutionNumber(e.target.value)} className="mt-1 w-full border border-slate-300 rounded-lg py-2 px-3 text-sm" required /></label>
              </div>}
            </div>

            {/* Section 2 - Item Information */}
            <div style={{ background: '#fff', border: '1px solid #888', padding: '14px 16px', fontFamily: 'Times New Roman, Times, serif' }}>
              <div style={{ fontWeight: 'bold', fontSize: '13px', textTransform: 'uppercase', letterSpacing: '0.5px', borderBottom: '1px solid #000', paddingBottom: '5px', marginBottom: '10px', color: '#000', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span>Section 2 – Details of the required items</span>
                <div className="flex items-center gap-3">
                  {itemsList.length > 1 && (
                    <button
                      type="button"
                      onClick={() => { setEstimatedAmount(''); setItemsList(itemsList.slice(0, -1)); }}
                      className="text-xs text-rose-600 hover:underline font-normal normal-case"
                    >
                      - Remove Item
                    </button>
                  )}
                  <button 
                    type="button" 
                    onClick={() => { setEstimatedAmount(''); setItemsList([...itemsList, { id: Date.now().toString(), description: '', qty: 1, unitCost: 0, gstRate: 18 }]); }}
                    className="text-xs text-blue-600 hover:underline font-normal normal-case"
                  >
                    + Add Item
                  </button>
                </div>
              </div>
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '12.5px', color: '#000', textAlign: 'center' }}>
                  <thead>
                    <tr style={{ background: '#f7f7f7' }}>
                      <th style={{ border: '1px solid #000', padding: '4px', width: '5%' }}>S.No</th>
                      <th style={{ border: '1px solid #000', padding: '4px', width: '35%' }}>Name &amp; Description of the item</th>
                      <th style={{ border: '1px solid #000', padding: '4px', width: '10%' }}>Qty</th>
                      <th style={{ border: '1px solid #000', padding: '4px', width: '15%' }}>Unit Cost (Rs.)</th>
                      <th style={{ border: '1px solid #000', padding: '4px', width: '10%' }}>GST in %</th>
                      <th style={{ border: '1px solid #000', padding: '4px', width: '10%' }}>GST amount (Rs.)</th>
                      <th style={{ border: '1px solid #000', padding: '4px', width: '15%' }}>Total Cost (Rs.)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {itemsList.map((item, index) => {
                      const itemBase = Math.round(item.qty * item.unitCost * 100) / 100;
                      const itemGst = Math.round(itemBase * item.gstRate) / 100;
                      const itemTotal = itemBase + itemGst;
                      return (
                        <tr key={item.id}>
                          <td style={{ border: '1px solid #000', padding: '4px' }}>
                            {index + 1}
                          </td>
                          <td style={{ border: '1px solid #000', padding: '2px' }}>
                            <textarea
                              rows={1}
                              value={item.description}
                              onChange={(e) => setItemsList(itemsList.map(i => i.id === item.id ? { ...i, description: e.target.value } : i))}
                              style={{ width: '100%', border: 'none', background: 'transparent', outline: 'none', resize: 'vertical', minHeight: '24px', fontSize: '12.5px', fontFamily: 'inherit', padding: '2px 4px' }}
                              placeholder="Enter item description..."
                              required
                            />
                          </td>
                          <td style={{ border: '1px solid #000', padding: '2px' }}>
                            <input
                              type="number"
                              min="1"
                              max={selectedBudget.quantity}
                              value={item.qty || ''}
                              onChange={(e) => { setEstimatedAmount(''); setItemsList(itemsList.map(i => i.id === item.id ? { ...i, qty: Math.max(1, parseInt(e.target.value) || 0) } : i)); }}
                              onWheel={(e) => (e.target as HTMLInputElement).blur()}
                              style={{ width: '100%', border: 'none', background: 'transparent', outline: 'none', textAlign: 'center', fontSize: '12.5px', fontFamily: 'inherit' }}
                              required
                            />
                          </td>
                          <td style={{ border: '1px solid #000', padding: '2px' }}>
                            <input
                              type="number"
                              min="0"
                              step="0.01"
                              value={item.unitCost === 0 ? '' : item.unitCost}
                              onChange={(e) => { setEstimatedAmount(''); setItemsList(itemsList.map(i => i.id === item.id ? { ...i, unitCost: parseFloat(e.target.value) || 0 } : i)); }}
                              onWheel={(e) => (e.target as HTMLInputElement).blur()}
                              style={{ width: '100%', border: 'none', background: 'transparent', outline: 'none', textAlign: 'center', fontSize: '12.5px', fontFamily: 'inherit' }}
                              placeholder="0.00"
                              required
                            />
                          </td>
                          <td style={{ border: '1px solid #000', padding: '2px' }}>
                            <input
                              type="number"
                              min="0"
                              max="100"
                              step="0.1"
                              value={item.gstRate === 0 ? '' : item.gstRate}
                              onChange={(e) => { setEstimatedAmount(''); setItemsList(itemsList.map(i => i.id === item.id ? { ...i, gstRate: parseFloat(e.target.value) || 0 } : i)); }}
                              onWheel={(e) => (e.target as HTMLInputElement).blur()}
                              style={{ width: '100%', border: 'none', background: 'transparent', outline: 'none', textAlign: 'center', fontSize: '12.5px', fontFamily: 'inherit' }}
                              placeholder="0"
                              required
                            />
                          </td>
                          <td style={{ border: '1px solid #000', padding: '4px' }}>
                            {formatCurrency(itemGst).replace('₹', '')}
                          </td>
                          <td style={{ border: '1px solid #000', padding: '4px', fontWeight: 'bold' }}>
                            {formatCurrency(itemTotal).replace('₹', '')}
                          </td>
                        </tr>
                      );
                    })}
                    <tr>
                      <td style={{ border: '1px solid #000', padding: '4px' }}></td>
                      <td style={{ border: '1px solid #000', padding: '4px', fontStyle: 'italic', textAlign: 'left' }}>Grand Total (Rs.)</td>
                      <td style={{ border: '1px solid #000', padding: '4px' }}></td>
                      <td style={{ border: '1px solid #000', padding: '4px' }}></td>
                      <td style={{ border: '1px solid #000', padding: '4px' }}></td>
                      <td style={{ border: '1px solid #000', padding: '4px' }}>{formatCurrency(calculatedValues.gstAmount).replace('₹', '')}</td>
                      <td style={{ border: '1px solid #000', padding: '4px', fontWeight: 'bold' }}>{formatCurrency(calculatedValues.totalCost).replace('₹', '')}</td>
                    </tr>
                    <tr>
                      <td style={{ border: '1px solid #000', padding: '4px' }}></td>
                      <td style={{ border: '1px solid #000', padding: '4px', fontStyle: 'italic', textAlign: 'left' }}>Grand Total (in words)</td>
                      <td style={{ border: '1px solid #000', padding: '4px', textAlign: 'left', textTransform: 'capitalize' }} colSpan={5}>
                        {calculatedValues.totalCost > 0 ? numberToWordsINR(calculatedValues.totalCost) : '—'}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>

                <div className="mt-4 pt-3 grid grid-cols-1 md:grid-cols-3 gap-4 text-[12.5px] text-black">
                  <div>
                    <label className="block font-semibold mb-1">Nature of the item: <span className="text-rose-500">*</span></label>
                    <select
                      value={natureOfItem}
                      onChange={(e) => setNatureOfItem(e.target.value as '' | 'Goods' | 'Services')}
                      className="w-full border border-slate-300 rounded-lg py-2 px-3 text-sm focus:outline-none focus:ring-1 focus:ring-[#1a3a6b] bg-white"
                      required
                    >
                      <option value="">-- Select Nature --</option>
                      <option value="Goods">Goods</option>
                      <option value="Services">Services</option>
                    </select>
                  </div>
                  <div>
                    <label className="block font-semibold mb-1">Category of the item: <span className="text-rose-500">*</span></label>
                    <select
                      value={itemCategory}
                      onChange={(e) => setItemCategory(e.target.value as 'Assets' | 'Consumables')}
                      className="w-full border border-slate-300 rounded-lg py-2 px-3 text-sm focus:outline-none focus:ring-1 focus:ring-[#1a3a6b] bg-white"
                      required
                    >
                      <option value="Assets">Assets</option>
                      <option value="Consumables">Consumables</option>
                    </select>
                  </div>
                  <div>
                    <label className="block font-semibold mb-1">Availability of the item in the department: <span className="text-rose-500">*</span></label>
                    <select
                      value={stockAvailable}
                      onChange={(e) => setStockAvailable(e.target.value as 'Yes' | 'No')}
                      className="w-full border border-slate-300 rounded-lg py-2 px-3 text-sm focus:outline-none focus:ring-1 focus:ring-[#1a3a6b] bg-white"
                      required
                    >
                      <option value="Yes">Yes</option>
                      <option value="No">No</option>
                    </select>
                  </div>
                </div>

                {stockAvailable === 'Yes' && (
                  <div className="bg-slate-50 border border-slate-200 rounded-lg p-4 space-y-4">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">Present Stock Quantity <span className="text-rose-500">*</span></label>
                        <input
                          type="text"
                          placeholder="e.g. 5 units, 10 liters"
                          value={presentStock}
                          onChange={(e) => setPresentStock(e.target.value)}
                          className="w-full border border-slate-300 rounded-lg py-2 px-3 text-sm focus:outline-none focus:ring-1 focus:ring-[#1a3a6b] bg-white"
                          required={stockAvailable === 'Yes'}
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">Stock Entry Details <span className="text-rose-500">*</span></label>
                        <input type="text" value={stockEntryDetails} onChange={e => setStockEntryDetails(e.target.value)} className="w-full border border-slate-300 rounded-lg py-2 px-3 text-sm bg-white" required placeholder="Register or stock ledger reference" />
                      </div>
                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">Reference of Previous File No. <span className="text-rose-500">*</span></label>
                        <input
                          type="text"
                          placeholder="e.g. NITT/F.No.025/CS/2025-26"
                          value={prevFileNo}
                          onChange={(e) => setPrevFileNo(e.target.value)}
                          className="w-full border border-slate-300 rounded-lg py-2 px-3 text-sm focus:outline-none focus:ring-1 focus:ring-[#1a3a6b] bg-white"
                          required={stockAvailable === 'Yes'}
                        />
                      </div>
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">Justification for Present Procurement <span className="text-rose-500">*</span></label>
                      <textarea
                        rows={2}
                        placeholder="Enter reasoning why additional procurement is required despite existing stock..."
                        value={justificationProcurement}
                        onChange={(e) => setJustificationProcurement(e.target.value)}
                        className="w-full border border-slate-300 rounded-lg py-2 px-3 text-sm focus:outline-none focus:ring-1 focus:ring-[#1a3a6b] bg-white"
                        required={stockAvailable === 'Yes'}
                      />
                    </div>
                  </div>
                )}
            </div>

            {/* Section 3 - Procurement Information */}
            <div className="card p-6 bg-white shadow rounded-lg border border-slate-200 space-y-4">
              <h2 className="text-sm font-bold text-slate-700 uppercase tracking-wider border-b pb-2">
                Section 3 – Procurement Information
              </h2>
              <div className="space-y-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Mode of Procurement <span className="text-rose-500">*</span></label>
                  <select
                    value={modeOfProcurement}
                    onChange={(e) => { setModeOfProcurement(e.target.value); setSubProcurementMethod('outside_gem'); }}
                    className="w-full border border-slate-300 rounded-lg py-2 px-3 text-sm focus:outline-none focus:ring-1 focus:ring-[#1a3a6b] bg-white"
                    required
                  >
                    <option value="GeM">GeM</option>
                    <option value="CPPP">CPPP</option>
                    <option value="Direct Purchase (GFR 154)">Direct Purchase (GFR 154)</option>
                    <option value="Committee purchase (GFR 155)">Committee purchase (GFR 155)</option>
                    <option value="PAC">PAC</option>
                    <option value="Limited Tender Enquiry">Limited Tender Enquiry</option>
                    <option value="Nomination">Nomination</option>
                    <option value="Global Tender Enquiry">Global Tender Enquiry</option>
                  </select>
                </div>

                {/* Sub-procurement method: applies for PAC, LTE, Nomination, GTE, Direct Purchase, Committee */}
                {needsSubMethod && (
                  <div className="bg-slate-50 border border-slate-200 rounded-lg p-4 space-y-3">
                    <label className="block text-xs font-semibold text-slate-700">
                      Will this <span className="font-bold">{modeOfProcurement}</span> procurement be done via GeM Portal, outside GeM, or via CPPP? <span className="text-rose-500">*</span>
                    </label>
                    <div className="flex flex-wrap gap-6">
                      <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                        <input
                          type="radio"
                          name="subProcurementMethod"
                          value="gem"
                          checked={subProcurementMethod === 'gem'}
                          onChange={() => setSubProcurementMethod('gem')}
                          className="accent-[#1a3a6b]"
                        />
                        Via GeM Portal
                      </label>
                      <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                        <input
                          type="radio"
                          name="subProcurementMethod"
                          value="outside_gem"
                          checked={subProcurementMethod === 'outside_gem'}
                          onChange={() => setSubProcurementMethod('outside_gem')}
                          className="accent-[#1a3a6b]"
                        />
                        Outside GeM
                      </label>
                      <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                        <input
                          type="radio"
                          name="subProcurementMethod"
                          value="cppp"
                          checked={subProcurementMethod === 'cppp'}
                          onChange={() => setSubProcurementMethod('cppp')}
                          className="accent-[#1a3a6b]"
                        />
                        Via CPPP
                      </label>
                    </div>
                    {subProcurementMethod === 'gem' && (
                      <p className="text-xs text-blue-700 bg-blue-50 border border-blue-200 rounded px-3 py-2">
                        Procurement will be processed through the <strong>Government e-Marketplace (GeM)</strong>. Justify why {modeOfProcurement} via GeM is the appropriate method.
                      </p>
                    )}
                    {subProcurementMethod === 'outside_gem' && (
                      <p className="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded px-3 py-2">
                        Procurement is <strong>outside GeM</strong>. A <strong>GeM Non-Availability Report</strong> is mandatory. Justify why GeM cannot be used and why {modeOfProcurement} is the chosen method.
                      </p>
                    )}
                    {subProcurementMethod === 'cppp' && (
                      <p className="text-xs text-indigo-800 bg-indigo-50 border border-indigo-200 rounded px-3 py-2">
                        Procurement will be processed through the <strong>Central Public Procurement Portal (CPPP)</strong>. Attach the CPPP NIT document.
                      </p>
                    )}
                  </div>
                )}

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    {needsSubMethod
                      ? subProcurementMethod === 'gem'
                        ? `Justification for ${modeOfProcurement} via GeM`
                        : subProcurementMethod === 'cppp'
                        ? `Justification for ${modeOfProcurement} via CPPP`
                        : `Justification for ${modeOfProcurement} outside GeM`
                      : 'Justification for Purchase'
                    }
                    {' '}<span className="text-rose-500">*</span>
                  </label>
                  <textarea
                    rows={3}
                    placeholder={
                      needsSubMethod
                        ? subProcurementMethod === 'gem'
                          ? `Explain why ${modeOfProcurement} via GeM is the appropriate procurement method for this item...`
                          : subProcurementMethod === 'cppp'
                          ? `Explain why ${modeOfProcurement} via CPPP is the appropriate method and provide CPPP tender details...`
                          : `Explain why GeM is not applicable and why ${modeOfProcurement} outside GeM is being chosen. Include details about non-availability on GeM...`
                        : 'Enter detailed reason and justification for selecting this item and procurement mode...'
                    }
                    value={justification}
                    onChange={(e) => setJustification(e.target.value)}
                    className="w-full border border-slate-300 rounded-lg py-2 px-3 text-sm focus:outline-none focus:ring-1 focus:ring-[#1a3a6b]"
                    required
                  />
                </div>
              </div>
            </div>

            {/* Section 4 – Compliance Documents Upload */}
            <div className="card p-6 bg-white shadow rounded-lg border border-slate-200 space-y-4">
              <h2 className="text-sm font-bold text-slate-700 uppercase tracking-wider border-b pb-2">
                Section 4 – Compliance Documents Upload
              </h2>
              <div className="space-y-4">
                {/* Basis of Estimation: two distinct fields (Estimation Basis + Supporting Document) */}
                <div className="border border-slate-200 rounded-lg p-4 bg-slate-50/50 space-y-3">
                  <div>
                    <label className="block text-sm font-semibold text-slate-800">
                      Estimation Basis <span className="text-rose-500">*</span>
                      <span className="ml-2 text-xs font-normal text-slate-500">(Select one or more)</span>
                    </label>
                    <div
                      id="basis-of-estimation-select"
                      ref={basisSelectRef}
                      tabIndex={-1}
                      className={`mt-2 grid grid-cols-1 sm:grid-cols-2 gap-2.5 rounded-lg p-1 ${basisError ? 'ring-1 ring-rose-500 bg-rose-50/40' : ''}`}
                    >
                      {BASIS_OPTIONS.map((option) => {
                        const checked = basisOfEstimation.includes(option);
                        return (
                          <label
                            key={option}
                            className={`flex items-center gap-2.5 px-3 py-2.5 rounded-lg border text-sm cursor-pointer transition-colors ${
                              checked
                                ? 'border-blue-600 bg-blue-50 text-blue-900 font-medium'
                                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => {
                                const nextBases = checked
                                  ? basisOfEstimation.filter((b) => b !== option)
                                  : BASIS_OPTIONS.filter((opt) => opt === option || basisOfEstimation.includes(opt));
                                setBasisOfEstimation(nextBases);
                                setFormDetails((prev) => sanitizeFormDetails(prev, nextBases));
                                if (nextBases.length > 0) setBasisError('');
                              }}
                              className="h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                            />
                            <span>{option}</span>
                          </label>
                        );
                      })}
                    </div>
                    {basisError && <p className="mt-1 text-xs font-medium text-rose-600">{basisError}</p>}
                  </div>

                  {basisOfEstimation
                    .filter((basis) => (basisFields[basis]?.length || 0) > 0)
                    .map((basis) => (
                      <div key={basis} className="pt-2 space-y-2 border-t border-slate-200/70">
                        <p className="text-xs font-bold uppercase tracking-wide text-slate-600">{basis} Details</p>
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                          {basisFields[basis]?.map((label) => {
                            const key = `basis_${label.toLowerCase().replace(/[^a-z0-9]+/g, '_')}`;
                            const isEstimatedTotal = label.includes('Estimated Amount Including GST');
                            return (
                              <label key={`${basis}-${key}`} className="block text-xs font-semibold text-slate-700">
                                {label} <span className="text-rose-500">*</span>
                                <input
                                  type={label.toLowerCase().includes('amount') ? 'number' : 'text'}
                                  min="0"
                                  step="0.01"
                                  value={isEstimatedTotal ? estimatedAmount : (formDetails[key] || '')}
                                  onChange={(e) =>
                                    isEstimatedTotal
                                      ? (setEstimatedAmount(e.target.value), setFormDetails({ ...formDetails, [key]: e.target.value }))
                                      : setFormDetails({ ...formDetails, [key]: e.target.value })
                                  }
                                  className="mt-1 w-full border border-slate-300 rounded-lg py-2 px-3 text-sm bg-white"
                                  required
                                />
                              </label>
                            );
                          })}
                        </div>
                      </div>
                    ))}

                  <div className="pt-2 border-t border-slate-200 flex flex-col md:flex-row md:items-center justify-between gap-4">
                    <div>
                      <label htmlFor="basis-of-estimation-file" className="block text-sm font-semibold text-slate-800">
                        Supporting Document <span className="text-rose-500">*</span>
                      </label>
                      <p className="text-xs text-slate-500">Attach budgetary quote, previous purchase reference, or market survey (PDF/Image).</p>
                      {basisFileError && <p className="mt-1 text-xs font-medium text-rose-600">{basisFileError}</p>}
                    </div>
                    <div className="flex flex-col items-start md:items-end gap-1.5">
                      <input
                        id="basis-of-estimation-file"
                        ref={basisFileRef}
                        type="file"
                        accept=".pdf,.png,.jpg,.jpeg"
                        onChange={(e) => {
                          const file = e.target.files?.[0] || null;
                          setBasisOfEstimationFile(file);
                          if (file) setBasisFileError('');
                        }}
                        className={`text-xs text-slate-600 ${basisFileError ? 'ring-1 ring-rose-500 rounded p-1' : ''}`}
                        required={!existingDocuments.basis_of_estimation}
                      />
                      {existingDocuments.basis_of_estimation && draftId && (
                        <div className="flex items-center gap-3 text-xs">
                          <a className="text-blue-700 underline" href={`/api/administrative-approvals/${draftId}/attachments/basis_of_estimation`} target="_blank" rel="noreferrer">
                            {draftData?.form_details?.document_metadata?.basis_of_estimation?.filename || 'View current supporting document'}
                          </a>
                          <span className="text-emerald-700">{draftData?.form_details?.document_metadata?.basis_of_estimation?.status || 'Uploaded'}</span>
                          {draftData?.form_details?.document_metadata?.basis_of_estimation?.size_bytes && (
                            <span>{(draftData.form_details.document_metadata.basis_of_estimation.size_bytes / 1024).toFixed(1)} KB</span>
                          )}
                          <button type="button" onClick={() => removeAttachment('basis_of_estimation')} className="text-rose-700 underline">Remove</button>
                        </div>
                      )}
                      {basisOfEstimationFile && (
                        <span className="text-xs text-slate-600">{basisOfEstimationFile.name} · {(basisOfEstimationFile.size / 1024).toFixed(1)} KB ready</span>
                      )}
                    </div>
                  </div>
                </div>

                {/* GeM Non-Availability (required when outside_gem sub-method, or non-GeM standalone modes) */}
                {showGemNonAvail && (
                  <div className="border border-rose-100 rounded-lg p-3 bg-rose-50/30 flex flex-col md:flex-row md:items-center justify-between gap-4">
                    <div>
                      <label className="block text-sm font-semibold text-slate-800">GeM Non-Availability Report <span className="text-rose-500">*</span></label>
                      <p className="text-xs text-rose-600/90 font-medium">Mandatory. Please enclose the GeM Non-Availability report for procurement outside GeM.</p>
                    </div>
                    <input
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg"
                      onChange={(e) => setGemNonAvailabilityFile(e.target.files?.[0] || null)}
                      className="text-xs text-slate-600"
                      required={showGemNonAvail && !existingDocuments.gem_non_availability}
                    />
                  </div>
                )}

                {/* Competent Authority Approval / CPPP NIT Document */}
                {showAuthorityApproval && (
                  <div className="border border-amber-100 rounded-lg p-3 bg-amber-50/30 flex flex-col md:flex-row md:items-center justify-between gap-4">
                    <div>
                      <label className="block text-sm font-semibold text-slate-800">
                        {subProcurementMethod === 'cppp'
                          ? 'CPPP NIT Document'
                          : 'Competent Authority Basic Approval'
                        } <span className="text-rose-500">*</span>
                      </label>
                      <p className="text-xs text-amber-800/90 font-medium">
                        {subProcurementMethod === 'cppp'
                          ? 'Mandatory. Attach the CPPP NIT (Notice Inviting Tender) document.'
                          : 'Mandatory. A separate basic approval from the competent authority has to be attached.'
                        }
                      </p>
                    </div>
                    <input
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg"
                      onChange={(e) => setAuthorityApprovalFile(e.target.files?.[0] || null)}
                      className="text-xs text-slate-600"
                      required={!existingDocuments.authority_approval}
                    />
                  </div>
                )}

                {/* PAC Certificates — only for PAC outside GeM */}
                {showPacCerts && (
                  <div className="border border-indigo-100 rounded-lg p-4 bg-indigo-50/20 space-y-3">
                    <span className="block text-xs font-bold text-indigo-800 uppercase tracking-wider">PAC Compliance Certificates</span>
                    
                    <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b pb-3 border-indigo-100/50">
                      <div>
                        <label className="block text-sm font-semibold text-slate-800">PAC Certificate from Department <span className="text-rose-500">*</span></label>
                        <p className="text-xs text-slate-500">Enclose the official PAC certificate from the indenting department.</p>
                      </div>
                      <input
                        type="file"
                        accept=".pdf,.png,.jpg,.jpeg"
                        onChange={(e) => setPacDeptCertFile(e.target.files?.[0] || null)}
                        className="text-xs text-slate-600"
                        required={showPacCerts && !existingDocuments.pac_dept_cert}
                      />
                    </div>

                    <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pt-1">
                      <div>
                        <label className="block text-sm font-semibold text-slate-800">PAC Certificate from Vendor <span className="text-rose-500">*</span></label>
                        <p className="text-xs text-slate-500">Enclose the proprietary certificate supplied by the OEM/Vendor.</p>
                      </div>
                      <input
                        type="file"
                        accept=".pdf,.png,.jpg,.jpeg"
                        onChange={(e) => setPacVendorCertFile(e.target.files?.[0] || null)}
                        className="text-xs text-slate-600"
                        required={showPacCerts && !existingDocuments.pac_vendor_cert}
                      />
                    </div>
                  </div>
                )}

                {/* Additional Supporting Attachment */}
                <div className="border border-slate-100 rounded-lg p-3 bg-slate-50/50 flex flex-col md:flex-row md:items-center justify-between gap-4">
                  <div>
                    <label className="block text-sm font-semibold text-slate-800 font-normal">Other Supporting Attachment (Optional)</label>
                    <p className="text-xs text-slate-500">Any other brochure, spec sheet, or document.</p>
                  </div>
                  <input
                    type="file"
                    accept=".pdf,.png,.jpg,.jpeg"
                    onChange={(e) => setAttachmentFile(e.target.files?.[0] || null)}
                    className="text-xs text-slate-600"
                  />
                </div>
                {draftId && Object.entries(existingDocuments).filter(([key, exists]) => exists && key !== 'basis_of_estimation').map(([key]) => {
                  const metadata = draftData?.form_details?.document_metadata?.[key];
                  return <div key={key} className="flex flex-wrap items-center gap-3 text-xs text-slate-600"><a className="text-blue-700 underline" href={`/api/administrative-approvals/${draftId}/attachments/${key}`} target="_blank" rel="noreferrer">{metadata?.filename || key.replace(/_/g, ' ')}</a><span className="text-emerald-700">{metadata?.status || 'Uploaded'}</span>{metadata?.size_bytes && <span>{(metadata.size_bytes / 1024).toFixed(1)} KB</span>}<button type="button" onClick={() => removeAttachment(key)} className="text-rose-700 underline">Remove</button></div>;
                })}
              </div>
            </div>

            {/* Section 5 – Compliance Declarations (NIT-style) */}
            <div style={{ background: '#fff', border: '1px solid #888', padding: '14px 16px', fontFamily: 'Times New Roman, Times, serif' }}>
              <div style={{ fontWeight: 'bold', fontSize: '13px', textTransform: 'uppercase', letterSpacing: '0.5px', borderBottom: '1px solid #000', paddingBottom: '5px', marginBottom: '10px', color: '#000' }}>
                Section 5 – Declaration
              </div>
              <p style={{ fontSize: '12.5px', marginBottom: '10px', color: '#000' }}>
                <strong>Certified that:</strong>
              </p>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                <label style={{ display: 'flex', alignItems: 'flex-start', gap: '10px', cursor: 'pointer', fontSize: '12.5px', color: '#000', lineHeight: '1.6' }}>
                  <input
                    type="checkbox"
                    checked={declEligibility}
                    onChange={(e) => setDeclEligibility(e.target.checked)}
                    style={{ marginTop: '3px', flexShrink: 0, width: '14px', height: '14px', cursor: 'pointer' }}
                    required
                  />
                  <span>
                    It is certified that the quantity proposed is not in excess than the occasion demands.
                  </span>
                </label>

                <label style={{ display: 'flex', alignItems: 'flex-start', gap: '10px', cursor: 'pointer', fontSize: '12.5px', color: '#000', lineHeight: '1.6' }}>
                  <input
                    type="checkbox"
                    checked={declDemandDivision}
                    onChange={(e) => setDeclDemandDivision(e.target.checked)}
                    style={{ marginTop: '3px', flexShrink: 0, width: '14px', height: '14px', cursor: 'pointer' }}
                    required
                  />
                  <span>
                    The department has properly assessed the requirement of the same product(s) in the near future, and the demand for goods is not divided into small quantities to make piecemeal purchases to avoid tendering or the necessity of obtaining the sanction of higher authorities required with reference to the estimated value of the total demand.
                  </span>
                </label>
              </div>
            </div>

            {/* Committee Note – dynamic based on saved AA nominations or selected budget's saved experts */}
            {(() => {
              const cost = calculatedValues.totalCost;
              const L = 100000;
              const savedAaHodNominees = (draftData?.nominees || []).filter((n: any) => n.status !== 'Director Nominated');
              const budgetSavedExperts: string[] = Array.isArray(selectedBudget?.saved_experts)
                ? selectedBudget.saved_experts.map((e: any) => e?.name).filter(Boolean)
                : [selectedBudget?.saved_expert1_name, selectedBudget?.saved_expert2_name].filter(Boolean);
              const expertNames: string[] =
                savedAaHodNominees.length > 0
                  ? savedAaHodNominees.map((n: any) => n.nominee_name).filter(Boolean)
                  : budgetSavedExperts;
              const show1Expert = expertNames.length >= 1;
              const show2Expert = expertNames.length >= 2;
              const showArDr = cost > 2 * L;
              const showIA = cost > 10 * L;

              const cellB = { border: '1px solid #000', padding: '4px 8px', fontWeight: 'bold' as const, width: '38%', background: '#f7f7f7' } as React.CSSProperties;
              const cellV = { border: '1px solid #000', padding: '4px 8px' } as React.CSSProperties;

              return (
                <div style={{ background: '#fff', border: '1px solid #888', padding: '14px 16px', fontFamily: 'Times New Roman, Times, serif' }}>
                  <div style={{ fontWeight: 'bold', fontSize: '13px', textTransform: 'uppercase', letterSpacing: '0.5px', borderBottom: '1px solid #000', paddingBottom: '5px', marginBottom: '10px', color: '#000' }}>
                    Note – Purchase Committee
                  </div>
                  <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '12.5px', color: '#000' }}>
                    <tbody>
                      <tr>
                        <td style={cellB}>HOD</td>
                        <td style={cellV}>{selectedBudget?.hod_name || '(As per department, nominated by Director)'}</td>
                      </tr>
                      <tr>
                        <td style={cellB}>Purchase Indentor</td>
                        <td style={cellV}>{user?.name || '—'}</td>
                      </tr>
                      {show1Expert && (
                        <tr>
                          <td style={cellB}>Technical Expert 1 (Nominated by HOD)</td>
                          <td style={cellV}>{expertNames[0]}</td>
                        </tr>
                      )}
                      {show2Expert && (
                        <tr>
                          <td style={cellB}>Technical Expert 2 (Nominated by HOD)</td>
                          <td style={cellV}>{expertNames[1]}</td>
                        </tr>
                      )}
                      {showArDr && (
                        <tr>
                          <td style={cellB}>AR/DR (Stores & Purchase)</td>
                          <td style={cellV}>(As per institutional roster)</td>
                        </tr>
                      )}
                      {showIA && (
                        <tr>
                          <td style={cellB}>Internal Auditor (IA)</td>
                          <td style={cellV}>(As per institutional roster)</td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                  {cost === 0 && (
                    <p style={{ fontSize: '11px', color: '#888', marginTop: '6px', fontStyle: 'italic' }}>
                      Enter item costs above to see the applicable committee composition.
                    </p>
                  )}
                </div>
              );
            })()}

            {/* Submission Controls */}
            <div className="flex gap-4 items-center justify-end">
              <button type="button" onClick={handleSaveDraft} disabled={submitting} className="btn-secondary py-2 px-4 border border-slate-300 hover:bg-slate-50 rounded text-slate-700 font-semibold text-sm disabled:opacity-50">{submitting ? 'Saving...' : 'Save Draft'}</button>
              <button
                type="button"
                className="btn-secondary py-2 px-4 border border-slate-300 hover:bg-slate-50 rounded text-slate-700 font-semibold text-sm"
                onClick={() => navigate('/administrative-approvals')}
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting || !budgetIsSufficient || !declEligibility || !declDemandDivision}
                className="btn-primary py-2 px-6 flex items-center justify-center gap-2 bg-[#1a3a6b] hover:bg-[#1a3a6b]/90 text-white font-semibold text-sm rounded shadow transition-all disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {submitting ? (
                  <>
                    <Loader2 size={16} className="animate-spin" /> Submitting...
                  </>
                ) : (
                  'Submit for Approval'
                )}
              </button>
            </div>
          </>
        )}
      </form>
    </div>
  );
};
