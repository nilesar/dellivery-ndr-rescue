import { useEffect, useState, useCallback } from "react";
import {
  RefreshCw,
  Plus,
  ShieldCheck,
  UserCheck,
  Bot,
  Send,
  Bell,
  Clock,
  CheckCircle2,
  AlertTriangle,
  IndianRupee,
  Eye,
  EyeOff,
  MessageSquare,
} from "lucide-react";
import { api } from "../api";

const STATUS_BADGE = {
  open: "bg-slate-100 text-slate-700",
  contacted: "bg-blue-100 text-blue-800",
  resolved: "bg-emerald-100 text-emerald-800",
  rto: "bg-amber-100 text-amber-800",
  opted_out: "bg-rose-100 text-rose-800",
  escalated: "bg-purple-100 text-purple-800",
};

const REASONS = [
  "all",
  "CUSTOMER_NOT_REACHABLE",
  "ADDRESS_ISSUE",
  "FUTURE_DELIVERY_REQUESTED",
  "CUSTOMER_REFUSED",
  "COD_NOT_READY",
];

const STATUSES = ["all", "open", "contacted", "resolved", "rto", "opted_out", "escalated"];

function formatSec(sec) {
  if (!sec) return "—";
  if (sec < 60) return `${Math.round(sec)}s`;
  return `${(sec / 60).toFixed(1)}m`;
}

