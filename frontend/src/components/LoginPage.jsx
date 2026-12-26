import { useEffect, useState } from "react";
import {
  Truck,
  ShieldCheck,
  MessageCircle,
  Lock,
  Eye,
  EyeOff,
  ArrowRight,
  Users,
  Sparkles,
  CheckCircle2,
  AlertCircle,
} from "lucide-react";
import { api, setStoredToken } from "../api";
import { ROLE_STYLE } from "../utils/formatters";

export default function LoginPage({ onAuthenticated }) {
  const [mode, setMode] = useState("login"); // login | register
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [demoAccounts, setDemoAccounts] = useState([]);

  useEffect(() => {
    api
      .getRoles()
      .then((data) => setDemoAccounts(data.demo_accounts || []))
      .catch(() => {});
  }, []);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const res =
        mode === "login"
          ? await api.login(email.trim(), password)
          : await api.register(fullName.trim(), email.trim(), password);
      setStoredToken(res.token);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err.message || "Authentication failed. Please check your credentials.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoLogin = async (acc) => {
    setError("");
    setMode("login");
    setEmail(acc.email);
    setPassword(acc.password);
    setSubmitting(true);
    try {
      const res = await api.login(acc.email, acc.password);
      setStoredToken(res.token);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err.message || "Demo sign-in failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 lg:grid lg:grid-cols-12">
      {/* Left Hero Panel */}
      <div className="relative hidden lg:col-span-6 lg:flex lg:flex-col lg:justify-between overflow-hidden bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950 p-12 text-white">
        <div
          className="pointer-events-none absolute -top-24 -left-24 h-96 w-96 rounded-full bg-indigo-500/20 blur-3xl"
          aria-hidden="true"
        />
        <div
          className="pointer-events-none absolute bottom-0 right-0 h-80 w-80 rounded-full bg-emerald-500/15 blur-3xl"
          aria-hidden="true"
        />

        <div className="relative z-10 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-500 text-white shadow-lg shadow-indigo-500/30">
            <Truck className="h-6 w-6" />
          </div>
          <div>
            <div className="text-lg font-bold tracking-tight">Dellivery NDR Rescue</div>
            <div className="text-xs text-slate-400">
              Enterprise Last-Mile Operations Platform
            </div>
          </div>
        </div>

        <div className="relative z-10 space-y-8 max-w-lg">
          <div className="space-y-4">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-3 py-1 text-xs font-medium text-emerald-300 ring-1 ring-emerald-400/30">
              <Sparkles className="h-3.5 w-3.5" />
              AI-Powered COD RTO Prevention · &lt; ₹0.03 / Rescued Shipment
            </span>
            <h1 className="text-4xl font-bold tracking-tight leading-tight text-white">
              Turn failed COD deliveries into confirmed rescues in real time.
            </h1>
            <p className="text-sm leading-relaxed text-slate-300">
              Unified workspace for NDR Operations Teams, Brand Partners, and Customers with
              strict role-based privileges, reversible PII protection, and idempotent TMS
              write-backs.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
            <FeatureTile
              icon={<MessageCircle className="h-4 w-4 text-emerald-400" />}
              title="4-Language AI Rescue"
              desc="Automated English, Hinglish, Hindi & Tamil WhatsApp resolution."
            />
            <FeatureTile
              icon={<ShieldCheck className="h-4 w-4 text-indigo-400" />}
              title="PII Firewall & RBAC"
              desc="Role-scoped visibility with server-enforced PII masking."
            />
            <FeatureTile
              icon={<CheckCircle2 className="h-4 w-4 text-sky-400" />}
              title="Exactly-Once TMS Sync"
              desc="Idempotent outbox & reconciliation prevent double-booking."
            />
            <FeatureTile
              icon={<Users className="h-4 w-4 text-amber-400" />}
              title="One-Click Takeover"
              desc="Seamless AI-to-human desk handoff with full audit trails."
            />
          </div>
        </div>

        <div className="relative z-10 flex items-center justify-between border-t border-white/10 pt-6 text-xs text-slate-400">
          <span>Dellivery Logistics · Pilot Operations Suite</span>
          <span className="inline-flex items-center gap-1.5 text-emerald-400">
            <span className="h-2 w-2 rounded-full bg-emerald-400" />
            Protected by RBAC &amp; Audit Logging
          </span>
        </div>
      </div>

      {/* Right Auth Workspace */}
      <div className="flex min-h-screen flex-col justify-center bg-slate-50 px-5 py-10 sm:px-10 lg:col-span-6">
        <div className="mx-auto w-full max-w-md space-y-6">
          {/* Mobile Brand Header */}
          <div className="flex items-center gap-3 lg:hidden">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white">
              <Truck className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900">Dellivery NDR Rescue</h1>
              <p className="text-xs text-slate-500">Operations &amp; WhatsApp AI Platform</p>
            </div>
          </div>

          {/* Auth Card */}
          <div className="rounded-2xl border border-slate-200 bg-white p-7 shadow-sm space-y-5">
            <div>
              <h2 className="text-xl font-bold text-slate-900">
                {mode === "login" ? "Sign in to your workspace" : "Create customer account"}
              </h2>
              <p className="mt-1 text-sm text-slate-500">
                {mode === "login"
                  ? "Access is tailored automatically to your assigned role & privileges."
                  : "Register for self-service WhatsApp delivery support."}
              </p>
            </div>

            {/* Mode Switcher */}
            <div className="grid grid-cols-2 rounded-xl bg-slate-100 p-1 text-sm font-medium">
              <button
                type="button"
                onClick={() => {
                  setMode("login");
                  setError("");
                }}
                className={`rounded-lg py-2 transition ${
                  mode === "login"
                    ? "bg-white text-slate-900 shadow-2xs"
                    : "text-slate-500 hover:text-slate-800"
                }`}
              >
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("register");
                  setError("");
                }}
                className={`rounded-lg py-2 transition ${
                  mode === "register"
                    ? "bg-white text-slate-900 shadow-2xs"
                    : "text-slate-500 hover:text-slate-800"
                }`}
              >
                Customer Sign Up
              </button>
            </div>

            {error && (
              <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-700">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4">
              {mode === "register" && (
                <div>
                  <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                    Full Name
                  </label>
                  <input
                    type="text"
                    required
                    minLength={2}
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="e.g. Aarav Mehta"
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                  />
                </div>
              )}

              <div>
                <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Work or Customer Email
                </label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="name@dellivery.in"
                  autoComplete="email"
                  className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                />
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Password
                </label>
                <div className="relative">
                  <input
                    type={showPassword ? "text" : "password"}
                    required
                    minLength={mode === "register" ? 6 : 1}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Enter your password"
                    autoComplete={mode === "login" ? "current-password" : "new-password"}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 pr-10 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                    aria-label="Toggle password visibility"
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              <button
                type="submit"
                disabled={submitting}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-60 transition"
              >
                <Lock className="h-4 w-4" />
                {submitting
                  ? "Authenticating..."
                  : mode === "login"
                  ? "Sign In"
                  : "Create Customer Account"}
                <ArrowRight className="h-4 w-4" />
              </button>
            </form>
          </div>

          {/* Demo Role Access Strip */}
          {demoAccounts.length > 0 && (
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-700">
                    Role-Based Quick Access (Demo Accounts)
                  </h3>
                  <p className="text-[11px] text-slate-500 mt-0.5">
                    Click any role to sign in and inspect its exact privileges
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {demoAccounts.map((acc) => {
                  const style = ROLE_STYLE[acc.role] || ROLE_STYLE.customer;
                  return (
                    <button
                      key={acc.email}
                      type="button"
                      disabled={submitting}
                      onClick={() => handleDemoLogin(acc)}
                      className="group flex flex-col items-start rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-left transition hover:border-indigo-300 hover:bg-indigo-50/40 disabled:opacity-50"
                    >
                      <div className="flex w-full items-center justify-between gap-1">
                        <span
                          className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${style.badge}`}
                        >
                          <span className={`h-1.5 w-1.5 rounded-full ${style.dot}`} />
                          {acc.label}
                        </span>
                        <ArrowRight className="h-3.5 w-3.5 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-indigo-600" />
                      </div>
                      <div className="mt-1.5 font-mono text-[11px] text-slate-700 truncate w-full">
                        {acc.email}
                      </div>
                      <div className="mt-0.5 text-[10px] text-slate-500 line-clamp-1">
                        {acc.note}
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function FeatureTile({ icon, title, desc }) {
  return (
    <div className="rounded-xl border border-white/10 bg-white/5 p-3.5 backdrop-blur-xs">
      <div className="flex items-center gap-2 text-xs font-semibold text-white">
        {icon}
        <span>{title}</span>
      </div>
      <p className="mt-1.5 text-xs leading-relaxed text-slate-400">{desc}</p>
    </div>
  );
}
