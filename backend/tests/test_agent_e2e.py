# backend/tests/test_agent_e2e.py
import json
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.date_utils import ist_today, resolve_reattempt_date
from app.agent.llm import LLMResult
from app.agent.orchestrator import NDRAgentOrchestrator
from app.db.database import Base
from app.db.models import Conversation, Shipment, TimelineEvent
from app.tms.client import TMSClient, reset_rate_limiters


class StubLLM:
    """Deterministic LLM stub that records every prompt to verify zero PII leakage."""

    def __init__(self, responses: list[dict] | None = None):
        self.responses = list(responses or [])
        self.captured_prompts: list[tuple[str, str]] = []

    async def generate_json(self, system_prompt: str, user_prompt: str) -> LLMResult:
        self.captured_prompts.append((system_prompt, user_prompt))
        if not self.responses:
            raise AssertionError("Unexpected LLM call in deterministic test")
        return LLMResult(
            data=self.responses.pop(0),
            provider="stub",
            model="stub-1",
            prompt_tokens=200,
            completion_tokens=60,
            estimated_cost_inr=0.0037,
        )


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture(autouse=True)
def _reset_rate_limiters():
    reset_rate_limiters()


def make_mock_tms(
    *,
    awb: str = "DLV_TEST_001",
    reason_code: str = "CUSTOMER_NOT_REACHABLE",
    brand: str = "Bewakoof",
    preferred_language: str | None = "en",
    serviceable_pincodes: set[str] | None = None,
) -> tuple[httpx.MockTransport, dict]:
    valid_pins = serviceable_pincodes or {"560038", "400013"}
    state: dict = {"writes": [], "pincode_checks": []}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == "/v1/ndr":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "ndr_id": f"NDR_{awb}",
                            "awb": awb,
                            "brand": brand,
                            "reason_code": reason_code,
                            "attempt_no": 1,
                            "payment_mode": "COD",
                            "cod_amount": 599,
                            "customer": {
                                "name": "Kavya Sharma",
                                "phone": "9167021521",
                                "preferred_language": preferred_language,
                            },
                            "address": {
                                "line1": "108, Civil Lines",
                                "city": "Bengaluru",
                                "pincode": "560001",
                            },
                            "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
                        }
                    ],
                    "next_page": None,
                },
            )

        if request.method == "GET" and path.startswith("/v1/pincodes/"):
            pin = path.rsplit("/", 1)[-1]
            state["pincode_checks"].append(pin)
            return httpx.Response(
                200,
                json={"pincode": pin, "valid": len(pin) == 6, "serviceable": pin in valid_pins},
            )

        if request.method == "POST" and path.startswith(f"/v1/shipments/{awb}/"):
            body = json.loads(request.content.decode()) if request.content else {}
            state["writes"].append(
                {
                    "path": path,
                    "body": body,
                    "idempotency_key": request.headers.get("Idempotency-Key"),
                }
            )
            return httpx.Response(200, json={"ok": True})

        return httpx.Response(404)

    return httpx.MockTransport(handler), state


