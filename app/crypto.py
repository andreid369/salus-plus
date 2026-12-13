"""Criptarea parolelor Salus salvate în baza de date (Fernet = AES-128-CBC + HMAC).

Cheia e derivată din SECRET_KEY (Docker secret), deci baza de date singură nu ajunge pentru a le citi.
Dacă schimbi SECRET_KEY, parolele Salus salvate nu mai pot fi decriptate și trebuie reintroduse.
"""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

_f: Fernet | None = None


def init(secret: str) -> None:
    global _f
    key = base64.urlsafe_b64encode(hashlib.sha256(b"salus-plus/salus-password/v1:" + secret.encode()).digest())
    _f = Fernet(key)


def encrypt(text: str) -> str:
    assert _f is not None
    return _f.encrypt(text.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str | None:
    """None dacă nu se poate decripta (cheie schimbată sau date corupte)."""
    assert _f is not None
    try:
        return _f.decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None
