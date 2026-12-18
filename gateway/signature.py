"""Webhook signature verification: HMAC-SHA256 over '{timestamp}.{body}' with a replay window."""
from __future__ import annotations

import hashlib
import hmac


def sign(secret: bytes, timestamp: int, body: bytes) -> str:
    return hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def verify(secret: bytes, timestamp: int, body: bytes, signature: str, now: int, tolerance: int = 300) -> bool:
    if abs(now - timestamp) > tolerance:
        return False                                      # replay or clock skew
    return hmac.compare_digest(sign(secret, timestamp, body), signature)