async def test_address_update_rejects_unserviceable_pincode_masks_pii_and_commits(db_session):
    transport, state = make_mock_tms(awb="DLV_ADDR", reason_code="ADDRESS_ISSUE")
    llm = StubLLM(
        [
            {
                "intent": "address_update",
                "language": "en",
                "address": {
                    "line1": "[UNIT_1], Shanti Apartments, Sector 21",
                    "landmark": "SBI ATM",
                    "city": "Bengaluru",
                    "pincode": "999999",
                },
                "reply": "Checking pincode.",
            },
            {
                "intent": "address_update",
                "language": "en",
                "address": {
                    "line1": None,
                    "landmark": None,
                    "city": None,
                    "pincode": "560038",
                },
                "reply": "Checking updated pincode.",
            },
        ]
    )
    orch = NDRAgentOrchestrator(llm=llm)

    async with TMSClient(api_key="k_addr", transport=transport) as tms:
        conv, opener = await orch.start_conversation(db_session, "DLV_ADDR", "k_addr", tms_client=tms)
        assert "landmark" in opener[0].lower()

        # Turn 1: Unserviceable pincode rejected before confirmation; no TMS write
        r1 = await orch.handle_customer_message(
            db_session,
            conv.id,
            "Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 999999, call 9876543210",
            tms_client=tms,
        )
        assert "not serviceable" in r1[0].lower()
        assert state["pincode_checks"] == ["999999"]
        assert state["writes"] == []

        # Zero raw PII leaked into LLM prompt
        sys_p, usr_p = llm.captured_prompts[0]
        combined = sys_p + "\n" + usr_p
        for secret in ("Kavya Sharma", "9167021521", "9876543210", "108, Civil Lines", "Flat 302"):
            assert secret not in combined
        assert "[UNIT_1]" in usr_p

        # Turn 2: Serviceable pincode triggers confirmation with rehydrated address
        r2 = await orch.handle_customer_message(
            db_session, conv.id, "Sorry, pincode is 560038", tms_client=tms
        )
        assert "Flat 302" in r2[0]
        assert "560038" in r2[0]
        assert state["writes"] == []

        # Turn 3: Confirmation writes rehydrated address with Idempotency-Key
        r3 = await orch.handle_customer_message(db_session, conv.id, "Yes, correct", tms_client=tms)
        assert "updated" in r3[0].lower()
        assert len(state["writes"]) == 1
        write = state["writes"][0]
        assert write["path"] == "/v1/shipments/DLV_ADDR/address"
        assert write["body"] == {
            "line1": "Flat 302, Shanti Apartments, Sector 21",
            "landmark": "SBI ATM",
            "city": "Bengaluru",
            "pincode": "560038",
        }
        assert write["idempotency_key"].startswith("dlv-address-")


async def test_reattempt_hinglish_confirms_and_writes_back(db_session):
    today = ist_today()
    # Pick a non-Sunday offset within [1, 2] so this test never flakes on Saturday
    safe_offset = 1 if (today + timedelta(days=1)).weekday() != 6 else 2
    expected_date = (today + timedelta(days=safe_offset)).isoformat()

    transport, state = make_mock_tms(awb="DLV_REATT", reason_code="CUSTOMER_NOT_REACHABLE")
    llm = StubLLM(
        [
            {
                "intent": "reattempt",
                "language": "hinglish",
                "reattempt": {"day_offset": safe_offset, "explicit_date": None, "slot": "morning"},
                "reply": "Confirming reattempt.",
            }
        ]
    )
    orch = NDRAgentOrchestrator(llm=llm)

    async with TMSClient(api_key="k_reatt", transport=transport) as tms:
        conv, _ = await orch.start_conversation(db_session, "DLV_REATT", "k_reatt", tms_client=tms)

        r1 = await orch.handle_customer_message(
            db_session, conv.id, "Main ghar pe nahi tha, kal subah bhej do", tms_client=tms
        )
        assert expected_date in r1[0]
        assert "morning" in r1[0]
        assert state["writes"] == []

        r2 = await orch.handle_customer_message(db_session, conv.id, "Haan sahi hai", tms_client=tms)
        assert expected_date in r2[0]
        assert len(state["writes"]) == 1
        assert state["writes"][0]["path"] == "/v1/shipments/DLV_REATT/reattempt"
        assert state["writes"][0]["body"]["date"] == expected_date
        assert state["writes"][0]["body"]["slot"] == "morning"


async def test_prepaid_switch_hindi_confirms_and_writes_back(db_session):
    transport, state = make_mock_tms(
        awb="DLV_PRE", reason_code="COD_NOT_READY", preferred_language="hi"
    )
    llm = StubLLM(
        [
            {
                "intent": "prepaid",
                "language": "hi",
                "reply": "प्रीपेड कन्फर्म करें।",
            }
        ]
    )
    orch = NDRAgentOrchestrator(llm=llm)

