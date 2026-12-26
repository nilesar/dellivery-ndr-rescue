export const REASON_LABELS = {
  CUSTOMER_NOT_REACHABLE: "Customer Unreachable",
  ADDRESS_ISSUE: "Address Issue",
  FUTURE_DELIVERY_REQUESTED: "Future Delivery",
  CUSTOMER_REFUSED: "Customer Refused",
  COD_NOT_READY: "COD Not Ready",
};

export const STATUS_META = {
  open: { label: "Open", badge: "bg-slate-100 text-slate-700 ring-slate-200" },
  contacted: { label: "In Progress", badge: "bg-sky-50 text-sky-700 ring-sky-200" },
  resolved: { label: "Rescued", badge: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
  rto: { label: "RTO Confirmed", badge: "bg-amber-50 text-amber-800 ring-amber-200" },
  opted_out: { label: "Opted Out", badge: "bg-rose-50 text-rose-700 ring-rose-200" },
  escalated: { label: "Escalated", badge: "bg-purple-50 text-purple-700 ring-purple-200" },
};

export const OUTCOME_META = {
  reattempt: { label: "Re-attempt Scheduled", color: "bg-emerald-500", badge: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
  address_update: { label: "Address Updated", color: "bg-teal-500", badge: "bg-teal-50 text-teal-700 ring-teal-200" },
  prepaid: { label: "Switched to Prepaid", color: "bg-indigo-500", badge: "bg-indigo-50 text-indigo-700 ring-indigo-200" },
  rto: { label: "Confirmed RTO", color: "bg-amber-500", badge: "bg-amber-50 text-amber-800 ring-amber-200" },
  opt_out: { label: "Customer STOP", color: "bg-rose-500", badge: "bg-rose-50 text-rose-700 ring-rose-200" },
  escalated: { label: "Escalated to Ops", color: "bg-purple-500", badge: "bg-purple-50 text-purple-700 ring-purple-200" },
  closed_abuse: { label: "Closed (Abuse)", color: "bg-slate-500", badge: "bg-slate-100 text-slate-700 ring-slate-200" },
  pending: { label: "Awaiting Outcome", color: "bg-slate-300", badge: "bg-slate-100 text-slate-600 ring-slate-200" },
};

export const ROLE_STYLE = {
  admin: {
    label: "System Admin",
    badge: "bg-indigo-50 text-indigo-700 ring-indigo-200",
    dot: "bg-indigo-500",
  },
  ops_agent: {
    label: "NDR Ops Agent",
    badge: "bg-emerald-50 text-emerald-700 ring-emerald-200",
    dot: "bg-emerald-500",
  },
  brand_viewer: {
    label: "Brand Partner",
    badge: "bg-amber-50 text-amber-800 ring-amber-200",
    dot: "bg-amber-500",
  },
  customer: {
    label: "Customer",
    badge: "bg-sky-50 text-sky-700 ring-sky-200",
    dot: "bg-sky-500",
  },
};

export const LANG_LABELS = {
  en: "English",
  hinglish: "Hinglish",
  hi: "Hindi",
  ta: "Tamil",
};

export function formatReason(code) {
  return REASON_LABELS[code] || (code || "Unknown").replaceAll("_", " ");
}

export function formatSec(sec) {
  if (!sec || sec <= 0) return "—";
  if (sec < 60) return `${Math.round(sec)}s`;
  if (sec < 3600) return `${(sec / 60).toFixed(1)}m`;
  return `${(sec / 3600).toFixed(1)}h`;
}

export function formatInr(amount, decimals = 0) {
  const num = Number(amount || 0);
  return `₹${num.toLocaleString("en-IN", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`;
}

export function formatDateTime(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("en-IN", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function can(user, permission) {
  return Boolean(user?.permissions?.includes(permission));
}

export function getInitials(name) {
  const parts = (name || "U").trim().split(/\s+/);
  return ((parts[0]?.[0] || "") + (parts[1]?.[0] || "")).toUpperCase() || "U";
}
