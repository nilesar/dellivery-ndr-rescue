import { useState } from "react";
import {
  Truck,
  BarChart3,
  Inbox,
  MessageCircle,
  Store,
  Users,
  ShieldAlert,
  LogOut,
  Menu,
  X,
  KeyRound,
  Shield,
  Lock,
  CheckCircle2,
  AlertCircle,
} from "lucide-react";
import { api } from "../api";
import { ROLE_STYLE, can, getInitials } from "../utils/formatters";

const NAV_ITEMS = [
  {
    id: "overview",
    label: "Overview & Analytics",
    icon: BarChart3,
    perm: "ops:metrics",
    section: "Operations",
  },
  {
    id: "queue",
    label: "NDR Rescue Queue",
    icon: Inbox,
    perm: "ops:read",
    section: "Operations",
  },
  {
    id: "chat",
    label: "WhatsApp Support",
    customerLabel: "Delivery Support Chat",
    icon: MessageCircle,
    perm: "chat:access",
    section: "Channels",
  },
  {
    id: "brands",
    label: "Brand Policies",
    icon: Store,
    perm: "brands:read",
    section: "Configuration",
  },
  {
    id: "users",
    label: "Users & Privileges",
    icon: Users,
    perm: "users:manage",
    section: "Administration",
  },
  {
    id: "audit",
    label: "Security Audit Log",
    icon: ShieldAlert,
    perm: "audit:read",
    section: "Administration",
  },
];

const PAGE_TITLES = {
  overview: {
    title: "Operations Overview",
    subtitle: "Live NDR rescue performance, RTO savings, and cost efficiency",
  },
  queue: {
    title: "NDR Rescue Queue",
    subtitle: "Inspect failed deliveries, monitor AI conversations, and manage interventions",
  },
  chat: {
    title: "WhatsApp Support Channel",
    subtitle: "Multilingual customer chat in English, Hinglish, Hindi & Tamil",
  },
  brands: {
    title: "Brand Policies",
    subtitle: "Per-brand tone, language support, and permitted rescue actions",
  },
  users: {
    title: "Users & Role Privileges",
    subtitle: "Manage accounts, role assignments, brand scopes, and access status",
  },
  audit: {
    title: "Security & Activity Audit Log",
    subtitle: "Immutable trace of sign-ins, role updates, takeovers, and manual TMS writes",
  },
};

