# backend/tests/test_ops_and_chat.py
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.database import Base, get_db
from app.db.models import Conversation, Message, Shipment
from app.main import app


@pytest.fixture
async def api_client():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    async with session_factory() as seed:
        seed.add(
            Shipment(
                awb="DLVOPS001",
                brand="Wakefit",
                reason_code="CUSTOMER_NOT_REACHABLE",
                customer_name="Rohan Verma",
                customer_phone="9876543210",
                address_city="Mumbai",
                address_pincode="400013",
                cod_amount=499,
                status="contacted",
            )
        )
        seed.add(
            Conversation(
                id="conv_ops_1",
                awb="DLVOPS001",
                language="hinglish",
                state="AWAITING_REPLY",
                estimated_cost_inr=0.05,
            )
        )
        seed.add(
            Message(
                conversation_id="conv_ops_1",
                sender="agent",
                text="Hi Rohan, please pick a slot.",
                masked_text="Hi [CUSTOMER_NAME], please pick a slot.",
            )
        )
        await seed.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()
    await engine.dispose()


async def test_ops_list_masks_phone_and_metrics_compute(api_client):
    res = await api_client.get("/api/ops/shipments")
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 1
    assert body["items"][0]["customer_phone_masked"] == "******3210"
    assert "9876543210" not in str(body)

    m = await api_client.get("/api/ops/metrics")
    assert m.status_code == 200
    metrics = m.json()
    assert metrics["total_shipments"] == 1
    assert metrics["contacted"] == 1


async def test_human_takeover_and_reply_silences_bot(api_client):
    r1 = await api_client.post(
        "/api/ops/conversations/conv_ops_1/takeover",
        json={"enabled": True, "agent_name": "Fatima"},
    )
    assert r1.status_code == 200
    assert r1.json()["human_takeover"] is True

    # Ops agent sends human reply
    r2 = await api_client.post(
        "/api/ops/conversations/conv_ops_1/human-reply",
        json={"text": "Hi, Fatima here from Dellivery desk!", "agent_name": "Fatima"},
    )
    assert r2.status_code == 200
    assert r2.json()["sender"] == "human"

    # Customer replies while under human takeover -> bot MUST stay silent
    r3 = await api_client.post(
        "/api/chat/conv_ops_1/messages",
        json={"text": "Thanks Fatima, call me at 5pm"},
    )
    assert r3.status_code == 200
    assert r3.json()["replies"] == []

    # Shipment detail includes messages and timeline
    det = await api_client.get("/api/ops/shipments/DLVOPS001")
    assert det.status_code == 200
    detail = det.json()
    assert len(detail["messages"]) == 3
    assert any(t["event_type"] == "human_takeover" for t in detail["timeline"])