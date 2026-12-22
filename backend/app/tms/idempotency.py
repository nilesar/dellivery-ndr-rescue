# backend/app/tms/idempotency.py
from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import TimelineEvent, WriteOutbox
from app.safety.pii_masker import mask_log_string
from app.tms.client import TMSAmbiguousWriteError, TMSClient, TMSError


ACTION_ENDPOINTS = {
    "reattempt": "/v1/shipments/{awb}/reattempt",
    "address": "/v1/shipments/{awb}/address",
    "payment-mode": "/v1/shipments/{awb}/payment-mode",
    "rto": "/v1/shipments/{awb}/rto",
    "opt-out": "/v1/shipments/{awb}/opt-out",
}


def compute_idempotency_key(awb: str, action: str, payload: dict[str, Any]) -> str:
    """Deterministic key so retries and duplicate triggers produce the exact same header."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(f"{awb}:{action}:{canonical}".encode("utf-8")).hexdigest()[:28]
    return f"dlv-{action}-{digest}"


def _state_matches_write(shipment: dict[str, Any], action: str, payload: dict[str, Any]) -> bool:
    """
    Read-before-retry verifier: inspects GET /v1/shipments/{awb} to detect whether
    a write whose HTTP response was dropped actually succeeded on the TMS.
    """
    if not shipment:
        return False

    if action == "reattempt":
        nxt = shipment.get("next_attempt") or {}
        if isinstance(nxt, dict):
            date_ok = nxt.get("date") == payload.get("date")
            slot_ok = nxt.get("slot") == payload.get("slot")
            if date_ok and slot_ok:
                return True
        for ev in shipment.get("timeline") or []:
            detail = str(ev.get("detail", ""))
            if payload.get("date", "") in detail and payload.get("slot", "") in detail:
                return True
        return False

    if action == "address":
        addr = shipment.get("address") or {}
        return (
            str(addr.get("pincode", "")).strip() == str(payload.get("pincode", "")).strip()
            and str(addr.get("line1", "")).strip().lower() == str(payload.get("line1", "")).strip().lower()
        )

    if action == "payment-mode":
        mode = str(shipment.get("payment_mode", "")).strip().lower()
        return mode == str(payload.get("mode", "prepaid")).strip().lower()

    if action == "rto":
        status = str(shipment.get("status", "")).upper()
        if "RTO" in status or "RETURN" in status:
            return True
        for ev in shipment.get("timeline") or []:
            if "RTO" in str(ev.get("event", "")).upper():
                return True
        return False

    if action == "opt-out":
        return bool(shipment.get("opted_out") is True)

    return False


def _masked_payload_for_audit(payload: dict[str, Any]) -> dict[str, Any]:
    """Ensure no raw address or phone enters TimelineEvent audit logs."""
    safe: dict[str, Any] = {}
    for k, v in payload.items():
        if k in {"line1", "phone", "customer_phone"} and isinstance(v, str):
            safe[k] = mask_log_string(v)
        else:
            safe[k] = v
    return safe


@dataclass
class WriteResult:
    ok: bool
    reconciled: bool
    deduped_locally: bool
    idempotency_key: str
    response: dict[str, Any]
    attempts: int


class IdempotentTMSWriter:
    """
    Executes TMS write-backs with:
    1. Local WriteOutbox deduplication
    2. Deterministic Idempotency-Key header
    3. Read-before-retry reconciliation when write responses are dropped
    4. Automatic PII-safe TimelineEvent audit entries
    """

    def __init__(
        self,
        db: AsyncSession,
        tms: TMSClient,
        max_write_attempts: int = 5,
        base_retry_delay: float = 0.35,
    ):
        self.db = db
        self.tms = tms
        self.max_write_attempts = max_write_attempts
        self.base_retry_delay = base_retry_delay

    async def _log_timeline(
        self,
        awb: str,
        event_type: str,
        summary: str,
        details: dict[str, Any],
        actor: str = "agent",
    ) -> None:
        self.db.add(
            TimelineEvent(
                awb=awb,
                event_type=event_type,
                actor=actor,
                summary=summary,
                details_json=details,
            )
        )

    async def execute_write(
        self,
        awb: str,
        action: str,
        payload: dict[str, Any],
        actor: str = "agent",
    ) -> WriteResult:
        if action not in ACTION_ENDPOINTS:
            raise ValueError(f"Unsupported TMS write action: {action}")

        endpoint = ACTION_ENDPOINTS[action].format(awb=awb)
        idem_key = compute_idempotency_key(awb, action, payload)
        safe_details = {"action": action, "idempotency_key": idem_key, "payload": _masked_payload_for_audit(payload)}

        # 1. Check local outbox first (prevents duplicate calls across turns/restarts)
        existing_q = await self.db.execute(
            select(WriteOutbox).where(WriteOutbox.idempotency_key == idem_key)
        )
        outbox = existing_q.scalar_one_or_none()

        if outbox and outbox.status == "succeeded":
            return WriteResult(
                ok=True,
                reconciled=False,
                deduped_locally=True,
                idempotency_key=idem_key,
                response=outbox.response_json or {},
                attempts=outbox.attempts,
            )

        if outbox is None:
            outbox = WriteOutbox(
                awb=awb,
                action=action,
                idempotency_key=idem_key,
                endpoint=endpoint,
                payload_json=_masked_payload_for_audit(payload),
                status="pending",
                attempts=0,
            )
            self.db.add(outbox)
            await self._log_timeline(
                awb,
                "tms_write_attempted",
                f"Initiating TMS write: {action}",
                safe_details,
                actor=actor,
            )
            await self.db.commit()

        # 2. Execute with read-before-retry reconciliation on ambiguous errors
        last_error: Exception | None = None
        for attempt in range(1, self.max_write_attempts + 1):
            outbox.attempts += 1
            try:
                resp = await self.tms.post_write(endpoint, payload, idempotency_key=idem_key)
                outbox.status = "succeeded"
                outbox.last_http_status = 200
                outbox.response_json = resp
                outbox.last_error = None
                await self._log_timeline(
                    awb,
                    "tms_write_succeeded",
                    f"TMS write succeeded: {action} (attempt {outbox.attempts})",
                    {**safe_details, "attempts": outbox.attempts},
                    actor=actor,
                )
                await self.db.commit()
                return WriteResult(
                    ok=True,
                    reconciled=False,
                    deduped_locally=False,
                    idempotency_key=idem_key,
                    response=resp,
                    attempts=outbox.attempts,
                )

            except TMSAmbiguousWriteError as exc:
                last_error = exc
                outbox.last_http_status = exc.status_code
                outbox.last_error = str(exc)
                await self.db.commit()

                # Read-before-retry: check if TMS already committed the write whose response dropped
                try:
                    live_shipment = await self.tms.get_shipment(awb)
                    if _state_matches_write(live_shipment, action, payload):
                        outbox.status = "succeeded"
                        outbox.response_json = {
                            "reconciled": True,
                            "shipment_status": live_shipment.get("status"),
                        }
                        outbox.last_error = None
                        await self._log_timeline(
                            awb,
                            "tms_write_reconciled",
                            f"Reconciled dropped response via GET /shipments/{awb}: {action} already applied",
                            {**safe_details, "attempts": outbox.attempts},
                            actor=actor,
                        )
                        await self.db.commit()
                        return WriteResult(
                            ok=True,
                            reconciled=True,
                            deduped_locally=False,
                            idempotency_key=idem_key,
                            response=outbox.response_json,
                            attempts=outbox.attempts,
                        )
                except TMSError:
                    # If reconciliation GET also failed transiently, proceed to idempotent retry
                    pass

                if attempt < self.max_write_attempts:
                    await asyncio.sleep(self.base_retry_delay * (2 ** (attempt - 1)))

            except TMSError as exc:
                # Deterministic 4xx (e.g., invalid date/pincode): do not retry
                outbox.status = "failed"
                outbox.last_http_status = exc.status_code
                outbox.last_error = str(exc)
                await self._log_timeline(
                    awb,
                    "tms_write_failed",
                    f"TMS write rejected ({exc.status_code}): {action}",
                    {**safe_details, "status_code": exc.status_code},
                    actor=actor,
                )
                await self.db.commit()
                raise

        outbox.status = "failed"
        await self._log_timeline(
            awb,
            "tms_write_failed",
            f"TMS write failed after {outbox.attempts} attempts: {action}",
            {**safe_details, "error": str(last_error)[:200]},
            actor=actor,
        )
        await self.db.commit()
        raise TMSError(f"TMS write {action} failed after {outbox.attempts} attempts: {last_error}")

    # -------------------- Typed Convenience Methods --------------------

    async def schedule_reattempt(
        self, awb: str, date: str, slot: str, note: str = "Customer confirmed on WhatsApp", actor: str = "agent"
    ) -> WriteResult:
        return await self.execute_write(
            awb, "reattempt", {"date": date, "slot": slot, "note": note}, actor=actor
        )

    async def update_address(
        self, awb: str, line1: str, landmark: str, city: str, pincode: str, actor: str = "agent"
    ) -> WriteResult:
        return await self.execute_write(
            awb,
            "address",
            {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode},
            actor=actor,
        )

    async def switch_to_prepaid(self, awb: str, actor: str = "agent") -> WriteResult:
        return await self.execute_write(awb, "payment-mode", {"mode": "prepaid"}, actor=actor)

    async def confirm_rto(self, awb: str, reason: str, actor: str = "agent") -> WriteResult:
        return await self.execute_write(awb, "rto", {"reason": reason}, actor=actor)

    async def record_opt_out(self, awb: str, actor: str = "agent") -> WriteResult:
        return await self.execute_write(awb, "opt-out", {}, actor=actor)