# backend/app/auth/deps.py
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import ROLE_METADATA, get_permissions_for_role, has_permission
from app.auth.security import ensure_utc, hash_token, utcnow
from app.db.database import get_db
from app.db.models import AuthAuditLog, User, UserSession

_bearer = HTTPBearer(auto_error=False)


def serialize_user(user: User) -> dict[str, Any]:
    meta = ROLE_METADATA.get(user.role, {})
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "role_label": meta.get("label", user.role),
        "default_view": meta.get("default_view", "chat"),
        "brand_scope": user.brand_scope,
        "is_active": user.is_active,
        "permissions": get_permissions_for_role(user.role),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def extract_client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    if request.client:
        return (request.client.host or "")[:64] or None
    return None


async def record_audit_event(
    db: AsyncSession,
    *,
    action: str,
    summary: str,
    user: User | None = None,
    actor_email: str | None = None,
    actor_role: str | None = None,
    target: str | None = None,
    ip_address: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuthAuditLog(
            user_id=user.id if user else None,
            actor_email=actor_email or (user.email if user else "anonymous"),
            actor_role=actor_role or (user.role if user else "anonymous"),
            action=action,
            target=target,
            summary=summary,
            ip_address=ip_address,
            details_json=details or {},
        )
    )


async def get_current_session_and_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> tuple[UserSession, User]:
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in.",
        )

    token_digest = hash_token(credentials.credentials.strip())
    sess = (
        await db.execute(
            select(UserSession).where(
                UserSession.token_hash == token_digest,
                UserSession.revoked.is_(False),
            )
        )
    ).scalar_one_or_none()

    if not sess:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session. Please sign in again.",
        )

    expires_at = ensure_utc(sess.expires_at)
    if expires_at and expires_at <= utcnow():
        sess.revoked = True
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
        )

    user = await db.get(User, sess.user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Contact your administrator.",
        )

    return sess, user


async def get_current_user(
    pair: tuple[UserSession, User] = Depends(get_current_session_and_user),
) -> User:
    return pair[1]


def require_permission(permission: str) -> Callable[..., User]:
    async def _checker(user: User = Depends(get_current_user)) -> User:
        if not has_permission(user.role, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient privileges: requires '{permission}' permission.",
            )
        return user

    return _checker


def require_roles(*roles: str) -> Callable[..., User]:
    allowed = set(roles)

    async def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access restricted to roles: {', '.join(sorted(allowed))}.",
            )
        return user

    return _checker
