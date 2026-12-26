# backend/tests/test_ops_and_chat.py
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.seed import seed_default_users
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
        await seed_default_users(seed)
        seed.add(
            Shipment(
                awb="DLVOPS001",
                brand="Wakefit",
                reason_code="CUSTOMER_NOT_REACHABLE",
                customer_name="Rohan Verma",
                customer_phone="9876543210",
                address_line1="Flat 402, Lotus Towers",
                address_city="Mumbai",
                address_pincode="400013",
                cod_amount=499,
                status="contacted",
            )
        )
        seed.add(
            Shipment(
                awb="DLVBOAT002",
                brand="boAt",
                reason_code="ADDRESS_ISSUE",
                customer_name="Sneha Kulkarni",
                customer_phone="9811223344",
                address_line1="12 MG Road",
                address_city="Pune",
                address_pincode="411001",
                cod_amount=1299,
                status="open",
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


async def _login_headers(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    res = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    token = res.json()["token"]
    return {"Authorization": f"Bearer {token}"}


async def test_ops_list_masks_phone_and_metrics_compute(api_client):
    # Unauthenticated access is blocked
    unauth = await api_client.get("/api/ops/shipments")
    assert unauth.status_code == 401

    headers = await _login_headers(api_client, "ops@dellivery.in", "Ops@123")
    res = await api_client.get("/api/ops/shipments", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 2
    wakefit_row = next(i for i in body["items"] if i["awb"] == "DLVOPS001")
    assert wakefit_row["customer_phone_masked"] == "******3210"
    assert "9876543210" not in str(body)

    m = await api_client.get("/api/ops/metrics", headers=headers)
    assert m.status_code == 200
    metrics = m.json()
    assert metrics["total_shipments"] == 2
    assert metrics["contacted"] == 1


async def test_human_takeover_and_reply_silences_bot(api_client):
    ops_headers = await _login_headers(api_client, "ops@dellivery.in", "Ops@123")
    cust_headers = await _login_headers(api_client, "customer@dellivery.in", "Customer@123")

    r1 = await api_client.post(
        "/api/ops/conversations/conv_ops_1/takeover",
        json={"enabled": True, "agent_name": "Fatima"},
        headers=ops_headers,
    )
    assert r1.status_code == 200
    assert r1.json()["human_takeover"] is True

    # Ops agent sends human reply
    r2 = await api_client.post(
        "/api/ops/conversations/conv_ops_1/human-reply",
        json={"text": "Hi, Fatima here from Dellivery desk!", "agent_name": "Fatima"},
        headers=ops_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["sender"] == "human"

    # Customer replies while under human takeover -> bot MUST stay silent
    r3 = await api_client.post(
        "/api/chat/conv_ops_1/messages",
        json={"text": "Thanks Fatima, call me at 5pm"},
        headers=cust_headers,
    )
    assert r3.status_code == 200
    assert r3.json()["replies"] == []

    # Shipment detail includes messages and timeline
    det = await api_client.get("/api/ops/shipments/DLVOPS001", headers=ops_headers)
    assert det.status_code == 200
    detail = det.json()
    assert len(detail["messages"]) == 3
    assert any(t["event_type"] == "human_takeover" for t in detail["timeline"])


async def test_rbac_brand_scope_pii_redaction_and_admin_controls(api_client):
    # 1. Brand Partner (Wakefit) is scoped strictly to Wakefit & PII redacted
    brand_headers = await _login_headers(api_client, "wakefit@dellivery.in", "Brand@123")
    q = await api_client.get("/api/ops/shipments", headers=brand_headers)
    assert q.status_code == 200
    assert q.json()["count"] == 1
    assert q.json()["items"][0]["awb"] == "DLVOPS001"
    assert q.json()["items"][0]["customer_name"] != "Rohan Verma"

    # Cross-brand access denied
    other = await api_client.get("/api/ops/shipments/DLVBOAT002", headers=brand_headers)
    assert other.status_code == 403

    # Detail transcript & address redacted for read-only brand partner
    det = await api_client.get("/api/ops/shipments/DLVOPS001", headers=brand_headers)
    assert det.status_code == 200
    d_body = det.json()
    assert d_body["pii_redacted"] is True
    assert "Flat 402" not in d_body["shipment"]["address"]["line1"]
    assert "Rohan" not in d_body["messages"][0]["text"]

    # Brand Partner cannot takeover or manage users
    deny_takeover = await api_client.post(
        "/api/ops/conversations/conv_ops_1/takeover",
        json={"enabled": True},
        headers=brand_headers,
    )
    assert deny_takeover.status_code == 403

    # 2. Customer cannot access Ops console, but can list chat shipments
    cust_headers = await _login_headers(api_client, "customer@dellivery.in", "Customer@123")
    assert (await api_client.get("/api/ops/shipments", headers=cust_headers)).status_code == 403
    assert (await api_client.get("/api/ops/metrics", headers=cust_headers)).status_code == 403
    avail = await api_client.get("/api/chat/shipments/available", headers=cust_headers)
    assert avail.status_code == 200
    assert avail.json()["count"] == 2

    # 3. Self-registration creates a least-privilege customer account
    reg = await api_client.post(
        "/api/auth/register",
        json={"full_name": "New Shopper", "email": "shopper@example.com", "password": "Password1"},
    )
    assert reg.status_code == 201
    assert reg.json()["user"]["role"] == "customer"

    # 4. Admin can create, deactivate (revoking session), and read audit logs
    admin_headers = await _login_headers(api_client, "admin@dellivery.in", "Admin@123")
    created = await api_client.post(
        "/api/auth/users",
        json={
            "full_name": "Temp Ops",
            "email": "temp.ops@dellivery.in",
            "password": "TempUser123",
            "role": "ops_agent",
        },
        headers=admin_headers,
    )
    assert created.status_code == 201
    temp_id = created.json()["user"]["id"]

    temp_headers = await _login_headers(api_client, "temp.ops@dellivery.in", "TempUser123")
    assert (await api_client.get("/api/auth/me", headers=temp_headers)).status_code == 200

    # Deactivating immediately revokes active sessions
    deact = await api_client.patch(
        f"/api/auth/users/{temp_id}",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert deact.status_code == 200
    assert (await api_client.get("/api/auth/me", headers=temp_headers)).status_code == 401

    # Audit log captures privileged events
    audit = await api_client.get("/api/auth/audit-logs", headers=admin_headers)
    assert audit.status_code == 200
    actions = {row["action"] for row in audit.json()["items"]}
    assert {"login_success", "user_created", "user_updated"}.issubset(actions)

    # Health check stays public
    assert (await api_client.get("/health")).status_code == 200
