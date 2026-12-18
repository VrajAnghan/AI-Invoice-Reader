"use client";

import { Bot, RotateCcw, Send, X } from "lucide-react";
import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import {
  formatMoney,
  type ChatHistoryResponse,
  type ChatResponse,
  type PendingConfirmationInfo,
} from "@/lib/invoice-types";

interface UiMessage {
  role: "user" | "assistant";
  content: string;
  referencedIds?: number[];
  toolsUsed?: string[];
}

interface InvoiceAssistantDrawerProps {
  open: boolean;
  onClose: () => void;
  onOpenInvoice: (invoiceId: number) => void;
  onInvoicesMutated: () => void;
  onPendingChange: (hasPending: boolean) => void;
  onNotify: (msg: string, tone?: "success" | "warning" | "error" | "info") => void;
}

const CONV_STORAGE_KEY = "ai_invoice_reader_v2_conv_id";
const QUICK_PROMPTS = [
  "Which invoices need review?",
  "What is the total GST amount?",
  "Stationery spend in November 2026?",
  "Show highest-value invoice",
];

function renderInlineParts(text: string): React.ReactNode[] {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      return <strong key={i} className="font-semibold text-foreground">{tok.slice(2, -2)}</strong>;
    }
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      return (
        <code key={i} className="rounded bg-muted px-1 py-0.5 font-mono text-[11px]">
          {tok.slice(1, -1)}
        </code>
      );
    }
    if (tok.startsWith("*") && tok.endsWith("*") && tok.length > 2) {
      return <em key={i} className="italic text-muted-foreground">{tok.slice(1, -1)}</em>;
    }
    return <Fragment key={i}>{tok}</Fragment>;
  });
}

