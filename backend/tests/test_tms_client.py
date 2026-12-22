# backend/tests/test_tms_client.py
import json
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.database import Base
from app.db.models import Shipment, TimelineEvent
from app.tms.client import RetryConfig, TMSClient, reset_rate_limiters
from app.tms.idempotency import IdempotentTMSWriter


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as session:
        session.add(
            Shipment(
                awb="DLVTEST001",
                reason_code="CUSTOMER_NOT_REACHABLE",
                brand="boAt",
            )
        )
        await session.commit()
        yield session
    await engine.dispose()


@pytest.fixture(autouse=True)
def clear_limiters():
    reset_rate_limiters()


async def test_pagination_and_500_429_retries():
    calls = {"p1": 0, "p2": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test_key"
        page = request.url.params.get("page")
        if page == "1":
            calls["p1"] += 1
            if calls["p1"] == 1:
                return httpx.Response(500, json={"error": "random boom"})
            return httpx.Response(
                200,
                json={"data": [{"awb": "AWB1"}, {"awb": "AWB2"}], "page": 1, "next_page": 2},
            )
        if page == "2":
            calls["p2"] += 1
            if calls["p2"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0.1"}, json={"error": "slow down"})
            return httpx.Response(
                200,
                json={"data": [{"awb": "AWB3"}], "page": 2, "next_page": None},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with TMSClient(
        api_key="test_key",
        transport=transport,
        retry_config=RetryConfig(max_attempts=4, base_delay=0.02, max_delay=0.1, jitter=0.01),
    ) as client:
        rows = await client.fetch_ndrs(status="open", per_page=2)

    assert [r["awb"] for r in rows] == ["AWB1", "AWB2", "AWB3"]
    assert calls["p1"] == 2
    assert calls["p2"] == 2


async def test_dropped_write_response_reconciles_without_double_booking(db_session):
    """
    Simulates the exact grader chaos scenario:
    POST /reattempt commits on the TMS side, then the HTTP response drops (ReadTimeout).
    Our writer MUST reconcile via GET /shipments/{awb} and NEVER send a second POST.
    """
    server_state = {
        "awb": "DLVTEST001",
        "status": "NDR",
        "next_attempt": None,
        "timeline": [],
        "post_count": 0,
        "seen_idem_keys": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/shipments/DLVTEST001/reattempt":
            server_state["post_count"] += 1
            server_state["seen_idem_keys"].append(request.headers.get("Idempotency-Key"))
            body = json.loads(request.content.decode())
            # Server COMMITS the write...
            server_state["status"] = "REATTEMPT_SCHEDULED"
            server_state["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            # ...and then drops the response!
            raise httpx.ReadTimeout("Simulated dropped response after commit")

        if request.method == "GET" and request.url.path == "/v1/shipments/DLVTEST001":
            return httpx.Response(200, json=server_state)

        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with TMSClient(api_key="chaos_key", transport=transport) as client:
        writer = IdempotentTMSWriter(db_session, client, max_write_attempts=4, base_retry_delay=0.02)

        # First call: POST drops response -> GET reconciles -> succeeds with only 1 POST
        res1 = await writer.schedule_reattempt("DLVTEST001", "2026-12-23", "morning")
        assert res1.ok is True
        assert res1.reconciled is True
        assert server_state["post_count"] == 1
        assert server_state["seen_idem_keys"][0].startswith("dlv-reattempt-")

        # Second identical call: deduped locally from WriteOutbox -> STILL only 1 POST
        res2 = await writer.schedule_reattempt("DLVTEST001", "2026-12-23", "morning")
        assert res2.ok is True
        assert res2.deduped_locally is True
        assert server_state["post_count"] == 1

    # Verify timeline captured reconciliation
    events = (
        await db_session.execute(select(TimelineEvent).where(TimelineEvent.awb == "DLVTEST001"))
    ).scalars().all()
    event_types = [e.event_type for e in events]
    assert "tms_write_attempted" in event_types
    assert "tms_write_reconciled" in event_types


async def test_failed_500_before_commit_retries_with_same_idempotency_key(db_session):
    """
    When a 500 happens BEFORE the TMS commits the write, GET shows state unchanged,
    so the writer retries with the EXACT SAME Idempotency-Key and succeeds on attempt 2.
    """
    seen_keys = []
    committed = {"done": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1/shipments/DLVTEST001/opt-out":
            seen_keys.append(request.headers.get("Idempotency-Key"))
            if len(seen_keys) == 1:
                return httpx.Response(500, json={"error": "transient failure before write"})
            committed["done"] = True
            return httpx.Response(200, json={"opted_out": True})

        if request.method == "GET" and request.url.path == "/v1/shipments/DLVTEST001":
            return httpx.Response(200, json={"awb": "DLVTEST001", "opted_out": committed["done"]})

        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with TMSClient(api_key="retry_key", transport=transport) as client:
        writer = IdempotentTMSWriter(db_session, client, max_write_attempts=3, base_retry_delay=0.02)
        res = await writer.record_opt_out("DLVTEST001")

    assert res.ok is True
    assert res.reconciled is False
    assert len(seen_keys) == 2
    assert seen_keys[0] == seen_keys[1]  # Exact same Idempotency-Key on retry!