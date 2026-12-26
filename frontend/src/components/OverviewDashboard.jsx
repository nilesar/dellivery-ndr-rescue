import { useEffect, useState, useCallback } from "react";
import {
  ShieldCheck,
  Clock,
  IndianRupee,
  TrendingUp,
  MessageSquare,
  AlertTriangle,
  RefreshCw,
  ArrowRight,
  Globe2,
  Package,
  Store,
  UserCheck,
} from "lucide-react";
import { api } from "../api";
import {
  LANG_LABELS,
  OUTCOME_META,
  STATUS_META,
  can,
  formatInr,
  formatReason,
  formatSec,
} from "../utils/formatters";

export default function OverviewDashboard({ user, onOpenQueue, onOpenAwb }) {
  const [metrics, setMetrics] = useState(null);
  const [recent, setRecent] = useState([]);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [banner, setBanner] = useState("");

  const load = useCallback(async () => {
    try {
      const [m, s] = await Promise.all([
        api.getMetrics(),
        api.listShipments({ limit: 8 }),
      ]);
      setMetrics(m);
      setRecent(s.items || []);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const t = setTimeout(() => {
      load();
    }, 0);
    const id = setInterval(load, 8000);
    return () => {
      clearTimeout(t);
      clearInterval(id);
    };
  }, [load]);

  const handleSync = async () => {
    setSyncing(true);
    setBanner("");
    try {
      const res = await api.syncTms(1, 25);
      setBanner(`Synced ${res.synced} shipments from Dellivery TMS.`);
      await load();
    } catch (err) {
      setBanner(`Sync failed: ${err.message}`);
    } finally {
      setSyncing(false);
    }
  };

  if (loading && !metrics) {
    return (
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {[...Array(6)].map((_, i) => (
          <div key={i} className="h-28 animate-pulse rounded-2xl border border-slate-200 bg-white" />
        ))}
      </div>
    );
  }

  const totalShipments = metrics?.total_shipments || 0;
  const outcomes = Object.entries(metrics?.by_outcome || {}).sort((a, b) => b[1] - a[1]);
  const reasons = Object.entries(metrics?.by_reason || {}).sort((a, b) => b[1] - a[1]);
  const languages = Object.entries(metrics?.by_language || {}).sort((a, b) => b[1] - a[1]);
  const brands = Object.entries(metrics?.by_brand || {})
    .sort((a, b) => b[1] - a[1])
    .slice(0, 6);

  return (
    <div className="space-y-6">
      {/* Scope / Action Banner */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-5 py-4 shadow-2xs">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-bold text-slate-900">
              Welcome back, {user.full_name}
            </h2>
            {metrics?.brand_scope && (
              <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800 ring-1 ring-amber-200">
                <Store className="h-3 w-3" />
                Scoped to {metrics.brand_scope}
              </span>
            )}
          </div>
          <p className="mt-0.5 text-xs text-slate-500">
            Live metrics auto-refresh every 8 seconds from PostgreSQL / TMS outbox.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {can(user, "ops:sync_tms") && (
            <button
              onClick={handleSync}
              disabled={syncing}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
              {syncing ? "Syncing TMS..." : "Sync Live TMS"}
            </button>
          )}
          <button
            onClick={onOpenQueue}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 shadow-2xs"
          >
            Open NDR Queue
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {banner && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-xs font-medium text-indigo-800">
          {banner}
        </div>
      )}

      {/* Primary KPI Grid */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-6">
        <MetricCard
          label="Active & Contacted"
          value={metrics?.contacted ?? 0}
          sub={`of ${totalShipments} total NDRs`}
          icon={<MessageSquare className="h-4 w-4 text-sky-600" />}
          accent="bg-sky-50"
        />
        <MetricCard
          label="Rescue Rate"
          value={`${metrics?.rescued_pct ?? 0}%`}
          sub={`${metrics?.rescued ?? 0} shipments rescued`}
          icon={<ShieldCheck className="h-4 w-4 text-emerald-600" />}
          accent="bg-emerald-50"
        />
        <MetricCard
          label="Est. RTO Savings"
          value={formatInr(metrics?.estimated_rto_savings_inr ?? 0)}
          sub="@ ₹175 avg RTO loss"
          icon={<TrendingUp className="h-4 w-4 text-teal-600" />}
          accent="bg-teal-50"
        />
        <MetricCard
          label="Median Resolve"
          value={formatSec(metrics?.median_time_to_resolve_sec)}
          sub="SLA target: < 2 hrs"
          icon={<Clock className="h-4 w-4 text-indigo-600" />}
          accent="bg-indigo-50"
        />
        <MetricCard
          label="AI Cost / Rescue"
          value={`₹${(metrics?.cost_per_rescued_inr ?? 0).toFixed(3)}`}
          sub={`${(metrics?.total_tokens ?? 0).toLocaleString("en-IN")} tokens · Cap ₹10`}
          icon={<IndianRupee className="h-4 w-4 text-amber-600" />}
          accent="bg-amber-50"
        />
        <MetricCard
          label="Escalated / Takeover"
          value={`${metrics?.escalated ?? 0} / ${metrics?.human_takeover_active ?? 0}`}
          sub={`${metrics?.rto_count ?? 0} RTO · ${metrics?.opted_out ?? 0} STOP`}
          icon={<UserCheck className="h-4 w-4 text-purple-600" />}
          accent="bg-purple-50"
        />
      </div>

      {/* Analytics Distribution Grid */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Outcome Breakdown */}
        <div className="lg:col-span-6 rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-bold text-slate-900">Resolution Outcomes</h3>
              <p className="text-xs text-slate-500">Breakdown across all tracked NDR shipments</p>
            </div>
            <Package className="h-4 w-4 text-slate-400" />
          </div>

          {outcomes.length === 0 ? (
            <EmptyChartHint />
          ) : (
            <div className="space-y-3">
              {outcomes.map(([key, count]) => {
                const meta = OUTCOME_META[key] || OUTCOME_META.pending;
                const pct = totalShipments ? Math.round((count / totalShipments) * 100) : 0;
                return (
                  <div key={key} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-slate-700">{meta.label}</span>
                      <span className="font-semibold text-slate-900">
                        {count} <span className="font-normal text-slate-400">({pct}%)</span>
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className={`h-full rounded-full transition-all ${meta.color}`}
                        style={{ width: `${Math.max(pct, 2)}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* NDR Failure Reasons */}
        <div className="lg:col-span-6 rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-bold text-slate-900">NDR Failure Reasons</h3>
              <p className="text-xs text-slate-500">Root cause distribution from courier attempts</p>
            </div>
            <AlertTriangle className="h-4 w-4 text-slate-400" />
          </div>

          {reasons.length === 0 ? (
            <EmptyChartHint />
          ) : (
            <div className="space-y-3">
              {reasons.map(([code, count]) => {
                const pct = totalShipments ? Math.round((count / totalShipments) * 100) : 0;
                return (
                  <div key={code} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-slate-700">{formatReason(code)}</span>
                      <span className="font-semibold text-slate-900">
                        {count} <span className="font-normal text-slate-400">({pct}%)</span>
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className="h-full rounded-full bg-indigo-500 transition-all"
                        style={{ width: `${Math.max(pct, 2)}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Bottom Row: Languages + Brands + Recent Shipments */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-4 space-y-5">
          {/* Languages */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">Conversation Languages</h3>
              <Globe2 className="h-4 w-4 text-slate-400" />
            </div>
            {languages.length === 0 ? (
              <p className="text-xs text-slate-400">No active chats recorded yet.</p>
            ) : (
              <div className="grid grid-cols-2 gap-2">
                {languages.map(([lang, count]) => (
                  <div
                    key={lang}
                    className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2.5"
                  >
                    <div className="text-xs font-medium text-slate-500">
                      {LANG_LABELS[lang] || lang.toUpperCase()}
                    </div>
                    <div className="mt-0.5 text-lg font-bold text-slate-900">{count}</div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Brands */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">Top D2C Brands</h3>
              <Store className="h-4 w-4 text-slate-400" />
            </div>
            {brands.length === 0 ? (
              <p className="text-xs text-slate-400">No brand shipments synced yet.</p>
            ) : (
              <div className="divide-y divide-slate-100">
                {brands.map(([brand, count]) => (
                  <div key={brand} className="flex items-center justify-between py-2 text-xs">
                    <span className="font-medium text-slate-700">{brand}</span>
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-semibold text-slate-800">
                      {count} NDRs
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Recent Shipments Table */}
        <div className="lg:col-span-8 rounded-2xl border border-slate-200 bg-white shadow-2xs overflow-hidden flex flex-col">
          <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
            <div>
              <h3 className="text-sm font-bold text-slate-900">Recent NDR Activity</h3>
              <p className="text-xs text-slate-500">Click any shipment to open its transcript &amp; audit timeline</p>
            </div>
            <button
              onClick={onOpenQueue}
              className="text-xs font-semibold text-indigo-600 hover:text-indigo-700"
            >
              View full queue →
            </button>
          </div>

          <div className="overflow-x-auto flex-1">
            {recent.length === 0 ? (
              <div className="p-10 text-center text-sm text-slate-500">
                No shipments in database yet. Use <strong>Sync Live TMS</strong> or create a live
                NDR in the queue.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500 border-b border-slate-200">
                  <tr>
                    <th className="px-4 py-3">AWB</th>
                    <th className="px-4 py-3">Brand</th>
                    <th className="px-4 py-3">Reason</th>
                    <th className="px-4 py-3">COD</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {recent.map((item) => {
                    const st = STATUS_META[item.status] || STATUS_META.open;
                    return (
                      <tr key={item.awb} className="hover:bg-slate-50/80 transition">
                        <td className="px-4 py-3 font-mono font-semibold text-slate-900">
                          {item.awb}
                        </td>
                        <td className="px-4 py-3 font-medium text-slate-700">{item.brand}</td>
                        <td className="px-4 py-3 text-slate-600">{formatReason(item.reason_code)}</td>
                        <td className="px-4 py-3 font-medium text-slate-800">
                          {formatInr(item.cod_amount)}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${st.badge}`}
                          >
                            {st.label}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            onClick={() => onOpenAwb(item.awb)}
                            className="font-semibold text-indigo-600 hover:text-indigo-800"
                          >
                            Inspect →
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function MetricCard({ label, value, sub, icon, accent }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-slate-500">{label}</span>
        <div className={`flex h-8 w-8 items-center justify-center rounded-xl ${accent}`}>
          {icon}
        </div>
      </div>
      <div className="mt-2 text-2xl font-bold tracking-tight text-slate-900">{value}</div>
      <div className="mt-0.5 text-[11px] text-slate-500 truncate">{sub}</div>
    </div>
  );
}

function EmptyChartHint() {
  return (
    <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50/50 py-8 text-center text-xs text-slate-400">
      No shipment data yet. Sync TMS or create a sandbox NDR to populate analytics.
    </div>
  );
}
