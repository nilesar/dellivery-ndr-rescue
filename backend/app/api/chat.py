# backend/app/api/chat.py
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.orchestrator import NDRAgentOrchestrator
from app.config import get_settings
from app.db.database import get_db
from app.db.models import Conversation, Message, Shipment

router = APIRouter(prefix="/api/chat", tags=["customer-chat"])
_orchestrator = NDRAgentOrchestrator()


class StartChatRequest(BaseModel):
    awb: str
    tms_api_key: str | None = None
    force_new: bool = False


class SendCustomerMessageRequest(BaseModel):
    text: str


@router.post("/start")
async def start_or_resume_chat(
    body: StartChatRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not body.force_new:
        existing = (
            await db.execute(
                select(Conversation)
                .where(Conversation.awb == body.awb)
                .order_by(desc(Conversation.created_at))
            )
        ).scalars().first()
        if existing:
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
                "state": existing.state,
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

    conv, replies = await _orchestrator.start_conversation(db, body.awb, api_key)
    msgs = (
        await db.execute(
            select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
        )
    ).scalars().all()
    return {
        "conversation_id": conv.id,
        "awb": conv.awb,
        "state": conv.state,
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