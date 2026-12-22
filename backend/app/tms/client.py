# backend/app/tms/client.py
from __future__ import annotations

import asyncio
import random
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings


class TMSError(Exception):
    """Base error for Dellivery TMS API failures."""

    def __init__(self, message: str, status_code: int | None = None, body: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class TMSAmbiguousWriteError(TMSError):
    """
    Raised when a write request failed after transmission (timeout, network drop,
    or 5xx), meaning the TMS may have already committed the write and lost the response.
    """


class _KeyRateLimiter:
    """Async sliding-window rate limiter for a single TMS API key."""

    def __init__(self, max_requests: int = 28, window_seconds: float = 60.5):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._timestamps: deque[float] = deque()
        self._blocked_until: float = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            wait_for = 0.0
            async with self._lock:
                now = time.monotonic()
                if now < self._blocked_until:
                    wait_for = self._blocked_until - now
                else:
                    cutoff = now - self.window_seconds
                    while self._timestamps and self._timestamps[0] <= cutoff:
                        self._timestamps.popleft()
                    if len(self._timestamps) < self.max_requests:
                        self._timestamps.append(now)
                        return
                    wait_for = (self._timestamps[0] + self.window_seconds) - now + 0.05
            await asyncio.sleep(max(wait_for, 0.05))

    async def apply_retry_after(self, seconds: float) -> None:
        async with self._lock:
            target = time.monotonic() + max(seconds, 0.5)
            if target > self._blocked_until:
                self._blocked_until = target


# Global per-API-key limiter registry so concurrent tasks sharing a key stay under 30 RPM
_LIMITERS: dict[str, _KeyRateLimiter] = {}


def get_rate_limiter(api_key: str, max_requests: int | None = None) -> _KeyRateLimiter:
    limit = max_requests if max_requests is not None else get_settings().tms_rpm_limit
    if api_key not in _LIMITERS:
        _LIMITERS[api_key] = _KeyRateLimiter(max_requests=limit)
    return _LIMITERS[api_key]


def reset_rate_limiters() -> None:
    """Test helper to clear per-key rate limiter state."""
    _LIMITERS.clear()


@dataclass
class RetryConfig:
    max_attempts: int = 5
    base_delay: float = 0.4
    max_delay: float = 8.0
    jitter: float = 0.25


class TMSClient:
    """Resilient async client for the Dellivery TMS API."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        rpm_limit: int | None = None,
        timeout: float = 15.0,
        retry_config: RetryConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        settings = get_settings()
        self.api_key = (api_key or settings.tms_api_key).strip()
        self.base_url = (base_url or settings.tms_base_url).rstrip("/")
        self.retry_config = retry_config or RetryConfig()
        self._limiter = get_rate_limiter(self.api_key, max_requests=rpm_limit)
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Accept": "application/json",
            },
            timeout=timeout,
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "TMSClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    def _backoff_seconds(self, attempt: int) -> float:
        exp = min(self.retry_config.base_delay * (2 ** (attempt - 1)), self.retry_config.max_delay)
        return exp + random.uniform(0, self.retry_config.jitter)

    @staticmethod
    def _parse_retry_after(response: httpx.Response) -> float:
        raw = response.headers.get("Retry-After")
        if not raw:
            return 2.0
        try:
            return min(max(float(raw), 0.5), 30.0)
        except ValueError:
            return 2.0

    @staticmethod
    def _safe_json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except Exception:
            return {"raw_text": response.text[:500]}

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        is_write: bool = False,
        max_attempts: int | None = None,
    ) -> dict[str, Any]:
        attempts = max_attempts or self.retry_config.max_attempts
        last_exc: Exception | None = None

        for attempt in range(1, attempts + 1):
            await self._limiter.acquire()
            try:
                resp = await self._client.request(
                    method=method,
                    url=path,
                    params=params,
                    json=json_body,
                    headers=headers,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if is_write:
                    # Hand control to idempotency orchestrator for read-before-retry reconciliation
                    raise TMSAmbiguousWriteError(
                        f"Network/timeout error on {method} {path}: {exc}"
                    ) from exc
                if attempt < attempts:
                    await asyncio.sleep(self._backoff_seconds(attempt))
                    continue
                raise TMSError(f"Network error after {attempts} attempts: {exc}") from exc

            if 200 <= resp.status_code < 300:
                data = self._safe_json(resp)
                return data if isinstance(data, dict) else {"data": data}

            body = self._safe_json(resp)

            # 429 Too Many Requests: honor Retry-After and retry
            if resp.status_code == 429:
                wait_s = self._parse_retry_after(resp)
                await self._limiter.apply_retry_after(wait_s)
                if attempt < attempts:
                    await asyncio.sleep(wait_s)
                    continue
                raise TMSError(f"Rate limited (429) on {method} {path}", 429, body)

            # 5xx Server Error: ambiguous for writes, retryable for reads
            if resp.status_code >= 500:
                if is_write:
                    raise TMSAmbiguousWriteError(
                        f"Server {resp.status_code} on {method} {path}",
                        status_code=resp.status_code,
                        body=body,
                    )
                if attempt < attempts:
                    await asyncio.sleep(self._backoff_seconds(attempt))
                    continue
                raise TMSError(
                    f"TMS {resp.status_code} after {attempts} attempts on {method} {path}",
                    resp.status_code,
                    body,
                )

            # Deterministic 4xx (400, 401, 404, 422): do NOT retry
            raise TMSError(
                f"TMS {resp.status_code} on {method} {path}: {body}",
                status_code=resp.status_code,
                body=body,
            )

        raise TMSError(f"Request failed: {last_exc}")

    # -------------------- Read Endpoints --------------------

    async def get_ndr_page(
        self,
        *,
        status: str = "open",
        page: int = 1,
        per_page: int = 50,
        awb: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"page": page, "per_page": per_page}
        if awb:
            params["awb"] = awb
        else:
            params["status"] = status
        return await self.request("GET", "/v1/ndr", params=params)

    async def fetch_ndrs(
        self,
        *,
        status: str = "open",
        per_page: int = 50,
        max_pages: int | None = None,
    ) -> list[dict[str, Any]]:
        """Auto-paginates GET /v1/ndr following next_page until null or max_pages."""
        results: list[dict[str, Any]] = []
        page: int | None = 1
        pages_fetched = 0

        while page is not None:
            payload = await self.get_ndr_page(status=status, page=page, per_page=per_page)
            batch = payload.get("data") or []
            results.extend(batch)
            pages_fetched += 1

            next_page = payload.get("next_page")
            if not next_page or (max_pages is not None and pages_fetched >= max_pages):
                break
            page = int(next_page)

        return results

    async def get_ndr_by_awb(self, awb: str) -> dict[str, Any] | None:
        payload = await self.get_ndr_page(awb=awb, page=1, per_page=5)
        items = payload.get("data") or []
        for item in items:
            if item.get("awb") == awb:
                return item
        return items[0] if items else None

    async def get_shipment(self, awb: str) -> dict[str, Any]:
        return await self.request("GET", f"/v1/shipments/{awb}")

    async def check_pincode(self, pincode: str) -> dict[str, Any]:
        clean_pin = "".join(ch for ch in str(pincode) if ch.isdigit())
        if len(clean_pin) != 6:
            return {"pincode": clean_pin, "valid": False, "serviceable": False}
        return await self.request("GET", f"/v1/pincodes/{clean_pin}")

    # -------------------- Raw Write Endpoints (Called via IdempotentTMSWriter) --------------------

    async def post_write(
        self,
        endpoint: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        return await self.request(
            "POST",
            endpoint,
            json_body=payload,
            headers={"Idempotency-Key": idempotency_key},
            is_write=True,
            max_attempts=1,
        )

    async def create_sandbox_ndr(
        self,
        reason_code: str,
        language: str = "en",
        customer_name: str = "Test Customer",
    ) -> dict[str, Any]:
        return await self.request(
            "POST",
            "/v1/sandbox/ndr",
            json_body={
                "reason_code": reason_code,
                "language": language,
                "customer_name": customer_name,
            },
        )

    async def register_webhook(self, url: str) -> dict[str, Any]:
        return await self.request("POST", "/v1/webhooks", json_body={"url": url})