export default function AppShell({ user, activeView, onNavigate, onLogout, children }) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [showProfile, setShowProfile] = useState(false);

  const visibleItems = NAV_ITEMS.filter((item) => can(user, item.perm));
  const grouped = visibleItems.reduce((acc, item) => {
    if (!acc[item.section]) acc[item.section] = [];
    acc[item.section].push(item);
    return acc;
  }, {});

  const roleStyle = ROLE_STYLE[user.role] || ROLE_STYLE.customer;
  const pageInfo = PAGE_TITLES[activeView] || PAGE_TITLES.overview;

  const sidebarContent = (
    <div className="flex h-full flex-col bg-slate-900 text-slate-200">
      {/* Brand Header */}
      <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-500 text-white shadow-sm">
            <Truck className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-bold tracking-tight text-white">Dellivery NDR</div>
            <div className="text-[11px] text-slate-400">Rescue Platform</div>
          </div>
        </div>
        <button
          onClick={() => setMobileOpen(false)}
          className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white lg:hidden"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      {/* Navigation */}
      <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-5">
        {Object.entries(grouped).map(([section, items]) => (
          <div key={section}>
            <div className="px-3 mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              {section}
            </div>
            <div className="space-y-1">
              {items.map((item) => {
                const Icon = item.icon;
                const active = activeView === item.id;
                const label =
                  user.role === "customer" && item.customerLabel
                    ? item.customerLabel
                    : item.label;
                return (
                  <button
                    key={item.id}
                    onClick={() => {
                      onNavigate(item.id);
                      setMobileOpen(false);
                    }}
                    className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm font-medium transition ${
                      active
                        ? "bg-indigo-600 text-white shadow-sm"
                        : "text-slate-300 hover:bg-slate-800/80 hover:text-white"
                    }`}
                  >
                    <Icon className={`h-4 w-4 ${active ? "text-white" : "text-slate-400"}`} />
                    <span className="truncate">{label}</span>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {/* User Account Footer */}
      <div className="border-t border-slate-800 p-3 space-y-2">
        <button
          onClick={() => setShowProfile(true)}
          className="flex w-full items-center gap-2.5 rounded-xl bg-slate-800/70 p-2.5 text-left hover:bg-slate-800 transition"
        >
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-500/20 text-xs font-bold text-indigo-300 ring-1 ring-indigo-400/30">
            {getInitials(user.full_name)}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-xs font-semibold text-white">{user.full_name}</div>
            <div className="truncate text-[11px] text-slate-400">{user.email}</div>
          </div>
          <KeyRound className="h-3.5 w-3.5 shrink-0 text-slate-400" />
        </button>

        <button
          onClick={onLogout}
          className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-700/80 px-3 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800 hover:text-white transition"
        >
          <LogOut className="h-3.5 w-3.5" />
          Sign Out
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-30 lg:block lg:w-64">
        {sidebarContent}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-950/60 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative z-10 w-72 max-w-[85vw]">{sidebarContent}</div>
        </div>
      )}

      {/* Main Content Column */}
      <div className="flex flex-1 flex-col lg:pl-64 min-w-0">
        {/* Top Header */}
        <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur-xs">
          <div className="flex items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
            <div className="flex items-center gap-3 min-w-0">
              <button
                onClick={() => setMobileOpen(true)}
                className="rounded-lg border border-slate-200 p-2 text-slate-600 hover:bg-slate-100 lg:hidden"
                aria-label="Open menu"
              >
                <Menu className="h-4 w-4" />
              </button>
              <div className="min-w-0">
                <h1 className="truncate text-base font-bold text-slate-900 sm:text-lg">
                  {user.role === "customer" && activeView === "chat"
                    ? "Delivery Support Portal"
                    : pageInfo.title}
                </h1>
                <p className="hidden truncate text-xs text-slate-500 sm:block">
                  {pageInfo.subtitle}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              {user.brand_scope && (
                <span className="hidden sm:inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800 ring-1 ring-amber-200">
                  <Store className="h-3 w-3" />
                  Brand: {user.brand_scope}
                </span>
              )}
              {!can(user, "ops:view_unmasked_pii") && user.role !== "customer" && (
                <span className="hidden md:inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 ring-1 ring-slate-200">
                  <Lock className="h-3 w-3" />
                  Read-Only · PII Masked
                </span>
              )}
              <button
                onClick={() => setShowProfile(true)}
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ring-1 transition hover:opacity-90 ${roleStyle.badge}`}
              >
                <span className={`h-1.5 w-1.5 rounded-full ${roleStyle.dot}`} />
                {roleStyle.label}
              </button>
            </div>
          </div>
        </header>

        {/* Page Body */}
        <main className="flex-1 p-4 sm:p-6 max-w-[1600px] w-full mx-auto">{children}</main>
      </div>

      {/* Profile & Privileges Modal */}
      {showProfile && (
        <AccountModal user={user} onClose={() => setShowProfile(false)} />
      )}
    </div>
  );
}

function AccountModal({ user, onClose }) {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState({ type: "", text: "" });

  const roleStyle = ROLE_STYLE[user.role] || ROLE_STYLE.customer;

  const handlePasswordChange = async (e) => {
    e.preventDefault();
    setBusy(true);
    setFeedback({ type: "", text: "" });
    try {
      await api.changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setFeedback({ type: "ok", text: "Password updated successfully." });
    } catch (err) {
      setFeedback({ type: "err", text: err.message || "Failed to update password." });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-xs">
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white shadow-xl overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div className="flex items-center gap-2">
            <Shield className="h-5 w-5 text-indigo-600" />
            <h3 className="text-base font-bold text-slate-900">Account &amp; Role Privileges</h3>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="p-5 space-y-5 max-h-[80vh] overflow-y-auto">
          <div className="flex items-center justify-between rounded-xl bg-slate-50 p-4 border border-slate-200">
            <div>
              <div className="text-sm font-bold text-slate-900">{user.full_name}</div>
              <div className="text-xs text-slate-500">{user.email}</div>
              {user.brand_scope && (
                <div className="mt-1 text-xs font-medium text-amber-700">
                  Brand Scope: {user.brand_scope}
                </div>
              )}
            </div>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ring-1 ${roleStyle.badge}`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${roleStyle.dot}`} />
              {roleStyle.label}
            </span>
          </div>

          <div>
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-2">
              Granted Permissions ({user.permissions?.length || 0})
            </h4>
            <div className="flex flex-wrap gap-1.5">
              {(user.permissions || []).map((perm) => (
                <span
                  key={perm}
                  className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-700"
                >
                  {perm}
                </span>
              ))}
            </div>
          </div>

          <form onSubmit={handlePasswordChange} className="space-y-3 border-t border-slate-200 pt-4">
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Change Password
            </h4>

            {feedback.text && (
              <div
                className={`flex items-center gap-2 rounded-xl px-3 py-2 text-xs font-medium ${
                  feedback.type === "ok"
                    ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                    : "bg-rose-50 text-rose-700 border border-rose-200"
                }`}
              >
                {feedback.type === "ok" ? (
                  <CheckCircle2 className="h-4 w-4" />
                ) : (
                  <AlertCircle className="h-4 w-4" />
                )}
                {feedback.text}
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <input
                type="password"
                required
                placeholder="Current password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className="rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
              <input
                type="password"
                required
                minLength={6}
                placeholder="New password (min 6 chars)"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={busy}
                className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {busy ? "Updating..." : "Update Password"}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
