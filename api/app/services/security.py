"""Passwords, PINs, signed tokens, client IPs."""
import secrets
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from ..config import get_settings

_ph = PasswordHasher()


def hash_secret(raw: str) -> str:
    return _ph.hash(raw)


def verify_secret(hashed: str, raw: str) -> bool:
    try:
        return _ph.verify(hashed, raw)
    except (VerificationError, InvalidHashError):
        return False


def new_guest_token() -> str:
    return secrets.token_urlsafe(32)  # 256 bits, 43 characters


def _ser(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt=salt)


def sign(salt: str, payload) -> str:
    return _ser(salt).dumps(payload)


def unsign(salt: str, token: str, max_age: int):
    try:
        return _ser(salt).loads(token, max_age=max_age)
    except BadSignature:
        return None


# admin session cookie
ADMIN_COOKIE = "ef_session"
ADMIN_MAX_AGE = 30 * 24 * 3600


def admin_session(user_id: uuid.UUID) -> str:
    return sign("admin", str(user_id))


def guest_session(event_id: uuid.UUID) -> str:
    return sign("guest", str(event_id))


def check_guest_session(token: str | None, event_id: uuid.UUID) -> bool:
    if not token:
        return False
    return unsign("guest", token, get_settings().guest_session_seconds) == str(event_id)


def download_token(event_id: uuid.UUID, photo_ids: list[uuid.UUID]) -> str:
    return sign("dl", {"e": str(event_id), "p": [str(p) for p in photo_ids]})


def check_download_token(token: str, event_id: uuid.UUID) -> list[uuid.UUID] | None:
    data = unsign("dl", token, get_settings().download_ttl_seconds)
    if not data or data.get("e") != str(event_id):
        return None
    return [uuid.UUID(p) for p in data["p"]]


def client_ip(request: Request) -> str:
    s = get_settings()
    if s.proxy_secret:
        given = request.headers.get("x-ef-proxy-secret", "")
        if secrets.compare_digest(given.encode(), s.proxy_secret.encode()):
            ip = request.headers.get("x-ef-client-ip")
            if ip:
                return ip
        return request.client.host if request.client else "unknown"
    if s.trust_proxy:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
