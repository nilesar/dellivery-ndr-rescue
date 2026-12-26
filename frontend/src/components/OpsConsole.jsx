import { useEffect, useState, useCallback } from "react";
import {
  RefreshCw,
  Plus,
  UserCheck,
  Bot,
  Send,
  Bell,
  Eye,
  EyeOff,
  Search,
  Lock,
  MessageSquare,
  Package,
  History,
  Wrench,
  ExternalLink,
  X,
  CheckCircle2,
  MapPin,
  CreditCard,
  AlertCircle,
} from "lucide-react";
import { api } from "../api";
import {
  LANG_LABELS,
  OUTCOME_META,
  STATUS_META,
  can,
  formatDateTime,
  formatInr,
  formatReason,
} from "../utils/formatters";

const REASONS = [
  "all",
  "CUSTOMER_NOT_REACHABLE",
  "ADDRESS_ISSUE",
  "FUTURE_DELIVERY_REQUESTED",
  "CUSTOMER_REFUSED",
  "COD_NOT_READY",
];

const STATUSES = ["all", "open", "contacted", "resolved", "rto", "opted_out", "escalated"];

function nextNonSundayDate() {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  if (d.getDay() === 0) d.setDate(d.getDate() + 1);
  return d.toISOString().slice(0, 10);
}

