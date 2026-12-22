import { useState } from "react";
import { LayoutDashboard, MessageCircle, Truck } from "lucide-react";
import OpsConsole from "./components/OpsConsole";
import WhatsAppChat from "./components/WhatsAppChat";

export default function App() {
  const [tab, setTab] = useState("ops");
  const [activeAwb, setActiveAwb] = useState("");
  const [activeConvId, setActiveConvId] = useState("");

  const handleOpenInWhatsApp = (awb, convId) => {
    setActiveAwb(awb);
    setActiveConvId(convId || "");
    setTab("chat");
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-white">
              <Truck className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold leading-tight text-slate-900">
                Dellivery NDR Rescue
              </h1>
              <p className="text-xs text-slate-500">
                Multilingual WhatsApp AI · Resilient TMS Write-Back · Ops Console
              </p>
            </div>
          </div>

          <nav className="flex items-center gap-1 rounded-lg bg-slate-100 p-1">
            <button
              onClick={() => setTab("ops")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition ${
                tab === "ops"
                  ? "bg-white text-indigo-700 shadow-2xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <LayoutDashboard className="h-4 w-4" />
              Ops Console
            </button>
            <button
              onClick={() => setTab("chat")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition ${
                tab === "chat"
                  ? "bg-white text-emerald-700 shadow-2xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <MessageCircle className="h-4 w-4" />
              WhatsApp Chat
            </button>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-5">
        {tab === "ops" ? (
          <OpsConsole onOpenInWhatsApp={handleOpenInWhatsApp} />
        ) : (
          <WhatsAppChat initialAwb={activeAwb} initialConvId={activeConvId} />
        )}
      </main>
    </div>
  );
}