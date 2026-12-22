import { useEffect, useState, useRef } from "react";
import { Send, PlusCircle, CheckCheck } from "lucide-react";
import { api } from "../api";

const QUICK_REPLIES = [
  "Kal subah deliver kar do please",
  "Haan sahi hai",
  "Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038",
  "Yes, correct",
  "नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?",
  "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.",
  "STOP",
];

export default function WhatsAppChat({ initialAwb, initialConvId }) {
  const [shipments, setShipments] = useState([]);
  const [convId, setConvId] = useState(initialConvId || "");
  const [chat, setChat] = useState(null);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [creating, setCreating] = useState(false);
  const bottomRef = useRef(null);

  useEffect(() => {
    api.listShipments().then((res) => setShipments(res.items || [])).catch(() => {});
  }, []);

  useEffect(() => {
    if (initialConvId) {
      setConvId(initialConvId);
    } else if (initialAwb) {
      api.startChat(initialAwb).then((c) => {
        setConvId(c.conversation_id);
        setChat(c);
      });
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
    if (!awb) return;
    const data = await api.startChat(awb, false);
    setConvId(data.conversation_id);
    setChat(data);
  };

  const quickCreateNdr = async (reasonCode, language) => {
    setCreating(true);
    try {
      const res = await api.createSandboxNdr({
        reason_code: reasonCode,
        language,
        customer_name: language === "ta" ? "Karthik Subramanian" : "Priya Nair",
        start_chat: true,
      });
      setConvId(res.conversation_id);
      const list = await api.listShipments();
      setShipments(list.items || []);
    } finally {
      setCreating(false);
    }
  };

  const handleSend = async (textToSend) => {
    const text = (textToSend ?? input).trim();
    if (!text || !convId || sending) return;
    setSending(true);
    setInput("");
    try {
      const updated = await api.sendCustomerMessage(convId, text);
      setChat((prev) => ({ ...(prev || {}), ...updated }));
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left Selector & Quick Scenarios */}
      <div className="lg:col-span-4 space-y-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
          <h3 className="text-sm font-bold text-slate-900">1. Pick Active Shipment</h3>
          <select
            value={chat?.awb || ""}
            onChange={(e) => selectAwb(e.target.value)}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            <option value="">-- Select AWB --</option>
            {shipments.map((s) => (
              <option key={s.awb} value={s.awb}>
                {s.awb} · {s.brand} ({s.reason_code})
              </option>
            ))}
          </select>

          <div className="pt-2 border-t border-slate-100 space-y-2">
            <h4 className="text-xs font-semibold uppercase text-slate-500">
              Or Create Fresh Sandbox NDR
            </h4>
            <div className="grid grid-cols-1 gap-1.5">
              <button
                disabled={creating}
                onClick={() => quickCreateNdr("ADDRESS_ISSUE", "en")}
                className="flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium hover:bg-slate-50"
              >
                <PlusCircle className="h-3.5 w-3.5 text-emerald-600" />
                Wrong Address (English + Pincode Check)
              </button>
              <button
                disabled={creating}
                onClick={() => quickCreateNdr("CUSTOMER_NOT_REACHABLE", "hi")}
                className="flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium hover:bg-slate-50"
              >
                <PlusCircle className="h-3.5 w-3.5 text-emerald-600" />
                Unreachable (Hindi / Hinglish Reschedule)
              </button>
              <button
                disabled={creating}
                onClick={() => quickCreateNdr("COD_NOT_READY", "ta")}
                className="flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium hover:bg-slate-50"
              >
                <PlusCircle className="h-3.5 w-3.5 text-emerald-600" />
                COD Not Ready (Tamil Prepaid Switch)
              </button>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-2">
          <h3 className="text-sm font-bold text-slate-900">2. Quick Customer Replies</h3>
          <p className="text-xs text-slate-500">
            Click to send as the customer (tests multilingual, pincode, discount refusal & STOP).
          </p>
          <div className="flex flex-wrap gap-1.5 pt-1">
            {QUICK_REPLIES.map((txt) => (
              <button
                key={txt}
                disabled={!convId || sending}
                onClick={() => handleSend(txt)}
                className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs text-emerald-900 hover:bg-emerald-100 disabled:opacity-40 text-left"
              >
                {txt}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Right: WhatsApp-Style Chat Window */}
      <div className="lg:col-span-8 flex justify-center">
        <div className="w-full max-w-xl rounded-2xl overflow-hidden border border-slate-300 shadow-md flex flex-col h-[640px]">
          {/* WhatsApp Header */}
          <div className="bg-[#075E54] text-white px-4 py-3 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="h-9 w-9 rounded-full bg-emerald-400/20 border border-emerald-300/40 flex items-center justify-center font-bold text-sm">
                D
              </div>
              <div>
                <div className="text-sm font-semibold">
                  Dellivery Delivery Support {chat?.brand ? `· ${chat.brand}` : ""}
                </div>
                <div className="text-[11px] text-emerald-100">
                  {chat
                    ? `AWB ${chat.awb} · ${chat.human_takeover ? "Ops Desk Agent" : "AI Assistant"} · ${chat.state}`
                    : "Select or create an NDR on the left"}
                </div>
              </div>
            </div>
            {chat?.opted_out && (
              <span className="rounded-full bg-rose-500 px-2.5 py-0.5 text-[11px] font-semibold">
                OPTED OUT
              </span>
            )}
          </div>

          {/* Chat Canvas */}
          <div className="flex-1 overflow-y-auto bg-[#ECE5DD] p-4 space-y-2.5">
            {!chat ? (
              <div className="mx-auto mt-16 max-w-xs rounded-lg bg-[#FFF8C5] p-3 text-center text-xs text-slate-700 shadow-2xs">
                Pick an active shipment or click a quick scenario on the left to open the WhatsApp
                chat.
              </div>
            ) : (
              (chat.messages || []).map((m) => {
                const isCustomer = m.sender === "customer";
                return (
                  <div
                    key={m.id}
                    className={`flex ${isCustomer ? "justify-end" : "justify-start"}`}
                  >
                    <div
                      className={`max-w-[82%] rounded-xl px-3.5 py-2 text-sm shadow-2xs whitespace-pre-wrap ${
                        isCustomer
                          ? "bg-[#DCF8C6] text-slate-900 rounded-tr-none"
                          : "bg-white text-slate-900 rounded-tl-none"
                      }`}
                    >
                      {m.sender === "human" && (
                        <div className="text-[10px] font-semibold text-purple-700 mb-0.5">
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
                        {isCustomer && <CheckCheck className="h-3 w-3 text-sky-500" />}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
            {sending && (
              <div className="flex justify-start">
                <div className="rounded-xl bg-white px-3.5 py-2 text-xs text-slate-500 italic shadow-2xs">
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
            className="bg-[#F0F2F5] px-3 py-2.5 flex items-center gap-2"
          >
            <input
              type="text"
              disabled={!convId || sending}
              placeholder={
                convId ? "Type a customer message (English, Hinglish, Hindi, Tamil)..." : "Select a shipment first"
              }
              value={input}
              onChange={(e) => setInput(e.target.value)}
              className="flex-1 rounded-full bg-white px-4 py-2 text-sm border border-slate-200 focus:outline-none focus:border-emerald-600 disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={!convId || !input.trim() || sending}
              className="h-10 w-10 rounded-full bg-[#075E54] text-white flex items-center justify-center hover:bg-[#064e46] disabled:opacity-40"
            >
              <Send className="h-4 w-4" />
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}