function FormattedMessage({ content }: { content: string }) {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: React.ReactNode[] = [];
  let listItems: string[] = [];
  let listKind: "ul" | "ol" | null = null;

  const flushList = (keyPrefix: string) => {
    if (!listKind || listItems.length === 0) return;
    const Tag = listKind;
    blocks.push(
      <Tag
        key={`${keyPrefix}-list`}
        className={Tag === "ul" ? "my-1 list-disc space-y-1 pl-4" : "my-1 list-decimal space-y-1 pl-4"}
      >
        {listItems.map((item, idx) => (
          <li key={idx}>{renderInlineParts(item)}</li>
        ))}
      </Tag>,
    );
    listItems = [];
    listKind = null;
  };

  lines.forEach((raw, idx) => {
    const line = raw.trim();
    if (!line) {
      flushList(String(idx));
      return;
    }
    const hMatch = line.match(/^#{1,4}\s+(.+)$/);
    if (hMatch) {
      flushList(String(idx));
      blocks.push(
        <h4 key={idx} className="mt-2.5 mb-1 text-xs font-bold first:mt-0">
          {renderInlineParts(hMatch[1]!)}
        </h4>,
      );
      return;
    }
    const ulMatch = line.match(/^[-*]\s+(.+)$/);
    if (ulMatch) {
      if (listKind && listKind !== "ul") flushList(String(idx));
      listKind = "ul";
      listItems.push(ulMatch[1]!);
      return;
    }
    const olMatch = line.match(/^\d+\.\s+(.+)$/);
    if (olMatch) {
      if (listKind && listKind !== "ol") flushList(String(idx));
      listKind = "ol";
      listItems.push(olMatch[1]!);
      return;
    }
    flushList(String(idx));
    blocks.push(
      <p key={idx} className="my-1">
        {renderInlineParts(line)}
      </p>,
    );
  });
  flushList("end");
  return <div className="space-y-0.5">{blocks}</div>;
}

function makeConversationId() {
  return `conv_${Math.random().toString(36).slice(2, 10)}_${Date.now().toString(36)}`;
}

export function InvoiceAssistantDrawer({
  open,
  onClose,
  onOpenInvoice,
  onInvoicesMutated,
  onPendingChange,
  onNotify,
}: InvoiceAssistantDrawerProps) {
  const [convId, setConvId] = useState<string>("");
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [pending, setPending] = useState<PendingConfirmationInfo | null>(null);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    onPendingChange(Boolean(pending));
  }, [pending, onPendingChange]);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, sending, open]);

  const loadHistory = useCallback(async (id: string) => {
    try {
      const res = await fetch(`/api/backend/chat/history/${encodeURIComponent(id)}`);
      if (!res.ok) return;
      const data = (await res.json()) as ChatHistoryResponse;
      setPending(data.pending_confirmation ?? null);
      const mapped: UiMessage[] = (data.messages ?? []).map((m) => {
        const tools = (m.tool_calls ?? [])
          .map((tc) => tc.name)
          .filter((x): x is string => Boolean(x));
        let refIds: number[] = [];
        for (const tr of m.tool_results ?? []) {
          const ids = tr?.result?.referenced_invoice_ids;
          if (Array.isArray(ids) && ids.length) refIds = ids;
        }
        return {
          role: m.role === "user" ? "user" : "assistant",
          content: m.content,
          referencedIds: refIds,
          toolsUsed: tools,
        };
      });
      setMessages(mapped);
    } catch {
      // ignore initial offline history load
    }
  }, []);

  useEffect(() => {
    let id = localStorage.getItem(CONV_STORAGE_KEY);
    if (!id) {
      id = makeConversationId();
      localStorage.setItem(CONV_STORAGE_KEY, id);
    }
    setConvId(id);
    loadHistory(id);
  }, [loadHistory]);

  const startNewChat = () => {
    const nextId = makeConversationId();
    localStorage.setItem(CONV_STORAGE_KEY, nextId);
    setConvId(nextId);
    setMessages([]);
    setPending(null);
    onNotify("Started a new assistant conversation.", "info");
  };

  const sendMessage = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || sending || !convId) return;

    setSending(true);
    setInput("");
    setMessages((prev) => [...prev, { role: "user", content: trimmed }]);

    try {
      const res = await fetch("/api/backend/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conversation_id: convId, message: trimmed }),
      });
      const data = await res.json();
      if (!res.ok) {
        const detail = data.detail || "Assistant request failed.";
        setMessages((prev) => [...prev, { role: "assistant", content: detail }]);
        onNotify(detail, "error");
        return;
      }

      const chatRes = data as ChatResponse;
      setPending(chatRes.requires_confirmation ? chatRes.pending_confirmation ?? null : null);
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: chatRes.response,
          referencedIds: chatRes.referenced_invoice_ids,
          toolsUsed: chatRes.tools_used,
        },
      ]);

      const mutated =
        (chatRes.tools_used || []).some(
          (t) => t === "approve_invoice" || t === "reject_invoice",
        ) && !chatRes.requires_confirmation;
      if (mutated) {
        onInvoicesMutated();
        onNotify("Invoice status updated via AI Assistant.", "success");
      }
    } catch {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: "Could not reach the FastAPI /chat endpoint." },
      ]);
    } finally {
      setSending(false);
    }
  };

  const handleCancelPending = async () => {
    if (!convId || sending) return;
    try {
      const res = await fetch("/api/backend/chat/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conversation_id: convId }),
      });
      const data = await res.json();
      setPending(null);
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: data.message || "Pending action cancelled." },
      ]);
    } catch {
      sendMessage("No");
    }
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/45 backdrop-blur-[1px]" onClick={(e) => {
      if (e.target === e.currentTarget) onClose();
    }}>
      <aside className="flex h-full w-full max-w-md flex-col border-l bg-background shadow-2xl">
        {/* Header */}
        <div className="flex shrink-0 items-center justify-between border-b bg-[#004d4d] px-4 py-3 text-white">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-[#20C9C3] text-[#003838]">
              <Bot className="size-4" />
            </span>
            <div className="min-w-0">
              <h2 className="truncate text-sm font-bold">AI Invoice Actions</h2>
              <p className="truncate text-[11px] text-[#a8e6e3]">
                Query SQLite &amp; Approve/Reject with Yes/No confirmation
              </p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              onClick={startNewChat}
              className="inline-flex items-center gap-1 rounded-lg border border-white/20 bg-white/10 px-2.5 py-1 text-[11px] font-semibold hover:bg-white/20 cursor-pointer"
            >
              <RotateCcw className="size-3" /> New
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close AI Actions"
              className="rounded-lg p-1 text-[#b8f3f0] hover:bg-white/10 hover:text-white cursor-pointer"
            >
              <X className="size-4" />
            </button>
          </div>
        </div>

        {/* Quick Prompts */}
        <div className="shrink-0 border-b bg-muted/30 px-3.5 py-2.5">
          <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-muted-foreground">
            Quick Queries
          </p>
          <div className="flex flex-wrap gap-1.5">
            {QUICK_PROMPTS.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => sendMessage(q)}
                className="rounded-full border bg-background px-2.5 py-1 text-[11px] font-medium hover:border-teal-500/60 hover:bg-teal-500/10 cursor-pointer"
              >
                {q}
              </button>
            ))}
          </div>
        </div>

        {/* Messages */}
        <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto p-4 text-xs">
          {messages.length === 0 && (
            <div className="space-y-1.5 rounded-2xl border bg-card p-3.5 text-muted-foreground">
              <p className="font-bold text-foreground">Ready to help manage your invoices.</p>
              <p>
                Ask for invoice details, totals, GST, or say &quot;Reject invoice #31&quot; /
                &quot;Approve invoice #14&quot;. Database changes always require explicit confirmation.
              </p>
            </div>
          )}

          {messages.map((m, idx) =>
            m.role === "user" ? (
              <div key={idx} className="flex justify-end">
                <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-[#004d4d] px-3.5 py-2.5 leading-relaxed text-white shadow-xs">
                  {m.content}
                </div>
              </div>
            ) : (
              <div key={idx} className="flex flex-col items-start">
                <div className="max-w-[94%] rounded-2xl rounded-bl-sm border bg-card px-3.5 py-2.5 leading-relaxed text-card-foreground shadow-xs">
                  <FormattedMessage content={m.content} />

                  {m.referencedIds && m.referencedIds.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5 border-t pt-2">
                      {m.referencedIds.slice(0, 8).map((id) => (
                        <button
                          key={id}
                          type="button"
                          onClick={() => onOpenInvoice(id)}
                          className="rounded-md border border-teal-500/40 bg-teal-500/10 px-2 py-0.5 text-[11px] font-semibold text-teal-800 hover:bg-teal-500/20 dark:text-teal-300 cursor-pointer"
                        >
                          Invoice #{id}
                        </button>
                      ))}
                    </div>
                  )}

                  {m.toolsUsed && m.toolsUsed.length > 0 && (
                    <p className="mt-1.5 text-[10px] text-muted-foreground">
                      Tools: {[...new Set(m.toolsUsed)].join(", ")}
                    </p>
                  )}
                </div>
              </div>
            ),
          )}

          {sending && (
            <p className="px-1 text-[11px] italic text-muted-foreground">
              Assistant is querying tools...
            </p>
          )}
        </div>

        {/* Pending Confirmation Bar */}
        {pending && (
          <div className="shrink-0 space-y-2 border-t border-amber-500/40 bg-amber-500/10 px-4 py-3">
            <div>
              <p className="text-[11px] font-bold uppercase tracking-wider text-amber-700 dark:text-amber-300">
                Confirmation Required
              </p>
              <p className="mt-0.5 text-xs font-medium">
                {pending.action === "approve_invoice" ? "Approve" : "Reject"}{" "}
                {pending.invoice_number
                  ? `${pending.invoice_number} (#${pending.invoice_id})`
                  : `Invoice #${pending.invoice_id}`}
                {pending.vendor_name ? ` · ${pending.vendor_name}` : ""}
                {pending.total_amount != null ? ` · ${formatMoney(pending.total_amount)}` : ""}
                {pending.reason ? ` · Reason: "${pending.reason}"` : ""}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => sendMessage("Yes")}
                className="flex-1 rounded-xl bg-[#004d4d] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#006666] cursor-pointer"
              >
                Yes, Confirm
              </button>
              <button
                type="button"
                onClick={handleCancelPending}
                className="flex-1 rounded-xl border border-rose-500/40 bg-background px-3 py-1.5 text-xs font-bold text-rose-600 hover:bg-rose-500/10 cursor-pointer"
              >
                No, Cancel
              </button>
            </div>
          </div>
        )}

        {/* Input */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendMessage(input);
          }}
          className="shrink-0 border-t bg-card p-3"
        >
          <div className="flex items-center gap-2">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={sending}
              placeholder="Ask about invoices, or approve/reject #id..."
              className="flex-1 rounded-xl border bg-background px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="inline-flex items-center gap-1 rounded-xl bg-[#004d4d] px-3.5 py-2 text-xs font-bold text-white hover:bg-[#006666] disabled:opacity-50 cursor-pointer"
            >
              <Send className="size-3.5" />
            </button>
          </div>
        </form>
      </aside>
    </div>
  );
}
