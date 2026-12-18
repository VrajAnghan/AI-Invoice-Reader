import type { DataTool } from "@openuidev/server";
import { z } from "zod";

const INVOICE_API_URL = (process.env.INVOICE_API_URL || "http://127.0.0.1:8000").replace(
  /\/+$/,
  "",
);

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

type RawInvoice = {
  id: number;
  vendor_name: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  gstin: string | null;
  subtotal: number | null;
  gst_amount: number | null;
  total_amount: number | null;
  status: "Approved" | "Needs Review" | "Rejected";
  rejection_reason?: string | null;
  validation_errors: string[];
  created_at: string;
  items: Array<{
    id: number;
    item_name: string | null;
    quantity: number | null;
    unit_price: number | null;
    item_amount: number | null;
  }>;
};

const round2 = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100;
const cleanStr = (v?: string | null) => {
  const s = (v ?? "").trim();
  return s.length > 0 ? s : undefined;
};

async function fetchAllInvoices(signal?: AbortSignal): Promise<RawInvoice[]> {
  const res = await fetch(`${INVOICE_API_URL}/invoices`, {
    signal,
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`FastAPI /invoices returned ${res.status}`);
  }
  return (await res.json()) as RawInvoice[];
}

function filterInvoices(
  invoices: RawInvoice[],
  opts: { status?: string | null; vendor?: string | null; month?: string | null },
): RawInvoice[] {
  const status = cleanStr(opts.status);
  const vendor = cleanStr(opts.vendor)?.toLowerCase();
  const month = cleanStr(opts.month);

  return invoices.filter((inv) => {
    if (status && status.toLowerCase() !== "all" && inv.status !== status) return false;
    if (vendor && !(inv.vendor_name || "").toLowerCase().includes(vendor)) return false;
    if (month && !(inv.invoice_date || "").startsWith(month)) return false;
    return true;
  });
}

const overviewParams = z.object({
  status: z.string().nullable().optional().describe("Optional status filter: all, Approved, Needs Review, or Rejected."),
  vendor: z.string().nullable().optional().describe("Optional vendor name substring filter."),
});

const vendorParams = z.object({
  status: z.string().nullable().optional().describe("Optional status filter: all, Approved, Needs Review, or Rejected."),
  limit: z.number().nullable().optional().describe("Maximum number of vendors to return (1-50, default 10)."),
});

const monthlyParams = z.object({
  status: z.string().nullable().optional().describe("Optional status filter: all, Approved, Needs Review, or Rejected."),
  vendor: z.string().nullable().optional().describe("Optional vendor name substring filter."),
});

const listParams = z.object({
  status: z.string().nullable().optional().describe("Optional status filter: all, Approved, Needs Review, or Rejected."),
  vendor: z.string().nullable().optional().describe("Optional vendor name substring filter."),
  month: z.string().nullable().optional().describe("Optional YYYY-MM month prefix filter, e.g. 2026-11."),
  sort_by: z.string().nullable().optional().describe("Sort field: total_amount, invoice_date, or id (default total_amount)."),
  limit: z.number().nullable().optional().describe("Maximum invoices to return (1-100, default 25)."),
});

