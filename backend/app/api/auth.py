# backend/app/api/auth.py
from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import (
    extract_client_ip,
    get_current_session_and_user,
    get_current_user,
    record_audit_event,
    require_permission,
    serialize_user,
)
from app.auth.rbac import (
    ROLE_ADMIN,
    ROLE_BRAND_VIEWER,
    ROLE_CUSTOMER,
    ROLE_METADATA,
    ROLE_OPS_AGENT,
    ROLE_PERMISSIONS,
    VALID_ROLES,
)
from app.auth.security import (
    generate_session_token,
    hash_password,
    hash_token,
    utcnow,
    verify_password,
)
from app.config import get_settings
from app.db.database import get_db
from app.db.models import AuthAuditLog, User, UserSession

router = APIRouter(prefix="/api/auth", tags=["authentication"])


class LoginRequest(BaseModel):
    email: str
    password: str


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=250)
    password: str = Field(min_length=6, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6, max_length=128)


class AdminCreateUserRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=250)
    password: str = Field(min_length=6, max_length=128)
    role: str = ROLE_OPS_AGENT
    brand_scope: str | None = None


class AdminUpdateUserRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    role: str | None = None
    brand_scope: str | None = None
    clear_brand_scope: bool = False
    is_active: bool | None = None


class AdminResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=6, max_length=128)


def _normalize_email(email: str) -> str:
    cleaned = (email or "").strip().lower()
    if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    return cleaned


async def _issue_session(
    db: AsyncSession,
    user: User,
    request: Request,
) -> tuple[str, UserSession]:
    settings = get_settings()
    raw_token = generate_session_token()
    expires_at = utcnow() + timedelta(hours=max(1, settings.session_ttl_hours))
    sess = UserSession(
        id=f"ses_{uuid.uuid4().hex[:14]}",
        user_id=user.id,
        token_hash=hash_token(raw_token),
        user_agent=(request.headers.get("user-agent") or "")[:250] or None,
        ip_address=extract_client_ip(request),
        expires_at=expires_at,
        revoked=False,
    )
    db.add(sess)
    user.last_login_at = utcnow()
    return raw_token, sess


@router.get("/roles")
async def get_role_catalog() -> dict[str, Any]:
    settings = get_settings()
    roles = []
    for role_key, meta in ROLE_METADATA.items():
        roles.append(
            {
                "role": role_key,
                "label": meta["label"],
                "short_label": meta["short_label"],
                "description": meta["description"],
                "default_view": meta["default_view"],
                "permissions": sorted(ROLE_PERMISSIONS.get(role_key, set())),
            }
        )
    demo_accounts = []
    if settings.seed_demo_users:
        demo_accounts = [
            {
                "role": ROLE_ADMIN,
                "label": "System Admin",
                "email": settings.admin_email.strip().lower(),
                "password": settings.admin_password,
                "note": "Full control · Users · Audit · Manual TMS",
            },
            {
                "role": "ops_agent",
                "label": "NDR Ops Agent",
                "email": "ops@dellivery.in",
                "password": "Ops@123",
                "note": "Live queue · Human takeover · Sync TMS",
            },
            {
                "role": ROLE_BRAND_VIEWER,
                "label": "Brand Partner (Wakefit)",
                "email": "wakefit@dellivery.in",
                "password": "Brand@123",
                "note": "Read-only · Wakefit scoped · PII masked",
            },
            {
                "role": ROLE_CUSTOMER,
                "label": "Customer Portal",
                "email": "customer@dellivery.in",
                "password": "Customer@123",
                "note": "WhatsApp delivery self-service only",
            },
        ]
    return {"roles": roles, "demo_accounts": demo_accounts}


