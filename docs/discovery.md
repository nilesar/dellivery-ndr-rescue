# Dellivery NDR Rescue — Discovery & Scoping Note

## 1. Problem & Today's Process
Dellivery fulfills COD orders for 2,000 D2C brands, with **~18% of COD shipments failing on the first attempt** (NDR: customer unreachable, wrong address, refused / "not ordered", future delivery requested, or COD not ready). Today, a **40-person NDR desk in Gurugram** manually calls customers from exported spreadsheets, reaching only **~35%**—often after the courier has already marked the shipment for Return-to-Origin (RTO). Each RTO costs brands **₹150–₹200** in two-way freight, driving brand churn (current pilot baseline: **31% RTO rate**).

## 2. Users & Stakeholders
* **End Customers (COD Shoppers):** Expect quick, polite chat resolution in **English, Hinglish (North India), Hindi script (UP/Bihar), or Tamil script (Tamil Nadu)** without spam.
* **NDR Desk Agents (Led by Fatima, 40-person team):** Need a single live console to monitor active chats, filter by failure reason/status, handle escalated no-replies or complex cases via one-click **human takeover**, and see a full shipment timeline.
* **Last-Mile Operations Head (Ritu Malhotra):** Needs measurable RTO reduction, visibility into rescue rate, median resolution time, and **cost per rescued shipment (< ₹10 target)**.
* **TMS Engineering (Karan):** Requires strict adherence to legacy **30 RPM** rate limits, resilient retries on random `5xx` errors, and **idempotent writes** (`Idempotency-Key`) so couriers are never double-booked.
* **Legal & Brand Partners:** Zero customer PII (phone numbers, addresses) in third-party LLM prompts/logs; immediate `"STOP"` opt-out enforcement; zero unauthorized refund, discount, or free-delivery promises.

## 3. Success Metrics (4-Week Pilot Targets & Week-1 Leading Indicators)
| Metric | Baseline | 4-Week Pilot Target | Week-1 Operational Check |
| :--- | :---: | :---: | :--- |
| **Pilot RTO Rate** | 31% | **< 24%** | Daily trend by reason code & brand |
| **Re-attempt Delivery Success** | — | **> 70%** | % of scheduled re-attempts delivered |
| **Median Time to Resolve** | Manual / missed window | **< 2 hours** (outreach < 30 min) | P50 & P95 outreach-to-writeback latency |
| **Customer Contact Rate** | ~35% (phone calls) | **> 80%** delivered on chat | Reply rate by language & reason |
| **Cost per Rescued Shipment** | Manual desk labor | **< ₹10 / rescued shipment** | LLM token + infra cost per rescue |
| **Double-Booking / Policy Breaches** | Past vendor incidents | **0** | Duplicate TMS writes, PII leaks, discount promises |

## 4. 5-Day Pilot Scope vs. Non-Scope
**In Scope (Shipped in 5 Days)**
1. **Resilient TMS Sync:** Polling (`GET /v1/ndr`, 50/page) + optional webhook receiver, strict 30 RPM rate limiting, jittered backoff on `5xx`/`429`, and idempotent write-backs (`Idempotency-Key` + local outbox reconciliation).
2. **Multilingual AI NDR Agent:** Reason-specific openers and replies in English, Hinglish, Hindi script, and Tamil script; structured capture & explicit confirmation for **re-attempt** (today–3 days IST, no Sundays; morning/afternoon/evening), **address correction** (house/flat, landmark, city + live `GET /v1/pincodes/{pincode}` serviceability check), **COD-to-prepaid switch**, and **RTO confirmation** ("not ordered" / refusal); **1 no-reply reminder** followed by ops handoff; polite termination on abuse.
3. **Safety & Compliance Layer:** Deterministic PII tokenization before every LLM prompt and log write; hard `"STOP"` interceptor calling `/opt-out`; post-generation guardrail blocking refund/discount promises.
4. **Ops Console & Customer Chat:** WhatsApp-style web chat channel + live ops dashboard with filters, per-shipment event timeline, live KPIs, and human takeover.
5. **Per-Brand Configuration & Offline Eval:** Brand-level tone/language/action rules + 300-conversation evaluation harness tracking outcome accuracy and ₹/rescued shipment.

**Explicit Non-Scope (Deferred Post-Pilot)**
* Production Meta WhatsApp Business API template approval & BSP billing (simulated via WhatsApp-style web channel + exact eval hooks for the 5-day pilot).
* Direct payment gateway checkout (TMS generates and sends the prepaid link once `payment-mode` is updated).
* Courier route optimization, warehouse WMS changes, or automated refund/cancellation settlement.
* Multi-channel automated outbound calling at scale (optional/bonus for high-value non-responders).

## 5. Key Risks & Mitigations
| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **Dropped TMS write responses** | Retry creates duplicate re-attempts; courier penalized. | Deterministic `Idempotency-Key` per `(awb, action, payload_hash)` + local `write_outbox` + `GET /v1/shipments/{awb}` reconciliation before any retry. |
| **TMS 30 RPM throttling & 500 spikes** | Backlog stalls outreach past 30-min SLA. | Per-API-key token bucket (<28 RPM safe ceiling), honor `Retry-After`, prioritize active write-backs over background polling. |
| **PII leakage to external LLM APIs** | Legal/compliance violation. | Regex + known-entity tokenization (`[CUSTOMER_NAME]`, `[PHONE]`, `[ADDRESS]`) before LLM calls and structured logs; unmask only locally on TMS write-back. |
| **Hallucinated discounts or invalid dates (Sundays / >3 days)** | Brand chargebacks or TMS write rejections. | Deterministic Python validation for IST dates, Sunday exclusion, pincode serviceability API, and output regex/policy guardrails. |
| **Abusive, off-topic, or non-responsive users** | Customer frustration or spam complaints. | Hard cap of 1 reminder before ops escalation; immediate polite closure on abuse; immediate `"STOP"` opt-out with DB + TMS lock. |