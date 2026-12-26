# backend/tests/test_auth_unit.py
from app.auth.rbac import (
    ROLE_ADMIN,
    ROLE_BRAND_VIEWER,
    ROLE_CUSTOMER,
    ROLE_OPS_AGENT,
    get_permissions_for_role,
    has_permission,
)
from app.auth.security import (
    generate_session_token,
    hash_password,
    hash_token,
    mask_name_for_viewer,
    verify_password,
)


def test_password_hashing_and_verification():
    pw = "SuperSecret@2026"
    h1 = hash_password(pw)
    h2 = hash_password(pw)
    assert h1 != h2  # unique random salts
    assert h1.startswith("pbkdf2_sha256$")
    assert verify_password(pw, h1) is True
    assert verify_password("WrongPass", h1) is False
    assert verify_password(pw, "corrupted_hash") is False


def test_session_token_generation_and_hashing():
    t1 = generate_session_token()
    t2 = generate_session_token()
    assert t1.startswith("dlv_")
    assert t1 != t2
    assert len(hash_token(t1)) == 64


def test_rbac_privilege_matrix():
    # Admin has full privileges
    assert has_permission(ROLE_ADMIN, "users:manage") is True
    assert has_permission(ROLE_ADMIN, "audit:read") is True
    assert has_permission(ROLE_ADMIN, "ops:manual_write") is True

    # Ops Agent can operate queue & TMS, but cannot manage users or read security audit logs
    assert has_permission(ROLE_OPS_AGENT, "ops:takeover") is True
    assert has_permission(ROLE_OPS_AGENT, "ops:manual_write") is True
    assert has_permission(ROLE_OPS_AGENT, "users:manage") is False
    assert has_permission(ROLE_OPS_AGENT, "audit:read") is False

    # Brand Partner is strictly read-only & cannot view unmasked PII
    assert has_permission(ROLE_BRAND_VIEWER, "ops:read") is True
    assert has_permission(ROLE_BRAND_VIEWER, "ops:metrics") is True
    assert has_permission(ROLE_BRAND_VIEWER, "ops:view_unmasked_pii") is False
    assert has_permission(ROLE_BRAND_VIEWER, "ops:takeover") is False
    assert has_permission(ROLE_BRAND_VIEWER, "ops:manual_write") is False

    # Customer only has WhatsApp self-service access
    assert get_permissions_for_role(ROLE_CUSTOMER) == ["chat:access"]


def test_viewer_name_masking():
    assert mask_name_for_viewer("Rohan Verma") == "R***n V***a"
    assert mask_name_for_viewer("Om") == "O*"
    assert mask_name_for_viewer("") == "Customer"
