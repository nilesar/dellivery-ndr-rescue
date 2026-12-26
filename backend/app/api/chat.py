# backend/app/api/chat.py
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.orchestrator import NDRAgentOrchestrator
from app.auth.deps import require_permission
from app.config import get_settings
from app.db.database import get_db
from app.db.models import Conversation, Message, Shipment, User

router = APIRouter(prefix="/api/chat", tags=["customer-chat"])
_orchestrator = NDRAgentOrchestrator()


class StartChatRequest(BaseModel):
    awb: str
    tms_api_key: str | None = None
    force_new: bool = False


class SendCustomerMessageRequest(BaseModel):
    text: str


@router.get("/shipments/available")
async def list_chat_shipments(
    search: str | None = Query(default=None),
    limit: int = Query(default=40, ge=1, le=100),
    _user: User = Depends(require_permission("chat:access")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Minimal non-PII shipment index so Customer & Ops WhatsApp portals can pick or look up an AWB."""
    shipments = (
        await db.execute(select(Shipment).order_by(desc(Shipment.updated_at)).limit(limit))
    ).scalars().all()
    q = (search or "").strip().lower()
    items = []
    for s in shipments:
        if q and q not in s.awb.lower() and q not in s.brand.lower():
            continue
        items.append(
            {
                "awb": s.awb,
                "brand": s.brand,
                "reason_code": s.reason_code,
                "status": s.status,
                "outcome_action": s.outcome_action,
                "payment_mode": s.payment_mode,
                "cod_amount": s.cod_amount,
                "city": s.address_city,
            }
        )
    return {"items": items, "count": len(items)}


@router.post("/start")
async def start_or_resume_chat(
    body: StartChatRequest,
    _user: User = Depends(require_permission("chat:access")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    awb = body.awb.strip()
    if not awb:
        raise HTTPException(status_code=400, detail="AWB is required")

    if not body.force_new:
        existing = (
            await db.execute(
                select(Conversation)
                .where(Conversation.awb == awb)
                .order_by(desc(Conversation.created_at))
            )
        ).scalars().first()
        if existing:
            shipment = await db.get(Shipment, existing.awb)
            msgs = (
                await db.execute(
                    select(Message)
                    .where(Message.conversation_id == existing.id)
                    .order_by(Message.created_at)
                )
            ).scalars().all()
            return {
                "conversation_id": existing.id,
                "awb": existing.awb,
                "brand": shipment.brand if shipment else "Dellivery",
                "reason_code": shipment.reason_code if shipment else "",
                "payment_mode": shipment.payment_mode if shipment else "COD",
                "cod_amount": shipment.cod_amount if shipment else 0.0,
                "state": existing.state,
                "language": existing.language,
                "human_takeover": existing.human_takeover,
                "opted_out": existing.opted_out,
                "messages": [
                    {
                        "id": m.id,
                        "sender": m.sender,
                        "text": m.text,
                        "created_at": m.created_at.isoformat() if m.created_at else None,
                    }
                    for m in msgs
                ],
            }

    api_key = (body.tms_api_key or get_settings().tms_api_key).strip()
    if not api_key:
        raise HTTPException(status_code=400, detail="Missing TMS API key")

    conv, _replies = await _orchestrator.start_conversation(db, awb, api_key)
    shipment = await db.get(Shipment, conv.awb)
    msgs = (
        await db.execute(
            select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
        )
    ).scalars().all()
    return {
        "conversation_id": conv.id,
        "awb": conv.awb,
        "brand": shipment.brand if shipment else "Dellivery",
        "reason_code": shipment.reason_code if shipment else "",
        "payment_mode": shipment.payment_mode if shipment else "COD",
        "cod_amount": shipment.cod_amount if shipment else 0.0,
        "state": conv.state,
        "language": conv.language,
        "human_takeover": conv.human_takeover,
        "opted_out": conv.opted_out,
        "messages": [
            {
                "id": m.id,
                "sender": m.sender,
                "text": m.text,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ],
    }


@router.get("/{conversation_id}")
async def get_chat_messages(
    conversation_id: str,
    _user: User = Depends(require_permission("chat:access")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = await db.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    shipment = await db.get(Shipment, conv.awb)
    msgs = (
        await db.execute(
            select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
        )
    ).scalars().all()
    return {
        "conversation_id": conv.id,
        "awb": conv.awb,
        "brand": shipment.brand if shipment else "Dellivery",
        "reason_code": shipment.reason_code if shipment else "",
        "payment_mode": shipment.payment_mode if shipment else "COD",
        "cod_amount": shipment.cod_amount if shipment else 0.0,
        "state": conv.state,
        "language": conv.language,
        "human_takeover": conv.human_takeover,
        "opted_out": conv.opted_out,
        "messages": [
            {
                "id": m.id,
                "sender": m.sender,
                "text": m.text,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ],
    }


@router.post("/{conversation_id}/messages")
async def post_customer_chat_message(
    conversation_id: str,
    body: SendCustomerMessageRequest,
    _user: User = Depends(require_permission("chat:access")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        replies = await _orchestrator.handle_customer_message(db, conversation_id, body.text)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    conv = await db.get(Conversation, conversation_id)
    msgs = (
        await db.execute(
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at)
        )
    ).scalars().all()
    return {
        "conversation_id": conversation_id,
        "state": conv.state if conv else "UNKNOWN",
        "human_takeover": conv.human_takeover if conv else False,
        "opted_out": conv.opted_out if conv else False,
        "replies": [{"text": r} for r in replies],
        "messages": [
            {
                "id": m.id,
                "sender": m.sender,
                "text": m.text,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ],
    }