export default function OpsConsole({ onOpenInWhatsApp }) {
  const [metrics, setMetrics] = useState(null);
  const [shipments, setShipments] = useState([]);
  const [selectedAwb, setSelectedAwb] = useState(null);
  const [detail, setDetail] = useState(null);

  const [statusFilter, setStatusFilter] = useState("all");
  const [reasonFilter, setReasonFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [showMaskedPii, setShowMaskedPii] = useState(false);

  const [humanInput, setHumanInput] = useState("");
  const [busy, setBusy] = useState("");
  const [toast, setToast] = useState("");

  // Create Sandbox NDR form
  const [showNewModal, setShowNewModal] = useState(false);
  const [newReason, setNewReason] = useState("CUSTOMER_NOT_REACHABLE");
  const [newLang, setNewLang] = useState("hi");
  const [newName, setNewName] = useState("Aarav Mehta");

  const flash = (msg) => {
    setToast(msg);
    setTimeout(() => setToast(""), 3500);
  };

  const refreshQueue = useCallback(async () => {
    try {
      const [m, s] = await Promise.all([
        api.getMetrics(),
        api.listShipments({
          status: statusFilter,
          reason_code: reasonFilter,
          search,
        }),
      ]);
      setMetrics(m);
      setShipments(s.items || []);
      if (!selectedAwb && s.items?.length > 0) {
        setSelectedAwb(s.items[0].awb);
      }
    } catch (e) {
      console.error(e);
    }
  }, [statusFilter, reasonFilter, search, selectedAwb]);

  const refreshDetail = useCallback(async () => {
    if (!selectedAwb) return;
    try {
      const d = await api.getShipmentDetail(selectedAwb);
      setDetail(d);
    } catch (e) {
      console.error(e);
    }
  }, [selectedAwb]);

  useEffect(() => {
    refreshQueue();
    const id = setInterval(refreshQueue, 5000);
    return () => clearInterval(id);
  }, [refreshQueue]);

  useEffect(() => {
    refreshDetail();
    const id = setInterval(refreshDetail, 4000);
    return () => clearInterval(id);
  }, [refreshDetail]);

  const handleSync = async () => {
    setBusy("sync");
    try {
      const res = await api.syncTms(1, 20);
      flash(`Synced ${res.synced} NDRs from Dellivery TMS`);
      await refreshQueue();
    } catch (e) {
      flash(`Sync failed: ${e.message}`);
    } finally {
      setBusy("");
    }
  };

  const handleCreateSandbox = async (e) => {
    e.preventDefault();
    setBusy("create");
    try {
      const res = await api.createSandboxNdr({
        reason_code: newReason,
        language: newLang,
        customer_name: newName,
        start_chat: true,
      });
      setShowNewModal(false);
      setSelectedAwb(res.awb);
      flash(`Created live NDR ${res.awb} & sent opener`);
      await refreshQueue();
      await refreshDetail();
    } catch (e) {
      flash(`Failed: ${e.message}`);
    } finally {
      setBusy("");
    }
  };

  const handleStartOutreach = async () => {
    if (!selectedAwb) return;
    setBusy("outreach");
    try {
      await api.startChat(selectedAwb, false);
      flash(`Outreach started for ${selectedAwb}`);
      await refreshQueue();
      await refreshDetail();
    } catch (e) {
      flash(`Error: ${e.message}`);
    } finally {
      setBusy("");
    }
  };

  const handleToggleTakeover = async () => {
    if (!detail?.conversation) return;
    setBusy("takeover");
    try {
      const next = !detail.conversation.human_takeover;
      await api.toggleTakeover(detail.conversation.id, next);
      flash(next ? "Human takeover enabled (AI paused)" : "Released back to AI agent");
      await refreshDetail();
      await refreshQueue();
    } catch (e) {
      flash(`Error: ${e.message}`);
    } finally {
      setBusy("");
    }
  };

  const handleSendHumanReply = async (e) => {
    e.preventDefault();
    if (!humanInput.trim() || !detail?.conversation) return;
    setBusy("reply");
    try {
      await api.sendHumanReply(detail.conversation.id, humanInput.trim());
      setHumanInput("");
      await refreshDetail();
      await refreshQueue();
    } catch (e) {
      flash(`Error: ${e.message}`);
    } finally {
      setBusy("");
    }
  };

  const handleReminder = async () => {
    if (!detail?.conversation) return;
    setBusy("remind");
    try {
      const res = await api.triggerReminder(detail.conversation.id);
      flash(`No-reply policy -> ${res.action}`);
      await refreshDetail();
      await refreshQueue();
    } catch (e) {
      flash(`Error: ${e.message}`);
    } finally {
      setBusy("");
    }
  };

  const handleManualAction = async (action) => {
    if (!selectedAwb) return;
    setBusy(action);
    try {
      let payload = { action };
      if (action === "rto") payload.reason = "Confirmed by NDR ops desk";
      if (action === "reattempt") {
        // Default next non-Sunday date (IST)
        const d = new Date();
        d.setDate(d.getDate() + 1);
        if (d.getDay() === 0) d.setDate(d.getDate() + 1);
        payload.date = d.toISOString().slice(0, 10);
        payload.slot = "morning";
      }
      const res = await api.manualWrite(selectedAwb, payload);
      flash(`TMS updated (${action}) · Key ${res.idempotency_key.slice(0, 16)}…`);
      await refreshDetail();
      await refreshQueue();
    } catch (e) {
      flash(`TMS write error: ${e.message}`);
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="space-y-4">
      {toast && (
        <div className="fixed bottom-4 right-4 z-50 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white shadow-lg">
          {toast}
        </div>
      )}

      {/* KPI Metrics Row */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        <KpiCard
          label="Contacted"
          value={metrics?.contacted ?? 0}
          sub={`of ${metrics?.total_shipments ?? 0} NDRs`}
          icon={<MessageSquare className="h-4 w-4 text-blue-600" />}
        />
        <KpiCard
          label="Resolved"
          value={metrics?.resolved ?? 0}
          sub={`${metrics?.rto_count ?? 0} RTO · ${metrics?.opted_out ?? 0} STOP`}
          icon={<CheckCircle2 className="h-4 w-4 text-emerald-600" />}
        />
        <KpiCard
          label="Rescued %"
          value={`${metrics?.rescued_pct ?? 0}%`}
          sub={`${metrics?.rescued ?? 0} shipments saved`}
          icon={<ShieldCheck className="h-4 w-4 text-emerald-600" />}
        />
        <KpiCard
          label="Median Resolve"
          value={formatSec(metrics?.median_time_to_resolve_sec)}
          sub="Target: < 2 hrs"
          icon={<Clock className="h-4 w-4 text-indigo-600" />}
        />
        <KpiCard
          label="Cost / Rescued"
          value={`₹${(metrics?.cost_per_rescued_inr ?? 0).toFixed(3)}`}
          sub="Finance cap: ₹10"
          icon={<IndianRupee className="h-4 w-4 text-amber-600" />}
        />
        <KpiCard
          label="Est. RTO Saved"
          value={`₹${Math.round(metrics?.estimated_rto_savings_inr ?? 0).toLocaleString("en-IN")}`}
          sub="@ ₹175/shipment"
          icon={<AlertTriangle className="h-4 w-4 text-teal-600" />}
        />
      </div>

      {/* Action & Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-3 shadow-xs">
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            placeholder="Search AWB, brand, city..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-52 rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
          />
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                Status: {s}
              </option>
            ))}
          </select>
          <select
            value={reasonFilter}
            onChange={(e) => setReasonFilter(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            {REASONS.map((r) => (
              <option key={r} value={r}>
                Reason: {r}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={handleSync}
            disabled={busy === "sync"}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${busy === "sync" ? "animate-spin" : ""}`} />
            Sync TMS (20)
          </button>
          <button
            onClick={() => setShowNewModal(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700"
          >
            <Plus className="h-4 w-4" />
            New Live NDR
          </button>
        </div>
      </div>

      {/* Main 3-Column Workspace */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Left: Live NDR Queue */}
        <div className="lg:col-span-4 rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden flex flex-col h-[640px]">
          <div className="border-b border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs font-semibold uppercase tracking-wide text-slate-500 flex justify-between">
            <span>Live NDR Queue ({shipments.length})</span>
            <span className="text-emerald-600">● Live</span>
          </div>
          <div className="divide-y divide-slate-100 overflow-y-auto flex-1">
            {shipments.length === 0 && (
              <div className="p-6 text-center text-sm text-slate-500">
                No shipments match filters. Click <strong>Sync TMS</strong> or{" "}
                <strong>New Live NDR</strong> to start.
              </div>
            )}
            {shipments.map((item) => {
              const active = item.awb === selectedAwb;
              return (
                <button
                  key={item.awb}
                  onClick={() => setSelectedAwb(item.awb)}
                  className={`w-full text-left px-3.5 py-3 transition hover:bg-slate-50 ${
                    active ? "bg-indigo-50/70 border-l-4 border-indigo-600" : ""
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-semibold text-slate-900">
                      {item.awb}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        STATUS_BADGE[item.status] || "bg-slate-100 text-slate-700"
                      }`}
                    >
                      {item.outcome_action || item.status}
                    </span>
                  </div>
                  <div className="mt-1 flex items-center justify-between text-xs text-slate-600">
                    <span className="font-medium text-slate-800">{item.brand}</span>
                    <span>₹{item.cod_amount} COD</span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
                    <span className="rounded bg-slate-100 px-1.5 py-0.5">{item.reason_code}</span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 uppercase">{item.language}</span>
                    {item.human_takeover && (
                      <span className="rounded bg-purple-100 px-1.5 py-0.5 font-medium text-purple-800">
                        HUMAN
                      </span>
                    )}
                    {item.opted_out && (
                      <span className="rounded bg-rose-100 px-1.5 py-0.5 font-medium text-rose-800">
                        STOP
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* Center: Conversation & Human Takeover */}
        <div className="lg:col-span-5 rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden flex flex-col h-[640px]">
          {!detail ? (
            <div className="flex flex-1 items-center justify-center text-sm text-slate-400">
              Select an NDR from the queue to inspect conversation & timeline.
            </div>
          ) : (
            <>
              {/* Shipment Header */}
              <div className="border-b border-slate-200 bg-slate-50 p-3 space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm font-bold text-slate-900">
                        {detail.shipment.awb}
                      </span>
                      <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[11px] font-medium">
                        {detail.shipment.brand}
                      </span>
                    </div>
                    <p className="text-xs text-slate-600 mt-0.5">
                      {detail.shipment.customer_name} · {detail.shipment.customer_phone_masked} ·{" "}
                      {detail.shipment.address.city} ({detail.shipment.address.pincode})
                    </p>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      onClick={() => setShowMaskedPii((v) => !v)}
                      title="Inspect PII-masked view sent to LLM/logs"
                      className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-xs font-medium ${
                        showMaskedPii
                          ? "border-emerald-600 bg-emerald-50 text-emerald-800"
                          : "border-slate-300 bg-white text-slate-600"
                      }`}
                    >
                      {showMaskedPii ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                      PII Mask
                    </button>
                    {detail.conversation && (
                      <button
                        onClick={() => onOpenInWhatsApp(detail.shipment.awb, detail.conversation.id)}
                        className="rounded-md bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-700"
                      >
                        Open Chat
                      </button>
                    )}
                  </div>
                </div>

                {/* Takeover & Quick Actions */}
                <div className="flex flex-wrap items-center gap-1.5">
                  {!detail.conversation ? (
                    <button
                      onClick={handleStartOutreach}
                      disabled={busy === "outreach"}
                      className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-700"
                    >
                      <Bot className="h-3.5 w-3.5" /> Start AI Outreach
                    </button>
                  ) : (
                    <>
                      <button
                        onClick={handleToggleTakeover}
                        disabled={busy === "takeover" || detail.conversation.opted_out}
                        className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium ${
                          detail.conversation.human_takeover
                            ? "bg-purple-600 text-white hover:bg-purple-700"
                            : "border border-purple-300 bg-purple-50 text-purple-800 hover:bg-purple-100"
                        } disabled:opacity-50`}
                      >
                        <UserCheck className="h-3.5 w-3.5" />
                        {detail.conversation.human_takeover ? "Human Active (Release)" : "Take Over"}
                      </button>
                      <button
                        onClick={handleReminder}
                        disabled={busy === "remind" || detail.conversation.opted_out}
                        className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                      >
                        <Bell className="h-3.5 w-3.5" />
                        {detail.conversation.reminder_sent ? "Escalate No-Reply" : "Send 1x Reminder"}
                      </button>
                      <button
                        onClick={() => handleManualAction("reattempt")}
                        disabled={!!busy}
                        className="rounded-md border border-emerald-300 bg-emerald-50 px-2 py-1 text-xs font-medium text-emerald-800 hover:bg-emerald-100"
                      >
                        Manual Reattempt
                      </button>
                      <button
                        onClick={() => handleManualAction("rto")}
                        disabled={!!busy}
                        className="rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-xs font-medium text-amber-800 hover:bg-amber-100"
                      >
                        Manual RTO
                      </button>
                    </>
                  )}
                </div>
              </div>

              {/* Transcript */}
              <div className="flex-1 overflow-y-auto p-3.5 space-y-2.5 bg-slate-50/50">
                {detail.messages.length === 0 ? (
                  <p className="text-center text-xs text-slate-400 mt-10">
                    No messages yet. Click "Start AI Outreach" above.
                  </p>
                ) : (
                  detail.messages.map((m) => {
                    const isCust = m.sender === "customer";
                    const isHuman = m.sender === "human";
                    return (
                      <div
                        key={m.id}
                        className={`flex flex-col ${isCust ? "items-start" : "items-end"}`}
                      >
                        <span className="text-[10px] font-medium uppercase text-slate-400 mb-0.5 px-1">
                          {isCust ? "Customer" : isHuman ? "Ops Human" : "AI Agent"}
                        </span>
                        <div
                          className={`max-w-[85%] rounded-xl px-3 py-2 text-sm shadow-2xs whitespace-pre-wrap ${
                            isCust
                              ? "bg-white border border-slate-200 text-slate-800"
                              : isHuman
                              ? "bg-purple-600 text-white"
                              : "bg-indigo-600 text-white"
                          }`}
                        >
                          {showMaskedPii ? m.masked_text || m.text : m.text}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              {/* Human Reply Box */}
              {detail.conversation && (
                <form
                  onSubmit={handleSendHumanReply}
                  className="border-t border-slate-200 bg-white p-2.5 flex items-center gap-2"
                >
                  <input
                    type="text"
                    disabled={detail.conversation.opted_out}
                    placeholder={
                      detail.conversation.opted_out
                        ? "Customer opted out (STOP) — messaging locked"
                        : "Reply as NDR Ops Desk (auto-enables takeover)..."
                    }
                    value={humanInput}
                    onChange={(e) => setHumanInput(e.target.value)}
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-purple-500 focus:outline-none disabled:bg-slate-100"
                  />
                  <button
                    type="submit"
                    disabled={!humanInput.trim() || detail.conversation.opted_out || busy === "reply"}
                    className="inline-flex items-center gap-1 rounded-lg bg-purple-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-50"
                  >
                    <Send className="h-4 w-4" />
                    Send
                  </button>
                </form>
              )}
            </>
          )}
        </div>

        {/* Right: Per-Shipment Timeline & Idempotent Write Outbox (M4) */}
        <div className="lg:col-span-3 rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden flex flex-col h-[640px]">
          <div className="border-b border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
            Shipment Audit Timeline & Writes
          </div>
          <div className="flex-1 overflow-y-auto p-3.5 space-y-4">
            {detail?.writes?.length > 0 && (
              <div>
                <h4 className="text-[11px] font-semibold uppercase text-slate-500 mb-2">
                  Idempotent TMS Writes
                </h4>
                <div className="space-y-2">
                  {detail.writes.map((w) => (
                    <div
                      key={w.id}
                      className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-2 text-xs"
                    >
                      <div className="flex justify-between font-semibold text-emerald-900">
                        <span>{w.action}</span>
                        <span className="uppercase">{w.status}</span>
                      </div>
                      <div className="mt-0.5 font-mono text-[10px] text-emerald-700 break-all">
                        Key: {w.idempotency_key}
                      </div>
                      <div className="text-[10px] text-slate-500 mt-0.5">
                        Attempts: {w.attempts} · HTTP {w.last_http_status ?? "—"}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div>
              <h4 className="text-[11px] font-semibold uppercase text-slate-500 mb-2">
                Event Timeline ({detail?.timeline?.length ?? 0})
              </h4>
              <ol className="relative border-l border-slate-200 ml-2 space-y-3">
                {(detail?.timeline || []).map((ev) => (
                  <li key={ev.id} className="ml-4">
                    <span className="absolute -left-1.5 mt-1 h-3 w-3 rounded-full border-2 border-white bg-indigo-500" />
                    <div className="text-xs font-semibold text-slate-800">{ev.event_type}</div>
                    <div className="text-xs text-slate-600">{ev.summary}</div>
                    <div className="text-[10px] text-slate-400 mt-0.5">
                      {ev.actor} · {ev.created_at ? new Date(ev.created_at).toLocaleTimeString() : ""}
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          </div>
        </div>
      </div>

      {/* Create Live Sandbox NDR Modal */}
      {showNewModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <form
            onSubmit={handleCreateSandbox}
            className="w-full max-w-md rounded-xl bg-white p-5 shadow-xl space-y-4"
          >
            <h3 className="text-base font-bold text-slate-900">
              Create Fresh Sandbox NDR (Live TMS)
            </h3>
            <div className="space-y-3 text-sm">
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">
                  Customer Name
                </label>
                <input
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  required
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">
                  NDR Reason Code
                </label>
                <select
                  value={newReason}
                  onChange={(e) => setNewReason(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 bg-white"
                >
                  {REASONS.filter((r) => r !== "all").map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">
                  Preferred Language
                </label>
                <select
                  value={newLang}
                  onChange={(e) => setNewLang(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 bg-white"
                >
                  <option value="en">English (en)</option>
                  <option value="hi">Hindi (hi)</option>
                  <option value="ta">Tamil (ta)</option>
                </select>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowNewModal(false)}
                className="rounded-lg border border-slate-300 px-3.5 py-2 text-sm text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busy === "create"}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {busy === "create" ? "Creating..." : "Create & Start Chat"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

function KpiCard({ label, value, sub, icon }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
      <div className="flex items-center justify-between text-xs font-medium text-slate-500">
        <span>{label}</span>
        {icon}
      </div>
      <div className="mt-1.5 text-xl font-bold text-slate-900">{value}</div>
      <div className="text-[11px] text-slate-500 mt-0.5">{sub}</div>
    </div>
  );
}