export const invoiceTools: Record<string, DataTool> = {
  get_invoice_overview: {
    description:
      "Overall invoice KPIs, total spend, GST paid, and status counts (Approved, Needs Review, Rejected), filterable by status and vendor.",
    parameters: z.toJSONSchema(overviewParams),
    output: {
      total_invoices: 19,
      total_amount: 641650.25,
      total_subtotal: 557616.0,
      total_gst: 96274.78,
      currency: "INR",
      status_breakdown: [
        { status: "Approved", count: 5, total_amount: 180000.0 },
        { status: "Needs Review", count: 12, total_amount: 420000.25 },
        { status: "Rejected", count: 2, total_amount: 41650.0 },
      ],
      unparsed_date_count: 4,
    },
    execute: async (args, _context, { signal }) => {
      const parsed = overviewParams.parse(args ?? {});
      const all = await fetchAllInvoices(signal);
      const filtered = filterInvoices(all, parsed);

      let totalAmount = 0;
      let totalSubtotal = 0;
      let totalGst = 0;
      let unparsedDates = 0;
      const byStatus = new Map<string, { count: number; total_amount: number }>();

      for (const s of ["Approved", "Needs Review", "Rejected"]) {
        byStatus.set(s, { count: 0, total_amount: 0 });
      }

      for (const inv of filtered) {
        const amt = Number(inv.total_amount) || 0;
        totalAmount += amt;
        totalSubtotal += Number(inv.subtotal) || 0;
        totalGst += Number(inv.gst_amount) || 0;
        if (!inv.invoice_date || !ISO_DATE_RE.test(inv.invoice_date)) {
          unparsedDates += 1;
        }
        const entry = byStatus.get(inv.status) ?? { count: 0, total_amount: 0 };
        entry.count += 1;
        entry.total_amount += amt;
        byStatus.set(inv.status, entry);
      }

      return {
        total_invoices: filtered.length,
        total_amount: round2(totalAmount),
        total_subtotal: round2(totalSubtotal),
        total_gst: round2(totalGst),
        currency: "INR",
        status_breakdown: Array.from(byStatus.entries()).map(([status, v]) => ({
          status,
          count: v.count,
          total_amount: round2(v.total_amount),
        })),
        unparsed_date_count: unparsedDates,
      };
    },
  },

  get_spending_by_vendor: {
    description:
      "Vendor spending breakdown with invoice count, subtotal, GST, and total amount in INR, filterable by status and limit.",
    parameters: z.toJSONSchema(vendorParams),
    output: {
      vendors: [
        {
          vendor_name: "Mahalaxmi Trading Company",
          invoice_count: 8,
          subtotal: 342065.36,
          gst_amount: 61571.77,
          total_amount: 403637.13,
        },
      ],
    },
    execute: async (args, _context, { signal }) => {
      const parsed = vendorParams.parse(args ?? {});
      const limit = Math.min(Math.max(Math.round(parsed.limit ?? 10), 1), 50);
      const all = await fetchAllInvoices(signal);
      const filtered = filterInvoices(all, { status: parsed.status });

      const map = new Map<
        string,
        { invoice_count: number; subtotal: number; gst_amount: number; total_amount: number }
      >();

      for (const inv of filtered) {
        const name = inv.vendor_name || "Unknown Vendor";
        const cur = map.get(name) ?? {
          invoice_count: 0,
          subtotal: 0,
          gst_amount: 0,
          total_amount: 0,
        };
        cur.invoice_count += 1;
        cur.subtotal += Number(inv.subtotal) || 0;
        cur.gst_amount += Number(inv.gst_amount) || 0;
        cur.total_amount += Number(inv.total_amount) || 0;
        map.set(name, cur);
      }

      const vendors = Array.from(map.entries())
        .map(([vendor_name, v]) => ({
          vendor_name,
          invoice_count: v.invoice_count,
          subtotal: round2(v.subtotal),
          gst_amount: round2(v.gst_amount),
          total_amount: round2(v.total_amount),
        }))
        .sort((a, b) => b.total_amount - a.total_amount)
        .slice(0, limit);

      return { vendors };
    },
  },

  get_monthly_spending: {
    description:
      "Monthly invoice spending trend (YYYY-MM) with invoice count, subtotal, GST, and total amount in INR, filterable by status and vendor.",
    parameters: z.toJSONSchema(monthlyParams),
    output: {
      months: [
        { month: "2026-09", invoice_count: 4, subtotal: 190000.0, gst_amount: 34200.0, total_amount: 224200.0 },
        { month: "2026-10", invoice_count: 6, subtotal: 210000.0, gst_amount: 37800.0, total_amount: 247800.0 },
        { month: "2026-11", invoice_count: 4, subtotal: 105232.0, gst_amount: 18941.8, total_amount: 124173.8 },
      ],
      excluded_unparsed_date_count: 4,
    },
    execute: async (args, _context, { signal }) => {
      const parsed = monthlyParams.parse(args ?? {});
      const all = await fetchAllInvoices(signal);
      const filtered = filterInvoices(all, parsed);

      const map = new Map<
        string,
        { invoice_count: number; subtotal: number; gst_amount: number; total_amount: number }
      >();
      let excluded = 0;

      for (const inv of filtered) {
        if (!inv.invoice_date || !ISO_DATE_RE.test(inv.invoice_date)) {
          excluded += 1;
          continue;
        }
        const month = inv.invoice_date.slice(0, 7);
        const cur = map.get(month) ?? {
          invoice_count: 0,
          subtotal: 0,
          gst_amount: 0,
          total_amount: 0,
        };
        cur.invoice_count += 1;
        cur.subtotal += Number(inv.subtotal) || 0;
        cur.gst_amount += Number(inv.gst_amount) || 0;
        cur.total_amount += Number(inv.total_amount) || 0;
        map.set(month, cur);
      }

      const months = Array.from(map.entries())
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([month, v]) => ({
          month,
          invoice_count: v.invoice_count,
          subtotal: round2(v.subtotal),
          gst_amount: round2(v.gst_amount),
          total_amount: round2(v.total_amount),
        }));

      return { months, excluded_unparsed_date_count: excluded };
    },
  },

  list_invoices: {
    description:
      "Detailed invoice rows with vendor, invoice number, date, GSTIN, amounts, status, and validation issue count, filterable by status, vendor, month, sort_by, and limit.",
    parameters: z.toJSONSchema(listParams),
    output: {
      count: 2,
      invoices: [
        {
          id: 31,
          vendor_name: "Mahalaxmi Trading Company",
          invoice_number: "MTC/26-27/672",
          invoice_date: "2026-10-07",
          gstin: "27AAEFM6612J1Z8",
          subtotal: 49397.0,
          gst_amount: 8891.46,
          total_amount: 58288.46,
          status: "Needs Review",
          validation_errors_count: 1,
          items_count: 22,
        },
      ],
    },
    execute: async (args, _context, { signal }) => {
      const parsed = listParams.parse(args ?? {});
      const limit = Math.min(Math.max(Math.round(parsed.limit ?? 25), 1), 100);
      const sortBy = cleanStr(parsed.sort_by) || "total_amount";
      const all = await fetchAllInvoices(signal);
      const filtered = filterInvoices(all, parsed);

      const sorted = [...filtered].sort((a, b) => {
        if (sortBy === "invoice_date") {
          return (b.invoice_date || "").localeCompare(a.invoice_date || "");
        }
        if (sortBy === "id") {
          return b.id - a.id;
        }
        return (Number(b.total_amount) || 0) - (Number(a.total_amount) || 0);
      });

      const invoices = sorted.slice(0, limit).map((inv) => ({
        id: inv.id,
        vendor_name: inv.vendor_name || "Unknown Vendor",
        invoice_number: inv.invoice_number || "N/A",
        invoice_date: inv.invoice_date || "N/A",
        gstin: inv.gstin || "N/A",
        subtotal: round2(Number(inv.subtotal) || 0),
        gst_amount: round2(Number(inv.gst_amount) || 0),
        total_amount: round2(Number(inv.total_amount) || 0),
        status: inv.status,
        validation_errors_count: (inv.validation_errors || []).length,
        items_count: (inv.items || []).length,
      }));

      return { count: invoices.length, invoices };
    },
  },
};
