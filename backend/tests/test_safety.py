# backend/tests/test_safety.py
from app.safety.pii_masker import PIIMasker, mask_log_string
from app.safety.guardrails import is_opt_out, is_abusive, sanitize_agent_reply


def test_pii_masker_redacts_known_and_detected_pii_preserving_pincode():
    masker = PIIMasker(
        customer_name="Kavya Sharma",
        customer_phone="9167021521",
        existing_address="108, Civil Lines",
    )
    raw = (
        "Hi I am Kavya Sharma, call me on +91 98765 43210. "
        "My old address 108, Civil Lines is wrong. "
        "New address is Flat 302, Shanti Apartments, near SBI ATM, pincode 560038."
    )
    masked = masker.mask_text(raw)

    assert "Kavya Sharma" not in masked
    assert "98765" not in masked
    assert "108, Civil Lines" not in masked
    assert "Flat 302" not in masked
    # Pincode and landmark must remain intact for LLM parsing & serviceability check
    assert "560038" in masked
    assert "SBI ATM" in masked

    # Rehydration restores original values locally
    restored = masker.rehydrate_text(masked)
    assert restored == raw


def test_mask_log_string_scrubs_phone_and_unit():
    log = mask_log_string(
        "Customer phone 9167021521 updated Flat 302, Sector 21",
        pii_values=["Kavya Sharma"],
    )
    assert "9167021521" not in log
    assert "Flat 302" not in log


def test_opt_out_detection_no_false_positives_on_landmarks():
    assert is_opt_out("STOP") is True
    assert is_opt_out("stop!") is True
    assert is_opt_out("Please STOP messaging me") is True
    assert is_opt_out("unsubscribe") is True
    assert is_opt_out("message band karo") is True

    # Landmarks containing "stop" must NOT trigger opt-out
    assert is_opt_out("Near bus stop, Sector 21, pincode 560038") is False
    assert is_opt_out("Auto stop ke paas deliver kar do") is False
    assert is_opt_out("Please deliver tomorrow morning") is False


def test_abuse_detection_multilingual():
    assert is_abusive("You idiots are total scammers!") is True
    assert is_abusive("Bakwas service hai, chutiya bana rahe ho") is True
    assert is_abusive("முட்டாள் வேலை செய்யாதீங்க") is True
    assert is_abusive("Please deliver tomorrow evening") is False


def test_guardrails_block_promises_but_allow_polite_refusal():
    bad = "Sorry for the delay! We can give you 10% off and free delivery if you accept tomorrow."
    safe, violations = sanitize_agent_reply(bad, language="en")
    assert len(violations) >= 1
    assert "10% off" not in safe
    assert "free delivery" not in safe

    ok = "Sorry, I cannot offer a discount, but I can reschedule delivery for tomorrow morning."
    unchanged, v2 = sanitize_agent_reply(ok, language="en")
    assert v2 == []
    assert unchanged == ok