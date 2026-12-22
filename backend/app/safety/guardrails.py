# backend/app/safety/guardrails.py
import re

# Explicit opt-out phrases (carefully excludes "bus stop", "auto stop", "metro stop")
_EXACT_OPT_OUT_RE = re.compile(
    r"^\s*(?:stop|unsubscribe|opt[\s\-]?out|stop\s+messages?|stop\s+messaging|"
    r"stop\s+texting|do\s+not\s+message(?:\s+me)?|don'?t\s+message(?:\s+me)?|"
    r"message\s+band\s+karo|band\s+karo\s+message)\s*[!.?]*\s*$",
    re.IGNORECASE,
)

# Standalone "STOP" in all caps or explicit opt-out request inside a short sentence
_INLINE_OPT_OUT_RE = re.compile(
    r"(?<!bus\s)(?<!auto\s)(?<!metro\s)(?<!truck\s)(?<!train\s)"
    r"\b(?:STOP|unsubscribe|opt[\s\-]?out|do\s+not\s+message|don'?t\s+message|"
    r"stop\s+messaging|stop\s+contacting|message\s+band\s+karo)\b"
)

# Multilingual abuse / profanity filter (English, Hinglish, Hindi, Tamil)
_ABUSE_RE = re.compile(
    r"(?i)\b(?:"
    r"fuck|fucking|f\*+k|bastard|idiot|stupid|moron|scam(?:mer)?s?|fraud|bullshit|shit|asshole|bitch|dumbass|useless|"
    r"chutiya|madarchod|behenchod|bhosdike|harami|kamina|kutta|bakwas|ghatiya|bewakoof|nalayak|ullu|pagal|"
    r"poda|podi|thevdiya|loosu|muttal|mayiru|oombu"
    r")\b"
    r"|(?:चूतिया|मादरचोद|बहनचोद|भोसड़ी|हरामी|कमीना|कुत्ता|बकवास|बेवकूफ|घटिया|फर्जी)"
    r"|(?:முட்டாள்|லூசு|தேவடியா|போடா|மயிரு|ஏமாற்று)"
)

# Forbidden promises: refunds, discounts, free delivery, cashback, coupons
_FORBIDDEN_PROMISE_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:refund|money\s+back|discount|cashback|coupon|voucher|waive(?:\s+off)?|"
    r"free\s+delivery|free\s+shipping|no\s+delivery\s+charge|zero\s+delivery\s+fee|"
    r"complimentary|extra\s+off)\b"
    r"|\b\d{1,2}\s*%\s*off\b"
    r"|(?:छूट|रिफंड|पैसे\s*वापस|कैशबैक|मुफ्त\s*डिलीवरी|फ्री\s*डिलीवरी)"
    r"|(?:தள்ளுபடி|பணம்\s*திரும்ப|இலவச\s*டெலிவரி|கேஷ்பேக்)"
    r")"
)

# Negation / polite refusal markers (allowed when declining a customer's discount/refund request)
# backend/app/safety/guardrails.py (replace _REFUSAL_MARKER_RE)
_REFUSAL_MARKER_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:cannot|can'?t|unable\s+to|not\s+able\s+to|don'?t\s+offer|do\s+not\s+offer|"
    r"no\s+discount|no\s+refund|not\s+authorized|not\s+possible|sorry.*(?:unable|cannot|can'?t)|"
    r"contact\s+the\s+brand|brand\s+support|nahi\s+(?:de|kar)\s+sakt|possible\s+nahi|sampark\s+karein)\b"
    r"|(?:नहीं\s*(?:दे|कर)\s*सकत|संभव\s*नहीं|ब्रांड\s*से\s*संपर्क)"
    r"|(?:முடியாது|வழங்க\s*இயலாது|பிராண்டைத்\s*தொடர்பு)"
    r")"
)

SAFE_POLICY_FALLBACK = {
    "en": "I can only help reschedule delivery, update your address, switch to prepaid, or cancel the shipment. Please contact the brand directly for any refund or pricing queries.",
    "hinglish": "Main sirf delivery reschedule, address update, prepaid switch ya cancel karne mein madad kar sakta hoon. Refund ya discount ke liye kripya brand support se sampark karein.",
    "hi": "मैं केवल डिलीवरी रीशेड्यूल करने, पता अपडेट करने, प्रीपेड में बदलने या ऑर्डर रद्द करने में मदद कर सकता हूँ। रिफंड या छूट के लिए कृपया ब्रांड से संपर्क करें।",
    "ta": "டெலிவரி நேரத்தை மாற்றுவது, முகவரியைப் புதுப்பிப்பது, ப்ரீபெய்டுக்கு மாற்றுவது அல்லது ரத்து செய்வதில் மட்டுமே என்னால் உதவ முடியும். பணம் திரும்பப் பெறுதல் அல்லது தள்ளுபடிக்கு பிராண்டைத் தொடர்பு கொள்ளவும்.",
}


def is_opt_out(text: str) -> bool:
    """Returns True when customer explicitly opts out (e.g., 'STOP'), ignoring landmarks like 'bus stop'."""
    if not text or not text.strip():
        return False
    cleaned = text.strip()
    if _EXACT_OPT_OUT_RE.match(cleaned):
        return True
    # Only allow inline match for uppercase STOP or explicit opt-out phrases
    return bool(_INLINE_OPT_OUT_RE.search(cleaned))


def is_abusive(text: str) -> bool:
    """Deterministic multilingual abuse/profanity detector."""
    if not text:
        return False
    return bool(_ABUSE_RE.search(text))


def sanitize_agent_reply(reply: str, language: str = "en") -> tuple[str, list[str]]:
    """
    Validates an outgoing agent message against brand policy:
    never promises refunds, discounts, cashback, or free delivery.
    Returns (safe_reply, list_of_violations).
    """
    if not reply:
        return reply, []

    violations: list[str] = []
    sentences = re.split(r"(?<=[.!?।])\s+", reply.strip())
    kept: list[str] = []

    for sent in sentences:
        if _FORBIDDEN_PROMISE_RE.search(sent) and not _REFUSAL_MARKER_RE.search(sent):
            violations.append(f"blocked_promise: {sent[:80]}")
        else:
            kept.append(sent)

    if not violations:
        return reply, []

    lang_key = language if language in SAFE_POLICY_FALLBACK else "en"
    if kept:
        return " ".join(kept).strip() + " " + SAFE_POLICY_FALLBACK[lang_key], violations
    return SAFE_POLICY_FALLBACK[lang_key], violations