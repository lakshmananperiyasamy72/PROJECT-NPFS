import React, { useEffect, useRef, useState } from 'react';
import { AlertCircle, Download, ExternalLink, FileText, Loader2, Maximize, Minus, Plus, X } from 'lucide-react';
import toast from 'react-hot-toast';
import { documentUrl, documentsApi } from '../../services/api';

type PreviewKind = 'pdf' | 'image' | 'unsupported';

interface DocumentViewerProps {
  source: string | Blob;
  name: string;
  onClose: () => void;
}

interface DocumentActionsProps {
  source?: string | Blob | null;
  name: string;
  className?: string;
  compact?: boolean;
}

const readSource = (source: string | Blob, disposition: 'inline' | 'attachment') => {
  if (source instanceof Blob) {
    return Promise.resolve({ data: source, headers: { 'content-type': source.type } });
  }
  if (!source.startsWith('blob:') && !source.startsWith('data:')) {
    return documentsApi.read(source, disposition);
  }
  return fetch(source).then(async (response) => {
    if (!response.ok) throw new Error('Unable to read local document.');
    const data = await response.blob();
    return { data, headers: { 'content-type': data.type } };
  });
};

const getDownloadName = (contentDisposition: string | undefined, fallback: string) => {
  const encoded = contentDisposition?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  if (encoded) {
    try {
      return decodeURIComponent(encoded);
    } catch {
      return fallback;
    }
  }
  return contentDisposition?.match(/filename="([^"]+)"/i)?.[1] || fallback;
};

const getContentDisposition = (headers: unknown): string | undefined => {
  if (!headers || typeof headers !== 'object') return undefined;
  const headerObject = headers as { get?: (name: string) => unknown };
  const value = headerObject.get?.('content-disposition')
    ?? (headers as Record<string, unknown>)['content-disposition']
    ?? (headers as Record<string, unknown>)['Content-Disposition'];
  return typeof value === 'string' ? value : undefined;
};

const getPreviewKind = (contentType: string, name: string): PreviewKind => {
  const type = contentType.toLowerCase().split(';')[0].trim();
  const extension = name.split('.').pop()?.toLowerCase();
  if (type === 'application/pdf' || extension === 'pdf') return 'pdf';
  if (type === 'image/png' || type === 'image/jpeg' || ['png', 'jpg', 'jpeg'].includes(extension || '')) {
    return 'image';
  }
  return 'unsupported';
};

const getErrorMessage = (error: unknown): string => {
  const response = (error as { response?: { status?: number } })?.response;
  if (response?.status === 404) return 'This document is missing or unavailable.';
  if (response?.status === 401) return 'Please sign in again to view this document.';
  if (response?.status === 403) return 'You are not authorized to view this document.';
  return 'Unable to load this document. It may be invalid or temporarily unavailable.';
};

