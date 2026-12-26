# backend/app/auth/rbac.py
from __future__ import annotations

from typing import Any

ROLE_ADMIN = "admin"
ROLE_OPS_AGENT = "ops_agent"
ROLE_BRAND_VIEWER = "brand_viewer"
ROLE_CUSTOMER = "customer"

VALID_ROLES = {ROLE_ADMIN, ROLE_OPS_AGENT, ROLE_BRAND_VIEWER, ROLE_CUSTOMER}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    ROLE_ADMIN: {
        "ops:read",
        "ops:metrics",
        "ops:takeover",
        "ops:reply",
        "ops:remind",
        "ops:manual_write",
        "ops:sync_tms",
        "ops:create_ndr",
        "ops:view_unmasked_pii",
        "chat:access",
        "brands:read",
        "users:manage",
        "audit:read",
    },
    ROLE_OPS_AGENT: {
        "ops:read",
        "ops:metrics",
        "ops:takeover",
        "ops:reply",
        "ops:remind",
        "ops:manual_write",
        "ops:sync_tms",
        "ops:create_ndr",
        "ops:view_unmasked_pii",
        "chat:access",
        "brands:read",
    },
    ROLE_BRAND_VIEWER: {
        "ops:read",
        "ops:metrics",
        "brands:read",
    },
    ROLE_CUSTOMER: {
        "chat:access",
    },
}

ROLE_METADATA: dict[str, dict[str, Any]] = {
    ROLE_ADMIN: {
        "label": "System Admin",
        "short_label": "Admin",
        "description": "Full platform access: NDR operations, manual TMS overrides, PII inspection, user & role administration, and security audit logs.",
        "default_view": "overview",
    },
    ROLE_OPS_AGENT: {
        "label": "NDR Ops Agent",
        "short_label": "Ops Desk",
        "description": "Live NDR desk operations: monitor chats, human takeover, customer replies, reminders, TMS sync, and manual overrides.",
        "default_view": "queue",
    },
    ROLE_BRAND_VIEWER: {
        "label": "Brand Partner",
        "short_label": "Brand Viewer",
        "description": "Read-only analytics, shipment tracking, and masked audit visibility (optionally scoped to a specific D2C brand).",
        "default_view": "overview",
    },
    ROLE_CUSTOMER: {
        "label": "Customer",
        "short_label": "Customer",
        "description": "Self-service WhatsApp delivery support portal to reschedule delivery, fix address, or switch COD to prepaid.",
        "default_view": "chat",
    },
}


def get_permissions_for_role(role: str) -> list[str]:
    return sorted(ROLE_PERMISSIONS.get(role, set()))


def has_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, set())
