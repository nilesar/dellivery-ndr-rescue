# backend/app/safety/pii_masker.py
import re
from dataclasses import dataclass, field

# Indian 10-digit mobile numbers (optional +91/91, optional space/hyphen)
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+?91[\s\-]?)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)"
)
_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"
)
# House / Flat / Door / Plot / Floor / Shop identifiers (reversible so address parsing still works)
_UNIT_RE = re.compile(
    r"(?i)\b(?:flat|house|h\.?\s*no\.?|door|d\.?\s*no\.?|plot|apt|apartment|room|shop|building|bldg)"
    r"\s*(?:no\.?|number|#)?\s*[:\-]?\s*[A-Za-z0-9/\-]+\b"
    r"|(?<!\w)#\d+[A-Za-z]?(?!\w)"
    r"|\b\d{1,4}[A-Za-z]?/\d{1,4}[A-Za-z]?\b"
)


@dataclass
class PIIMasker:
    """
    Deterministic, reversible PII tokenizer for a single conversation session.
    Ensures raw customer names, phone numbers, emails, and house/street identifiers
    never leave the server to external LLM APIs or application logs.
    """

    customer_name: str = ""
    customer_phone: str = ""
    existing_address: str = ""
    token_to_raw: dict[str, str] = field(default_factory=dict)
    raw_to_token: dict[str, str] = field(default_factory=dict)
    _counters: dict[str, int] = field(default_factory=lambda: {"PHONE": 0, "EMAIL": 0, "UNIT": 0})

    def __post_init__(self) -> None:
        if self.customer_name and self.customer_name.strip():
            self._register_fixed("[CUSTOMER_NAME]", self.customer_name.strip())
        if self.customer_phone and self.customer_phone.strip():
            digits = re.sub(r"\D", "", self.customer_phone)
            self._register_fixed("[CUSTOMER_PHONE]", self.customer_phone.strip())
            if len(digits) >= 10:
                self.raw_to_token[digits[-10:]] = "[CUSTOMER_PHONE]"
        if self.existing_address and self.existing_address.strip():
            self._register_fixed("[EXISTING_ADDRESS]", self.existing_address.strip())

    def _register_fixed(self, token: str, raw: str) -> None:
        self.token_to_raw[token] = raw
        self.raw_to_token[raw] = token

    def _get_or_create_token(self, prefix: str, raw: str) -> str:
        norm = raw.strip()
        if norm in self.raw_to_token:
            return self.raw_to_token[norm]
        self._counters[prefix] += 1
        token = f"[{prefix}_{self._counters[prefix]}]"
        self.token_to_raw[token] = norm
        self.raw_to_token[norm] = token
        return token

    def mask_text(self, text: str) -> str:
        """Mask known shipment PII + detected phone/email/unit identifiers before LLM or logs."""
        if not text:
            return text

        masked = text

        # 1. Replace known shipment PII (longest first to avoid partial collisions)
        known_raws = [
            r for r in (self.existing_address, self.customer_name, self.customer_phone)
            if r and len(r.strip()) >= 3
        ]
        for raw in sorted(known_raws, key=len, reverse=True):
            token = self.raw_to_token.get(raw.strip())
            if token:
                masked = re.sub(re.escape(raw.strip()), token, masked, flags=re.IGNORECASE)

        # 2. Mask phone numbers (will NOT match 6-digit Indian pincodes)
        masked = _PHONE_RE.sub(
            lambda m: self._get_or_create_token("PHONE", m.group(0)),
            masked,
        )

        # 3. Mask email addresses
        masked = _EMAIL_RE.sub(
            lambda m: self._get_or_create_token("EMAIL", m.group(0)),
            masked,
        )

        # 4. Mask house/flat/door/plot numbers while keeping street/landmark/pincode intact
        masked = _UNIT_RE.sub(
            lambda m: self._get_or_create_token("UNIT", m.group(0)),
            masked,
        )

        return masked

    def rehydrate_text(self, text: str) -> str:
        """Restore placeholders locally for customer display or TMS write-back."""
        if not text:
            return text
        restored = text
        for token, raw in self.token_to_raw.items():
            restored = restored.replace(token, raw)
        return restored

    def rehydrate_dict(self, data: dict) -> dict:
        """Recursively rehydrate string values in a structured payload before TMS write-back."""
        result = {}
        for k, v in data.items():
            if isinstance(v, str):
                result[k] = self.rehydrate_text(v)
            elif isinstance(v, dict):
                result[k] = self.rehydrate_dict(v)
            elif isinstance(v, list):
                result[k] = [self.rehydrate_text(x) if isinstance(x, str) else x for x in v]
            else:
                result[k] = v
        return result


def mask_log_string(text: str, pii_values: list[str] | None = None) -> str:
    """Stateless helper to scrub PII before writing to application logs or timeline details."""
    masker = PIIMasker()
    out = text
    for val in sorted([v.strip() for v in (pii_values or []) if v and len(v.strip()) >= 3], key=len, reverse=True):
        out = re.sub(re.escape(val), "[REDACTED]", out, flags=re.IGNORECASE)
    return masker.mask_text(out)