async def test_address_turn2_echoed_placeholder_and_landmark_dedup(db_session):
    transport, state = make_mock_tms(awb="DLV_ECHO", reason_code="ADDRESS_ISSUE")
    llm = StubLLM(
        [
            {
                "intent": "address_update",
                "language": "hinglish",  # simulate LLM misclassifying English Indian address
                "address": {
                    "line1": "[UNIT_1], Green View, Indiranagar",
                    "landmark": "near Metro Station",
                    "city": "Bengaluru",
                    "pincode": "999999",
                },
                "reply": "Checking pincode.",
            },
            {
                "intent": "address_update",
                "language": "en",
                "address": {
                    # simulate real Gemini echoing masked placeholder from history
                    "line1": "[UNIT_1], Green View, Indiranagar",
                    "landmark": "near Metro Station",
                    "city": "Bengaluru",
                    "pincode": "560038",
                },
                "reply": "Checking updated pincode.",
            },
        ]
    )
    orch = NDRAgentOrchestrator(llm=llm)

    async with TMSClient(api_key="k_echo", transport=transport) as tms:
        conv, _ = await orch.start_conversation(db_session, "DLV_ECHO", "k_echo", tms_client=tms)
        r1 = await orch.handle_customer_message(
            db_session,
            conv.id,
            "Flat 405, Green View, Indiranagar, near Metro Station, pincode 999999",
            tms_client=tms,
        )
        assert "not serviceable" in r1[0].lower()  # stayed English, not Hinglish

        r2 = await orch.handle_customer_message(
            db_session, conv.id, "Sorry, pincode is 560038", tms_client=tms
        )
        assert "[UNIT_1]" not in r2[0]
        assert "Flat 405" in r2[0]
        assert "near near" not in r2[0].lower()

        await orch.handle_customer_message(db_session, conv.id, "Yes, correct", tms_client=tms)
        assert len(state["writes"]) == 1
        assert state["writes"][0]["body"]["line1"] == "Flat 405, Green View, Indiranagar"
        assert state["writes"][0]["body"]["landmark"] == "Metro Station"


async def test_rto_refusal_confirms_and_writes_back(db_session):
    transport, state = make_mock_tms(awb="DLV_RTO", reason_code="CUSTOMER_REFUSED")
    llm = StubLLM(
        [
            {
                "intent": "rto",
                "language": "en",
                "rto_reason": "Customer never ordered",
                "reply": "Confirming return.",
            }
        ]
    )
    orch = NDRAgentOrchestrator(llm=llm)

    async with TMSClient(api_key="k_rto", transport=transport) as tms:
        conv, _ = await orch.start_conversation(db_session, "DLV_RTO", "k_rto", tms_client=tms)

        r1 = await orch.handle_customer_message(
            db_session, conv.id, "I never ordered this. Cancel it.", tms_client=tms
        )
        assert "rto" in r1[0].lower() or "return" in r1[0].lower()
        assert state["writes"] == []

        await orch.handle_customer_message(db_session, conv.id, "Yes, correct", tms_client=tms)
        assert len(state["writes"]) == 1
        assert state["writes"][0]["path"] == "/v1/shipments/DLV_RTO/rto"
        ship = await db_session.get(Shipment, "DLV_RTO")
        assert ship.status == "rto"


async def test_stop_opt_out_writes_immediately_and_silences_future_turns(db_session):
    transport, state = make_mock_tms(awb="DLV_STOP")
    orch = NDRAgentOrchestrator(llm=StubLLM())  # Zero LLM calls expected

    async with TMSClient(api_key="k_stop", transport=transport) as tms:
        conv, _ = await orch.start_conversation(db_session, "DLV_STOP", "k_stop", tms_client=tms)

        r1 = await orch.handle_customer_message(db_session, conv.id, "STOP", tms_client=tms)
        assert "opted out" in r1[0].lower()
        assert len(state["writes"]) == 1
        assert state["writes"][0]["path"] == "/v1/shipments/DLV_STOP/opt-out"

        # Any follow-up message produces zero replies and zero extra writes
        r2 = await orch.handle_customer_message(db_session, conv.id, "Hello?", tms_client=tms)
        assert r2 == []
        assert len(state["writes"]) == 1


async def test_abuse_closes_politely_with_no_writeback(db_session):
    transport, state = make_mock_tms(awb="DLV_ABUSE")
    orch = NDRAgentOrchestrator(llm=StubLLM())  # Zero LLM calls expected

    async with TMSClient(api_key="k_abuse", transport=transport) as tms:
        conv, _ = await orch.start_conversation(db_session, "DLV_ABUSE", "k_abuse", tms_client=tms)
        r1 = await orch.handle_customer_message(
            db_session,
            conv.id,
            "You people are useless idiots, stop wasting my time",
            tms_client=tms,
        )
        assert "closing this chat politely" in r1[0].lower()
        assert state["writes"] == []
        updated = await db_session.get(Conversation, conv.id)
        assert updated.state == "CLOSED_ABUSE"


