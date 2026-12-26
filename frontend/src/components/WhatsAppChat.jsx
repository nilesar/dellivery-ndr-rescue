import { useEffect, useState, useRef } from "react";
import {
  Send,
  PlusCircle,
  CheckCheck,
  Search,
  Package,
  ShieldCheck,
  AlertCircle,
} from "lucide-react";
import { api } from "../api";
import { can, formatInr, formatReason } from "../utils/formatters";

const QUICK_REPLIES = [
  "Kal subah deliver kar do please",
  "Haan sahi hai",
  "Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038",
  "Yes, correct",
  "नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?",
  "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.",
  "STOP",
];

export default function WhatsAppChat({ user, initialAwb, initialConvId }) {
  const [shipments, setShipments] = useState([]);
  const [awbLookup, setAwbLookup] = useState("");
  const [convId, setConvId] = useState(initialConvId || "");
  const [chat, setChat] = useState(null);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const bottomRef = useRef(null);

  const canCreateSandbox = can(user, "ops:create_ndr");
  const isCustomer = user?.role === "customer";

  const loadShipments = () => {
    api
      .listChatShipments()
      .then((res) => setShipments(res.items || []))
      .catch(() => {});
  };

  useEffect(() => {
    loadShipments();
  }, []);

  useEffect(() => {
    if (!initialConvId && initialAwb) {
      api
        .startChat(initialAwb)
        .then((c) => {
          setConvId(c.conversation_id);
          setChat(c);
        })
        .catch((err) => setError(err.message));
    }
  }, [initialAwb, initialConvId]);

  useEffect(() => {
    if (!convId) return;
    const load = () =>
      api
        .getChat(convId)
        .then((data) => setChat(data))
        .catch(() => {});
    load();
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [convId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat?.messages?.length]);

  const selectAwb = async (awb) => {
    const cleaned = (awb || "").trim();
    if (!cleaned) return;
    setError("");
    try {
      const data = await api.startChat(cleaned, false);
      setConvId(data.conversation_id);
      setChat(data);
    } catch (err) {
      setError(err.message || "Could not open chat for that AWB.");
    }
  };

  const quickCreateNdr = async (reasonCode, language) => {
    setCreating(true);
    setError("");
    try {
      const res = await api.createSandboxNdr({
        reason_code: reasonCode,
        language,
        customer_name: language === "ta" ? "Karthik Subramanian" : "Priya Nair",
        start_chat: true,
      });
      setConvId(res.conversation_id);
      loadShipments();
    } catch (err) {
      setError(err.message);
    } finally {
      setCreating(false);
    }
  };

  const handleSend = async (textToSend) => {
    const text = (textToSend ?? input).trim();
    if (!text || !convId || sending) return;
    setSending(true);
    setInput("");
    setError("");
    try {
      const updated = await api.sendCustomerMessage(convId, text);
      setChat((prev) => ({ ...(prev || {}), ...updated }));
    } catch (err) {
      setError(err.message);
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
      {/* Left Panel */}
      <div className="lg:col-span-4 space-y-4">
        {error && (
          <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {/* Shipment Selector / AWB Lookup */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs space-y-4">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              {isCustomer ? "Track & Resolve Your Delivery" : "1. Select Active Shipment"}
            </h3>
            <p className="mt-0.5 text-xs text-slate-500">
              {isCustomer
                ? "Enter your AWB number or choose an active delivery below to chat with support."
                : "Open an existing NDR conversation or launch a fresh live sandbox scenario."}
            </p>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              selectAwb(awbLookup);
            }}
            className="flex gap-2"
          >
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                value={awbLookup}
                onChange={(e) => setAwbLookup(e.target.value)}
                placeholder="Enter AWB (e.g. DLV...)"
                className="w-full rounded-xl border border-slate-300 py-2 pl-8 pr-3 text-xs font-mono focus:border-emerald-600 focus:outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={!awbLookup.trim()}
              className="rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
            >
              Open
            </button>
          </form>

          <div>
            <label className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Active Shipments ({shipments.length})
            </label>
            <select
              value={chat?.awb || ""}
              onChange={(e) => selectAwb(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700"
            >
              <option value="">-- Choose an active AWB --</option>
              {shipments.map((s) => (
                <option key={s.awb} value={s.awb}>
                  {s.awb} · {s.brand} ({formatReason(s.reason_code)})
                </option>
              ))}
            </select>
          </div>

          {/* Active Order Summary Card */}
          {chat && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-3.5 space-y-1.5 text-xs">
              <div className="flex items-center justify-between font-bold text-emerald-950">
                <span className="flex items-center gap-1.5">
                  <Package className="h-3.5 w-3.5 text-emerald-700" />
                  {chat.brand || "Dellivery Order"}
                </span>
                <span className="font-mono text-[11px]">{chat.awb}</span>
              </div>
              <div className="flex items-center justify-between text-[11px] text-emerald-900">
                <span>{formatReason(chat.reason_code)}</span>
                {chat.cod_amount > 0 && (
                  <span className="font-semibold">
                    {formatInr(chat.cod_amount)} {chat.payment_mode}
                  </span>
                )}
              </div>
            </div>
          )}

          {/* Ops / Admin Sandbox Scenario Launcher */}
          {canCreateSandbox && (
            <div className="border-t border-slate-100 pt-3 space-y-2">
              <h4 className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Launch Live Sandbox NDR
              </h4>
              <div className="grid grid-cols-1 gap-1.5">
                <button
                  disabled={creating}
                  onClick={() => quickCreateNdr("ADDRESS_ISSUE", "en")}
                  className="flex items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 hover:border-emerald-300 hover:bg-emerald-50/40 disabled:opacity-50"
                >
                  <PlusCircle className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                  Wrong Address (English + Pincode Check)
                </button>
                <button
                  disabled={creating}
                  onClick={() => quickCreateNdr("CUSTOMER_NOT_REACHABLE", "hi")}
                  className="flex items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 hover:border-emerald-300 hover:bg-emerald-50/40 disabled:opacity-50"
                >
                  <PlusCircle className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                  Unreachable (Hindi / Hinglish Reschedule)
                </button>
                <button
                  disabled={creating}
                  onClick={() => quickCreateNdr("COD_NOT_READY", "ta")}
                  className="flex items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 hover:border-emerald-300 hover:bg-emerald-50/40 disabled:opacity-50"
                >
                  <PlusCircle className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                  COD Not Ready (Tamil Prepaid Switch)
                </button>
              </div>
            </div>
          )}
        </div>

        {/* Quick Replies Helper */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-slate-900">
              {isCustomer ? "Quick Replies" : "2. Multilingual Test Replies"}
            </h3>
            <ShieldCheck className="h-4 w-4 text-emerald-600" />
          </div>
          <p className="text-xs text-slate-500">
            Tap any phrase to send immediately (supports English, Hinglish, Hindi, Tamil &amp; STOP).
          </p>
          <div className="flex flex-wrap gap-1.5 pt-1">
            {QUICK_REPLIES.map((txt) => (
              <button
                key={txt}
                disabled={!convId || sending || chat?.opted_out}
                onClick={() => handleSend(txt)}
                className="rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-900 hover:bg-emerald-100 disabled:opacity-40 text-left transition"
              >
                {txt}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Right: WhatsApp-Style Chat Window */}
      <div className="lg:col-span-8 flex justify-center">
        <div className="w-full max-w-2xl rounded-2xl overflow-hidden border border-slate-300 shadow-md flex flex-col h-[calc(100vh-170px)] min-h-[580px] bg-white">
          {/* WhatsApp Header */}
          <div className="bg-[#075E54] text-white px-5 py-3.5 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="h-10 w-10 rounded-full bg-emerald-400/20 border border-emerald-300/40 flex items-center justify-center font-bold text-sm">
                D
              </div>
              <div>
                <div className="text-sm font-semibold">
                  Dellivery Delivery Support {chat?.brand ? `· ${chat.brand}` : ""}
                </div>
                <div className="text-[11px] text-emerald-100">
                  {chat
                    ? `AWB ${chat.awb} · ${
                        chat.human_takeover ? "Ops Desk Specialist" : "Verified AI Assistant"
                      } · ${chat.state}`
                    : "Select or look up an AWB on the left to start"}
                </div>
              </div>
            </div>
            {chat?.opted_out && (
              <span className="rounded-full bg-rose-500 px-2.5 py-0.5 text-[11px] font-bold">
                OPTED OUT
              </span>
            )}
          </div>

          {/* Chat Canvas */}
          <div className="flex-1 overflow-y-auto bg-[#ECE5DD] p-5 space-y-3">
            {!chat ? (
              <div className="mx-auto mt-20 max-w-sm rounded-xl bg-[#FFF8C5] p-4 text-center text-xs text-slate-700 shadow-2xs space-y-1">
                <div className="font-semibold text-slate-900">End-to-End Protected Support</div>
                <p>
                  Enter your AWB number or select a shipment on the left to reschedule delivery,
                  update your address, or switch COD to prepaid.
                </p>
              </div>
            ) : (
              (chat.messages || []).map((m) => {
                const isCust = m.sender === "customer";
                return (
                  <div
                    key={m.id}
                    className={`flex ${isCust ? "justify-end" : "justify-start"}`}
                  >
                    <div
                      className={`max-w-[82%] rounded-xl px-3.5 py-2.5 text-sm shadow-2xs whitespace-pre-wrap leading-relaxed ${
                        isCust
                          ? "bg-[#DCF8C6] text-slate-900 rounded-tr-none"
                          : "bg-white text-slate-900 rounded-tl-none"
                      }`}
                    >
                      {m.sender === "human" && (
                        <div className="text-[10px] font-bold uppercase text-purple-700 mb-0.5">
                          Ops Desk Specialist
                        </div>
                      )}
                      <div>{m.text}</div>
                      <div className="mt-1 flex items-center justify-end gap-1 text-[10px] text-slate-500">
                        <span>
                          {m.created_at
                            ? new Date(m.created_at).toLocaleTimeString([], {
                                hour: "2-digit",
                                minute: "2-digit",
                              })
                            : ""}
                        </span>
                        {isCust && <CheckCheck className="h-3.5 w-3.5 text-sky-500" />}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
            {sending && (
              <div className="flex justify-start">
                <div className="rounded-xl bg-white px-4 py-2 text-xs text-slate-500 italic shadow-2xs">
                  Dellivery is typing...
                </div>
              </div>
            )}
            <div ref={bottomRef} />
          </div>

          {/* Input Bar */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSend();
            }}
            className="bg-[#F0F2F5] px-4 py-3 flex items-center gap-2.5"
          >
            <input
              type="text"
              disabled={!convId || sending || chat?.opted_out}
              placeholder={
                chat?.opted_out
                  ? "You have opted out of messages for this shipment"
                  : convId
                  ? "Type a message in English, Hinglish, Hindi, or Tamil..."
                  : "Select an AWB shipment first"
              }
              value={input}
              onChange={(e) => setInput(e.target.value)}
              className="flex-1 rounded-full bg-white px-4 py-2.5 text-sm border border-slate-200 focus:outline-none focus:border-emerald-600 disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={!convId || !input.trim() || sending || chat?.opted_out}
              className="h-10 w-10 rounded-full bg-[#075E54] text-white flex items-center justify-center hover:bg-[#064e46] disabled:opacity-40 transition"
            >
              <Send className="h-4 w-4" />
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
