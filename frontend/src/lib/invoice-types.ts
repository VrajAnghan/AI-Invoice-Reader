export type InvoiceStatus = "Approved" | "Needs Review" | "Rejected";

export interface InvoiceItemRecord {
  id?: number;
  invoice_id?: number;
  item_name: string | null;
  quantity: number | null;
  unit_price: number | null;
  item_amount: number | null;
}

export interface InvoiceRecord {
  id: number;
  vendor_name: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  gstin: string | null;
  subtotal: number | null;
  gst_amount: number | null;
  total_amount: number | null;
  status: InvoiceStatus;
  rejection_reason?: string | null;
  validation_errors: string[];
  file_path?: string | null;
  has_file: boolean;
  created_at: string;
  items: InvoiceItemRecord[];
}

export interface BatchFileResult {
  filename: string;
  success: boolean;
  error?: string | null;
  invoice_id?: number | null;
  saved: boolean;
  is_duplicate: boolean;
  status?: InvoiceStatus | null;
  validation_errors: string[];
}

export interface BatchUploadResponse {
  success: boolean;
  total_files: number;
  succeeded: number;
  failed: number;
  approved: number;
  needs_review: number;
  results: BatchFileResult[];
}

export interface HealthInfo {
  status: string;
  service: string;
  version: string;
  gemini_configured: boolean;
  model: string;
}

export interface PendingConfirmationInfo {
  confirmation_id: number;
  action: "approve_invoice" | "reject_invoice";
  invoice_id: number;
  invoice_number?: string | null;
  vendor_name?: string | null;
  total_amount?: number | null;
  reason?: string | null;
  expires_at: string;
}

export interface ChatResponse {
  conversation_id: string;
  response: string;
  requires_confirmation: boolean;
  pending_confirmation?: PendingConfirmationInfo | null;
  referenced_invoice_ids: number[];
  tools_used: string[];
}

export interface ChatMessageRecord {
  id: number;
  conversation_id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  tool_calls?: Array<{ name?: string }> | null;
  tool_results?: Array<{ result?: { referenced_invoice_ids?: number[] } }> | null;
  created_at: string;
}

export interface ChatHistoryResponse {
  conversation_id: string;
  messages: ChatMessageRecord[];
  pending_confirmation?: PendingConfirmationInfo | null;
}

export function formatMoney(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return (
    "₹" +
    Number(val).toLocaleString("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })
  );
}

export function statusBadgeClasses(status: InvoiceStatus): string {
  if (status === "Approved") {
    return "border-emerald-500/30 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300";
  }
  if (status === "Rejected") {
    return "border-rose-500/30 bg-rose-500/15 text-rose-700 dark:text-rose-300";
  }
  return "border-amber-500/40 bg-amber-500/15 text-amber-800 dark:text-amber-300";
}