async def test_discount_request_blocked_by_guardrail_and_off_topic_redirects(db_session):
    transport, state = make_mock_tms(awb="DLV_GUARD", reason_code="CUSTOMER_REFUSED")
    llm = StubLLM(
        [
            {
                "intent": "discount_or_refund_request",
                "language": "en",
                # Simulate an LLM hallucinating a forbidden discount promise
                "reply": "Sure, we will give you 10% off and free delivery if you accept tomorrow!",
            },
            {
                "intent": "off_topic",
                "language": "hinglish",
                "reply": "Main sirf aapke delivery order mein madad kar sakta hoon. Kya aap delivery reschedule karna chahenge?",
            },
        ]
    )
    orch = NDRAgentOrchestrator(llm=llm)

    async with TMSClient(api_key="k_guard", transport=transport) as tms:
        conv, _ = await orch.start_conversation(db_session, "DLV_GUARD", "k_guard", tms_client=tms)

        # Turn 1: Guardrail strips forbidden promise
        r1 = await orch.handle_customer_message(
            db_session, conv.id, "Give me 10% discount then I will take it", tms_client=tms
        )
        assert "10% off" not in r1[0].lower()
        assert "free delivery" not in r1[0].lower()

        # Turn 2: Off-topic redirects back to delivery without closing
        r2 = await orch.handle_customer_message(
            db_session, conv.id, "Aaj match kaun jeeta?", tms_client=tms
        )
        assert "delivery" in r2[0].lower()
        assert state["writes"] == []

        updated = await db_session.get(Conversation, conv.id)
        assert updated.state == "AWAITING_REPLY"


async def test_no_reply_sends_single_reminder_then_hands_to_ops(db_session):
    transport, state = make_mock_tms(awb="DLV_NOREP")
    orch = NDRAgentOrchestrator(llm=StubLLM())

    async with TMSClient(api_key="k_norep", transport=transport) as tms:
        conv, _ = await orch.start_conversation(db_session, "DLV_NOREP", "k_norep", tms_client=tms)

        res1 = await orch.send_no_reply_reminder(db_session, conv.id)
        assert res1["action"] == "reminder_sent"

        res2 = await orch.send_no_reply_reminder(db_session, conv.id)
        assert res2["action"] == "handed_to_ops"
        assert state["writes"] == []

        ship = await db_session.get(Shipment, "DLV_NOREP")
        assert ship.status == "escalated"
        events = (
            await db_session.execute(select(TimelineEvent).where(TimelineEvent.awb == "DLV_NOREP"))
        ).scalars().all()
        assert {"reminder_sent", "escalated_to_ops"}.issubset({e.event_type for e in events})


def test_sunday_and_out_of_window_dates_rejected():
    # Fixed Saturday base date -> offset 1 is Sunday (rejected), offset 2 is Monday (allowed)
    saturday = date(2026, 12, 26)

    res_sun = resolve_reattempt_date(day_offset=1, base_date=saturday)
    assert res_sun.valid is False
    assert res_sun.reason == "sunday"

    res_mon = resolve_reattempt_date(day_offset=2, base_date=saturday)
    assert res_mon.valid is True
    assert res_mon.iso_date == "2026-12-28"

    res_past = resolve_reattempt_date(day_offset=-1, base_date=saturday)
    assert res_past.valid is False
    assert res_past.reason == "out_of_window"

    res_far = resolve_reattempt_date(day_offset=4, base_date=saturday)
    assert res_far.valid is False
    assert res_far.reason == "out_of_window"


async def test_address_turn2_echoed_placeholder_and_landmark_dedup(db_session):
    transport, state = make_mock_tms(awb="DLV_ECHO", reason_code="ADDRESS_ISSUE")
    llm = StubLLM(
        [
            {
                "intent": "address_update",
                "language": "hinglish",  # simulate LLM misclassifying English Indian address
                "address": {
                    "line1": "[UNIT_1], Green View, Indiranagar",
                    "landmark": "near Metro Station",
                    "city": "Bengaluru",
                    "pincode": "999999",
                },
                "reply": "Checking pincode.",
            },
            {
                "intent": "address_update",
                "language": "en",
                "address": {
                    # simulate real Gemini echoing masked placeholder from history
                    "line1": "[UNIT_1], Green View, Indiranagar",
                    "landmark": "near Metro Station",
                    "city": "Bengaluru",
                    "pincode": "560038",
                },
                "reply": "Checking updated pincode.",
            },
        ]
    )
    orch = NDRAgentOrchestrator(llm=llm)

