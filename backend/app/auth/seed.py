# backend/app/auth/seed.py
from __future__ import annotations

import uuid
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import (
    ROLE_ADMIN,
    ROLE_BRAND_VIEWER,
    ROLE_CUSTOMER,
    ROLE_OPS_AGENT,
)
from app.auth.security import hash_password
from app.config import get_settings
from app.db.models import User


def _default_accounts() -> list[dict]:
    settings = get_settings()
    accounts = [
        {
            "email": settings.admin_email.strip().lower(),
            "full_name": "Ritu Malhotra",
            "password": settings.admin_password,
            "role": ROLE_ADMIN,
            "brand_scope": None,
        }
    ]
    if settings.seed_demo_users:
        accounts.extend(
            [
                {
                    "email": "ops@dellivery.in",
                    "full_name": "Fatima Khan",
                    "password": "Ops@123",
                    "role": ROLE_OPS_AGENT,
                    "brand_scope": None,
                },
                {
                    "email": "wakefit@dellivery.in",
                    "full_name": "Arjun Nair (Wakefit)",
                    "password": "Brand@123",
                    "role": ROLE_BRAND_VIEWER,
                    "brand_scope": "Wakefit",
                },
                {
                    "email": "auditor@dellivery.in",
                    "full_name": "Meera Iyer (Audit)",
                    "password": "Audit@123",
                    "role": ROLE_BRAND_VIEWER,
                    "brand_scope": None,
                },
                {
                    "email": "customer@dellivery.in",
                    "full_name": "Aarav Mehta",
                    "password": "Customer@123",
                    "role": ROLE_CUSTOMER,
                    "brand_scope": None,
                },
            ]
        )
    return accounts


async def seed_default_users(db: AsyncSession) -> None:
    """Idempotently ensure default RBAC accounts exist (safe on Neon & multi-worker Render)."""
    for acc in _default_accounts():
        existing = (
            await db.execute(select(User).where(User.email == acc["email"]))
        ).scalar_one_or_none()
        if existing:
            continue
        user = User(
            id=f"usr_{uuid.uuid4().hex[:12]}",
            email=acc["email"],
            full_name=acc["full_name"],
            password_hash=hash_password(acc["password"]),
            role=acc["role"],
            brand_scope=acc["brand_scope"],
            is_active=True,
        )
        db.add(user)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
