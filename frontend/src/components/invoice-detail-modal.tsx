"use client";

import { ExternalLink, Pencil, Plus, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import {
  formatMoney,
  statusBadgeClasses,
  type InvoiceItemRecord,
  type InvoiceRecord,
} from "@/lib/invoice-types";

interface InvoiceDetailModalProps {
  invoice: InvoiceRecord | null;
  onClose: () => void;
  onUpdated: (updated: InvoiceRecord) => void;
  onNotify: (msg: string, tone?: "success" | "warning" | "error" | "info") => void;
}

export function InvoiceDetailModal({
  invoice,
  onClose,
  onUpdated,
  onNotify,
}: InvoiceDetailModalProps) {
  const [editMode, setEditMode] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [vendorName, setVendorName] = useState("");
  const [invoiceNumber, setInvoiceNumber] = useState("");
  const [invoiceDate, setInvoiceDate] = useState("");
  const [gstin, setGstin] = useState("");
  const [subtotal, setSubtotal] = useState("");
  const [gstAmount, setGstAmount] = useState("");
  const [totalAmount, setTotalAmount] = useState("");
  const [items, setItems] = useState<InvoiceItemRecord[]>([]);

  useEffect(() => {
    if (!invoice) return;
    setEditMode(false);
    setErrorMsg(null);
    setVendorName(invoice.vendor_name ?? "");
    setInvoiceNumber(invoice.invoice_number ?? "");
    setInvoiceDate(invoice.invoice_date ?? "");
    setGstin(invoice.gstin ?? "");
    setSubtotal(invoice.subtotal !== null && invoice.subtotal !== undefined ? String(invoice.subtotal) : "");
    setGstAmount(invoice.gst_amount !== null && invoice.gst_amount !== undefined ? String(invoice.gst_amount) : "");
    setTotalAmount(invoice.total_amount !== null && invoice.total_amount !== undefined ? String(invoice.total_amount) : "");
    setItems(
      (invoice.items ?? []).map((it) => ({
        item_name: it.item_name ?? "",
        quantity: it.quantity ?? null,
        unit_price: it.unit_price ?? null,
        item_amount: it.item_amount ?? null,
      })),
    );
  }, [invoice]);

  useEffect(() => {
    if (!invoice) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [invoice, onClose]);

  if (!invoice) return null;

  const fileUrl = invoice.has_file ? `/api/backend/invoices/${invoice.id}/file?t=${invoice.created_at}` : null;
  const isPdf = (invoice.file_path ?? "").toLowerCase().endsWith(".pdf");

  const updateItemField = (
    idx: number,
    field: keyof InvoiceItemRecord,
    rawVal: string,
  ) => {
    setItems((prev) =>
      prev.map((it, i) => {
        if (i !== idx) return it;
        const next: InvoiceItemRecord = {
          ...it,
          [field]: field === "item_name" ? rawVal : rawVal === "" ? null : Number(rawVal),
        };
        if (
          (field === "quantity" || field === "unit_price") &&
          next.quantity !== null &&
          next.unit_price !== null
        ) {
          next.item_amount = Number((next.quantity * next.unit_price).toFixed(2));
        }
        return next;
      }),
    );
  };

  const autoCalcTotals = () => {
    const itemsSum = items.reduce((acc, it) => acc + (Number(it.item_amount) || 0), 0);
    const nextSub = items.length > 0 ? itemsSum : Number(subtotal || 0);
    if (items.length > 0) setSubtotal(nextSub.toFixed(2));
    const gstVal = Number(gstAmount || 0);
    setTotalAmount((nextSub + gstVal).toFixed(2));
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setErrorMsg(null);
    const numOrNull = (v: string) => (v.trim() === "" ? null : Number(v));

    try {
      const res = await fetch(`/api/backend/invoices/${invoice.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          vendor_name: vendorName.trim() || null,
          invoice_number: invoiceNumber.trim() || null,
          invoice_date: invoiceDate.trim() || null,
          gstin: gstin.trim() || null,
          subtotal: numOrNull(subtotal),
          gst_amount: numOrNull(gstAmount),
          total_amount: numOrNull(totalAmount),
          items,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setErrorMsg(data.detail || "Failed to update invoice.");
        return;
      }
      setEditMode(false);
      onUpdated(data);
      onNotify(
        `Invoice #${invoice.id} updated — Status: ${data.status}`,
        data.status === "Approved" ? "success" : "warning",
      );
    } catch {
      setErrorMsg("Network error while saving invoice.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4 backdrop-blur-[2px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex max-h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border bg-card text-card-foreground shadow-2xl">
        {/* Header */}
        <div className="flex shrink-0 items-center justify-between border-b bg-muted/40 px-5 py-3.5">
          <div className="flex min-w-0 items-center gap-3">
            <div className="min-w-0">
              <h3 className="truncate text-sm font-bold">
                {invoice.vendor_name || "Unknown Vendor"} — {invoice.invoice_number || "No Invoice #"}
              </h3>
              <p className="text-xs text-muted-foreground">
                Stored ID #{invoice.id} · Created{" "}
                {(invoice.created_at || "").slice(0, 19).replace("T", " ")}
              </p>
            </div>
            <span
              className={`inline-flex shrink-0 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${statusBadgeClasses(invoice.status)}`}
            >
              {invoice.status}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {fileUrl && (
              <a
                href={fileUrl}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 rounded-lg border bg-background px-3 py-1.5 text-xs font-medium hover:bg-accent"
              >
                Open Original
                <ExternalLink className="size-3.5" />
              </a>
            )}
            <button
              type="button"
              onClick={() => setEditMode((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-teal-500/40 bg-teal-500/10 px-3 py-1.5 text-xs font-semibold text-teal-800 hover:bg-teal-500/20 dark:text-teal-300 cursor-pointer"
            >
              <Pencil className="size-3.5" />
              {editMode ? "Cancel Edit" : "Edit & Re-Validate"}
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close modal"
              className="rounded-lg p-1.5 text-muted-foreground hover:bg-accent hover:text-foreground cursor-pointer"
            >
              <X className="size-4" />
            </button>
          </div>
        </div>

        {/* Side-by-Side Body */}
        <div className="grid min-h-0 flex-1 grid-cols-1 overflow-hidden lg:grid-cols-12">
          {/* Original Document Preview */}
          <div className="flex min-h-[260px] items-center justify-center overflow-auto border-b bg-muted/30 p-3 lg:col-span-6 lg:border-b-0 lg:border-r">
            {!fileUrl ? (
              <span className="p-6 text-center text-xs text-muted-foreground">
                Original file preview is not stored for this record.
              </span>
            ) : isPdf ? (
              <iframe
                src={fileUrl}
                title={`Invoice ${invoice.id} PDF`}
                className="h-full min-h-[420px] w-full rounded-xl border bg-white"
              />
            ) : (
              <img
                src={fileUrl}
                alt={`Invoice ${invoice.id}`}
                className="max-h-[72vh] w-auto rounded-xl border object-contain shadow-sm"
              />
            )}
          </div>

          {/* Details / Edit Form */}
          <div className="space-y-4 overflow-y-auto p-5 text-xs lg:col-span-6">
            {invoice.status === "Rejected" && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-rose-800 dark:text-rose-200">
                <p className="font-bold">Invoice Rejected</p>
                {invoice.rejection_reason && (
                  <p className="mt-0.5">Reason: {invoice.rejection_reason}</p>
                )}
              </div>
            )}

            {invoice.validation_errors.length > 0 ? (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-amber-900 dark:text-amber-200">
                <p className="mb-1 font-bold">
                  Validation Issues ({invoice.validation_errors.length})
                </p>
                <ul className="list-disc space-y-1 pl-4">
                  {invoice.validation_errors.map((err, idx) => (
                    <li key={idx}>{err}</li>
                  ))}
                </ul>
              </div>
            ) : (
              <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 font-semibold text-emerald-800 dark:text-emerald-200">
                All deterministic validation checks passed.
              </div>
            )}

            {editMode ? (
              <form onSubmit={handleSave} className="space-y-4">
                {errorMsg && (
                  <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-rose-700 dark:text-rose-300">
                    {errorMsg}
                  </div>
                )}

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold">Vendor Name</label>
                    <input
                      value={vendorName}
                      onChange={(e) => setVendorName(e.target.value)}
                      className="w-full rounded-lg border bg-background px-2.5 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold">Invoice Number</label>
                    <input
                      value={invoiceNumber}
                      onChange={(e) => setInvoiceNumber(e.target.value)}
                      className="w-full rounded-lg border bg-background px-2.5 py-1.5 font-mono text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold">
                      Invoice Date (YYYY-MM-DD)
                    </label>
                    <input
                      value={invoiceDate}
                      onChange={(e) => setInvoiceDate(e.target.value)}
                      className="w-full rounded-lg border bg-background px-2.5 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold">
                      GSTIN (15 characters)
                    </label>
                    <input
                      value={gstin}
                      onChange={(e) => setGstin(e.target.value)}
                      className="w-full rounded-lg border bg-background px-2.5 py-1.5 font-mono text-xs uppercase focus:outline-none focus:ring-2 focus:ring-teal-500"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold">Subtotal</label>
                    <input
                      type="number"
                      step="0.01"
                      value={subtotal}
                      onChange={(e) => setSubtotal(e.target.value)}
                      className="w-full rounded-lg border bg-background px-2.5 py-1.5 text-xs tabular-nums focus:outline-none focus:ring-2 focus:ring-teal-500"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-semibold">GST Amount</label>
                    <input
                      type="number"
                      step="0.01"
                      value={gstAmount}
                      onChange={(e) => setGstAmount(e.target.value)}
                      className="w-full rounded-lg border bg-background px-2.5 py-1.5 text-xs tabular-nums focus:outline-none focus:ring-2 focus:ring-teal-500"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <div className="mb-1 flex items-center justify-between">
                      <label className="text-[11px] font-semibold">Total Amount</label>
                      <button
                        type="button"
                        onClick={autoCalcTotals}
                        className="text-[11px] font-semibold text-teal-700 hover:underline dark:text-teal-300 cursor-pointer"
                      >
                        Auto-calc from items + GST
                      </button>
                    </div>
                    <input
                      type="number"
                      step="0.01"
                      value={totalAmount}
                      onChange={(e) => setTotalAmount(e.target.value)}
                      className="w-full rounded-lg border bg-background px-2.5 py-1.5 text-xs font-bold tabular-nums focus:outline-none focus:ring-2 focus:ring-teal-500"
                    />
                  </div>
                </div>

                {/* Line Items Editor */}
                <div className="rounded-xl border bg-muted/30 p-3">
                  <div className="mb-2 flex items-center justify-between">
                    <span className="font-bold">Line Items</span>
                    <button
                      type="button"
                      onClick={() =>
                        setItems((prev) => [
                          ...prev,
                          { item_name: "", quantity: 1, unit_price: 0, item_amount: 0 },
                        ])
                      }
                      className="inline-flex items-center gap-1 rounded-lg bg-primary px-2.5 py-1 text-[11px] font-semibold text-primary-foreground cursor-pointer"
                    >
                      <Plus className="size-3" /> Add Item
                    </button>
                  </div>
                  <table className="w-full text-left">
                    <thead className="text-[10px] uppercase text-muted-foreground">
                      <tr>
                        <th className="pb-1">Item</th>
                        <th className="pb-1 text-right">Qty</th>
                        <th className="pb-1 text-right">Rate</th>
                        <th className="pb-1 text-right">Amount</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {items.length === 0 ? (
                        <tr>
                          <td colSpan={5} className="py-3 text-center text-muted-foreground">
                            No line items. Click &quot;Add Item&quot; above.
                          </td>
                        </tr>
                      ) : (
                        items.map((it, idx) => (
                          <tr key={idx} className="border-t">
                            <td className="py-1.5 pr-1.5">
                              <input
                                value={it.item_name ?? ""}
                                onChange={(e) => updateItemField(idx, "item_name", e.target.value)}
                                placeholder="Description"
                                className="w-full rounded border bg-background px-2 py-1 text-xs"
                              />
                            </td>
                            <td className="w-16 px-1 py-1.5">
                              <input
                                type="number"
                                step="0.01"
                                value={it.quantity ?? ""}
                                onChange={(e) => updateItemField(idx, "quantity", e.target.value)}
                                className="w-full rounded border bg-background px-1.5 py-1 text-right text-xs tabular-nums"
                              />
                            </td>
                            <td className="w-20 px-1 py-1.5">
                              <input
                                type="number"
                                step="0.01"
                                value={it.unit_price ?? ""}
                                onChange={(e) => updateItemField(idx, "unit_price", e.target.value)}
                                className="w-full rounded border bg-background px-1.5 py-1 text-right text-xs tabular-nums"
                              />
                            </td>
                            <td className="w-24 px-1 py-1.5">
                              <input
                                type="number"
                                step="0.01"
                                value={it.item_amount ?? ""}
                                onChange={(e) => updateItemField(idx, "item_amount", e.target.value)}
                                className="w-full rounded border bg-background px-1.5 py-1 text-right text-xs font-semibold tabular-nums"
                              />
                            </td>
                            <td className="py-1.5 pl-1 text-right">
                              <button
                                type="button"
                                onClick={() => setItems((prev) => prev.filter((_, i) => i !== idx))}
                                className="rounded p-1 text-rose-600 hover:bg-rose-500/10 cursor-pointer"
                              >
                                <Trash2 className="size-3.5" />
                              </button>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>

                <div className="flex justify-end pt-1">
                  <button
                    type="submit"
                    disabled={saving}
                    className="rounded-xl bg-[#004d4d] px-4 py-2 text-xs font-bold text-white hover:bg-[#006666] disabled:opacity-50 cursor-pointer"
                  >
                    {saving ? "Saving..." : "Save & Re-Validate"}
                  </button>
                </div>
              </form>
            ) : (
              <>
                <div className="grid grid-cols-2 gap-3 rounded-xl border bg-muted/30 p-4 sm:grid-cols-3">
                  <div>
                    <span className="block text-muted-foreground">Vendor</span>
                    <span className="font-semibold">{invoice.vendor_name || "—"}</span>
                  </div>
                  <div>
                    <span className="block text-muted-foreground">Invoice #</span>
                    <span className="font-mono font-semibold">{invoice.invoice_number || "—"}</span>
                  </div>
                  <div>
                    <span className="block text-muted-foreground">Invoice Date</span>
                    <span className="font-semibold tabular-nums">{invoice.invoice_date || "—"}</span>
                  </div>
                  <div>
                    <span className="block text-muted-foreground">GSTIN</span>
                    <span className="font-mono font-semibold">{invoice.gstin || "—"}</span>
                  </div>
                  <div>
                    <span className="block text-muted-foreground">Subtotal</span>
                    <span className="font-semibold tabular-nums">{formatMoney(invoice.subtotal)}</span>
                  </div>
                  <div>
                    <span className="block text-muted-foreground">GST Amount</span>
                    <span className="font-semibold tabular-nums">{formatMoney(invoice.gst_amount)}</span>
                  </div>
                  <div className="col-span-2 flex items-center justify-between border-t pt-2.5 sm:col-span-3">
                    <span className="font-semibold">Grand Total</span>
                    <span className="text-sm font-bold text-teal-700 dark:text-teal-300 tabular-nums">
                      {formatMoney(invoice.total_amount)}
                    </span>
                  </div>
                </div>

                <div>
                  <p className="mb-2 font-bold">Line Items ({invoice.items.length})</p>
                  <div className="overflow-x-auto rounded-xl border">
                    <table className="w-full text-left">
                      <thead className="border-b bg-muted/40 text-[11px] uppercase text-muted-foreground">
                        <tr>
                          <th className="px-3 py-2">Description</th>
                          <th className="px-2 py-2 text-right">Qty</th>
                          <th className="px-2 py-2 text-right">Unit Price</th>
                          <th className="px-3 py-2 text-right">Amount</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y">
                        {invoice.items.length === 0 ? (
                          <tr>
                            <td colSpan={4} className="py-4 text-center text-muted-foreground">
                              No line items extracted.
                            </td>
                          </tr>
                        ) : (
                          invoice.items.map((it, idx) => (
                            <tr key={it.id ?? idx}>
                              <td className="px-3 py-2 font-medium">{it.item_name || "—"}</td>
                              <td className="px-2 py-2 text-right text-muted-foreground tabular-nums">
                                {it.quantity ?? "—"}
                              </td>
                              <td className="px-2 py-2 text-right text-muted-foreground tabular-nums">
                                {formatMoney(it.unit_price)}
                              </td>
                              <td className="px-3 py-2 text-right font-semibold tabular-nums">
                                {formatMoney(it.item_amount)}
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
