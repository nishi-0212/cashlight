"""Dependency-free authentication: PBKDF2 password hashing and HMAC-signed bearer tokens."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

ITERATIONS = 310_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2${ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt_b64, dk_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except Exception:
        return False


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _secret() -> bytes:
    key = os.getenv("APP_SECRET", "")
    if not key:
        raise RuntimeError("APP_SECRET is not set. Set a long random string in .env.")
    return key.encode()


def make_token(user_id: str, org_id: str, *, ttl_seconds: int = 7 * 24 * 3600, secret: bytes | None = None) -> str:
    payload = _b64(json.dumps({"u": user_id, "o": org_id, "exp": int(time.time()) + ttl_seconds}).encode())
    sig = _b64(hmac.new(secret or _secret(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def parse_token(token: str, *, secret: bytes | None = None) -> dict:
    try:
        payload, sig = token.split(".")
        expected = _b64(hmac.new(secret or _secret(), payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            raise ValueError("bad signature")
        data = json.loads(_unb64(payload))
        if data["exp"] < time.time():
            raise ValueError("expired")
        return data
    except Exception as e:
        raise PermissionError("Invalid or expired session.") from e