export default function OpsConsole({ user, initialSelectedAwb = "", onOpenInWhatsApp }) {
  const [shipments, setShipments] = useState([]);
  const [selectedAwb, setSelectedAwb] = useState(initialSelectedAwb || "");
  const [detail, setDetail] = useState(null);
  const [detailTab, setDetailTab] = useState("chat"); // chat | shipment | audit

  const [statusFilter, setStatusFilter] = useState("all");
  const [reasonFilter, setReasonFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [showMaskedPii, setShowMaskedPii] = useState(false);

  const [humanInput, setHumanInput] = useState("");
  const [busy, setBusy] = useState("");
  const [toast, setToast] = useState({ type: "", text: "" });

  // Create Sandbox NDR Modal
  const [showNewModal, setShowNewModal] = useState(false);
  const [newReason, setNewReason] = useState("CUSTOMER_NOT_REACHABLE");
  const [newLang, setNewLang] = useState("hi");
  const [newName, setNewName] = useState("Aarav Mehta");

  // Manual Override Modal
  const [showManualModal, setShowManualModal] = useState(false);
  const [manualAction, setManualAction] = useState("reattempt");
  const [manualDate, setManualDate] = useState(nextNonSundayDate);
  const [manualSlot, setManualSlot] = useState("morning");
  const [manualReason, setManualReason] = useState("Confirmed by NDR ops desk");

  const canTakeover = can(user, "ops:takeover");
  const canReply = can(user, "ops:reply");
  const canRemind = can(user, "ops:remind");
  const canManualWrite = can(user, "ops:manual_write");
  const canSync = can(user, "ops:sync_tms");
  const canCreateNdr = can(user, "ops:create_ndr");
  const canUnmaskPii = can(user, "ops:view_unmasked_pii");
  const canChat = can(user, "chat:access");

  const flash = (text, type = "ok") => {
    setToast({ type, text });
    setTimeout(() => setToast({ type: "", text: "" }), 3800);
  };

  const refreshQueue = useCallback(async () => {
    try {
      const s = await api.listShipments({
        status: statusFilter,
        reason_code: reasonFilter,
        search,
      });
      const items = s.items || [];
      setShipments(items);
      if (!selectedAwb && items.length > 0) {
        setSelectedAwb(items[0].awb);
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
    const t = setTimeout(() => {
      refreshQueue();
    }, 0);
    const id = setInterval(refreshQueue, 6000);
    return () => {
      clearTimeout(t);
      clearInterval(id);
    };
  }, [refreshQueue]);

  useEffect(() => {
    const t = setTimeout(() => {
      refreshDetail();
    }, 0);
    const id = setInterval(refreshDetail, 4500);
    return () => {
      clearTimeout(t);
      clearInterval(id);
    };
  }, [refreshDetail]);

  const handleSync = async () => {
    setBusy("sync");
    try {
      const res = await api.syncTms(1, 25);
      flash(`Synced ${res.synced} NDRs from Dellivery TMS`);
      await refreshQueue();
    } catch (e) {
      flash(`Sync failed: ${e.message}`, "err");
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
      setDetailTab("chat");
      flash(`Created live NDR ${res.awb} and initiated outreach`);
      await refreshQueue();
      await refreshDetail();
    } catch (e) {
      flash(`Failed: ${e.message}`, "err");
    } finally {
      setBusy("");
    }
  };

  const handleStartOutreach = async () => {
    if (!selectedAwb) return;
    setBusy("outreach");
    try {
      await api.startChat(selectedAwb, false);
      flash(`AI outreach initiated for ${selectedAwb}`);
      await refreshQueue();
      await refreshDetail();
    } catch (e) {
      flash(`Error: ${e.message}`, "err");
    } finally {
      setBusy("");
    }
  };

  const handleToggleTakeover = async () => {
    if (!detail?.conversation) return;
    setBusy("takeover");
    try {
      const next = !detail.conversation.human_takeover;
      await api.toggleTakeover(detail.conversation.id, next, user.full_name);
      flash(next ? "Human takeover enabled (AI paused)" : "Conversation released back to AI");
      await refreshDetail();
      await refreshQueue();
    } catch (e) {
      flash(`Error: ${e.message}`, "err");
    } finally {
      setBusy("");
    }
  };

  const handleSendHumanReply = async (e) => {
    e.preventDefault();
    if (!humanInput.trim() || !detail?.conversation) return;
    setBusy("reply");
    try {
      await api.sendHumanReply(detail.conversation.id, humanInput.trim(), user.full_name);
      setHumanInput("");
      await refreshDetail();
      await refreshQueue();
    } catch (e) {
      flash(`Error: ${e.message}`, "err");
    } finally {
      setBusy("");
    }
  };

  const handleReminder = async () => {
    if (!detail?.conversation) return;
    setBusy("remind");
    try {
      const res = await api.triggerReminder(detail.conversation.id);
      flash(`No-reply policy executed: ${res.action}`);
      await refreshDetail();
      await refreshQueue();
    } catch (e) {
      flash(`Error: ${e.message}`, "err");
    } finally {
      setBusy("");
    }
  };

  const handleManualWriteSubmit = async (e) => {
    e.preventDefault();
    if (!selectedAwb) return;
    setBusy("manual");
    try {
      const payload = { action: manualAction };
      if (manualAction === "reattempt") {
        payload.date = manualDate;
        payload.slot = manualSlot;
        payload.reason = manualReason;
      } else if (manualAction === "rto") {
        payload.reason = manualReason || "Confirmed by NDR ops desk";
      }
      const res = await api.manualWrite(selectedAwb, payload);
      setShowManualModal(false);
      flash(`TMS updated (${manualAction}) · Key ${res.idempotency_key.slice(0, 14)}…`);
      await refreshDetail();
      await refreshQueue();
    } catch (e) {
      flash(`TMS write failed: ${e.message}`, "err");
    } finally {
      setBusy("");
    }
  };

  const shipStatusMeta =
    STATUS_META[detail?.shipment?.status] || STATUS_META.open;
  const shipOutcomeMeta =
    OUTCOME_META[detail?.shipment?.outcome_action] || null;

  return (
    <div className="space-y-4">
      {/* Toast Notification */}
      {toast.text && (
        <div
          className={`fixed bottom-5 right-5 z-50 flex items-center gap-2 rounded-xl px-4 py-3 text-xs font-semibold shadow-lg ring-1 ${
            toast.type === "err"
              ? "bg-rose-950 text-rose-100 ring-rose-700"
              : "bg-slate-900 text-white ring-slate-700"
          }`}
        >
          {toast.type === "err" ? (
            <AlertCircle className="h-4 w-4 text-rose-400" />
          ) : (
            <CheckCircle2 className="h-4 w-4 text-emerald-400" />
          )}
          {toast.text}
        </div>
      )}

      {/* Filter & Action Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-3.5 shadow-2xs">
        <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[260px]">
          <div className="relative flex-1 min-w-[200px] max-w-xs">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              placeholder="Search AWB, brand, or city..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white py-2 pl-9 pr-3 text-xs font-medium text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700"
          >
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                Status: {s === "all" ? "All" : STATUS_META[s]?.label || s}
              </option>
            ))}
          </select>

          <select
            value={reasonFilter}
            onChange={(e) => setReasonFilter(e.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700"
          >
            {REASONS.map((r) => (
              <option key={r} value={r}>
                Reason: {r === "all" ? "All" : formatReason(r)}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          {canSync && (
            <button
              onClick={handleSync}
              disabled={busy === "sync"}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${busy === "sync" ? "animate-spin" : ""}`} />
              Sync TMS
            </button>
          )}
          {canCreateNdr && (
            <button
              onClick={() => setShowNewModal(true)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 shadow-2xs"
            >
              <Plus className="h-3.5 w-3.5" />
              New Live NDR
            </button>
          )}
        </div>
      </div>

      {/* Main Master-Detail Split */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Left: NDR Queue List */}
        <div className="lg:col-span-4 rounded-2xl border border-slate-200 bg-white shadow-2xs overflow-hidden flex flex-col h-[calc(100vh-225px)] min-h-[560px]">
          <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-3">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-600">
              NDR Queue ({shipments.length})
            </span>
            <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-emerald-600">
              <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
              Live
            </span>
          </div>

          <div className="divide-y divide-slate-100 overflow-y-auto flex-1">
            {shipments.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500 space-y-2">
                <p className="font-medium text-slate-700">No NDR shipments match your filters.</p>
                {canSync && (
                  <p>
                    Use <strong>Sync TMS</strong> or <strong>New Live NDR</strong> above to load
                    cases.
                  </p>
                )}
              </div>
            ) : (
              shipments.map((item) => {
                const active = item.awb === selectedAwb;
                const st = STATUS_META[item.status] || STATUS_META.open;
                return (
                  <button
                    key={item.awb}
                    onClick={() => setSelectedAwb(item.awb)}
                    className={`w-full text-left px-4 py-3.5 transition ${
                      active
                        ? "bg-indigo-50/80 border-l-4 border-indigo-600"
                        : "hover:bg-slate-50 border-l-4 border-transparent"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-slate-900">
                        {item.awb}
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ${st.badge}`}
                      >
                        {item.outcome_action
                          ? OUTCOME_META[item.outcome_action]?.label || item.outcome_action
                          : st.label}
                      </span>
                    </div>

                    <div className="mt-1.5 flex items-center justify-between text-xs">
                      <span className="font-semibold text-slate-800 truncate">
                        {item.brand} · <span className="font-normal text-slate-500">{item.city}</span>
                      </span>
                      <span className="font-semibold text-slate-900 shrink-0">
                        {formatInr(item.cod_amount)} {item.payment_mode}
                      </span>
                    </div>

                    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10px]">
                      <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700">
                        {formatReason(item.reason_code)}
                      </span>
                      <span className="rounded-md bg-slate-100 px-1.5 py-0.5 font-medium text-slate-600">
                        {LANG_LABELS[item.language] || item.language}
                      </span>
                      {item.human_takeover && (
                        <span className="rounded-md bg-purple-100 px-1.5 py-0.5 font-bold text-purple-800">
                          HUMAN ACTIVE
                        </span>
                      )}
                      {item.opted_out && (
                        <span className="rounded-md bg-rose-100 px-1.5 py-0.5 font-bold text-rose-800">
                          STOP
                        </span>
                      )}
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Right: Spacious Shipment & Conversation Workspace */}
        <div className="lg:col-span-8 rounded-2xl border border-slate-200 bg-white shadow-2xs overflow-hidden flex flex-col h-[calc(100vh-225px)] min-h-[560px]">
          {!detail ? (
            <div className="flex flex-1 flex-col items-center justify-center p-10 text-center text-slate-400">
              <Package className="h-10 w-10 text-slate-300 mb-3" />
              <p className="text-sm font-semibold text-slate-600">Select an NDR Shipment</p>
              <p className="mt-1 text-xs max-w-sm">
                Pick any shipment from the left queue to inspect its WhatsApp conversation,
                delivery metadata, and idempotent TMS write audit trail.
              </p>
            </div>
          ) : (
            <>
              {/* Workspace Header */}
              <div className="border-b border-slate-200 bg-slate-50/80 px-5 py-4 space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-base font-bold text-slate-900">
                        {detail.shipment.awb}
                      </span>
                      <span className="rounded-md bg-slate-200/80 px-2 py-0.5 text-xs font-semibold text-slate-800">
                        {detail.shipment.brand}
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ${shipStatusMeta.badge}`}
                      >
                        {shipStatusMeta.label}
                      </span>
                      {shipOutcomeMeta && (
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ${shipOutcomeMeta.badge}`}
                        >
                          {shipOutcomeMeta.label}
                        </span>
                      )}
                    </div>

                    <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600">
                      <span className="font-medium text-slate-800">
                        {detail.shipment.customer_name}
                      </span>
                      <span>·</span>
                      <span className="font-mono">{detail.shipment.customer_phone_masked}</span>
                      <span>·</span>
                      <span>
                        {detail.shipment.address.city} ({detail.shipment.address.pincode})
                      </span>
                      <span>·</span>
                      <span className="font-semibold text-slate-800">
                        {formatInr(detail.shipment.cod_amount)} {detail.shipment.payment_mode}
                      </span>
                    </div>
                  </div>

                  {/* Header Right Controls */}
                  <div className="flex flex-wrap items-center gap-2">
                    {canUnmaskPii ? (
                      <button
                        onClick={() => setShowMaskedPii((v) => !v)}
                        title="Toggle between raw view and PII-masked LLM/log transcript"
                        className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                          showMaskedPii
                            ? "border-emerald-600 bg-emerald-50 text-emerald-800"
                            : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                        }`}
                      >
                        {showMaskedPii ? (
                          <EyeOff className="h-3.5 w-3.5" />
                        ) : (
                          <Eye className="h-3.5 w-3.5" />
                        )}
                        {showMaskedPii ? "PII Masked View" : "Inspect PII Mask"}
                      </button>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-slate-100 px-3 py-1.5 text-[11px] font-semibold text-slate-600">
                        <Lock className="h-3.5 w-3.5" />
                        PII Auto-Redacted
                      </span>
                    )}

                    {canChat && detail.conversation && (
                      <button
                        onClick={() =>
                          onOpenInWhatsApp(detail.shipment.awb, detail.conversation.id)
                        }
                        className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                        Open WhatsApp
                      </button>
                    )}
                  </div>
                </div>

                {/* Privileged Operations Strip */}
                {(canTakeover || canRemind || canManualWrite || canChat) && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {!detail.conversation ? (
                      canChat && (
                        <button
                          onClick={handleStartOutreach}
                          disabled={busy === "outreach"}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                        >
                          <Bot className="h-3.5 w-3.5" />
                          {busy === "outreach" ? "Starting..." : "Start AI Outreach"}
                        </button>
                      )
                    ) : (
                      <>
                        {canTakeover && (
                          <button
                            onClick={handleToggleTakeover}
                            disabled={busy === "takeover" || detail.conversation.opted_out}
                            className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${
                              detail.conversation.human_takeover
                                ? "bg-purple-600 text-white hover:bg-purple-700"
                                : "border border-purple-300 bg-purple-50 text-purple-800 hover:bg-purple-100"
                            }`}
                          >
                            <UserCheck className="h-3.5 w-3.5" />
                            {detail.conversation.human_takeover
                              ? "Release to AI Agent"
                              : "Take Over Chat"}
                          </button>
                        )}
                        {canRemind && (
                          <button
                            onClick={handleReminder}
                            disabled={busy === "remind" || detail.conversation.opted_out}
                            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                          >
                            <Bell className="h-3.5 w-3.5" />
                            {detail.conversation.reminder_sent
                              ? "Escalate No-Reply"
                              : "Send 1x Reminder"}
                          </button>
                        )}
                      </>
                    )}

                    {canManualWrite && (
                      <button
                        onClick={() => setShowManualModal(true)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                      >
                        <Wrench className="h-3.5 w-3.5" />
                        Manual TMS Override
                      </button>
                    )}
                  </div>
                )}

                {/* Detail Sub-Tabs */}
                <div className="flex items-center gap-1 border-t border-slate-200/80 pt-2.5">
                  <SubTab
                    active={detailTab === "chat"}
                    onClick={() => setDetailTab("chat")}
                    icon={<MessageSquare className="h-3.5 w-3.5" />}
                    label={`Conversation (${detail.messages?.length || 0})`}
                  />
                  <SubTab
                    active={detailTab === "shipment"}
                    onClick={() => setDetailTab("shipment")}
                    icon={<Package className="h-3.5 w-3.5" />}
                    label="Shipment & Items"
                  />
                  <SubTab
                    active={detailTab === "audit"}
                    onClick={() => setDetailTab("audit")}
                    icon={<History className="h-3.5 w-3.5" />}
                    label={`Timeline & Writes (${detail.timeline?.length || 0})`}
                  />
                </div>
              </div>

              {/* Tab Body */}
              {detailTab === "chat" && (
                <>
                  <div className="flex-1 overflow-y-auto bg-slate-50/60 p-5 space-y-3">
                    {detail.conversation?.human_takeover && (
                      <div className="rounded-xl border border-purple-200 bg-purple-50 px-3.5 py-2 text-xs font-medium text-purple-800">
                        Human Takeover Active — Automated AI replies are paused while the NDR desk
                        handles this customer.
                      </div>
                    )}
                    {detail.conversation?.opted_out && (
                      <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-800">
                        Customer sent STOP — Messaging is permanently locked and synced with TMS
                        opt-out.
                      </div>
                    )}

                    {detail.messages.length === 0 ? (
                      <div className="py-12 text-center text-xs text-slate-400">
                        No WhatsApp messages yet.
                        {canChat ? ' Click "Start AI Outreach" above to initiate.' : ""}
                      </div>
                    ) : (
                      detail.messages.map((m) => {
                        const isCust = m.sender === "customer";
                        const isHuman = m.sender === "human";
                        const senderLabel = isCust
                          ? "Customer"
                          : isHuman
                          ? m.metadata?.agent_name
                            ? `Ops · ${m.metadata.agent_name}`
                            : "Ops Desk"
                          : "Dellivery AI";
                        return (
                          <div
                            key={m.id}
                            className={`flex flex-col ${isCust ? "items-start" : "items-end"}`}
                          >
                            <span className="mb-1 px-1 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                              {senderLabel} · {formatDateTime(m.created_at)}
                            </span>
                            <div
                              className={`max-w-[82%] rounded-2xl px-4 py-2.5 text-sm shadow-2xs whitespace-pre-wrap leading-relaxed ${
                                isCust
                                  ? "rounded-tl-sm border border-slate-200 bg-white text-slate-800"
                                  : isHuman
                                  ? "rounded-tr-sm bg-purple-600 text-white"
                                  : "rounded-tr-sm bg-indigo-600 text-white"
                              }`}
                            >
                              {showMaskedPii || detail.pii_redacted
                                ? m.masked_text || m.text
                                : m.text}
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>

                  {/* Ops Reply Composer */}
                  {detail.conversation && canReply ? (
                    <form
                      onSubmit={handleSendHumanReply}
                      className="flex items-center gap-2 border-t border-slate-200 bg-white px-4 py-3"
                    >
                      <input
                        type="text"
                        disabled={detail.conversation.opted_out}
                        placeholder={
                          detail.conversation.opted_out
                            ? "Customer opted out (STOP) — messaging locked"
                            : `Reply as ${user.full_name} (automatically activates human takeover)...`
                        }
                        value={humanInput}
                        onChange={(e) => setHumanInput(e.target.value)}
                        className="flex-1 rounded-xl border border-slate-300 px-3.5 py-2 text-sm focus:border-purple-500 focus:outline-none disabled:bg-slate-100"
                      />
                      <button
                        type="submit"
                        disabled={
                          !humanInput.trim() || detail.conversation.opted_out || busy === "reply"
                        }
                        className="inline-flex items-center gap-1.5 rounded-xl bg-purple-600 px-4 py-2 text-xs font-semibold text-white hover:bg-purple-700 disabled:opacity-50"
                      >
                        <Send className="h-3.5 w-3.5" />
                        Send Reply
                      </button>
                    </form>
                  ) : (
                    <div className="border-t border-slate-200 bg-slate-50 px-4 py-2.5 text-xs text-slate-500 flex items-center gap-1.5">
                      <Lock className="h-3.5 w-3.5" />
                      {detail.conversation
                        ? "Read-only role: replying to customers requires NDR Ops Agent or Admin privileges."
                        : "Start outreach to begin conversation."}
                    </div>
                  )}
                </>
              )}

              {detailTab === "shipment" && (
                <div className="flex-1 overflow-y-auto p-5 space-y-5">
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-2">
                      <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-500">
                        <MapPin className="h-3.5 w-3.5 text-indigo-500" />
                        Delivery Address
                      </div>
                      <div className="text-sm font-medium text-slate-900">
                        {detail.shipment.address.line1 || "—"}
                      </div>
                      {detail.shipment.address.landmark && (
                        <div className="text-xs text-slate-600">
                          Landmark: {detail.shipment.address.landmark}
                        </div>
                      )}
                      <div className="text-xs font-semibold text-slate-700">
                        {detail.shipment.address.city} — {detail.shipment.address.pincode}
                      </div>
                    </div>

                    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-2">
                      <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wide text-slate-500">
                        <CreditCard className="h-3.5 w-3.5 text-emerald-500" />
                        NDR &amp; Payment Metadata
                      </div>
                      <div className="grid grid-cols-2 gap-2 text-xs">
                        <div>
                          <span className="text-slate-500">Failure Reason:</span>
                          <div className="font-semibold text-slate-800">
                            {formatReason(detail.shipment.reason_code)}
                          </div>
                        </div>
                        <div>
                          <span className="text-slate-500">Attempt #:</span>
                          <div className="font-semibold text-slate-800">
                            Attempt {detail.shipment.attempt_no}
                          </div>
                        </div>
                        <div>
                          <span className="text-slate-500">Payment Mode:</span>
                          <div className="font-semibold text-slate-800">
                            {detail.shipment.payment_mode} ({formatInr(detail.shipment.cod_amount)})
                          </div>
                        </div>
                        <div>
                          <span className="text-slate-500">AI Cost:</span>
                          <div className="font-semibold text-slate-800">
                            ₹{(detail.conversation?.estimated_cost_inr ?? 0).toFixed(4)}
                          </div>
                        </div>
                      </div>
                      {detail.shipment.courier_remark && (
                        <div className="pt-1 text-xs text-slate-600">
                          <span className="font-semibold">Courier Remark:</span>{" "}
                          {detail.shipment.courier_remark}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Items Table */}
                  <div className="rounded-xl border border-slate-200 overflow-hidden">
                    <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-bold uppercase tracking-wide text-slate-500">
                      Order Items ({detail.shipment.items?.length || 0})
                    </div>
                    {detail.shipment.items?.length ? (
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50/50 text-slate-500 border-b border-slate-100">
                          <tr>
                            <th className="px-4 py-2">SKU</th>
                            <th className="px-4 py-2">Item Name</th>
                            <th className="px-4 py-2 text-right">Qty</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {detail.shipment.items.map((it, idx) => (
                            <tr key={idx}>
                              <td className="px-4 py-2 font-mono text-slate-600">
                                {it.sku || "—"}
                              </td>
                              <td className="px-4 py-2 font-medium text-slate-900">
                                {it.name || "Item"}
                              </td>
                              <td className="px-4 py-2 text-right font-semibold text-slate-800">
                                {it.qty ?? 1}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    ) : (
                      <div className="p-4 text-xs text-slate-400">
                        No itemized SKU breakdown provided by TMS.
                      </div>
                    )}
                  </div>
                </div>
              )}

              {detailTab === "audit" && (
                <div className="flex-1 overflow-y-auto p-5 grid grid-cols-1 gap-5 md:grid-cols-12">
                  {/* Idempotent Writes */}
                  <div className="md:col-span-5 space-y-3">
                    <h4 className="text-xs font-bold uppercase tracking-wide text-slate-500">
                      Idempotent TMS Write Outbox ({detail.writes?.length || 0})
                    </h4>
                    {!detail.writes?.length ? (
                      <div className="rounded-xl border border-dashed border-slate-200 p-4 text-xs text-slate-400">
                        No TMS write-backs executed yet for this shipment.
                      </div>
                    ) : (
                      detail.writes.map((w) => (
                        <div
                          key={w.id}
                          className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-3.5 text-xs space-y-1"
                        >
                          <div className="flex items-center justify-between font-bold text-emerald-900">
                            <span className="uppercase">{w.action}</span>
                            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px]">
                              {w.status}
                            </span>
                          </div>
                          <div className="font-mono text-[10px] text-emerald-700 break-all">
                            {w.idempotency_key}
                          </div>
                          <div className="text-[11px] text-slate-600">
                            Attempts: {w.attempts} · HTTP {w.last_http_status ?? "—"} ·{" "}
                            {formatDateTime(w.created_at)}
                          </div>
                        </div>
                      ))
                    )}
                  </div>

                  {/* Per-Shipment Event Timeline */}
                  <div className="md:col-span-7 space-y-3">
                    <h4 className="text-xs font-bold uppercase tracking-wide text-slate-500">
                      Event Audit Timeline ({detail.timeline?.length || 0})
                    </h4>
                    <ol className="relative ml-2 border-l-2 border-slate-200 space-y-4">
                      {(detail.timeline || []).map((ev) => (
                        <li key={ev.id} className="ml-4">
                          <span className="absolute -left-[7px] mt-1 h-3 w-3 rounded-full border-2 border-white bg-indigo-600" />
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono text-[11px] font-bold text-slate-900">
                              {ev.event_type}
                            </span>
                            <span className="text-[10px] text-slate-400">
                              {formatDateTime(ev.created_at)}
                            </span>
                          </div>
                          <p className="mt-0.5 text-xs text-slate-600">{ev.summary}</p>
                          <span className="text-[10px] font-medium uppercase text-slate-400">
                            actor: {ev.actor}
                          </span>
                        </li>
                      ))}
                    </ol>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Create Live Sandbox NDR Modal */}
      {showNewModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-xs">
          <form
            onSubmit={handleCreateSandbox}
            className="w-full max-w-md rounded-2xl border border-slate-200 bg-white shadow-xl overflow-hidden"
          >
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
              <h3 className="text-sm font-bold text-slate-900">
                Create Live Sandbox NDR (Dellivery TMS)
              </h3>
              <button
                type="button"
                onClick={() => setShowNewModal(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="p-5 space-y-4 text-sm">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">
                  Customer Name
                </label>
                <input
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  required
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">
                  NDR Reason Code
                </label>
                <select
                  value={newReason}
                  onChange={(e) => setNewReason(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
                >
                  {REASONS.filter((r) => r !== "all").map((r) => (
                    <option key={r} value={r}>
                      {formatReason(r)} ({r})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">
                  Preferred Customer Language
                </label>
                <select
                  value={newLang}
                  onChange={(e) => setNewLang(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
                >
                  <option value="en">English (en)</option>
                  <option value="hi">Hindi (hi)</option>
                  <option value="ta">Tamil (ta)</option>
                </select>
              </div>
            </div>
            <div className="flex justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3.5">
              <button
                type="button"
                onClick={() => setShowNewModal(false)}
                className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busy === "create"}
                className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {busy === "create" ? "Creating..." : "Create & Start Outreach"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Manual TMS Override Modal */}
      {showManualModal && detail && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-xs">
          <form
            onSubmit={handleManualWriteSubmit}
            className="w-full max-w-md rounded-2xl border border-slate-200 bg-white shadow-xl overflow-hidden"
          >
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
              <div>
                <h3 className="text-sm font-bold text-slate-900">Manual TMS Write-Back</h3>
                <p className="text-[11px] font-mono text-slate-500">{detail.shipment.awb}</p>
              </div>
              <button
                type="button"
                onClick={() => setShowManualModal(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="p-5 space-y-4 text-sm">
              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-600">
                  TMS Override Action
                </label>
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { id: "reattempt", label: "Re-attempt" },
                    { id: "prepaid", label: "Prepaid Link" },
                    { id: "rto", label: "Confirm RTO" },
                  ].map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setManualAction(opt.id)}
                      className={`rounded-xl border px-2.5 py-2 text-xs font-semibold transition ${
                        manualAction === opt.id
                          ? "border-indigo-600 bg-indigo-50 text-indigo-700"
                          : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>

              {manualAction === "reattempt" && (
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">
                      Delivery Date
                    </label>
                    <input
                      type="date"
                      required
                      value={manualDate}
                      onChange={(e) => setManualDate(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-600">Slot</label>
                    <select
                      value={manualSlot}
                      onChange={(e) => setManualSlot(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs"
                    >
                      <option value="morning">Morning</option>
                      <option value="afternoon">Afternoon</option>
                      <option value="evening">Evening</option>
                    </select>
                  </div>
                </div>
              )}

              {(manualAction === "reattempt" || manualAction === "rto") && (
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-600">
                    Audit Note / Reason
                  </label>
                  <input
                    type="text"
                    value={manualReason}
                    onChange={(e) => setManualReason(e.target.value)}
                    placeholder="Reason recorded in TMS & audit trail"
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>
              )}

              <p className="rounded-xl bg-amber-50 border border-amber-200 px-3 py-2 text-[11px] text-amber-800">
                This write executes synchronously with an idempotency key and is logged under{" "}
                <strong>{user.email}</strong>.
              </p>
            </div>

            <div className="flex justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3.5">
              <button
                type="button"
                onClick={() => setShowManualModal(false)}
                className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={busy === "manual"}
                className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {busy === "manual" ? "Writing to TMS..." : "Confirm & Write to TMS"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

function SubTab({ active, onClick, icon, label }) {
  return (
    <button
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
        active
          ? "bg-indigo-600 text-white shadow-2xs"
          : "text-slate-600 hover:bg-slate-200/60 hover:text-slate-900"
      }`}
    >
      {icon}
      {label}
    </button>
  );
}
