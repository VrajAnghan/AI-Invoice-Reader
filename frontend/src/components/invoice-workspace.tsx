"use client";

import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  IndianRupee,
  LayoutDashboard,
  RefreshCw,
  Search,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { useMemo, useRef, useState } from "react";
import {
  formatMoney,
  statusBadgeClasses,
  type BatchUploadResponse,
  type InvoiceRecord,
} from "@/lib/invoice-types";

const MAX_BYTES = 15 * 1024 * 1024;
const ALLOWED_EXT = [".pdf", ".jpg", ".jpeg", ".png"];

type FilterTab = "all" | "Approved" | "Needs Review" | "Rejected";
type SortField = "id" | "vendor_name" | "invoice_date" | "total_amount" | "status";

interface InvoiceWorkspaceProps {
  invoices: InvoiceRecord[];
  loading: boolean;
  backendError: boolean;
  onRefresh: () => Promise<void>;
  onOpenDetail: (invoiceId: number) => void;
  onSwitchToDashboards: () => void;
  onNotify: (msg: string, tone?: "success" | "warning" | "error" | "info") => void;
}

export function InvoiceWorkspace({
  invoices,
  loading,
  backendError,
  onRefresh,
  onOpenDetail,
  onSwitchToDashboards,
  onNotify,
}: InvoiceWorkspaceProps) {
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadPct, setUploadPct] = useState(0);
  const [batchResult, setBatchResult] = useState<BatchUploadResponse | null>(null);

  const [activeTab, setActiveTab] = useState<FilterTab>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [sortBy, setSortBy] = useState<SortField>("id");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  const [deleteTarget, setDeleteTarget] = useState<{ id: number; label: string } | null>(null);
  const [deleting, setDeleting] = useState(false);

  const fileInputRef = useRef<HTMLInputElement>(null);

  // KPI & analytics calculations
  const stats = useMemo(() => {
    const approved = invoices.filter((i) => i.status === "Approved");
    const review = invoices.filter((i) => i.status === "Needs Review");
    const rejected = invoices.filter((i) => i.status === "Rejected");
    const approvedSum = approved.reduce((acc, i) => acc + (Number(i.total_amount) || 0), 0);
    const total = invoices.length;
    const approvedPct = total ? Math.round((approved.length / total) * 100) : 0;

    const vendorMap = new Map<string, number>();
    for (const inv of invoices) {
      const name = inv.vendor_name || "Unknown Vendor";
      vendorMap.set(name, (vendorMap.get(name) ?? 0) + (Number(inv.total_amount) || 0));
    }
    const topVendors = Array.from(vendorMap.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 3);
    const maxVendorSpend = topVendors.length ? Math.max(topVendors[0]![1], 1) : 1;

    return {
      total,
      approvedCount: approved.length,
      reviewCount: review.length,
      rejectedCount: rejected.length,
      approvedSum,
      approvedPct,
      reviewPct: total ? 100 - approvedPct : 0,
      topVendors,
      maxVendorSpend,
    };
  }, [invoices]);

  // Filtered + sorted + paginated rows
  const { pageRows, totalRows, totalPages, startIdx } = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const filtered = invoices.filter((inv) => {
      if (activeTab !== "all" && inv.status !== activeTab) return false;
      if (!q) return true;
      return (
        (inv.vendor_name || "").toLowerCase().includes(q) ||
        (inv.invoice_number || "").toLowerCase().includes(q) ||
        (inv.gstin || "").toLowerCase().includes(q)
      );
    });

    const sorted = [...filtered].sort((a, b) => {
      if (sortBy === "total_amount" || sortBy === "id") {
        const va = Number(a[sortBy]) || 0;
        const vb = Number(b[sortBy]) || 0;
        return sortDir === "asc" ? va - vb : vb - va;
      }
      const va = String(a[sortBy] || "").toLowerCase();
      const vb = String(b[sortBy] || "").toLowerCase();
      return sortDir === "asc" ? va.localeCompare(vb) : vb.localeCompare(va);
    });

    const pages = Math.max(1, Math.ceil(sorted.length / pageSize));
    const safePage = Math.min(Math.max(1, page), pages);
    const start = (safePage - 1) * pageSize;

    return {
      pageRows: sorted.slice(start, start + pageSize),
      totalRows: sorted.length,
      totalPages: pages,
      startIdx: start,
    };
  }, [invoices, activeTab, searchQuery, sortBy, sortDir, page, pageSize]);

  const toggleSort = (col: SortField) => {
    if (sortBy === col) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortDir("asc");
    }
  };

  const addFiles = (incoming: FileList | null) => {
    if (!incoming) return;
    const valid: File[] = [];
    for (const f of Array.from(incoming)) {
      const dot = f.name.lastIndexOf(".");
      const ext = dot >= 0 ? f.name.slice(dot).toLowerCase() : "";
      if (!ALLOWED_EXT.includes(ext)) {
        onNotify(`Unsupported file "${f.name}". Allowed: PDF, JPG, PNG.`, "warning");
        continue;
      }
      if (f.size > MAX_BYTES) {
        onNotify(`"${f.name}" exceeds the 15 MB limit.`, "warning");
        continue;
      }
      if (!selectedFiles.some((sf) => sf.name === f.name && sf.size === f.size)) {
        valid.push(f);
      }
    }
    if (valid.length > 0) setSelectedFiles((prev) => [...prev, ...valid]);
  };

  const handleUpload = async () => {
    if (selectedFiles.length === 0 || uploading) return;
    setUploading(true);
    setUploadPct(0);

    const formData = new FormData();
    selectedFiles.forEach((f) => formData.append("files", f));

    try {
      const data = await new Promise<BatchUploadResponse>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/backend/upload/batch");
        xhr.upload.onprogress = (ev) => {
          if (ev.lengthComputable) {
            setUploadPct(Math.min(92, Math.round((ev.loaded / ev.total) * 90)));
          }
        };
        xhr.onload = () => {
          setUploadPct(100);
          try {
            const parsed = JSON.parse(xhr.responseText);
            if (xhr.status >= 200 && xhr.status < 300) resolve(parsed);
            else reject(new Error(parsed.detail || "Upload failed"));
          } catch {
            reject(new Error("Invalid server response"));
          }
        };
        xhr.onerror = () => reject(new Error("Network error during upload"));
        xhr.send(formData);
      });

      setBatchResult(data);
      setSelectedFiles([]);
      await onRefresh();
      onNotify(
        `Processed ${data.succeeded}/${data.total_files} file(s): ${data.approved} Approved, ${data.needs_review} Needs Review.`,
        data.failed > 0 ? "warning" : "success",
      );
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Upload failed.", "error");
    } finally {
      setUploading(false);
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget || deleting) return;
    setDeleting(true);
    try {
      const res = await fetch(`/api/backend/invoices/${deleteTarget.id}`, {
        method: "DELETE",
      });
      if (!res.ok) throw new Error("Delete failed");
      onNotify(`Invoice ${deleteTarget.label} deleted.`, "info");
      setDeleteTarget(null);
      await onRefresh();
    } catch {
      onNotify("Could not delete invoice.", "error");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="h-full overflow-y-auto bg-muted/20">
      <div className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6">
        {backendError && (
          <div className="flex items-center justify-between rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-700 dark:text-rose-300">
            <span className="font-medium">
              Unable to reach FastAPI backend at /api/backend. Ensure uvicorn is running on port 8000.
            </span>
            <button
              type="button"
              onClick={onRefresh}
              className="rounded-lg bg-rose-600 px-3 py-1 font-semibold text-white hover:bg-rose-700 cursor-pointer"
            >
              Retry
            </button>
          </div>
        )}

        {/* KPI Cards */}
        <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <div className="rounded-2xl border border-t-4 border-t-[#004d4d] bg-card p-4 shadow-xs">
            <div className="flex items-center justify-between">
              <p className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
                Total Invoices
              </p>
              <span className="flex size-7 items-center justify-center rounded-lg bg-[#004d4d]/10 text-[#004d4d] dark:text-teal-300">
                <FileText className="size-4" />
              </span>
            </div>
            <p className="mt-2 text-2xl font-bold tabular-nums">{stats.total}</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">Stored in SQLite</p>
          </div>

          <div className="rounded-2xl border border-t-4 border-t-[#20C9C3] bg-card p-4 shadow-xs">
            <div className="flex items-center justify-between">
              <p className="text-[11px] font-bold uppercase tracking-wider text-emerald-700 dark:text-emerald-300">
                Approved
              </p>
              <span className="flex size-7 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                <CheckCircle2 className="size-4" />
              </span>
            </div>
            <p className="mt-2 text-2xl font-bold tabular-nums">{stats.approvedCount}</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">Passed all checks</p>
          </div>

          <div className="rounded-2xl border border-t-4 border-t-amber-500 bg-card p-4 shadow-xs">
            <div className="flex items-center justify-between">
              <p className="text-[11px] font-bold uppercase tracking-wider text-amber-700 dark:text-amber-300">
                Needs Review
              </p>
              <span className="flex size-7 items-center justify-center rounded-lg bg-amber-500/15 text-amber-700 dark:text-amber-300">
                <AlertTriangle className="size-4" />
              </span>
            </div>
            <p className="mt-2 text-2xl font-bold tabular-nums">{stats.reviewCount}</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">Requires human check</p>
          </div>

          <div className="rounded-2xl border border-t-4 border-t-orange-600 bg-card p-4 shadow-xs">
            <div className="flex items-center justify-between">
              <p className="text-[11px] font-bold uppercase tracking-wider text-orange-700 dark:text-orange-300">
                Approved Value
              </p>
              <span className="flex size-7 items-center justify-center rounded-lg bg-orange-500/15 text-orange-700 dark:text-orange-300">
                <IndianRupee className="size-4" />
              </span>
            </div>
            <p className="mt-2 text-2xl font-bold tabular-nums">
              {formatMoney(stats.approvedSum)}
            </p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">Verified payables</p>
          </div>
        </section>

        {/* Analytics Strip */}
        <section className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="rounded-2xl border bg-card p-5 shadow-xs lg:col-span-5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-bold">Validation Pass Rate</span>
              <span className="rounded-full bg-teal-500/15 px-2.5 py-0.5 font-bold text-teal-800 dark:text-teal-300 tabular-nums">
                {stats.approvedPct}% Approved
              </span>
            </div>
            <div className="mt-3.5 flex h-3.5 w-full overflow-hidden rounded-full bg-muted">
              <div
                className="bg-[#20C9C3] transition-all duration-300"
                style={{ width: `${stats.approvedPct}%` }}
              />
              <div
                className="bg-amber-400 transition-all duration-300"
                style={{ width: `${stats.reviewPct}%` }}
              />
            </div>
            <div className="mt-3 flex items-center justify-between text-[11px] text-muted-foreground">
              <div className="flex items-center gap-4">
                <span className="inline-flex items-center gap-1.5">
                  <span className="size-2.5 rounded-full bg-[#20C9C3]" /> Approved
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="size-2.5 rounded-full bg-amber-400" /> Needs Review / Other
                </span>
              </div>
              <span className="tabular-nums">
                {stats.approvedCount} / {stats.total}
              </span>
            </div>
          </div>

          <div className="rounded-2xl border bg-card p-5 shadow-xs lg:col-span-7">
            <div className="mb-3 flex items-center justify-between text-xs">
              <span className="font-bold">Top Vendors by Total Value</span>
              <button
                type="button"
                onClick={onSwitchToDashboards}
                className="inline-flex items-center gap-1 font-semibold text-teal-700 hover:underline dark:text-teal-300 cursor-pointer"
              >
                <LayoutDashboard className="size-3.5" /> Open Live AI Dashboards →
              </button>
            </div>
            {stats.topVendors.length === 0 ? (
              <p className="text-xs text-muted-foreground">
                Upload invoices to see vendor spend distribution.
              </p>
            ) : (
              <div className="space-y-2.5">
                {stats.topVendors.map(([name, val], idx) => {
                  const pct = Math.max(4, Math.round((val / stats.maxVendorSpend) * 100));
                  const barCls =
                    idx === 0
                      ? "bg-[#004d4d]"
                      : idx === 1
                        ? "bg-[#20C9C3]"
                        : "bg-orange-600";
                  return (
                    <div key={name}>
                      <div className="mb-1 flex justify-between text-[11px]">
                        <span className="max-w-[65%] truncate font-medium">{name}</span>
                        <span className="font-bold tabular-nums">{formatMoney(val)}</span>
                      </div>
                      <div className="h-2.5 w-full overflow-hidden rounded-full bg-muted">
                        <div
                          className={`h-full rounded-full transition-all duration-300 ${barCls}`}
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </section>

        {/* Main Operations Grid */}
        <section className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Upload Panel */}
          <div className="lg:col-span-4">
            <div className="rounded-2xl border bg-card p-5 shadow-xs">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold">Upload Invoices</h2>
                <span className="rounded-md bg-teal-500/15 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-teal-800 dark:text-teal-300">
                  Multi-File
                </span>
              </div>
              <p className="mt-1 text-xs text-muted-foreground">
                Drag &amp; drop PDF, JPG, JPEG, or PNG files (English &amp; Hindi supported).
              </p>

              <div
                role="button"
                tabIndex={0}
                onClick={() => fileInputRef.current?.click()}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    fileInputRef.current?.click();
                  }
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOver(true);
                }}
                onDragLeave={() => setDragOver(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragOver(false);
                  addFiles(e.dataTransfer.files);
                }}
                className={`mt-4 flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-6 text-center transition ${
                  dragOver
                    ? "border-[#004d4d] bg-teal-500/15"
                    : "border-teal-500/50 bg-teal-500/5 hover:border-[#004d4d]"
                }`}
              >
                <div className="flex size-11 items-center justify-center rounded-full bg-[#004d4d] text-[#20C9C3]">
                  <UploadCloud className="size-5" />
                </div>
                <p className="mt-3 text-sm font-semibold">Drop invoices here or click to browse</p>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  Max 15 MB per file · Instant validation
                </p>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,.jpg,.jpeg,.png"
                  multiple
                  className="hidden"
                  onChange={(e) => {
                    addFiles(e.target.files);
                    e.target.value = "";
                  }}
                />
              </div>

              {selectedFiles.length > 0 && (
                <div className="mt-4 space-y-2">
                  <div className="flex items-center justify-between text-xs font-semibold">
                    <span>
                      {selectedFiles.length} file{selectedFiles.length > 1 ? "s" : ""} ready
                    </span>
                    <button
                      type="button"
                      onClick={() => setSelectedFiles([])}
                      className="text-rose-600 hover:underline cursor-pointer"
                    >
                      Clear all
                    </button>
                  </div>
                  <ul className="max-h-40 space-y-1.5 overflow-y-auto text-xs">
                    {selectedFiles.map((f, idx) => (
                      <li
                        key={`${f.name}-${idx}`}
                        className="flex items-center justify-between rounded-lg border bg-muted/40 px-2.5 py-1.5"
                      >
                        <span className="truncate font-medium">{f.name}</span>
                        <span className="ml-2 shrink-0 text-[11px] text-muted-foreground">
                          {(f.size / 1024).toFixed(0)} KB
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {uploading && (
                <div className="mt-4 space-y-1.5">
                  <div className="flex justify-between text-[11px] font-semibold">
                    <span>Extracting with Gemini...</span>
                    <span className="tabular-nums">{uploadPct}%</span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full rounded-full bg-[#20C9C3] transition-all duration-200"
                      style={{ width: `${uploadPct}%` }}
                    />
                  </div>
                </div>
              )}

              <button
                type="button"
                disabled={selectedFiles.length === 0 || uploading}
                onClick={handleUpload}
                className="mt-4 w-full rounded-xl bg-[#004d4d] px-4 py-2.5 text-xs font-bold text-white shadow-sm hover:bg-[#006666] disabled:cursor-not-allowed disabled:opacity-50 cursor-pointer transition"
              >
                {uploading ? "Processing..." : "Extract & Validate Invoices"}
              </button>

              {batchResult && (
                <div className="mt-4 space-y-2">
                  <div className="flex items-center justify-between">
                    <p className="text-xs font-bold">Latest Batch Results</p>
                    <button
                      type="button"
                      onClick={() => setBatchResult(null)}
                      className="text-[11px] text-muted-foreground hover:text-foreground cursor-pointer"
                    >
                      Dismiss
                    </button>
                  </div>
                  <div className="max-h-64 space-y-2 overflow-y-auto pr-0.5">
                    {batchResult.results.map((r, idx) => (
                      <div
                        key={idx}
                        className="rounded-xl border bg-muted/30 p-2.5 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate font-semibold">{r.filename}</span>
                          {r.success && r.status ? (
                            <span
                              className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${statusBadgeClasses(r.status)}`}
                            >
                              {r.status}
                            </span>
                          ) : (
                            <span className="shrink-0 rounded-full border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 text-[10px] font-semibold text-rose-600">
                              Failed
                            </span>
                          )}
                        </div>
                        {r.error && <p className="mt-1 text-[11px] text-rose-600">{r.error}</p>}
                        {r.invoice_id && (
                          <button
                            type="button"
                            onClick={() => onOpenDetail(r.invoice_id!)}
                            className="mt-1 text-[11px] font-semibold text-teal-700 hover:underline dark:text-teal-300 cursor-pointer"
                          >
                            Review Invoice #{r.invoice_id} →
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Stored Invoices Table */}
          <div className="lg:col-span-8">
            <div className="flex flex-col overflow-hidden rounded-2xl border bg-card shadow-xs">
              <div className="flex flex-col gap-3 border-b bg-muted/30 p-4 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex flex-wrap items-center gap-1 rounded-xl bg-muted p-1">
                  {(
                    [
                      ["all", `All (${stats.total})`],
                      ["Approved", `Approved (${stats.approvedCount})`],
                      ["Needs Review", `Needs Review (${stats.reviewCount})`],
                      ["Rejected", `Rejected (${stats.rejectedCount})`],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => {
                        setActiveTab(key);
                        setPage(1);
                      }}
                      className={`rounded-lg px-2.5 py-1.5 text-xs transition cursor-pointer ${
                        activeTab === key
                          ? "bg-[#004d4d] font-semibold text-white shadow-xs"
                          : "font-medium text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <div className="flex items-center gap-2">
                  <div className="relative flex-1 sm:flex-initial">
                    <Search className="pointer-events-none absolute left-2.5 top-2 size-3.5 text-muted-foreground" />
                    <input
                      type="text"
                      value={searchQuery}
                      onChange={(e) => {
                        setSearchQuery(e.target.value);
                        setPage(1);
                      }}
                      placeholder="Search vendor, invoice #, GSTIN..."
                      className="w-full rounded-xl border bg-background py-1.5 pl-8 pr-3 text-xs focus:outline-none focus:ring-2 focus:ring-teal-500 sm:w-56"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={onRefresh}
                    title="Refresh invoices"
                    className="rounded-xl border bg-background p-1.5 hover:bg-accent cursor-pointer"
                  >
                    <RefreshCw className={`size-4 ${loading ? "animate-spin" : ""}`} />
                  </button>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b bg-muted/40 text-[11px] font-bold uppercase tracking-wider text-muted-foreground">
                    <tr>
                      <th
                        onClick={() => toggleSort("vendor_name")}
                        className="cursor-pointer select-none px-4 py-3 hover:text-foreground"
                      >
                        Vendor {sortBy === "vendor_name" ? (sortDir === "asc" ? "↑" : "↓") : ""}
                      </th>
                      <th className="px-4 py-3">Invoice #</th>
                      <th
                        onClick={() => toggleSort("invoice_date")}
                        className="cursor-pointer select-none px-4 py-3 hover:text-foreground"
                      >
                        Date {sortBy === "invoice_date" ? (sortDir === "asc" ? "↑" : "↓") : ""}
                      </th>
                      <th className="px-4 py-3">GSTIN</th>
                      <th
                        onClick={() => toggleSort("total_amount")}
                        className="cursor-pointer select-none px-4 py-3 text-right hover:text-foreground"
                      >
                        Total {sortBy === "total_amount" ? (sortDir === "asc" ? "↑" : "↓") : ""}
                      </th>
                      <th
                        onClick={() => toggleSort("status")}
                        className="cursor-pointer select-none px-4 py-3 hover:text-foreground"
                      >
                        Status {sortBy === "status" ? (sortDir === "asc" ? "↑" : "↓") : ""}
                      </th>
                      <th className="px-4 py-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {loading && invoices.length === 0 ? (
                      <tr>
                        <td colSpan={7} className="px-4 py-12 text-center text-muted-foreground">
                          Loading invoices...
                        </td>
                      </tr>
                    ) : pageRows.length === 0 ? (
                      <tr>
                        <td colSpan={7} className="px-4 py-12 text-center text-muted-foreground">
                          No invoices match this filter or search query.
                        </td>
                      </tr>
                    ) : (
                      pageRows.map((inv) => (
                        <tr key={inv.id} className="transition hover:bg-muted/30">
                          <td className="px-4 py-3 font-semibold">
                            {inv.vendor_name || "—"}
                          </td>
                          <td className="px-4 py-3 font-mono text-muted-foreground">
                            {inv.invoice_number || "—"}
                          </td>
                          <td className="px-4 py-3 text-muted-foreground tabular-nums">
                            {inv.invoice_date || "—"}
                          </td>
                          <td className="px-4 py-3 font-mono text-muted-foreground">
                            {inv.gstin || "—"}
                          </td>
                          <td className="px-4 py-3 text-right font-bold tabular-nums">
                            {formatMoney(inv.total_amount)}
                          </td>
                          <td className="px-4 py-3">
                            <span
                              className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${statusBadgeClasses(inv.status)}`}
                            >
                              {inv.status}
                            </span>
                          </td>
                          <td className="space-x-2.5 whitespace-nowrap px-4 py-3 text-right">
                            <button
                              type="button"
                              onClick={() => onOpenDetail(inv.id)}
                              className="font-semibold text-teal-700 hover:underline dark:text-teal-300 cursor-pointer"
                            >
                              Review
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                setDeleteTarget({
                                  id: inv.id,
                                  label: inv.invoice_number || `#${inv.id}`,
                                })
                              }
                              className="font-semibold text-rose-600 hover:underline cursor-pointer"
                            >
                              Delete
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              {/* Pagination Footer */}
              <div className="flex flex-col gap-2 border-t bg-muted/30 px-4 py-3 text-xs text-muted-foreground sm:flex-row sm:items-center sm:justify-between">
                <span className="tabular-nums">
                  {totalRows > 0
                    ? `Showing ${startIdx + 1}–${Math.min(startIdx + pageSize, totalRows)} of ${totalRows} invoice${totalRows > 1 ? "s" : ""}`
                    : "Showing 0 invoices"}
                </span>
                <div className="flex items-center gap-2">
                  <select
                    value={pageSize}
                    onChange={(e) => {
                      setPageSize(Number(e.target.value));
                      setPage(1);
                    }}
                    className="rounded-lg border bg-background px-2 py-1 text-xs"
                  >
                    <option value={10}>10 / page</option>
                    <option value={25}>25 / page</option>
                    <option value={50}>50 / page</option>
                  </select>
                  <button
                    type="button"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    className="rounded-lg border bg-background px-2.5 py-1 font-medium hover:bg-accent disabled:opacity-40 cursor-pointer"
                  >
                    Prev
                  </button>
                  <span className="px-1 font-semibold text-foreground tabular-nums">
                    {page} / {totalPages}
                  </span>
                  <button
                    type="button"
                    disabled={page >= totalPages}
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    className="rounded-lg border bg-background px-2.5 py-1 font-medium hover:bg-accent disabled:opacity-40 cursor-pointer"
                  >
                    Next
                  </button>
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>

      {/* Delete Confirmation Modal */}
      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4 backdrop-blur-[2px]">
          <div className="w-full max-w-md space-y-4 rounded-2xl border bg-card p-6 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-rose-500/15 text-rose-600">
                <Trash2 className="size-5" />
              </div>
              <div>
                <h3 className="text-sm font-bold">Delete Invoice</h3>
                <p className="mt-1 text-xs text-muted-foreground">
                  Are you sure you want to permanently remove invoice {deleteTarget.label} and its
                  original file?
                </p>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setDeleteTarget(null)}
                className="rounded-xl border bg-background px-4 py-2 text-xs font-semibold hover:bg-accent cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deleting}
                onClick={confirmDelete}
                className="rounded-xl bg-rose-600 px-4 py-2 text-xs font-bold text-white hover:bg-rose-700 disabled:opacity-50 cursor-pointer"
              >
                {deleting ? "Deleting..." : "Delete Permanently"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
