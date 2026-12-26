# Dellivery NDR Rescue

AI-powered WhatsApp NDR rescue agent, resilient Dellivery TMS integration, and live Ops Console built to reduce COD Return-to-Origin (RTO) losses (₹150–₹200/shipment) at **< ₹0.03 per rescued shipment**.

## Architecture
`Dellivery TMS (Polling + Webhook)` → `TMS Resilient Client (Per-Key 28 RPM Limiter, Backoff, Outbox + Read-Before-Retry)` → `PII Firewall & Multilingual Agent Orchestrator (EN / Hinglish / HI / TA)` → `WhatsApp Web Chat + Synchronous Eval Hooks` & `Ops Console (Human Takeover, Audit Timeline, Live KPIs)`

## Key Capabilities
- **Discovery & Scoping (M1):** Grounded discovery note in [`docs/discovery.md`](docs/discovery.md).
- **Resilient TMS Integration (M2):** Sliding-window per-API-key rate limiter (< 30 RPM), `Retry-After` handling, jittered exponential backoff on `5xx`, pagination across `next_page`, and **exactly-once idempotent writes** (`Idempotency-Key` + `WriteOutbox` + `GET /v1/shipments/{awb}` reconciliation on dropped responses).
- **Multilingual NDR Agent (M3 + Bonus):** Reason-specific openers in English, Hinglish, Hindi script, and Tamil script; strict IST date validation (today to +3 days, no Sundays); live `GET /v1/pincodes/{pincode}` serviceability check before address confirmation; 1-reminder no-reply policy before ops handoff; polite termination on abuse.
- **Write-Back & Audit Timeline (M4):** Synchronous TMS updates (`reattempt`, `address`, `payment-mode`, `rto`, `opt-out`) and full per-shipment event audit trail.
- **Ops Console & WhatsApp Simulator (M5):** Role-aware operations platform with Executive Overview & Analytics, Live NDR Queue with filters, PII-masked transcript toggle, one-click human takeover + ops reply, manual TMS override modal, Brand Policies directory, and WhatsApp Customer Portal.
- **Role-Based Access Control & Security Audit:** Persistent PostgreSQL/Neon-backed user accounts & hashed session tokens across 4 privilege tiers (`admin`, `ops_agent`, `brand_viewer` with optional brand scope & server-enforced PII redaction, and `customer`), plus Admin User Management and Security Audit Logs.
- **Safety & Privacy (M6):** Deterministic reversible PII masking (`PIIMasker`) ensures raw names, phone numbers, and house/flat units never enter LLM prompts or logs; immediate `"STOP"` opt-out; post-generation guardrail blocking refund/discount promises.
- **Offline Eval & Brand Config (G1, G2):** Stratified eval harness in `backend/eval/run_eval.py` (see [`docs/eval_report.md`](docs/eval_report.md)) and per-brand policies in `data/brands.json`.

## Automated Grader Endpoints (`ENABLE_EVAL_HOOKS=true`)
- `POST /api/eval/conversations` — Body: `{"awb", "tms_api_key"}` → Returns `{"conversation_id", "messages": [{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` — Body: `{"text"}` → Executes validation & TMS write-back synchronously before returning `{"messages": [{"text"}]}`

## Local Development
```bash
# Backend
python -m venv backend/.venv
backend/.venv/Scripts/activate   # or source backend/.venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env             # add TMS_API_KEY, GEMINI_API_KEY, GROQ_API_KEY

# Frontend build
cd frontend && npm ci && npm run build && cd ..

# Run unified app (API + UI at [http://127.0.0.1:8000](http://127.0.0.1:8000))
PYTHONPATH=backend uvicorn app.main:app --port 8000

# Run tests & offline eval
pytest -v
PYTHONPATH=backend python backend/eval/run_eval.py --limit 30 --delay 1.2