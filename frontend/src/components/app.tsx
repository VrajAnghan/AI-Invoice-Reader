"use client";

import { ThreadList } from "@/components/assistant-ui/elements/thread-list.aui";
import { Thread } from "@/components/assistant-ui/elements/thread.aui";
import {
  type HealthInfo,
  type InvoiceRecord,
} from "@/lib/invoice-types";
import { cn } from "@/lib/utils";
import { useChatRuntime } from "@assistant-ui/ai-sdk";
import {
  AssistantRuntimeProvider,
  AuiConfig,
  AuiProvider,
  Suggestions,
  Tools,
  useAui,
  useRemoteThreadListRuntime,
} from "@assistant-ui/react";
import { OpenUICloudProvider } from "@openuidev/react-ui/cloud";
import {
  Bot,
  Download,
  FileText,
  LayoutDashboard,
  MessageSquare,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  DashboardCard,
  DashboardPanel,
  OpenDashboardProvider,
  useOpenDashboard,
} from "./dashboard";
import { DashboardList } from "./dashboard-list";
import { InvoiceAssistantDrawer } from "./invoice-assistant-drawer";
import { InvoiceDetailModal } from "./invoice-detail-modal";
import { InvoiceWorkspace } from "./invoice-workspace";
import { localThreadList } from "./threads";

const token = "/api/frontend-token";
const dashboardCard = { type: "backend", display: "standalone", render: DashboardCard } as const;

type WorkspaceMode = "invoices" | "dashboards";
type ToastItem = { id: number; message: string; tone: "success" | "warning" | "error" | "info" };

export default function App({ apiBaseUrl }: { apiBaseUrl?: string }) {
  const runtime = useRemoteThreadListRuntime({
    runtimeHook: () => useChatRuntime(),
    adapter: localThreadList,
  });
  return (
    <OpenUICloudProvider token={token} apiBaseUrl={apiBaseUrl}>
      <AssistantRuntimeProvider runtime={runtime}>
        <Scopes />
      </AssistantRuntimeProvider>
    </OpenUICloudProvider>
  );
}

function Scopes() {
  const aui = useAui();
  const config = AuiConfig({
    tools: Tools({ toolkit: { create_dashboard: dashboardCard, edit_dashboard: dashboardCard } }),
    suggestions: Suggestions([
      "Build an executive spending dashboard with KPIs, monthly trend, and top vendors",
      "Show a vendor spend & GST breakdown dashboard across all invoices",
      "Create a review queue dashboard for invoices needing attention",
      "Monthly invoice spend comparison with top 10 highest-value invoices",
    ]),
  });
  return (
    <AuiProvider extends={aui} config={config}>
      <OpenDashboardProvider>
        <UnifiedShell />
      </OpenDashboardProvider>
    </AuiProvider>
  );
}

