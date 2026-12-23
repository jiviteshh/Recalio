import pytest

from app.services.sensitive_encryption import (
    SensitiveEncryptionError,
    decrypt_json,
    decrypt_text,
    encrypt_json,
    encrypt_text,
)


def test_sensitive_text_is_authenticated_and_reversible():
    plaintext = "fictional locker password: 902"
    encrypted = encrypt_text(plaintext, purpose="sensitive-memory-content")

    assert encrypted.startswith("enc:v1:")
    assert plaintext not in encrypted
    assert decrypt_text(encrypted, purpose="sensitive-memory-content") == plaintext
    assert encrypt_text(plaintext, purpose="sensitive-memory-content") != encrypted


def test_sensitive_ciphertext_rejects_wrong_purpose_and_tampering():
    encrypted = encrypt_text("test-only secret", purpose="sensitive-memory-content")

    with pytest.raises(SensitiveEncryptionError):
        decrypt_text(encrypted, purpose="memory-version")

    tampered = encrypted[:-2] + ("AA" if encrypted[-2:] != "AA" else "BB")
    with pytest.raises(SensitiveEncryptionError):
        decrypt_text(tampered, purpose="sensitive-memory-content")


def test_sensitive_metadata_roundtrips_as_authenticated_json():
    metadata = {
        "event_date": "2030-03-18",
        "event_timezone": "Asia/Kolkata",
        "event_description": "test-only date description",
    }
    encrypted = encrypt_json(metadata, purpose="sensitive-memory-date-metadata")

    assert "2030-03-18" not in encrypted
    assert decrypt_json(encrypted, purpose="sensitive-memory-date-metadata") == metadata
