# backend/app/api/ops.py
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.brand_config import list_brand_configs
from app.agent.orchestrator import NDRAgentOrchestrator
from app.config import get_settings
from app.db.database import get_db
from app.db.models import Conversation, Message, Shipment, TimelineEvent, WriteOutbox
from app.safety.pii_masker import mask_log_string
from app.tms.client import TMSClient, TMSError
from app.tms.idempotency import IdempotentTMSWriter

router = APIRouter(prefix="/api/ops", tags=["ops-console"])
_orchestrator = NDRAgentOrchestrator()

AVG_RTO_COST_INR = 175.0  # Midpoint of ₹150–₹200 two-way freight loss


def _mask_phone(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) < 4:
        return "****"
    return f"{'*' * (len(digits) - 4)}{digits[-4:]}"


class TakeoverRequest(BaseModel):
    enabled: bool = True
    agent_name: str = "Ops Desk"


class HumanReplyRequest(BaseModel):
    text: str
    agent_name: str = "Ops Desk"


class SyncTMSRequest(BaseModel):
    max_pages: int = 1
    per_page: int = 25
    status: str = "open"


class CreateSandboxNDRRequest(BaseModel):
    reason_code: str = "CUSTOMER_NOT_REACHABLE"
    language: str = "en"
    customer_name: str = "Aarav Mehta"
    start_chat: bool = True


class ManualWriteRequest(BaseModel):
    action: str  # reattempt | rto | prepaid
    date: str | None = None
    slot: str | None = None
    reason: str | None = None


