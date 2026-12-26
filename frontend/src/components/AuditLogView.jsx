import { useEffect, useState, useCallback } from "react";
import { RefreshCw, ShieldAlert } from "lucide-react";
import { api } from "../api";
import { ROLE_STYLE, formatDateTime } from "../utils/formatters";

const ACTION_FILTERS = [
  "all",
  "login_success",
  "login_failed",
  "user_registered",
  "user_created",
  "user_updated",
  "password_changed",
  "password_reset",
  "human_takeover",
  "manual_tms_write",
  "tms_sync",
  "sandbox_ndr_created",
  "logout",
];

const ACTION_BADGE = {
  login_success: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  login_failed: "bg-rose-50 text-rose-700 ring-rose-200",
  login_blocked: "bg-rose-50 text-rose-700 ring-rose-200",
  manual_tms_write: "bg-amber-50 text-amber-800 ring-amber-200",
  human_takeover: "bg-purple-50 text-purple-700 ring-purple-200",
  user_created: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  user_updated: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  password_reset: "bg-amber-50 text-amber-800 ring-amber-200",
};

export default function AuditLogView() {
  const [logs, setLogs] = useState([]);
  const [actionFilter, setActionFilter] = useState("all");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getAuditLogs({ action: actionFilter, limit: 150 });
      setLogs(res.items || []);
    } catch (err) {
      console.error(err);
    } finally {
      setLoading(false);
    }
  }, [actionFilter]);

  useEffect(() => {
    const t = setTimeout(() => {
      load();
    }, 0);
    return () => clearTimeout(t);
  }, [load]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
        <div className="flex items-center gap-2">
          <ShieldAlert className="h-4 w-4 text-indigo-600" />
          <span className="text-xs font-semibold text-slate-700">
            Showing {logs.length} recorded security &amp; operational events
          </span>
        </div>

        <div className="flex items-center gap-2">
          <select
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700"
          >
            {ACTION_FILTERS.map((a) => (
              <option key={a} value={a}>
                Action: {a}
              </option>
            ))}
          </select>
          <button
            onClick={load}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      <div className="rounded-2xl border border-slate-200 bg-white shadow-2xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-3">Timestamp</th>
                <th className="px-4 py-3">Actor</th>
                <th className="px-4 py-3">Event</th>
                <th className="px-4 py-3">Summary</th>
                <th className="px-4 py-3">Target</th>
                <th className="px-4 py-3">IP</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading && logs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                    Loading audit events...
                  </td>
                </tr>
              ) : logs.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                    No audit events match this filter.
                  </td>
                </tr>
              ) : (
                logs.map((row) => {
                  const rStyle = ROLE_STYLE[row.actor_role];
                  const aStyle =
                    ACTION_BADGE[row.action] || "bg-slate-100 text-slate-700 ring-slate-200";
                  return (
                    <tr key={row.id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3 whitespace-nowrap text-slate-500">
                        {formatDateTime(row.created_at)}
                      </td>
                      <td className="px-4 py-3">
                        <div className="font-mono text-[11px] text-slate-800">
                          {row.actor_email}
                        </div>
                        {rStyle ? (
                          <span
                            className={`mt-0.5 inline-flex rounded-full px-1.5 py-0.5 text-[10px] font-semibold ring-1 ${rStyle.badge}`}
                          >
                            {rStyle.label}
                          </span>
                        ) : (
                          <span className="text-[10px] text-slate-400">{row.actor_role}</span>
                        )}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">
                        <span
                          className={`inline-flex rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ring-1 ${aStyle}`}
                        >
                          {row.action}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-slate-700 max-w-md">{row.summary}</td>
                      <td className="px-4 py-3 font-mono text-[11px] text-slate-600">
                        {row.target || "—"}
                      </td>
                      <td className="px-4 py-3 font-mono text-[11px] text-slate-400">
                        {row.ip_address || "—"}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