function UnifiedShell() {
  const [workspace, setWorkspace] = useState<WorkspaceMode>("invoices");
  const [invoices, setInvoices] = useState<InvoiceRecord[]>([]);
  const [loadingInvoices, setLoadingInvoices] = useState(true);
  const [backendError, setBackendError] = useState(false);
  const [health, setHealth] = useState<HealthInfo | null>(null);

  const [detailInvoice, setDetailInvoice] = useState<InvoiceRecord | null>(null);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [hasPendingConfirmation, setHasPendingConfirmation] = useState(false);
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const notify = useCallback(
    (message: string, tone: ToastItem["tone"] = "info") => {
      const id = Date.now() + Math.random();
      setToasts((prev) => [...prev, { id, message, tone }]);
      setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 3800);
    },
    [],
  );

  const loadHealth = useCallback(async () => {
    try {
      const res = await fetch("/api/backend/health");
      if (!res.ok) throw new Error("Health failed");
      setHealth((await res.json()) as HealthInfo);
      setBackendError(false);
    } catch {
      setHealth(null);
      setBackendError(true);
    }
  }, []);

  const loadInvoices = useCallback(async () => {
    setLoadingInvoices(true);
    try {
      const res = await fetch("/api/backend/invoices");
      if (!res.ok) throw new Error("Invoices fetch failed");
      setInvoices((await res.json()) as InvoiceRecord[]);
      setBackendError(false);
    } catch {
      setBackendError(true);
    } finally {
      setLoadingInvoices(false);
    }
  }, []);

  useEffect(() => {
    loadHealth();
    loadInvoices();
  }, [loadHealth, loadInvoices]);

  const openDetailById = useCallback(
    async (invoiceId: number) => {
      try {
        const res = await fetch(`/api/backend/invoices/${invoiceId}`);
        if (!res.ok) {
          notify(`Could not load Invoice #${invoiceId}.`, "error");
          return;
        }
        setDetailInvoice((await res.json()) as InvoiceRecord);
      } catch {
        notify("Network error while loading invoice details.", "error");
      }
    },
    [notify],
  );

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-background text-foreground">
      {/* Unified Persistent Top Bar */}
      <header className="z-30 flex h-14 shrink-0 items-center justify-between border-b border-[#003b3b] bg-[#004d4d] px-4 text-white shadow-sm sm:px-6">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-[#20C9C3] text-[#003838] shadow-xs">
            <FileText className="size-4.5" />
          </div>
          <div className="hidden sm:block min-w-0">
            <h1 className="truncate text-sm font-bold tracking-tight">AI Invoice Reader</h1>
            <p className="truncate text-[11px] text-[#a8e6e3]">
              Operations · Gemini Tools · OpenUI Live Dashboards
            </p>
          </div>
        </div>

        {/* Seamless Mode Switcher */}
        <nav
          aria-label="Workspace switcher"
          className="flex items-center gap-1 rounded-xl border border-white/15 bg-[#003838] p-1"
        >
          <button
            type="button"
            onClick={() => {
              setWorkspace("invoices");
              loadInvoices();
            }}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition cursor-pointer",
              workspace === "invoices"
                ? "bg-[#20C9C3] text-[#003838] shadow-xs"
                : "text-[#c7f2f0] hover:bg-white/10 hover:text-white",
            )}
          >
            <FileText className="size-3.5" />
            <span>Invoices &amp; Upload</span>
          </button>
          <button
            type="button"
            onClick={() => setWorkspace("dashboards")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition cursor-pointer",
              workspace === "dashboards"
                ? "bg-[#20C9C3] text-[#003838] shadow-xs"
                : "text-[#c7f2f0] hover:bg-white/10 hover:text-white",
            )}
          >
            <LayoutDashboard className="size-3.5" />
            <span>Live Dashboards</span>
          </button>
        </nav>

        {/* Right Actions */}
        <div className="flex items-center gap-2 shrink-0">
          <span className="hidden lg:inline-flex items-center gap-1.5 rounded-full border border-[#20C9C3]/40 bg-[#003b3b] px-3 py-1 text-[11px] font-medium text-[#b8f3f0]">
            <span
              className={cn(
                "size-2 rounded-full",
                health ? "bg-[#20C9C3]" : "bg-rose-400",
              )}
            />
            {health ? health.model : "Backend Offline"}
          </span>

          <button
            type="button"
            onClick={() => setAssistantOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-[#20C9C3]/50 bg-[#20C9C3]/15 px-3 py-1.5 text-xs font-bold text-white hover:bg-[#20C9C3]/25 transition cursor-pointer"
          >
            <Bot className="size-3.5 text-[#20C9C3]" />
            <span className="hidden md:inline">AI Actions</span>
            {hasPendingConfirmation && (
              <span className="size-2 rounded-full bg-amber-400 animate-pulse" />
            )}
          </button>

          <a
            href="/api/backend/export/excel"
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#dfaf34] px-3 py-1.5 text-xs font-bold text-[#2c1e00] shadow-xs hover:bg-[#cfa028] transition"
          >
            <Download className="size-3.5" />
            <span className="hidden md:inline">Export Excel</span>
          </a>
        </div>
      </header>

      {/* Active Workspace Area */}
      <div className="min-h-0 flex-1 overflow-hidden">
        {workspace === "invoices" ? (
          <InvoiceWorkspace
            invoices={invoices}
            loading={loadingInvoices}
            backendError={backendError}
            onRefresh={loadInvoices}
            onOpenDetail={openDetailById}
            onSwitchToDashboards={() => setWorkspace("dashboards")}
            onNotify={notify}
          />
        ) : (
          <DashboardsWorkspace />
        )}
      </div>

      {/* Global Side-by-Side Invoice Detail & Edit Modal */}
      <InvoiceDetailModal
        invoice={detailInvoice}
        onClose={() => setDetailInvoice(null)}
        onUpdated={(updated) => {
          setDetailInvoice(updated);
          loadInvoices();
        }}
        onNotify={notify}
      />

      {/* Global V2 AI Actions Drawer (Query + Yes/No Approve/Reject) */}
      <InvoiceAssistantDrawer
        open={assistantOpen}
        onClose={() => setAssistantOpen(false)}
        onOpenInvoice={openDetailById}
        onInvoicesMutated={loadInvoices}
        onPendingChange={setHasPendingConfirmation}
        onNotify={notify}
      />

      {/* Non-blocking Toasts */}
      <div className="fixed bottom-4 right-4 z-50 flex max-w-sm flex-col gap-2">
        {toasts.map((t) => {
          const toneCls =
            t.tone === "success"
              ? "border-teal-500 bg-[#004d4d] text-white"
              : t.tone === "warning"
                ? "border-amber-500 bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-100"
                : t.tone === "error"
                  ? "border-rose-600 bg-rose-600 text-white"
                  : "border-border bg-card text-card-foreground";
          return (
            <div
              key={t.id}
              className={`rounded-xl border px-4 py-2.5 text-xs font-semibold shadow-lg ${toneCls}`}
            >
              {t.message}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function DashboardsWorkspace() {
  const { open } = useOpenDashboard();
  return (
    <div className="flex h-full overflow-hidden bg-background">
      {/* Sidebar: Chats & Saved Dashboards */}
      <aside
        className={cn(
          "hidden w-64 shrink-0 flex-col gap-3 border-r bg-sidebar p-3 text-sidebar-foreground min-[900px]:flex",
          open && "min-[900px]:max-[1279px]:hidden",
        )}
      >
        <Sidebar />
      </aside>

      {/* OpenUI Chat Thread */}
      <main
        className={cn(
          "min-w-0 flex-1",
          open && "hidden min-[900px]:block min-[900px]:w-[440px] min-[900px]:flex-none",
        )}
      >
        <Thread components={{ Welcome }} />
      </main>

      {/* Live Dashboard Panel */}
      {open && (
        <aside className="fixed inset-0 z-40 min-w-0 flex-1 bg-background min-[900px]:static min-[900px]:z-auto min-[900px]:border-l">
          <DashboardPanel
            key={open.key}
            {...("id" in open ? { id: open.id } : { response: open.response })}
          />
        </aside>
      )}
    </div>
  );
}

const tabs = [
  { id: "chats", label: "Chats", icon: MessageSquare },
  { id: "dashboards", label: "Dashboards", icon: LayoutDashboard },
] as const;

function Sidebar() {
  const [tab, setTab] = useState<(typeof tabs)[number]["id"]>("chats");
  return (
    <>
      <div role="tablist" className="grid grid-cols-2 gap-1 rounded-lg bg-sidebar-accent p-1">
        {tabs.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={cn(
              "flex items-center justify-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium text-muted-foreground cursor-pointer",
              tab === id && "bg-background text-foreground shadow-xs",
            )}
          >
            <Icon className="size-3.5" />
            {label}
          </button>
        ))}
      </div>
      {tab === "chats" ? (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <ThreadList />
        </div>
      ) : (
        <DashboardList />
      )}
    </>
  );
}

function Welcome() {
  return (
    <div className="mb-6 flex flex-col gap-2 px-2">
      <span className="flex size-10 items-center justify-center rounded-lg bg-[#004d4d] text-[#20C9C3]">
        <LayoutDashboard className="size-5" />
      </span>
      <h1 className="text-2xl font-medium tracking-tight">Invoice Intelligence Dashboards</h1>
      <p className="text-sm text-muted-foreground">
        Ask for a dashboard and it builds beside the chat, with live data from your SQLite invoice
        database.
      </p>
    </div>
  );
}