@router.get("/metrics")
async def get_ops_metrics(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    shipments = (await db.execute(select(Shipment))).scalars().all()
    conversations = (await db.execute(select(Conversation))).scalars().all()

    total_shipments = len(shipments)
    contacted = sum(1 for s in shipments if s.status != "open")
    resolved = sum(1 for s in shipments if s.status in {"resolved", "rto", "opted_out"})
    rescued = sum(
        1
        for s in shipments
        if s.outcome_action in {"reattempt", "address_update", "prepaid"}
    )
    rto_count = sum(1 for s in shipments if s.outcome_action == "rto")
    opted_out = sum(1 for s in shipments if s.outcome_action == "opt_out")
    escalated = sum(1 for s in shipments if s.status == "escalated")

    resolution_seconds: list[float] = []
    total_cost_inr = 0.0
    total_tokens = 0
    for c in conversations:
        total_cost_inr += float(c.estimated_cost_inr or 0.0)
        total_tokens += int((c.prompt_tokens or 0) + (c.completion_tokens or 0))
        if c.resolved_at and c.created_at:
            delta = (c.resolved_at - c.created_at).total_seconds()
            if delta >= 0:
                resolution_seconds.append(delta)

    median_resolve_sec = round(median(resolution_seconds), 1) if resolution_seconds else 0.0
    rescued_pct = round((rescued / contacted) * 100.0, 1) if contacted > 0 else 0.0
    cost_per_rescued = round(total_cost_inr / rescued, 4) if rescued > 0 else 0.0

    by_reason: dict[str, int] = {}
    by_outcome: dict[str, int] = {}
    for s in shipments:
        by_reason[s.reason_code] = by_reason.get(s.reason_code, 0) + 1
        key = s.outcome_action or "pending"
        by_outcome[key] = by_outcome.get(key, 0) + 1

    return {
        "total_shipments": total_shipments,
        "contacted": contacted,
        "resolved": resolved,
        "rescued": rescued,
        "rescued_pct": rescued_pct,
        "rto_count": rto_count,
        "opted_out": opted_out,
        "escalated": escalated,
        "median_time_to_resolve_sec": median_resolve_sec,
        "total_llm_cost_inr": round(total_cost_inr, 4),
        "cost_per_rescued_inr": cost_per_rescued,
        "estimated_rto_savings_inr": round(rescued * AVG_RTO_COST_INR, 2),
        "total_tokens": total_tokens,
        "by_reason": by_reason,
        "by_outcome": by_outcome,
    }


@router.get("/shipments")
async def list_shipments(
    status: str | None = Query(default=None),
    reason_code: str | None = Query(default=None),
    brand: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Shipment).order_by(desc(Shipment.updated_at)).limit(limit)
    if status and status != "all":
        stmt = stmt.where(Shipment.status == status)
    if reason_code and reason_code != "all":
        stmt = stmt.where(Shipment.reason_code == reason_code)
    if brand and brand != "all":
        stmt = stmt.where(Shipment.brand == brand)

    shipments = (await db.execute(stmt)).scalars().all()

    # Load latest conversation per AWB
    awbs = [s.awb for s in shipments]
    conv_map: dict[str, Conversation] = {}
    if awbs:
        convs = (
            await db.execute(
                select(Conversation)
                .where(Conversation.awb.in_(awbs))
                .order_by(desc(Conversation.created_at))
            )
        ).scalars().all()
        for c in convs:
            if c.awb not in conv_map:
                conv_map[c.awb] = c

    items = []
    q = (search or "").strip().lower()
    for s in shipments:
        if q and q not in s.awb.lower() and q not in s.brand.lower() and q not in s.address_city.lower():
            continue
        conv = conv_map.get(s.awb)
        items.append(
            {
                "awb": s.awb,
                "ndr_id": s.ndr_id,
                "brand": s.brand,
                "reason_code": s.reason_code,
                "attempt_no": s.attempt_no,
                "payment_mode": s.payment_mode,
                "cod_amount": s.cod_amount,
                "customer_name": s.customer_name,
                "customer_phone_masked": _mask_phone(s.customer_phone),
                "city": s.address_city,
                "pincode": s.address_pincode,
                "status": s.status,
                "outcome_action": s.outcome_action,
                "conversation_id": conv.id if conv else None,
                "conversation_state": conv.state if conv else None,
                "language": conv.language if conv else (s.preferred_language or "en"),
                "human_takeover": conv.human_takeover if conv else False,
                "opted_out": conv.opted_out if conv else False,
                "reminder_sent": conv.reminder_sent if conv else False,
                "estimated_cost_inr": conv.estimated_cost_inr if conv else 0.0,
                "updated_at": s.updated_at.isoformat() if s.updated_at else None,
            }
        )

    return {"items": items, "count": len(items)}


@router.get("/shipments/{awb}")
async def get_shipment_detail(awb: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    shipment = await db.get(Shipment, awb)
    if not shipment:
        raise HTTPException(status_code=404, detail="Shipment not found")

    convs = (
        await db.execute(
            select(Conversation)
            .where(Conversation.awb == awb)
            .order_by(desc(Conversation.created_at))
        )
    ).scalars().all()
    active_conv = convs[0] if convs else None

    messages = []
    if active_conv:
        msg_rows = (
            await db.execute(
                select(Message)
                .where(Message.conversation_id == active_conv.id)
                .order_by(Message.created_at)
            )
        ).scalars().all()
        messages = [
            {
                "id": m.id,
                "sender": m.sender,
                "text": m.text,
                "masked_text": m.masked_text,
                "metadata": m.metadata_json,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msg_rows
        ]

    timeline_rows = (
        await db.execute(
            select(TimelineEvent)
            .where(TimelineEvent.awb == awb)
            .order_by(TimelineEvent.created_at)
        )
    ).scalars().all()

    outbox_rows = (
        await db.execute(
            select(WriteOutbox)
            .where(WriteOutbox.awb == awb)
            .order_by(WriteOutbox.created_at)
        )
    ).scalars().all()

    return {
        "shipment": {
            "awb": shipment.awb,
            "ndr_id": shipment.ndr_id,
            "brand": shipment.brand,
            "reason_code": shipment.reason_code,
            "courier_remark": shipment.courier_remark,
            "attempt_no": shipment.attempt_no,
            "payment_mode": shipment.payment_mode,
            "cod_amount": shipment.cod_amount,
            "customer_name": shipment.customer_name,
            "customer_phone_masked": _mask_phone(shipment.customer_phone),
            "address": {
                "line1": shipment.address_line1,
                "landmark": shipment.address_landmark,
                "city": shipment.address_city,
                "pincode": shipment.address_pincode,
            },
            "items": shipment.items_json,
            "status": shipment.status,
            "outcome_action": shipment.outcome_action,
            "outcome_payload": shipment.outcome_payload,
        },
        "conversation": (
            {
                "id": active_conv.id,
                "language": active_conv.language,
                "state": active_conv.state,
                "human_takeover": active_conv.human_takeover,
                "opted_out": active_conv.opted_out,
                "reminder_sent": active_conv.reminder_sent,
                "pending_action": active_conv.pending_action,
                "prompt_tokens": active_conv.prompt_tokens,
                "completion_tokens": active_conv.completion_tokens,
                "estimated_cost_inr": active_conv.estimated_cost_inr,
                "created_at": active_conv.created_at.isoformat() if active_conv.created_at else None,
                "resolved_at": active_conv.resolved_at.isoformat() if active_conv.resolved_at else None,
            }
            if active_conv
            else None
        ),
        "messages": messages,
        "timeline": [
            {
                "id": t.id,
                "event_type": t.event_type,
                "actor": t.actor,
                "summary": t.summary,
                "details": t.details_json,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in timeline_rows
        ],
        "writes": [
            {
                "id": w.id,
                "action": w.action,
                "idempotency_key": w.idempotency_key,
                "status": w.status,
                "attempts": w.attempts,
                "last_http_status": w.last_http_status,
                "created_at": w.created_at.isoformat() if w.created_at else None,
            }
            for w in outbox_rows
        ],
    }


@router.post("/conversations/{conversation_id}/takeover")
async def toggle_human_takeover(
    conversation_id: str,
    body: TakeoverRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = await db.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    conv.human_takeover = body.enabled
    if body.enabled and conv.state not in {"OPTED_OUT", "RESOLVED", "RTO"}:
        conv.state = "HUMAN_HANDOFF"
    elif not body.enabled and conv.state == "HUMAN_HANDOFF":
        conv.state = "AWAITING_REPLY"

    db.add(
        TimelineEvent(
            awb=conv.awb,
            event_type="human_takeover",
            actor="ops_human",
            summary=f"Human takeover {'enabled' if body.enabled else 'released'} by {body.agent_name}",
            details_json={"conversation_id": conv.id, "enabled": body.enabled},
        )
    )
    await db.commit()
    return {"conversation_id": conv.id, "human_takeover": conv.human_takeover, "state": conv.state}


@router.post("/conversations/{conversation_id}/human-reply")
async def send_human_reply(
    conversation_id: str,
    body: HumanReplyRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = await db.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if conv.opted_out:
        raise HTTPException(status_code=400, detail="Customer opted out (STOP); cannot send messages")

    if not conv.human_takeover:
        conv.human_takeover = True
        conv.state = "HUMAN_HANDOFF"

    msg = Message(
        conversation_id=conv.id,
        sender="human",
        text=body.text.strip(),
        masked_text=mask_log_string(body.text.strip()),
        metadata_json={"agent_name": body.agent_name},
    )
    db.add(msg)
    conv.last_message_at = datetime.now(timezone.utc)
    db.add(
        TimelineEvent(
            awb=conv.awb,
            event_type="human_reply_sent",
            actor="ops_human",
            summary=f"Ops agent ({body.agent_name}) replied to customer",
            details_json={"masked_text": msg.masked_text[:120]},
        )
    )
    await db.commit()
    await db.refresh(msg)
    return {
        "id": msg.id,
        "sender": msg.sender,
        "text": msg.text,
        "created_at": msg.created_at.isoformat() if msg.created_at else None,
    }


@router.post("/conversations/{conversation_id}/remind")
async def trigger_no_reply_reminder(
    conversation_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await _orchestrator.send_no_reply_reminder(db, conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/shipments/{awb}/manual-write")
async def manual_tms_write(
    awb: str,
    body: ManualWriteRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    shipment = await db.get(Shipment, awb)
    if not shipment:
        raise HTTPException(status_code=404, detail="Shipment not found")

    convs = (
        await db.execute(select(Conversation).where(Conversation.awb == awb).order_by(desc(Conversation.created_at)))
    ).scalars().all()
    api_key = (convs[0].tms_api_key if convs and convs[0].tms_api_key else get_settings().tms_api_key)

    async with TMSClient(api_key=api_key) as client:
        writer = IdempotentTMSWriter(db, client)
        try:
            if body.action == "reattempt":
                if not body.date or not body.slot:
                    raise HTTPException(status_code=400, detail="date and slot required")
                res = await writer.schedule_reattempt(awb, body.date, body.slot, "Manual ops reschedule", actor="ops_human")
                shipment.status = "resolved"
                shipment.outcome_action = "reattempt"
            elif body.action == "prepaid":
                res = await writer.switch_to_prepaid(awb, actor="ops_human")
                shipment.payment_mode = "PREPAID"
                shipment.status = "resolved"
                shipment.outcome_action = "prepaid"
            elif body.action == "rto":
                res = await writer.confirm_rto(awb, body.reason or "Manual ops RTO confirmation", actor="ops_human")
                shipment.status = "rto"
                shipment.outcome_action = "rto"
            else:
                raise HTTPException(status_code=400, detail=f"Unsupported manual action: {body.action}")
        except TMSError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    if convs:
        convs[0].state = "RTO" if body.action == "rto" else "RESOLVED"
        convs[0].resolved_at = datetime.now(timezone.utc)
    await db.commit()
    return {"ok": res.ok, "idempotency_key": res.idempotency_key, "reconciled": res.reconciled}


@router.post("/sync-tms")
async def sync_ndrs_from_tms(
    body: SyncTMSRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    api_key = get_settings().tms_api_key
    if not api_key:
        raise HTTPException(status_code=400, detail="TMS_API_KEY not configured")

    async with TMSClient(api_key=api_key) as client:
        rows = await client.fetch_ndrs(
            status=body.status,
            per_page=body.per_page,
            max_pages=body.max_pages,
        )

    synced = 0
    for ndr in rows:
        await _orchestrator.upsert_shipment_from_tms(db, ndr)
        synced += 1
    return {"synced": synced, "fetched": len(rows)}


@router.post("/sandbox/create-ndr")
async def create_live_sandbox_ndr(
    body: CreateSandboxNDRRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    api_key = get_settings().tms_api_key
    if not api_key:
        raise HTTPException(status_code=400, detail="TMS_API_KEY not configured")

    async with TMSClient(api_key=api_key) as client:
        created = await client.create_sandbox_ndr(
            reason_code=body.reason_code,
            language=body.language,
            customer_name=body.customer_name,
        )
        awb = created["awb"]
        conv_id = None
        opener = None
        if body.start_chat:
            conv, msgs = await _orchestrator.start_conversation(db, awb, api_key, tms_client=client)
            conv_id = conv.id
            opener = msgs[0] if msgs else None
        else:
            ndr = await client.get_ndr_by_awb(awb)
            if ndr:
                await _orchestrator.upsert_shipment_from_tms(db, ndr)

    return {"awb": awb, "conversation_id": conv_id, "opener": opener, "raw": created}


@router.get("/brands")
async def get_brands() -> dict[str, Any]:
    return {"brands": list_brand_configs()}


@router.post("/webhooks/tms")
async def receive_tms_webhook(
    payload: dict[str, Any],
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Webhook receiver for ndr.created events (supplements polling)."""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not data or "awb" not in data:
        return {"accepted": False, "reason": "missing awb"}
    await _orchestrator.upsert_shipment_from_tms(db, data)
    return {"accepted": True, "awb": data["awb"]}