const TOKEN_KEY = "dlv_auth_token";

export function getStoredToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

export function setStoredToken(token) {
  try {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  } catch {
    // Ignore storage errors
  }
}

async function req(url, options = {}) {
  const token = getStoredToken();
  const headers = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options.headers || {}),
  };

  const res = await fetch(url, { ...options, headers });

  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") {
        message = data.detail;
      } else if (Array.isArray(data?.detail)) {
        message = data.detail.map((d) => d.msg || JSON.stringify(d)).join(", ");
      }
    } catch {
      const text = await res.text().catch(() => "");
      if (text) message = text;
    }

    if (res.status === 401 && !options.skipAuthEvent) {
      setStoredToken("");
      window.dispatchEvent(new CustomEvent("auth:unauthorized"));
    }
    const err = new Error(message);
    err.status = res.status;
    throw err;
  }

  return res.json();
}

export const api = {
  // Authentication & RBAC
  getRoles: () => req("/api/auth/roles", { skipAuthEvent: true }),
  login: (email, password) =>
    req("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
      skipAuthEvent: true,
    }),
  register: (full_name, email, password) =>
    req("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({ full_name, email, password }),
      skipAuthEvent: true,
    }),
  logout: () => req("/api/auth/logout", { method: "POST" }),
  me: () => req("/api/auth/me"),
  changePassword: (current_password, new_password) =>
    req("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    }),

  // Admin User Management & Audit
  listUsers: () => req("/api/auth/users"),
  createUser: (payload) =>
    req("/api/auth/users", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateUser: (userId, payload) =>
    req(`/api/auth/users/${encodeURIComponent(userId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  resetUserPassword: (userId, new_password) =>
    req(`/api/auth/users/${encodeURIComponent(userId)}/reset-password`, {
      method: "POST",
      body: JSON.stringify({ new_password }),
    }),
  getAuditLogs: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v && v !== "all") qs.set(k, v);
    });
    return req(`/api/auth/audit-logs?${qs.toString()}`);
  },

  // Ops Console
  getMetrics: () => req("/api/ops/metrics"),
  listShipments: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v && v !== "all") qs.set(k, v);
    });
    return req(`/api/ops/shipments?${qs.toString()}`);
  },
  getShipmentDetail: (awb) => req(`/api/ops/shipments/${encodeURIComponent(awb)}`),
  getBrands: () => req("/api/ops/brands"),
  toggleTakeover: (convId, enabled, agentName = "") =>
    req(`/api/ops/conversations/${encodeURIComponent(convId)}/takeover`, {
      method: "POST",
      body: JSON.stringify({ enabled, agent_name: agentName }),
    }),
  sendHumanReply: (convId, text, agentName = "") =>
    req(`/api/ops/conversations/${encodeURIComponent(convId)}/human-reply`, {
      method: "POST",
      body: JSON.stringify({ text, agent_name: agentName }),
    }),
  triggerReminder: (convId) =>
    req(`/api/ops/conversations/${encodeURIComponent(convId)}/remind`, { method: "POST" }),
  manualWrite: (awb, payload) =>
    req(`/api/ops/shipments/${encodeURIComponent(awb)}/manual-write`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  syncTms: (maxPages = 1, perPage = 25) =>
    req("/api/ops/sync-tms", {
      method: "POST",
      body: JSON.stringify({ max_pages: maxPages, per_page: perPage, status: "open" }),
    }),
  createSandboxNdr: (payload) =>
    req("/api/ops/sandbox/create-ndr", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // WhatsApp Customer Channel
  listChatShipments: (search = "") => {
    const qs = search ? `?search=${encodeURIComponent(search)}` : "";
    return req(`/api/chat/shipments/available${qs}`);
  },
  startChat: (awb, forceNew = false) =>
    req("/api/chat/start", {
      method: "POST",
      body: JSON.stringify({ awb, force_new: forceNew }),
    }),
  getChat: (convId) => req(`/api/chat/${encodeURIComponent(convId)}`),
  sendCustomerMessage: (convId, text) =>
    req(`/api/chat/${encodeURIComponent(convId)}/messages`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
};
