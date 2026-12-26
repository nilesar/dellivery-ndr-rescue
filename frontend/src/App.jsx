import { useEffect, useState, useCallback } from "react";
import { Truck } from "lucide-react";
import { api, getStoredToken, setStoredToken } from "./api";
import { can } from "./utils/formatters";
import LoginPage from "./components/LoginPage";
import AppShell from "./components/AppShell";
import OverviewDashboard from "./components/OverviewDashboard";
import OpsConsole from "./components/OpsConsole";
import WhatsAppChat from "./components/WhatsAppChat";
import BrandsView from "./components/BrandsView";
import AdminUsersView from "./components/AdminUsersView";
import AuditLogView from "./components/AuditLogView";

function pickDefaultView(user) {
  if (!user) return "overview";
  const pref = user.default_view;
  if (pref === "overview" && can(user, "ops:metrics")) return "overview";
  if (pref === "queue" && can(user, "ops:read")) return "queue";
  if (pref === "chat" && can(user, "chat:access")) return "chat";
  if (can(user, "ops:metrics")) return "overview";
  if (can(user, "ops:read")) return "queue";
  return "chat";
}

export default function App() {
  const [user, setUser] = useState(null);
  const [booting, setBooting] = useState(() => Boolean(getStoredToken()));
  const [activeView, setActiveView] = useState("overview");
  const [selectedQueueAwb, setSelectedQueueAwb] = useState("");
  const [activeChatAwb, setActiveChatAwb] = useState("");
  const [activeChatConvId, setActiveChatConvId] = useState("");

  const handleUnauthorized = useCallback(() => {
    setStoredToken("");
    setUser(null);
  }, []);

  useEffect(() => {
    window.addEventListener("auth:unauthorized", handleUnauthorized);
    return () => window.removeEventListener("auth:unauthorized", handleUnauthorized);
  }, [handleUnauthorized]);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      return;
    }
    api
      .me()
      .then((res) => {
        setUser(res.user);
        setActiveView(pickDefaultView(res.user));
      })
      .catch(() => {
        setStoredToken("");
        setUser(null);
      })
      .finally(() => setBooting(false));
  }, []);

  const handleAuthenticated = (authedUser) => {
    setUser(authedUser);
    setActiveView(pickDefaultView(authedUser));
  };

  const handleLogout = async () => {
    try {
      await api.logout();
    } catch {
      // Ignore network errors on logout
    } finally {
      setStoredToken("");
      setUser(null);
      setSelectedQueueAwb("");
      setActiveChatAwb("");
      setActiveChatConvId("");
    }
  };

  const handleOpenInWhatsApp = (awb, convId) => {
    setActiveChatAwb(awb);
    setActiveChatConvId(convId || "");
    setActiveView("chat");
  };

  const handleOpenQueueAwb = (awb) => {
    setSelectedQueueAwb(awb);
    setActiveView("queue");
  };

  if (booting) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-slate-950 text-white gap-3">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-600 shadow-lg animate-pulse">
          <Truck className="h-6 w-6" />
        </div>
        <div className="text-sm font-medium text-slate-300">
          Loading Dellivery NDR Rescue...
        </div>
      </div>
    );
  }

  if (!user) {
    return <LoginPage onAuthenticated={handleAuthenticated} />;
  }

  return (
    <AppShell
      user={user}
      activeView={activeView}
      onNavigate={setActiveView}
      onLogout={handleLogout}
    >
      {activeView === "overview" && can(user, "ops:metrics") && (
        <OverviewDashboard
          user={user}
          onOpenQueue={() => setActiveView("queue")}
          onOpenAwb={handleOpenQueueAwb}
        />
      )}

      {activeView === "queue" && can(user, "ops:read") && (
        <OpsConsole
          key={selectedQueueAwb || "queue-default"}
          user={user}
          initialSelectedAwb={selectedQueueAwb}
          onOpenInWhatsApp={handleOpenInWhatsApp}
        />
      )}

      {activeView === "chat" && can(user, "chat:access") && (
        <WhatsAppChat
          key={`${activeChatAwb}-${activeChatConvId}`}
          user={user}
          initialAwb={activeChatAwb}
          initialConvId={activeChatConvId}
        />
      )}

      {activeView === "brands" && can(user, "brands:read") && <BrandsView />}

      {activeView === "users" && can(user, "users:manage") && (
        <AdminUsersView currentUser={user} />
      )}

      {activeView === "audit" && can(user, "audit:read") && <AuditLogView />}
    </AppShell>
  );
}
