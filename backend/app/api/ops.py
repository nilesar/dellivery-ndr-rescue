# backend/app/api/ops.py
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.brand_config import list_brand_configs
from app.agent.orchestrator import NDRAgentOrchestrator
from app.auth.deps import extract_client_ip, record_audit_event, require_permission
from app.auth.rbac import has_permission
from app.auth.security import mask_name_for_viewer
from app.config import get_settings
from app.db.database import get_db
from app.db.models import Conversation, Message, Shipment, TimelineEvent, User, WriteOutbox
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


def _resolve_agent_name(body_name: str | None, user: User) -> str:
    cleaned = (body_name or "").strip()
    if cleaned and cleaned not in {"Ops Desk", "Fatima (NDR Desk)"}:
        return cleaned
    return f"{user.full_name}"


class TakeoverRequest(BaseModel):
    enabled: bool = True
    agent_name: str = ""


class HumanReplyRequest(BaseModel):
    text: str
    agent_name: str = ""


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
async def get_ops_metrics(
    user: User = Depends(require_permission("ops:metrics")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    ship_stmt = select(Shipment)
    if user.brand_scope:
        ship_stmt = ship_stmt.where(Shipment.brand == user.brand_scope)
    shipments = (await db.execute(ship_stmt)).scalars().all()

    scoped_awbs = {s.awb for s in shipments}
    if user.brand_scope:
        conversations = (
            (
                await db.execute(
                    select(Conversation).where(Conversation.awb.in_(scoped_awbs))
                )
            )
            .scalars()
            .all()
            if scoped_awbs
            else []
        )
    else:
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
    human_takeover_active = sum(1 for c in conversations if c.human_takeover)

    resolution_seconds: list[float] = []
    total_cost_inr = 0.0
    total_tokens = 0
    by_language: dict[str, int] = {}
    for c in conversations:
        total_cost_inr += float(c.estimated_cost_inr or 0.0)
        total_tokens += int((c.prompt_tokens or 0) + (c.completion_tokens or 0))
        lang = c.language or "en"
        by_language[lang] = by_language.get(lang, 0) + 1
        if c.resolved_at and c.created_at:
            delta = (c.resolved_at - c.created_at).total_seconds()
            if delta >= 0:
                resolution_seconds.append(delta)

    median_resolve_sec = round(median(resolution_seconds), 1) if resolution_seconds else 0.0
    rescued_pct = round((rescued / contacted) * 100.0, 1) if contacted > 0 else 0.0
    cost_per_rescued = round(total_cost_inr / rescued, 4) if rescued > 0 else 0.0

    by_reason: dict[str, int] = {}
    by_outcome: dict[str, int] = {}
    by_brand: dict[str, int] = {}
    for s in shipments:
        by_reason[s.reason_code] = by_reason.get(s.reason_code, 0) + 1
        key = s.outcome_action or "pending"
        by_outcome[key] = by_outcome.get(key, 0) + 1
        by_brand[s.brand] = by_brand.get(s.brand, 0) + 1

    return {
        "brand_scope": user.brand_scope,
        "total_shipments": total_shipments,
        "contacted": contacted,
        "resolved": resolved,
        "rescued": rescued,
        "rescued_pct": rescued_pct,
        "rto_count": rto_count,
        "opted_out": opted_out,
        "escalated": escalated,
        "human_takeover_active": human_takeover_active,
        "median_time_to_resolve_sec": median_resolve_sec,
        "total_llm_cost_inr": round(total_cost_inr, 4),
        "cost_per_rescued_inr": cost_per_rescued,
        "estimated_rto_savings_inr": round(rescued * AVG_RTO_COST_INR, 2),
        "total_tokens": total_tokens,
        "by_reason": by_reason,
        "by_outcome": by_outcome,
        "by_brand": by_brand,
        "by_language": by_language,
    }


@router.get("/shipments")
async def list_shipments(
    status: str | None = Query(default=None),
    reason_code: str | None = Query(default=None),
    brand: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    user: User = Depends(require_permission("ops:read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    can_view_pii = has_permission(user.role, "ops:view_unmasked_pii")
    stmt = select(Shipment).order_by(desc(Shipment.updated_at)).limit(limit)
    if status and status != "all":
        stmt = stmt.where(Shipment.status == status)
    if reason_code and reason_code != "all":
        stmt = stmt.where(Shipment.reason_code == reason_code)

    # Enforce brand_scope server-side for Brand Partner roles
    effective_brand = user.brand_scope or (brand if brand and brand != "all" else None)
    if effective_brand:
        stmt = stmt.where(Shipment.brand == effective_brand)

    shipments = (await db.execute(stmt)).scalars().all()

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
                "customer_name": s.customer_name if can_view_pii else mask_name_for_viewer(s.customer_name),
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

    return {"items": items, "count": len(items), "brand_scope": user.brand_scope}


@router.get("/shipments/{awb}")
async def get_shipment_detail(
    awb: str,
    user: User = Depends(require_permission("ops:read")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    shipment = await db.get(Shipment, awb)
    if not shipment:
        raise HTTPException(status_code=404, detail="Shipment not found")

    if user.brand_scope and shipment.brand != user.brand_scope:
        raise HTTPException(
            status_code=403,
            detail=f"Access restricted to '{user.brand_scope}' shipments.",
        )

    can_view_pii = has_permission(user.role, "ops:view_unmasked_pii")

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
        for m in msg_rows:
            safe_masked = m.masked_text or mask_log_string(m.text)
            messages.append(
                {
                    "id": m.id,
                    "sender": m.sender,
                    "text": m.text if can_view_pii else safe_masked,
                    "masked_text": safe_masked,
                    "metadata": m.metadata_json,
                    "created_at": m.created_at.isoformat() if m.created_at else None,
                }
            )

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
        "pii_redacted": not can_view_pii,
        "shipment": {
            "awb": shipment.awb,
            "ndr_id": shipment.ndr_id,
            "brand": shipment.brand,
            "reason_code": shipment.reason_code,
            "courier_remark": shipment.courier_remark,
            "attempt_no": shipment.attempt_no,
            "payment_mode": shipment.payment_mode,
            "cod_amount": shipment.cod_amount,
            "customer_name": (
                shipment.customer_name
                if can_view_pii
                else mask_name_for_viewer(shipment.customer_name)
            ),
            "customer_phone_masked": _mask_phone(shipment.customer_phone),
            "address": {
                "line1": (
                    shipment.address_line1
                    if can_view_pii
                    else "[REDACTED — READ-ONLY ROLE]"
                ),
                "landmark": shipment.address_landmark if can_view_pii else None,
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
    request: Request,
    user: User = Depends(require_permission("ops:takeover")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = await db.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    actor_label = _resolve_agent_name(body.agent_name, user)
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
            summary=f"Human takeover {'enabled' if body.enabled else 'released'} by {actor_label}",
            details_json={
                "conversation_id": conv.id,
                "enabled": body.enabled,
                "operator_email": user.email,
            },
        )
    )
    await record_audit_event(
        db,
        action="human_takeover",
        summary=f"{'Enabled' if body.enabled else 'Released'} takeover on {conv.awb}",
        user=user,
        target=conv.awb,
        ip_address=extract_client_ip(request),
        details={"conversation_id": conv.id, "enabled": body.enabled},
    )
    await db.commit()
    return {"conversation_id": conv.id, "human_takeover": conv.human_takeover, "state": conv.state}


@router.post("/conversations/{conversation_id}/human-reply")
async def send_human_reply(
    conversation_id: str,
    body: HumanReplyRequest,
    user: User = Depends(require_permission("ops:reply")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = await db.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if conv.opted_out:
        raise HTTPException(status_code=400, detail="Customer opted out (STOP); cannot send messages")

    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    actor_label = _resolve_agent_name(body.agent_name, user)
    if not conv.human_takeover:
        conv.human_takeover = True
        conv.state = "HUMAN_HANDOFF"

    msg = Message(
        conversation_id=conv.id,
        sender="human",
        text=text,
        masked_text=mask_log_string(text),
        metadata_json={"agent_name": actor_label, "operator_email": user.email},
    )
    db.add(msg)
    conv.last_message_at = datetime.now(timezone.utc)
    db.add(
        TimelineEvent(
            awb=conv.awb,
            event_type="human_reply_sent",
            actor="ops_human",
            summary=f"Ops agent ({actor_label}) replied to customer",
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
    _user: User = Depends(require_permission("ops:remind")),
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
    request: Request,
    user: User = Depends(require_permission("ops:manual_write")),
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
                res = await writer.schedule_reattempt(
                    awb,
                    body.date,
                    body.slot,
                    body.reason or f"Manual ops reschedule by {user.full_name}",
                    actor="ops_human",
                )
                shipment.status = "resolved"
                shipment.outcome_action = "reattempt"
                shipment.outcome_payload = {"date": body.date, "slot": body.slot, "by": user.email}
            elif body.action == "prepaid":
                res = await writer.switch_to_prepaid(awb, actor="ops_human")
                shipment.payment_mode = "PREPAID"
                shipment.status = "resolved"
                shipment.outcome_action = "prepaid"
                shipment.outcome_payload = {"by": user.email}
            elif body.action == "rto":
                res = await writer.confirm_rto(
                    awb,
                    body.reason or f"Manual ops RTO confirmation by {user.full_name}",
                    actor="ops_human",
                )
                shipment.status = "rto"
                shipment.outcome_action = "rto"
                shipment.outcome_payload = {"reason": body.reason, "by": user.email}
            else:
                raise HTTPException(status_code=400, detail=f"Unsupported manual action: {body.action}")
        except TMSError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    if convs:
        convs[0].state = "RTO" if body.action == "rto" else "RESOLVED"
        convs[0].resolved_at = datetime.now(timezone.utc)

    await record_audit_event(
        db,
        action="manual_tms_write",
        summary=f"Manual TMS '{body.action}' executed on {awb}",
        user=user,
        target=awb,
        ip_address=extract_client_ip(request),
        details={"action": body.action, "date": body.date, "slot": body.slot, "idempotency_key": res.idempotency_key},
    )
    await db.commit()
    return {"ok": res.ok, "idempotency_key": res.idempotency_key, "reconciled": res.reconciled}


@router.post("/sync-tms")
async def sync_ndrs_from_tms(
    body: SyncTMSRequest,
    request: Request,
    user: User = Depends(require_permission("ops:sync_tms")),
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

    await record_audit_event(
        db,
        action="tms_sync",
        summary=f"Synced {synced} NDRs from Dellivery TMS",
        user=user,
        ip_address=extract_client_ip(request),
        details={"synced": synced, "fetched": len(rows)},
    )
    await db.commit()
    return {"synced": synced, "fetched": len(rows)}


@router.post("/sandbox/create-ndr")
async def create_live_sandbox_ndr(
    body: CreateSandboxNDRRequest,
    request: Request,
    user: User = Depends(require_permission("ops:create_ndr")),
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

    await record_audit_event(
        db,
        action="sandbox_ndr_created",
        summary=f"Created live sandbox NDR {awb} ({body.reason_code}, {body.language})",
        user=user,
        target=awb,
        ip_address=extract_client_ip(request),
    )
    await db.commit()
    return {"awb": awb, "conversation_id": conv_id, "opener": opener, "raw": created}


@router.get("/brands")
async def get_brands(
    user: User = Depends(require_permission("brands:read")),
) -> dict[str, Any]:
    brands = list_brand_configs()
    if user.brand_scope and user.brand_scope in brands:
        return {"brands": {user.brand_scope: brands[user.brand_scope]}, "brand_scope": user.brand_scope}
    return {"brands": brands, "brand_scope": user.brand_scope}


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
