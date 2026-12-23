import base64
import binascii
import json
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings

_PREFIX = "enc:v1:"
_AAD_PREFIX = b"recallio:"


class SensitiveEncryptionError(Exception):
    pass


def _encryption_key() -> bytes:
    secret_key = get_settings().secret_key.encode("utf-8")
    return HKDF(
        algorithm=SHA256(),
        length=32,
        salt=b"recallio-sensitive-memory-v1",
        info=b"field-encryption",
    ).derive(secret_key)


def encrypt_text(value: str, *, purpose: str) -> str:
    nonce = os.urandom(12)
    associated_data = _AAD_PREFIX + purpose.encode("utf-8")
    encrypted = AESGCM(_encryption_key()).encrypt(
        nonce,
        value.encode("utf-8"),
        associated_data,
    )
    payload = base64.urlsafe_b64encode(nonce + encrypted).decode("ascii")
    return _PREFIX + payload


def decrypt_text(value: str, *, purpose: str) -> str:
    if not value.startswith(_PREFIX):
        raise SensitiveEncryptionError("Sensitive data is not encrypted with a supported version.")
    try:
        payload = base64.b64decode(value[len(_PREFIX):], altchars=b"-_", validate=True)
        if len(payload) < 12 + 16:
            raise ValueError("Encrypted payload is too short.")
        associated_data = _AAD_PREFIX + purpose.encode("utf-8")
        plaintext = AESGCM(_encryption_key()).decrypt(
            payload[:12],
            payload[12:],
            associated_data,
        )
        return plaintext.decode("utf-8")
    except (InvalidTag, UnicodeDecodeError, ValueError, binascii.Error) as exc:
        raise SensitiveEncryptionError("Sensitive data could not be decrypted.") from exc


def encrypt_json(value: dict[str, Any], *, purpose: str) -> str:
    serialized = json.dumps(value, separators=(",", ":"), sort_keys=True)
    return encrypt_text(serialized, purpose=purpose)


def decrypt_json(value: str, *, purpose: str) -> dict[str, Any]:
    try:
        decoded = json.loads(decrypt_text(value, purpose=purpose))
    except (json.JSONDecodeError, TypeError) as exc:
        raise SensitiveEncryptionError("Sensitive data could not be decrypted.") from exc
    if not isinstance(decoded, dict):
        raise SensitiveEncryptionError("Sensitive data could not be decrypted.")
    return decoded
