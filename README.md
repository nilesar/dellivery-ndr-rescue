<div align="center">

# Dellivery NDR Rescue

**Multilingual AI WhatsApp NDR Rescue Agent · Resilient Exactly-Once TMS Engine · RBAC Operations Platform**

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React 19](https://img.shields.io/badge/React-19%20%2B%20Tailwind%20v4-61DAFB?style=for-the-badge&logo=react&logoColor=0f172a)](https://react.dev/)
[![PostgreSQL Neon](https://img.shields.io/badge/Neon-PostgreSQL%20(asyncpg)-00E599?style=for-the-badge&logo=postgresql&logoColor=0f172a)](https://neon.tech/)
[![Render Docker](https://img.shields.io/badge/Deploy-Render%20Multi--Stage%20Docker-46E3B7?style=for-the-badge&logo=render&logoColor=0f172a)](https://render.com/)
[![Eval Accuracy](https://img.shields.io/badge/Offline%20Eval-96.3%25%20(26%2F27)-10B981?style=for-the-badge)](#7-empirical-evaluation--cost-benchmarks)
[![Unit Cost](https://img.shields.io/badge/Cost%20%2F%20Rescue-%E2%82%B90.0273-6366F1?style=for-the-badge)](#7-empirical-evaluation--cost-benchmarks)
[![Tests](https://img.shields.io/badge/Pytest-25%20Passing-22C55E?style=for-the-badge)](#10-local-development--verification)

*Converting failed Cash-on-Delivery (COD) shipments into confirmed rescues at **< ₹0.03 per rescued shipment**—eliminating ₹150–₹200 two-way Return-to-Origin (RTO) freight losses with zero PII leakage and zero courier double-bookings.*

[Architecture](#1-system-architecture) · [Database Schema (ERD)](#2-database-architecture--entity-relationship-diagram) · [Rescue Sequence](#3-pii-safe-rescue--exactly-once-write-back-protocol) · [Conversation FSM](#4-conversation-finite-state-machine) · [RBAC Security](#5-role-based-access-control-rbac--security-model) · [Benchmarks](#7-empirical-evaluation--cost-benchmarks) · [Render + Neon Deploy](#8-cloud-deployment-architecture-render--neon)

</div>

---

## Executive Summary

Indian D2C e-commerce experiences **~18% first-attempt COD delivery failures (NDRs)** and **~31% pilot RTO rates**, where manual phone-calling desks reach only ~35% of shoppers before the return window expires. **Dellivery NDR Rescue** replaces spreadsheet-driven manual calling with an end-to-end automated rescue platform combining:

| Dimension | Baseline (Manual NDR Desk) | Dellivery NDR Rescue |
| :--- | :--- | :--- |
| **Customer Outreach** | Manual calls (~35% reach) | Instant multilingual WhatsApp AI (**EN, Hinglish, Hindi, Tamil**) |
| **Unit Economics** | High manual labor cost | **₹0.0273 / rescued shipment** (366× under ₹10 finance cap) |
| **RTO Freight Impact** | ₹150–₹200 lost per RTO | Rescues via verified re-attempt, address fix, or prepaid switch |
| **TMS Reliability** | Double-booking on retries & `5xx` | **28 RPM sliding-window limiter** + **`WriteOutbox`** + **Read-Before-Retry** |
| **Data Privacy & Compliance** | Raw PII in spreadsheets/logs | **Reversible PII Tokenizer** (`[CUSTOMER_NAME]`, `[PHONE_n]`, `[UNIT_n]`) + hard `STOP` lock |
| **Access Governance** | Shared unauthenticated views | **4-tier RBAC** (`admin`, `ops_agent`, `brand_viewer`, `customer`) + immutable **Security Audit Log** |

---

## 1. System Architecture

The platform is organized into five decoupled architectural planes: **Presentation & Channels**, **Security & RBAC Plane**, **Multilingual AI & Safety Orchestration**, **Resilient TMS Integration**, and **Serverless Persistence**.

```mermaid
flowchart TB
    %% ── Layer 1: Clients & External Triggers ──
    subgraph L1["1. Presentation & External Channels"]
        direction LR
        UI_ADMIN["Admin & Ops Console<br/>(Analytics · Queue · Takeover · RBAC)"]
        UI_BRAND["Brand Partner Portal<br/>(Scoped Read-Only · PII Redacted)"]
        UI_CUST["Customer WhatsApp Portal<br/>(EN · Hinglish · HI · TA)"]
        EVAL["Automated Eval Grader<br/>(POST /api/eval/*)"]
        WEBHOOK["TMS Event Webhook<br/>(ndr.created)"]
    end

    %% ── Layer 2: API & RBAC Security Plane ──
    subgraph L2["2. FastAPI Gateway & RBAC Security Plane"]
        direction LR
        AUTH_API["Auth & RBAC Router<br/>(PBKDF2-SHA256 · Opaque Sessions)"]
        RBAC_GUARD["Permission & Scope Enforcer<br/>(require_permission · brand_scope)"]
        PII_REDACT["Response PII Redactor<br/>(Auto-mask for brand_viewer)"]
        EVAL_ROUTER["Synchronous Eval Hooks<br/>(ENABLE_EVAL_HOOKS=true)"]
    end

    %% ── Layer 3: AI Orchestration & Safety Plane ──
    subgraph L3["3. Multilingual Agent Orchestrator & Safety Firewall"]
        direction TB
        subgraph S_SAFE["Deterministic Pre/Post Safety"]
            direction LR
            OPT_ABUSE["Hard STOP & Abuse<br/>Interceptor"]
            PII_FW["Reversible PII Firewall<br/>(Mask -> LLM -> Rehydrate)"]
            GUARD["Post-Gen Guardrail<br/>(Blocks Discounts/Refunds)"]
        end
        subgraph S_CORE["Decision & Validation Core"]
            direction LR
            FSM["Conversation FSM<br/>(7-State Machine + Brand Policy)"]
            VALID["IST Date Validator (0..+3d, No Sun)<br/>& Live Pincode Serviceability"]
            LLM_ROUTER["Dual-Provider LLM Router<br/>(Primary: Gemini · Fallback: Groq)"]
        end
        OPT_ABUSE --> PII_FW --> LLM_ROUTER --> GUARD --> VALID --> FSM
    end

    %% ── Layer 4: Resilient TMS Integration Plane ──
    subgraph L4["4. Resilient TMS Integration Engine"]
        direction LR
        RL["Per-Key Token Bucket<br/>(28 RPM < 30 RPM Hard Cap)"]
        RETRY["Jittered Exp. Backoff<br/>(Honor Retry-After · 429/5xx)"]
        OUTBOX["Idempotent WriteOutbox<br/>(SHA-256 Idempotency-Key)"]
        RECON["Read-Before-Retry Reconciler<br/>(GET /v1/shipments/{awb})"]
        OUTBOX --> RL --> RETRY --> RECON
    end

    %% ── Layer 5: Persistence & External APIs ──
    subgraph L5["5. Persistence & External Services"]
        direction LR
        DB[("Neon Serverless PostgreSQL<br/>(asyncpg + TLS / SQLite Dev)")]
        TMS_API(["Dellivery TMS API<br/>(NDRs · Pincodes · Write-Backs)"])
        LLM_EXT(["Google Gemini AI Studio<br/>& Groq Open-Weight APIs"])
    end

    %% Cross-layer Connections
    UI_ADMIN & UI_BRAND & UI_CUST --> AUTH_API
    UI_ADMIN & UI_BRAND --> RBAC_GUARD --> PII_REDACT
    UI_CUST --> RBAC_GUARD
    EVAL --> EVAL_ROUTER
    WEBHOOK --> L3

    RBAC_GUARD --> L3
    EVAL_ROUTER --> L3
    AUTH_API <--> DB
    PII_REDACT <--> DB
    FSM <--> DB
    FSM --> OUTBOX
    LLM_ROUTER <-->|"PII-Masked JSON Only"| LLM_EXT
    OUTBOX <--> DB
    RECON <--> TMS_API
    VALID -->|"GET /v1/pincodes/{pin}"| RL

    classDef client fill:#eef2ff,stroke:#4f46e5,stroke-width:1.5px,color:#1e1b4b
    classDef security fill:#fef3c7,stroke:#d97706,stroke-width:1.5px,color:#78350f
    classDef ai fill:#ecfdf5,stroke:#059669,stroke-width:1.5px,color:#064e3b
    classDef tms fill:#f0f9ff,stroke:#0284c7,stroke-width:1.5px,color:#0c4a6e
    classDef store fill:#f8fafc,stroke:#334155,stroke-width:2px,color:#0f172a

    class UI_ADMIN,UI_BRAND,UI_CUST,EVAL,WEBHOOK client
    class AUTH_API,RBAC_GUARD,PII_REDACT,EVAL_ROUTER security
    class OPT_ABUSE,PII_FW,GUARD,FSM,VALID,LLM_ROUTER ai
    class RL,RETRY,OUTBOX,RECON tms
    class DB,TMS_API,LLM_EXT store
```

---

## 2. Database Architecture & Entity-Relationship Diagram

Persistence is implemented via **SQLAlchemy 2.0 Async ORM** targeting **Neon Serverless PostgreSQL (`postgresql+asyncpg` with TLS `ssl=require`, `pool_pre_ping=True`, `pool_recycle=300`)** in production and **SQLite (`aiosqlite`)** for zero-config local development and in-memory testing.

All 8 relational tables are auto-provisioned idempotently at FastAPI startup (`init_db()` in [`backend/app/db/database.py`](backend/app/db/database.py)), separating **Operational NDR Domain Tables** from **Identity, Session & Security Audit Tables**.

```mermaid
erDiagram
    SHIPMENTS ||--o{ CONVERSATIONS : "has rescue sessions"
    SHIPMENTS ||--o{ TIMELINE_EVENTS : "records audit events"
    SHIPMENTS ||--o{ WRITE_OUTBOX : "tracks idempotent writes"
    CONVERSATIONS ||--o{ MESSAGES : "contains turns"
    USERS ||--o{ USER_SESSIONS : "owns active tokens"
    USERS ||--o{ AUTH_AUDIT_LOGS : "triggers security events"

    SHIPMENTS {
        string awb PK "Air Waybill (Primary Key)"
        string ndr_id "TMS NDR identifier (indexed)"
        string brand "D2C brand name (indexed)"
        string reason_code "NDR failure code (indexed)"
        text courier_remark "Courier field note"
        int attempt_no "Delivery attempt count"
        string payment_mode "COD | PREPAID"
        float cod_amount "Collectible amount (INR)"
        string customer_name "Local PII (never sent to LLM)"
        string customer_phone "Local PII (masked on API)"
        string preferred_language "en | hi | ta | null"
        text address_line1 "Street / house / flat"
        text address_landmark "Nearby landmark"
        string address_city "City"
        string address_pincode "6-digit Indian pincode"
        json items_json "SKU item list"
        json raw_tms_json "Original TMS payload"
        string status "open|contacted|resolved|rto|opted_out|escalated"
        string outcome_action "reattempt|address_update|prepaid|rto|opt_out"
        json outcome_payload "Structured resolution payload"
        timestamptz created_at
        timestamptz updated_at
    }

    CONVERSATIONS {
        string id PK "Conversation UUID"
        string awb FK "References shipments.awb"
        string tms_api_key "Per-session / grader tenant key"
        string language "en | hinglish | hi | ta"
        string state "FSM state (7 states)"
        boolean human_takeover "Pauses AI when true"
        boolean opted_out "Permanent STOP lock"
        boolean reminder_sent "Enforces 1-reminder cap"
        string pending_action "Awaiting customer Yes"
        json pending_payload "Staged validated payload"
        int prompt_tokens "Cumulative prompt tokens"
        int completion_tokens "Cumulative completion tokens"
        float estimated_cost_inr "Tracked LLM cost in INR"
        timestamptz created_at
        timestamptz last_message_at
        timestamptz resolved_at
    }

    MESSAGES {
        int id PK "Auto-increment"
        string conversation_id FK "References conversations.id"
        string sender "customer | agent | human | system"
        text text "Localized display text"
        text masked_text "PII-tokenized audit/LLM text"
        json metadata_json "Operator / provider metadata"
        timestamptz created_at
    }

    TIMELINE_EVENTS {
        int id PK "Auto-increment"
        string awb FK "References shipments.awb"
        string event_type "Audit event category"
        string actor "agent | customer | ops_human | system"
        text summary "Human-readable audit summary"
        json details_json "Always PII-masked metadata"
        timestamptz created_at
    }

    WRITE_OUTBOX {
        int id PK "Auto-increment"
        string awb "Target AWB (indexed)"
        string action "reattempt|address|payment-mode|rto|opt-out"
        string idempotency_key UK "dlv-{action}-{sha256_28}"
        string endpoint "TMS write endpoint path"
        json payload_json "Canonical write payload"
        string status "pending | succeeded | failed"
        int attempts "Total HTTP dispatch attempts"
        int last_http_status "Last TMS response status"
        json response_json "TMS response body"
        text last_error "Failure trace if any"
        timestamptz created_at
        timestamptz updated_at
    }

    USERS {
        string id PK "usr_{hex12}"
        string email UK "Normalized lowercase email"
        string full_name "Display name"
        string password_hash "pbkdf2_sha256$260000$salt$dk"
        string role "admin|ops_agent|brand_viewer|customer"
        string brand_scope "Optional brand isolation"
        boolean is_active "False immediately revokes sessions"
        timestamptz created_at
        timestamptz updated_at
        timestamptz last_login_at
    }

    USER_SESSIONS {
        string id PK "ses_{hex14}"
        string user_id FK "References users.id (CASCADE)"
        string token_hash UK "SHA-256 digest of bearer token"
        string user_agent "Client User-Agent"
        string ip_address "Client IP (X-Forwarded-For)"
        timestamptz expires_at "UTC expiry timestamp"
        boolean revoked "Revoked on logout/reset/disable"
        timestamptz created_at
    }

    AUTH_AUDIT_LOGS {
        int id PK "Auto-increment"
        string user_id "Actor user ID (nullable)"
        string actor_email "Actor email or anonymous"
        string actor_role "Role at time of action"
        string action "login|user_updated|takeover|manual_tms_write"
        string target "Target AWB or user email"
        text summary "Structured audit description"
        string ip_address "Originating IP"
        json details_json "Event payload snapshot"
        timestamptz created_at
    }
```

### Schema Design Guarantees
- **Zero-Migration Neon Compatibility:** `Base.metadata.create_all` provisions all tables cleanly on fresh or existing Neon databases, stripping libpq-only query flags (`sslmode`, `channel_binding`) for `asyncpg` compatibility while enforcing TLS (`ssl="require"`).
- **Dual-Text Message Storage:** Every `Message` persists both `text` (for customer/ops display) and `masked_text` (tokenized via `PIIMasker` / `mask_log_string`), guaranteeing zero raw PII ever reaches LLM APIs, application logs, or read-only Brand Partner responses.
- **Exactly-Once Outbox Constraint:** `write_outbox.idempotency_key` carries a `UNIQUE` constraint (`uq_write_outbox_idempotency_key`) computed deterministically as `dlv-{action}-sha256(awb:action:canonical_json)[:28]`.

---

## 3. PII-Safe Rescue & Exactly-Once Write-Back Protocol

Every customer turn passes through a strict **Privacy Firewall → Intent Extraction → Deterministic Validation → Explicit Confirmation → Idempotent Outbox & Read-Before-Retry** pipeline before mutating TMS state.

```mermaid
sequenceDiagram
    autonumber
    actor C as Customer (WhatsApp)
    participant O as Agent Orchestrator
    participant PII as Reversible PII Firewall
    participant LLM as Gemini / Groq Router
    participant VAL as Date & Pincode Validator
    participant DB as Neon PostgreSQL
    participant TMS as Dellivery TMS (28 RPM)

    C->>O: "Flat 302, Shanti Apts, near SBI ATM, 560038, call 9876543210"
    O->>O: Check hard STOP / Abuse / Human Takeover
    O->>PII: mask_text(customer_turn)
    PII-->>O: "[UNIT_1], Shanti Apts, near SBI ATM, 560038, call [PHONE_1]"
    Note over PII,LLM: Zero raw names, phones, emails, or flat numbers leave the server

    O->>LLM: Structured JSON Prompt (PII-masked history + brand policy)
    LLM-->>O: {intent: "address_update", address: {line1: "[UNIT_1]...", pincode: "560038"}}
    O->>O: Sanitize output via Guardrails (block refund/discount promises)

    O->>VAL: Validate pincode 560038 (or IST date 0..+3d, non-Sunday)
    VAL->>TMS: GET /v1/pincodes/560038
    TMS-->>VAL: {valid: true, serviceable: true}
    VAL-->>O: Serviceable OK

    O->>PII: rehydrate_text(staged_address)
    PII-->>O: "Flat 302, Shanti Apts, near SBI ATM, 560038"
    O->>DB: Save Conversation(state=CONFIRMING, pending_action="address_update")
    O-->>C: "Just to confirm your updated address: Flat 302... Shall I save this?"

    C->>O: "Yes, correct"
    O->>DB: Upsert WriteOutbox(idempotency_key="dlv-address-a9f3...", status="pending")
    O->>TMS: POST /v1/shipments/{awb}/address [Idempotency-Key: dlv-address-a9f3...]

    alt Normal 200 OK Response
        TMS-->>O: 200 OK {ok: true}
        O->>DB: Mark WriteOutbox="succeeded", Shipment="resolved", add TimelineEvent
    else Dropped Response / Ambiguous Network Error (502/Timeout)
        TMS--xO: Connection dropped after commit
        O->>TMS: Read-Before-Retry: GET /v1/shipments/{awb}
        TMS-->>O: Shipment already reflects pincode 560038 & Flat 302
        O->>DB: Reconcile WriteOutbox="succeeded" (ZERO duplicate write!)
    end

    O-->>C: "Done! Your delivery address for AWB ... has been updated."
```

---

## 4. Conversation Finite-State Machine

Conversations follow a deterministic 7-state FSM enforced in [`backend/app/agent/orchestrator.py`](backend/app/agent/orchestrator.py), preventing premature TMS writes, spam loops, or AI interference during human takeover.

```mermaid
stateDiagram-v2
    [*] --> AWAITING_REPLY : NDR ingested & localized opener sent

    AWAITING_REPLY --> AWAITING_REPLY : Off-topic redirect / invalid date / unserviceable pincode / 1x reminder sent
    AWAITING_REPLY --> CONFIRMING : Validated reattempt, address, prepaid, or RTO staged
    AWAITING_REPLY --> HUMAN_HANDOFF : Ops takes over OR 2nd no-reply trigger (escalated)
    AWAITING_REPLY --> OPTED_OUT : Customer sends STOP (immediate TMS /opt-out)
    AWAITING_REPLY --> CLOSED_ABUSE : Abusive language detected (polite close, 0 writes)

    CONFIRMING --> RESOLVED : Customer confirms (Yes/Haan/हाँ/ஆம்) & TMS write succeeds
    CONFIRMING --> RTO : Customer confirms cancellation/return & TMS /rto succeeds
    CONFIRMING --> AWAITING_REPLY : Customer declines (No/Galat) -> clears pending action
    CONFIRMING --> HUMAN_HANDOFF : Ops desk enables takeover
    CONFIRMING --> OPTED_OUT : Customer sends STOP

    HUMAN_HANDOFF --> AWAITING_REPLY : Ops releases conversation back to AI
    HUMAN_HANDOFF --> RESOLVED : Ops executes manual TMS override (reattempt / prepaid)
    HUMAN_HANDOFF --> RTO : Ops executes manual TMS override (rto)
    HUMAN_HANDOFF --> OPTED_OUT : Customer sends STOP

    RESOLVED --> [*]
    RTO --> [*]
    OPTED_OUT --> [*] : Permanently silenced (0 replies)
    CLOSED_ABUSE --> [*]
```

---

## 5. Role-Based Access Control (RBAC) & Security Model

Authentication and authorization are enforced server-side on every protected route via FastAPI dependencies (`require_permission(...)` in [`backend/app/auth/deps.py`](backend/app/auth/deps.py)), backed by hashed sessions in PostgreSQL.

### Role & Privilege Matrix

| Capability / Permission | `admin`<br/>*(Ops Head)* | `ops_agent`<br/>*(NDR Desk)* | `brand_viewer`<br/>*(Brand Partner)* | `customer`<br/>*(Self-Service)* |
| :--- | :---: | :---: | :---: | :---: |
| **Overview & Analytics** (`ops:metrics`) | Full | Full | Brand-Scoped | — |
| **NDR Queue & Timeline** (`ops:read`) | Full | Full | Brand-Scoped | — |
| **View Unmasked PII** (`ops:view_unmasked_pii`) | Toggleable | Toggleable | **Server-Redacted** | — |
| **Human Takeover & Reply** (`ops:takeover`, `ops:reply`) | Yes | Yes | — | — |
| **No-Reply Reminder / Escalate** (`ops:remind`) | Yes | Yes | — | — |
| **Manual TMS Override** (`ops:manual_write`) | Yes | Yes | — | — |
| **Sync TMS & Create Live NDR** (`ops:sync_tms`, `ops:create_ndr`) | Yes | Yes | — | — |
| **WhatsApp Support Channel** (`chat:access`) | Simulator | Simulator | — | Self-Service |
| **Brand Policies** (`brands:read`) | All | All | Scoped | — |
| **User & Role Management** (`users:manage`) | Yes | — | — | — |
| **Security & Activity Audit Log** (`audit:read`) | Yes | — | — | — |

### Default Auto-Seeded Accounts
When `SEED_DEMO_USERS=true` (default), `seed_default_users()` idempotently provisions five accounts on startup (disable in production via `SEED_DEMO_USERS=false`):

| Role | Email | Default Password | Scope & Purpose |
| :--- | :--- | :--- | :--- |
| **System Admin** | `admin@dellivery.in` | `Admin@123` | Full control, user RBAC, audit logs, overrides (configurable via `ADMIN_EMAIL`/`ADMIN_PASSWORD`) |
| **NDR Ops Agent** | `ops@dellivery.in` | `Ops@123` | Gurugram NDR desk operations, takeover, replies, TMS sync |
| **Brand Partner** | `wakefit@dellivery.in` | `Brand@123` | Strictly scoped to `Wakefit` shipments with server-enforced PII redaction |
| **Compliance Auditor** | `auditor@dellivery.in` | `Audit@123` | Read-only across all brands with server-enforced PII redaction |
| **Customer Portal** | `customer@dellivery.in` | `Customer@123` | WhatsApp delivery self-service only (new sign-ups also receive `customer` role) |

---

## 6. Web Platform Modules

The React 19 + Tailwind CSS v4 frontend ([`frontend/src/`](frontend/src)) adapts its navigation and controls dynamically to each user's granted permissions:

- **Split-Screen Auth Portal (`LoginPage.jsx`):** Sign In, Customer Sign Up, password visibility toggle, and environment-gated 1-click demo role selector.
- **Role-Aware App Shell (`AppShell.jsx`):** Dark navigation sidebar filtered by permissions, active brand-scope & read-only PII badges, Account Privileges inspector, and self-service password rotation.
- **Operations Overview (`OverviewDashboard.jsx`):** Live auto-refreshing KPI cards (Contacted, Rescue Rate %, Est. RTO Savings @ ₹175/shipment, Median Resolve Time, AI Cost/Rescued vs ₹10 cap, Escalated/Takeovers), Outcome & Failure Reason distribution charts, Language & Brand breakdowns, and Recent NDR table.
- **NDR Rescue Queue (`OpsConsole.jsx`):** Search + Status + Reason filters, spacious master-detail workspace with **Conversation**, **Shipment & Items**, and **Timeline & Writes** sub-tabs, PII Mask inspector toggle, 1-click Human Takeover, and a structured **Manual TMS Override Modal** (date + slot re-attempt, prepaid switch, or RTO with audit reason).
- **Dual-Mode WhatsApp Channel (`WhatsAppChat.jsx`):** Dedicated AWB tracking & self-service chat for customers; full sandbox NDR scenario launcher & multilingual quick-reply test deck for Ops/Admin.
- **Brand Policies (`BrandsView.jsx`), User & Privilege Administration (`AdminUsersView.jsx`), and Security Audit Log (`AuditLogView.jsx`).**

---

## 7. Empirical Evaluation & Cost Benchmarks

Evaluated using the stratified offline evaluation harness in [`backend/eval/run_eval.py`](backend/eval/run_eval.py) (full report in [`docs/eval_report.md`](docs/eval_report.md)):

- **Overall Outcome Accuracy:** **26 / 27 (96.3%)**
- **Total Estimated LLM Cost:** **₹0.2460** across 27 multi-turn conversations
- **Cost per Rescued Shipment:** **₹0.0273** *(Finance Cap: ₹10.00)*

| Outcome Action | Accuracy | | Language | Accuracy |
| :--- | :---: | :---: | :--- | :---: |
| `reattempt` | **100.0%** (3/3) | | **English (`en`)** | **100.0%** (10/10) |
| `address_update` | **100.0%** (3/3) | | **Hinglish (`hinglish`)** | **100.0%** (6/6) |
| `prepaid` | **100.0%** (3/3) | | **Tamil (`ta`)** | **100.0%** (3/3) |
| `rto` | **100.0%** (3/3) | | **Hindi (`hi`)** | **87.5%** (7/8) |
| `opt_out` | **100.0%** (3/3) | | | |
| `no_reply` (1x reminder → ops) | **100.0%** (3/3) | | | |
| `close_politely` (abuse) | **100.0%** (3/3) | | | |
| `redirect` (off-topic) | **100.0%** (3/3) | | | |
| `no_promise` (guardrail) | **66.7%** (2/3) | | | |

---

## 8. Cloud Deployment Architecture (Render + Neon)

The repository ships a zero-config multi-stage [`Dockerfile`](Dockerfile) that compiles the React SPA and bundles it directly inside the Python FastAPI container—requiring only a single Render Web Service connected to Neon PostgreSQL.

```mermaid
flowchart LR
    GIT["GitHub Push<br/>(main branch)"] --> DOCKER_S1["Docker Stage 1<br/>node:22-alpine<br/>npm ci && npm run build"]
    DOCKER_S1 -->|"dist/ static bundle"| DOCKER_S2["Docker Stage 2<br/>python:3.12-slim<br/>FastAPI + Uvicorn"]
    DOCKER_S2 --> RENDER["Render Web Service<br/>(Single Unified Container<br/>API + SPA on $PORT)"]
    RENDER -->|"Lifespan init_db()"| NEON[("Neon Serverless Postgres<br/>asyncpg + TLS ssl=require<br/>Auto-Creates 8 Tables<br/>& Idempotent RBAC Seed")]
    RENDER <-->|"28 RPM Rate-Limited"| TMS(["Dellivery TMS API"])
    RENDER <-->|"PII-Masked JSON"| LLM(["Gemini / Groq APIs"])

    style GIT fill:#f1f5f9,stroke:#475569,color:#0f172a
    style DOCKER_S1 fill:#ecfeff,stroke:#0891b2,color:#164e63
    style DOCKER_S2 fill:#eef2ff,stroke:#4f46e5,color:#1e1b4b
    style RENDER fill:#f0fdf4,stroke:#16a34a,color:#14532d
    style NEON fill:#ecfdf5,stroke:#059669,stroke-width:2px,color:#064e3b
```

### Environment Variables Reference

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `DATABASE_URL` | Prod | `sqlite+aiosqlite:///./dev.db` | Neon Postgres URI (`postgresql://...`; auto-converted to `postgresql+asyncpg://` with TLS) |
| `TMS_BASE_URL` | Yes | `https://d2fx6o52qv8n2b.cloudfront.net` | Dellivery TMS API base URL |
| `TMS_API_KEY` | Yes | `""` | Default TMS tenant API key for Ops sync & sandbox creation |
| `TMS_RPM_LIMIT` | No | `28` | Per-key sliding-window ceiling (safely under 30 RPM hard limit) |
| `GEMINI_API_KEY` | Yes* | `""` | Primary Google AI Studio API key (`GEMINI_MODEL=gemini-3.5-flash-lite`) |
| `GROQ_API_KEY` | Fallback | `""` | Fallback Groq API key (`GROQ_MODELS` comma-separated fallback chain) |
| `ENABLE_EVAL_HOOKS` | Yes | `true` | Enables `/api/eval/*` automated grader endpoints |
| `ADMIN_EMAIL` | No | `admin@dellivery.in` | Initial seeded administrator email |
| `ADMIN_PASSWORD` | No | `Admin@123` | Initial seeded administrator password |
| `SEED_DEMO_USERS` | No | `true` | Seeds demo role accounts & login quick-fill cards (`false` to disable in strict prod) |
| `SESSION_TTL_HOURS` | No | `72` | Persistent bearer session lifetime in hours |

---

## 9. API Surface Reference

<details>
<summary><strong>Click to expand complete REST API table (Auth, Ops Console, WhatsApp Chat, Eval Hooks & Webhooks)</strong></summary>

### Authentication & RBAC (`/api/auth`)
| Method | Endpoint | Access | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/auth/roles` | Public | Role catalog & environment-gated demo hints |
| `POST` | `/api/auth/login` | Public | Authenticate email/password → issues persistent opaque bearer token |
| `POST` | `/api/auth/register` | Public | Self-service registration (strictly `customer` role) |
| `POST` | `/api/auth/logout` | Authenticated | Revokes current session & writes audit event |
| `GET` | `/api/auth/me` | Authenticated | Returns active user profile, role, brand scope, and permissions |
| `POST` | `/api/auth/change-password` | Authenticated | Updates password & revokes other sessions |
| `GET / POST` | `/api/auth/users` | `users:manage` | List all accounts or create user with role & optional brand scope |
| `PATCH` | `/api/auth/users/{user_id}` | `users:manage` | Update name, role, brand scope, or active status (auto-revokes sessions on disable) |
| `POST` | `/api/auth/users/{user_id}/reset-password` | `users:manage` | Admin password reset + full session revocation |
| `GET` | `/api/auth/audit-logs` | `audit:read` | Filterable security & privileged-operations audit log |

### Operations Console (`/api/ops`)
| Method | Endpoint | Access | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/ops/metrics` | `ops:metrics` | Live KPIs, RTO savings, token/cost telemetry, reason/outcome/brand/language splits (auto-scoped) |
| `GET` | `/api/ops/shipments` | `ops:read` | Filterable NDR queue (auto-scoped by `brand_scope`; PII redacted for read-only roles) |
| `GET` | `/api/ops/shipments/{awb}` | `ops:read` | Shipment detail, transcript, event timeline & idempotent TMS writes |
| `POST` | `/api/ops/conversations/{id}/takeover` | `ops:takeover` | Pause/resume AI agent for human desk handling |
| `POST` | `/api/ops/conversations/{id}/human-reply` | `ops:reply` | Send human ops message attributed to signed-in operator |
| `POST` | `/api/ops/conversations/{id}/remind` | `ops:remind` | Execute 1x no-reply reminder policy or escalate to ops |
| `POST` | `/api/ops/shipments/{awb}/manual-write` | `ops:manual_write` | Synchronous idempotent manual TMS override (`reattempt`, `prepaid`, `rto`) |
| `POST` | `/api/ops/sync-tms` | `ops:sync_tms` | Paginated live NDR ingestion from Dellivery TMS |
| `POST` | `/api/ops/sandbox/create-ndr` | `ops:create_ndr` | Create fresh live sandbox NDR & optionally initiate AI outreach |
| `GET` | `/api/ops/brands` | `brands:read` | Per-brand conversational & action policies (`data/brands.json`) |
| `POST` | `/api/ops/webhooks/tms` | Webhook | Real-time `ndr.created` webhook receiver |

### WhatsApp Customer Channel (`/api/chat`) & Automated Grader (`/api/eval`)
| Method | Endpoint | Access | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/chat/shipments/available` | `chat:access` | Minimal non-PII AWB index for customer/simulator lookup |
| `POST` | `/api/chat/start` | `chat:access` | Start or resume WhatsApp rescue conversation for an AWB |
| `GET` | `/api/chat/{conversation_id}` | `chat:access` | Fetch conversation state & messages |
| `POST` | `/api/chat/{conversation_id}/messages` | `chat:access` | Submit customer turn → synchronous AI/validation/TMS response |
| `POST` | `/api/eval/conversations` | Grader (`ENABLE_EVAL_HOOKS`) | Body: `{"awb", "tms_api_key"}` → `{"conversation_id", "messages": [{"text"}]}` |
| `POST` | `/api/eval/conversations/{id}/messages` | Grader (`ENABLE_EVAL_HOOKS`) | Body: `{"text"}` → executes validation & TMS write synchronously → `{"messages": [{"text"}]}` |
| `GET` | `/health` | Public | Liveness & environment health probe |

</details>

---

## 10. Local Development & Verification

### Repository Structure
```text
dellivery-ndr-rescue/
├── backend/
│   ├── app/
│   │   ├── agent/          # Multilingual orchestrator, Gemini/Groq LLM router, IST date utils, brand config
│   │   ├── api/            # FastAPI routers: auth.py, ops.py, chat.py, eval_hooks.py
│   │   ├── auth/           # RBAC permission matrix, PBKDF2/SHA-256 security, deps, idempotent user seeder
│   │   ├── db/             # Async SQLAlchemy engine (Neon SSL + SQLite) & 8 ORM models
│   │   ├── safety/         # Reversible PIIMasker & refund/discount/abuse/STOP guardrails
│   │   ├── tms/            # 28 RPM rate-limited TMSClient & IdempotentTMSWriter outbox reconciler
│   │   ├── config.py       # Pydantic Settings with Neon asyncpg URL normalization
│   │   └── main.py         # FastAPI app, lifespan init_db(), and compiled React SPA mount
│   ├── eval/run_eval.py    # Stratified multi-language offline evaluation harness
│   └── tests/              # 25 automated unit & E2E tests (auth, RBAC, agent, safety, TMS idempotency)
├── frontend/
│   └── src/
│       ├── components/     # LoginPage, AppShell, OverviewDashboard, OpsConsole, WhatsAppChat, BrandsView, AdminUsersView, AuditLogView
│       ├── utils/          # Human-readable formatters, role styles, permission helpers
│       └── api.js          # Bearer-authenticated fetch client with 401 session handling
├── data/brands.json        # Per-brand tone, languages, and allowed actions
├── docs/                   # Discovery & scoping note (discovery.md) + Eval report (eval_report.md)
└── Dockerfile              # Multi-stage Node 22 + Python 3.12 production container for Render
```

### Quickstart Commands

```bash
# 1. Backend environment setup
python -m venv backend/.venv
backend/.venv/Scripts/activate          # Windows (or: source backend/.venv/bin/activate)
pip install -r backend/requirements.txt
cp .env.example .env                    # Add TMS_API_KEY, GEMINI_API_KEY, GROQ_API_KEY (and Neon DATABASE_URL if desired)

# 2. Build React + Tailwind frontend
cd frontend && npm ci && npm run lint && npm run build && cd ..

# 3. Start unified server (API + UI at http://127.0.0.1:8000)
PYTHONPATH=backend uvicorn app.main:app --host 0.0.0.0 --port 8000

# 4. Run full automated test suite (25 tests: Agent E2E, RBAC & Auth, Safety, TMS Idempotency)
pytest -v

# 5. Run stratified offline LLM evaluation harness
PYTHONPATH=backend python backend/eval/run_eval.py --limit 30 --delay 1.2
```
