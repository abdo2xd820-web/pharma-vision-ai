"""Password hashing, session tokens, signed URLs. Standard library only."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time

ROLES = ("admin", "pharmacist", "doctor", "patient", "viewer")
# RBAC permission matrix (Phase 2.0).
PERMISSIONS = {
    "admin": {"upload", "review", "read_own", "read_all", "delete", "mask", "audit"},
    "pharmacist": {"upload", "review", "read_own", "delete", "mask"},
    "doctor": {"read_own"},
    "patient": {"read_own"},
    "viewer": {"read_own"},
}


def can(role: str, permission: str) -> bool:
    return permission in PERMISSIONS.get(role, set())


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240_000)
    return "pbkdf2_sha256$240000$%s$%s" % (
        base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        _, iterations, salt_b64, digest_b64 = stored.split("$")
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), base64.b64decode(salt_b64), int(iterations))
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except Exception:
        return False


def new_session_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, hashlib.sha256(token.encode()).hexdigest()


def sign_image_url(secret: str, image_id: str, ttl_seconds: int, now: int | None = None,
                   purpose: str = "masked", actor_id: str = "") -> str:
    """Signed URL bound to purpose (masked|original) and the actual actor.

    The signature covers actor_id, so audit can attribute access to the
    authenticated user the URL was issued to — never anonymous, never
    silently the prescription owner.
    """
    exp = int(now if now is not None else time.time()) + ttl_seconds
    msg = f"{image_id}.{exp}.{purpose}.{actor_id}".encode()
    sig = hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()
    return (f"/api/v1/images/{image_id}?exp={exp}&purpose={purpose}"
            f"&actor={actor_id}&sig={sig}")


def verify_image_signature(secret: str, image_id: str, exp: str, sig: str,
                           now: int | None = None, purpose: str = "masked",
                           actor_id: str = "") -> bool:
    if purpose not in ("masked", "original") or not actor_id:
        return False
    try:
        exp_int = int(exp)
    except (TypeError, ValueError):
        return False
    if exp_int < int(now if now is not None else time.time()):
        return False
    expected = hmac.new(secret.encode(),
                        f"{image_id}.{exp_int}.{purpose}.{actor_id}".encode(),
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig or "")