@router.post("/login")
async def login(
    body: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    email = _normalize_email(body.email)
    ip = extract_client_ip(request)
    user = (
        await db.execute(select(User).where(User.email == email))
    ).scalar_one_or_none()

    if not user or not verify_password(body.password, user.password_hash):
        await record_audit_event(
            db,
            action="login_failed",
            summary=f"Failed sign-in attempt for {email}",
            actor_email=email,
            actor_role=user.role if user else "unknown",
            ip_address=ip,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        await record_audit_event(
            db,
            action="login_blocked",
            summary=f"Blocked sign-in for deactivated account {email}",
            user=user,
            ip_address=ip,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is deactivated. Please contact your administrator.",
        )

    token, sess = await _issue_session(db, user, request)
    await record_audit_event(
        db,
        action="login_success",
        summary=f"{user.full_name} ({user.role}) signed in",
        user=user,
        ip_address=ip,
    )
    await db.commit()
    return {
        "token": token,
        "expires_at": sess.expires_at.isoformat(),
        "user": serialize_user(user),
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_customer(
    body: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Self-service registration creates a standard Customer account (least privilege)."""
    email = _normalize_email(body.email)
    existing = (
        await db.execute(select(User).where(User.email == email))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        id=f"usr_{uuid.uuid4().hex[:12]}",
        email=email,
        full_name=body.full_name.strip(),
        password_hash=hash_password(body.password),
        role=ROLE_CUSTOMER,
        brand_scope=None,
        is_active=True,
    )
    db.add(user)
    await db.flush()

    token, sess = await _issue_session(db, user, request)
    await record_audit_event(
        db,
        action="user_registered",
        summary=f"New customer registered: {email}",
        user=user,
        ip_address=extract_client_ip(request),
    )
    await db.commit()
    return {
        "token": token,
        "expires_at": sess.expires_at.isoformat(),
        "user": serialize_user(user),
    }


@router.post("/logout")
async def logout(
    request: Request,
    pair: tuple[UserSession, User] = Depends(get_current_session_and_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sess, user = pair
    sess.revoked = True
    await record_audit_event(
        db,
        action="logout",
        summary=f"{user.full_name} signed out",
        user=user,
        ip_address=extract_client_ip(request),
    )
    await db.commit()
    return {"ok": True}


@router.get("/me")
async def get_me(user: User = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": serialize_user(user)}


@router.post("/change-password")
async def change_own_password(
    body: ChangePasswordRequest,
    request: Request,
    pair: tuple[UserSession, User] = Depends(get_current_session_and_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sess, user = pair
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")

    user.password_hash = hash_password(body.new_password)
    # Revoke other sessions while keeping the active session logged in
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.id != sess.id)
        .values(revoked=True)
    )
    await record_audit_event(
        db,
        action="password_changed",
        summary=f"{user.email} updated their password",
        user=user,
        ip_address=extract_client_ip(request),
    )
    await db.commit()
    return {"ok": True}


# ---------------- Admin User & Role Management ----------------


@router.get("/users")
async def list_users(
    _admin: User = Depends(require_permission("users:manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    users = (
        await db.execute(select(User).order_by(desc(User.created_at)))
    ).scalars().all()
    by_role: dict[str, int] = {}
    for u in users:
        by_role[u.role] = by_role.get(u.role, 0) + 1
    return {
        "items": [serialize_user(u) for u in users],
        "count": len(users),
        "by_role": by_role,
    }


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user_admin(
    body: AdminCreateUserRequest,
    request: Request,
    admin: User = Depends(require_permission("users:manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    email = _normalize_email(body.email)
    if body.role not in VALID_ROLES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid role '{body.role}'. Valid roles: {', '.join(sorted(VALID_ROLES))}",
        )

    existing = (
        await db.execute(select(User).where(User.email == email))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered.")

    brand_scope = (body.brand_scope or "").strip() or None
    if body.role != ROLE_BRAND_VIEWER:
        brand_scope = None

    new_user = User(
        id=f"usr_{uuid.uuid4().hex[:12]}",
        email=email,
        full_name=body.full_name.strip(),
        password_hash=hash_password(body.password),
        role=body.role,
        brand_scope=brand_scope,
        is_active=True,
    )
    db.add(new_user)
    await record_audit_event(
        db,
        action="user_created",
        summary=f"Created user {email} with role '{body.role}'"
        + (f" (brand: {brand_scope})" if brand_scope else ""),
        user=admin,
        target=email,
        ip_address=extract_client_ip(request),
        details={"role": body.role, "brand_scope": brand_scope},
    )
    await db.commit()
    await db.refresh(new_user)
    return {"user": serialize_user(new_user)}


@router.patch("/users/{user_id}")
async def update_user_admin(
    user_id: str,
    body: AdminUpdateUserRequest,
    request: Request,
    admin: User = Depends(require_permission("users:manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target_user = await db.get(User, user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found.")

    changes: dict[str, Any] = {}
    if body.full_name is not None:
        target_user.full_name = body.full_name.strip()
        changes["full_name"] = target_user.full_name

    if body.role is not None:
        if body.role not in VALID_ROLES:
            raise HTTPException(status_code=400, detail=f"Invalid role '{body.role}'.")
        if target_user.id == admin.id and body.role != ROLE_ADMIN:
            raise HTTPException(
                status_code=400,
                detail="You cannot demote your own administrator account.",
            )
        target_user.role = body.role
        changes["role"] = body.role
        if body.role != ROLE_BRAND_VIEWER:
            target_user.brand_scope = None

    if body.clear_brand_scope:
        target_user.brand_scope = None
        changes["brand_scope"] = None
    elif body.brand_scope is not None:
        cleaned_scope = body.brand_scope.strip() or None
        target_user.brand_scope = cleaned_scope if target_user.role == ROLE_BRAND_VIEWER else None
        changes["brand_scope"] = target_user.brand_scope

    if body.is_active is not None:
        if target_user.id == admin.id and not body.is_active:
            raise HTTPException(
                status_code=400,
                detail="You cannot deactivate your own administrator account.",
            )
        target_user.is_active = body.is_active
        changes["is_active"] = body.is_active
        if not body.is_active:
            await db.execute(
                update(UserSession)
                .where(UserSession.user_id == target_user.id)
                .values(revoked=True)
            )

    await record_audit_event(
        db,
        action="user_updated",
        summary=f"Updated user {target_user.email}: {', '.join(f'{k}={v}' for k, v in changes.items()) or 'no changes'}",
        user=admin,
        target=target_user.email,
        ip_address=extract_client_ip(request),
        details=changes,
    )
    await db.commit()
    await db.refresh(target_user)
    return {"user": serialize_user(target_user)}


@router.post("/users/{user_id}/reset-password")
async def reset_user_password_admin(
    user_id: str,
    body: AdminResetPasswordRequest,
    request: Request,
    admin: User = Depends(require_permission("users:manage")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target_user = await db.get(User, user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found.")

    target_user.password_hash = hash_password(body.new_password)
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == target_user.id)
        .values(revoked=True)
    )
    await record_audit_event(
        db,
        action="password_reset",
        summary=f"Admin reset password for {target_user.email} and revoked active sessions",
        user=admin,
        target=target_user.email,
        ip_address=extract_client_ip(request),
    )
    await db.commit()
    return {"ok": True}


@router.get("/audit-logs")
async def get_audit_logs(
    action: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
    _admin: User = Depends(require_permission("audit:read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AuthAuditLog).order_by(desc(AuthAuditLog.created_at)).limit(limit)
    if action and action != "all":
        stmt = stmt.where(AuthAuditLog.action == action)
    rows = (await db.execute(stmt)).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "actor_email": r.actor_email,
                "actor_role": r.actor_role,
                "action": r.action,
                "target": r.target,
                "summary": r.summary,
                "ip_address": r.ip_address,
                "details": r.details_json,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "count": len(rows),
    }
