"""Signing and RC4 helpers for the Xiaomi cloud API.

Adapted from PiotrMachowski/Home-Assistant-custom-components-Xiaomi-Cloud-Map-Extractor
(MIT licence). RC4 is implemented in pure Python so the integration needs no
pycryptodome; the payloads are small (a few kB).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import random


def _rc4_stream(key: bytes):
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 0xFF
        s[i], s[j] = s[j], s[i]
    i = j = 0
    while True:
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        yield s[(s[i] + s[j]) & 0xFF]


def rc4(key: bytes, data: bytes) -> bytes:
    """RC4 with the first 1024 bytes of keystream dropped (as Xiaomi does)."""
    ks = _rc4_stream(key)
    for _ in range(1024):
        next(ks)
    return bytes(b ^ next(ks) for b in data)


def encrypt_rc4(password: str, payload: str) -> str:
    return base64.b64encode(rc4(base64.b64decode(password), payload.encode())).decode()


def decrypt_rc4(password: str, payload: str) -> bytes:
    return rc4(base64.b64decode(password), base64.b64decode(payload))


def random_text(chr_from: int, chr_to: int, length: int) -> str:
    return "".join(chr(random.randint(chr_from, chr_to)) for _ in range(length))


def generate_nonce(millis: int) -> str:
    nonce_bytes = os.urandom(8) + (int(millis / 60000)).to_bytes(4, byteorder="big")
    return base64.b64encode(nonce_bytes).decode()


def generate_agent() -> str:
    agent_id = random_text(65, 69, 13)
    prefix = random_text(97, 122, 18)
    return f"{prefix}-{agent_id} APP/com.xiaomi.mihome APPV/10.5.201"


def generate_device_id() -> str:
    return random_text(97, 122, 6)


def signed_nonce(ssecurity: str, nonce: str) -> str:
    digest = hashlib.sha256(base64.b64decode(ssecurity) + base64.b64decode(nonce)).digest()
    return base64.b64encode(digest).decode()


def generate_enc_signature(url: str, method: str, s_nonce: str, params: dict[str, str]) -> str:
    parts = [str(method).upper(), url.split("com")[1].replace("/app/", "/")]
    parts += [f"{k}={v}" for k, v in params.items()]
    parts.append(s_nonce)
    return base64.b64encode(hashlib.sha1("&".join(parts).encode("utf-8")).digest()).decode()


def generate_enc_params(
    url: str, method: str, s_nonce: str, nonce: str, params: dict[str, str], ssecurity: str
) -> dict[str, str]:
    params = dict(params)
    params["rc4_hash__"] = generate_enc_signature(url, method, s_nonce, params)
    for k, v in params.items():
        params[k] = encrypt_rc4(s_nonce, v)
    params.update(
        {
            "signature": generate_enc_signature(url, method, s_nonce, params),
            "ssecurity": ssecurity,
            "_nonce": nonce,
        }
    )
    return params


def hmac_signature(url: str, s_nonce: str, nonce: str, params: dict[str, str]) -> str:
    parts = [url.split("com")[1], s_nonce, nonce] + [f"{k}={v}" for k, v in params.items()]
    sig = hmac.new(base64.b64decode(s_nonce), msg="&".join(parts).encode(), digestmod=hashlib.sha256)
    return base64.b64encode(sig.digest()).decode()


def to_json(text: str):
    return json.loads(text.replace("&&&START&&&", ""))
