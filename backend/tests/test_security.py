from datetime import datetime, timedelta, timezone
from uuid import uuid4
import jwt
import pytest
from app.core.config import get_settings
from app.services.security import create_access_token, decode_access_token, hash_password, verify_password


def test_password_hashing_and_verification():
    hashed = hash_password("a-long-test-password")
    assert hashed != "a-long-test-password"
    assert verify_password("a-long-test-password", hashed)
    assert not verify_password("wrong-password", hashed)


def test_session_token_round_trip():
    user_id = uuid4()
    assert decode_access_token(create_access_token(user_id)) == user_id


def test_expired_session_tokens_are_rejected():
    token = jwt.encode(
        {"sub": str(uuid4()), "exp": datetime.now(timezone.utc) - timedelta(seconds=1)},
        get_settings().secret_key,
        algorithm="HS256",
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token)