export const DocumentViewer: React.FC<DocumentViewerProps> = ({ source, name, onClose }) => {
  const [objectUrl, setObjectUrl] = useState('');
  const [contentType, setContentType] = useState('');
  const [error, setError] = useState('');
  const [zoom, setZoom] = useState<number | 'fit'>('fit');
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const viewerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let active = true;
    let loadedUrl = '';
    setLoading(true);
    setError('');
    setObjectUrl('');
    setPage(1);
    setZoom('fit');

    readSource(source, 'inline')
      .then((response) => {
        loadedUrl = URL.createObjectURL(response.data);
        if (active) {
          setObjectUrl(loadedUrl);
          setContentType(response.headers['content-type'] || response.data.type || '');
          setLoading(false);
        }
      })
      .catch((requestError: unknown) => {
        if (active) {
          setError(getErrorMessage(requestError));
          setLoading(false);
        }
      });

    return () => {
      active = false;
      if (loadedUrl) URL.revokeObjectURL(loadedUrl);
    };
  }, [source]);

  const previewKind = getPreviewKind(contentType, name);
  const inlineSource = previewKind === 'pdf'
    ? `${objectUrl}#toolbar=1&navpanes=0&page=${page}&zoom=${zoom === 'fit' ? 'page-width' : zoom}`
    : objectUrl;

  const download = async () => {
    try {
      const response = await readSource(source, 'attachment');
      const downloadUrl = URL.createObjectURL(response.data);
      const link = document.createElement('a');
      link.href = downloadUrl;
      link.download = getDownloadName(getContentDisposition(response.headers), name);
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(downloadUrl);
    } catch (requestError) {
      toast.error(getErrorMessage(requestError));
    }
  };

  const openNewTab = () => {
    if (objectUrl) window.open(objectUrl, '_blank', 'noopener,noreferrer');
  };

  const toggleFullscreen = async () => {
    if (!viewerRef.current) return;
    if (document.fullscreenElement) {
      await document.exitFullscreen();
    } else {
      await viewerRef.current.requestFullscreen();
    }
  };

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-950/75 p-2 sm:p-5" role="dialog" aria-modal="true" aria-label={`Document viewer: ${name}`}>
      <div ref={viewerRef} className="flex h-[96vh] w-full max-w-6xl flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between gap-3 bg-[#1a3a6b] px-3 py-3 text-white sm:px-5">
          <div className="flex min-w-0 items-center gap-2">
            <FileText size={18} className="shrink-0" />
            <div className="min-w-0">
              <h2 className="truncate text-sm font-bold sm:text-base">{name}</h2>
              <p className="text-[11px] text-blue-100">{contentType || 'Document'}</p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {!loading && !error && previewKind === 'pdf' && (
              <>
                <button type="button" onClick={() => setPage((current) => Math.max(1, current - 1))} disabled={page === 1} className="rounded px-2 py-1 text-xs hover:bg-white/10 disabled:opacity-40" aria-label="Previous PDF page">‹ Page</button>
                <span className="px-1 text-xs">{page}</span>
                <button type="button" onClick={() => setPage((current) => current + 1)} className="rounded px-2 py-1 text-xs hover:bg-white/10" aria-label="Next PDF page">Page ›</button>
                <button type="button" onClick={() => setZoom((current) => Math.max(50, (typeof current === 'number' ? current : 100) - 25))} className="rounded p-1.5 hover:bg-white/10" aria-label="Zoom out"><Minus size={16} /></button>
                <button type="button" onClick={() => setZoom((current) => Math.min(200, (typeof current === 'number' ? current : 100) + 25))} className="rounded p-1.5 hover:bg-white/10" aria-label="Zoom in"><Plus size={16} /></button>
                <button type="button" onClick={() => setZoom('fit')} className="hidden rounded px-2 py-1 text-xs hover:bg-white/10 sm:block">Fit width</button>
              </>
            )}
            {!loading && !error && previewKind === 'image' && (
              <>
                <button type="button" onClick={() => setZoom((current) => Math.max(50, (typeof current === 'number' ? current : 100) - 25))} className="rounded p-1.5 hover:bg-white/10" aria-label="Zoom out"><Minus size={16} /></button>
                <button type="button" onClick={() => setZoom((current) => Math.min(300, (typeof current === 'number' ? current : 100) + 25))} className="rounded p-1.5 hover:bg-white/10" aria-label="Zoom in"><Plus size={16} /></button>
                <button type="button" onClick={() => setZoom('fit')} className="hidden rounded px-2 py-1 text-xs hover:bg-white/10 sm:block">Fit width</button>
              </>
            )}
            <button type="button" onClick={openNewTab} disabled={!objectUrl || previewKind === 'unsupported'} className="rounded p-1.5 hover:bg-white/10 disabled:opacity-40" title="Open in new tab"><ExternalLink size={16} /></button>
            <button type="button" onClick={download} className="rounded p-1.5 hover:bg-white/10" title="Download"><Download size={16} /></button>
            <button type="button" onClick={toggleFullscreen} disabled={loading || !!error} className="rounded p-1.5 hover:bg-white/10 disabled:opacity-40" title="Full screen"><Maximize size={16} /></button>
            <button type="button" onClick={onClose} className="rounded p-1.5 hover:bg-white/10" title="Close viewer"><X size={18} /></button>
          </div>
        </div>

        <div className="flex min-h-0 flex-1 items-center justify-center overflow-auto bg-slate-100 p-2 sm:p-4">
          {loading ? (
            <div className="flex items-center gap-3 text-sm font-medium text-slate-600"><Loader2 size={24} className="animate-spin text-[#1a3a6b]" /> Loading document...</div>
          ) : error ? (
            <div className="max-w-md rounded-lg border border-rose-200 bg-rose-50 p-5 text-center text-sm text-rose-800">
              <AlertCircle size={24} className="mx-auto mb-2" />
              {error}
            </div>
          ) : previewKind === 'pdf' ? (
            <iframe src={inlineSource} title={name} className="h-full w-full rounded border border-slate-300 bg-white" />
          ) : previewKind === 'image' ? (
            <img src={objectUrl} alt={name} className="max-h-full max-w-full object-contain" style={{ transform: `scale(${typeof zoom === 'number' ? zoom / 100 : 1})` }} />
          ) : (
            <div className="max-w-md rounded-lg border border-amber-200 bg-amber-50 p-5 text-center text-sm text-amber-900">
              <AlertCircle size={24} className="mx-auto mb-2" />
              Preview is not available for this file type. You can download the document instead.
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export const DocumentActions: React.FC<DocumentActionsProps> = ({ source, name, className = '', compact = false }) => {
  const [downloading, setDownloading] = useState(false);

  if (!source) return null;

  const download = async () => {
    setDownloading(true);
    try {
      const response = await readSource(source, 'attachment');
      const objectUrl = URL.createObjectURL(response.data);
      const link = document.createElement('a');
      link.href = objectUrl;
      link.download = getDownloadName(getContentDisposition(response.headers), name);
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
    } catch (error) {
      toast.error(getErrorMessage(error));
    } finally {
      setDownloading(false);
    }
  };

  const viewInNewTab = async () => {
    const isLocalUrl = typeof source === 'string' && (source.startsWith('blob:') || source.startsWith('data:'));
    const tab = window.open(
      typeof source === 'string' && !isLocalUrl ? documentUrl(source, 'inline') : '',
      '_blank',
    );
    if (!tab) {
      toast.error('Allow pop-ups to view this document in a new tab.');
      return;
    }
    tab.opener = null;

    try {
      if (source instanceof Blob) {
        tab.location.replace(URL.createObjectURL(source));
      } else if (isLocalUrl) {
        tab.location.replace(source);
      }
    } catch (error) {
      tab.close();
      toast.error(getErrorMessage(error));
    }
  };

  return (
    <>
      <span className={`inline-flex flex-wrap items-center gap-1.5 ${className}`}>
        <button type="button" onClick={viewInNewTab} className="inline-flex items-center gap-1 rounded border border-blue-200 bg-blue-50 px-2 py-1 text-xs font-semibold text-[#1a3a6b] hover:bg-blue-100">
          <FileText size={13} /> View
        </button>
        <button type="button" onClick={download} disabled={downloading} className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
          {downloading ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
          {compact ? '' : 'Download'}
        </button>
      </span>
    </>
  );
};
