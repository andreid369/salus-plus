"""Citire configurație din variabile de mediu sau din fișiere (Docker secrets) + hash de parolă (scrypt, doar stdlib)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets


def get(name: str, default: str | None = None, required: bool = False) -> str | None:
    """NAME_FILE=/run/secrets/x are prioritate față de NAME."""
    path = os.environ.get(f"{name}_FILE")
    if path:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    val = os.environ.get(name, default)
    if required and not val:
        raise RuntimeError(f"Lipsește configurația {name} (sau {name}_FILE)")
    return val


_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "scrypt${}${}${}${}${}".format(_N, _R, _P, base64.b64encode(salt).decode(), base64.b64encode(h).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, h = stored.split("$")
        if scheme != "scrypt":
            return False
        calc = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(h))
    except Exception:  # noqa: BLE001
        return False
