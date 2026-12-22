async function req(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json();
}

export const api = {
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
  toggleTakeover: (convId, enabled, agentName = "Fatima (NDR Desk)") =>
    req(`/api/ops/conversations/${convId}/takeover`, {
      method: "POST",
      body: JSON.stringify({ enabled, agent_name: agentName }),
    }),
  sendHumanReply: (convId, text, agentName = "Fatima (NDR Desk)") =>
    req(`/api/ops/conversations/${convId}/human-reply`, {
      method: "POST",
      body: JSON.stringify({ text, agent_name: agentName }),
    }),
  triggerReminder: (convId) =>
    req(`/api/ops/conversations/${convId}/remind`, { method: "POST" }),
  manualWrite: (awb, payload) =>
    req(`/api/ops/shipments/${encodeURIComponent(awb)}/manual-write`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  syncTms: (maxPages = 1, perPage = 20) =>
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
  startChat: (awb, forceNew = false) =>
    req("/api/chat/start", {
      method: "POST",
      body: JSON.stringify({ awb, force_new: forceNew }),
    }),
  getChat: (convId) => req(`/api/chat/${convId}`),
  sendCustomerMessage: (convId, text) =>
    req(`/api/chat/${convId}/messages`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
};