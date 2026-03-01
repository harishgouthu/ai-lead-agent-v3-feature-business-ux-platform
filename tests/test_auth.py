from app.core.security import (
    create_access_token,
    create_chat_token,
    decode_token,
    hash_password,
    verify_hmac_signature,
    verify_password,
)


def test_token_roundtrip():
    token = create_access_token('1')
    payload = decode_token(token)
    assert payload['sub'] == '1'
    assert payload['type'] == 'access'
    assert payload.get('jti')


def test_password_hash_supports_long_unicode_without_truncation():
    # historically risky with plain bcrypt because of 72-byte truncation
    password = '🔐' * 100 + 'safe-tail'
    hashed = hash_password(password)
    assert verify_password(password, hashed)
    assert not verify_password(password + 'x', hashed)


def test_verify_hmac_signature_requires_sha256_prefix():
    payload = b'{"hello":"world"}'
    secret = 'top-secret'

    import hashlib
    import hmac

    digest = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    assert verify_hmac_signature(payload, f'sha256={digest}', secret)
    assert not verify_hmac_signature(payload, digest, secret)


def test_chat_token_roundtrip():
    token = create_chat_token('tenant-1', session_external_id='web-1')
    payload = decode_token(token)
    assert payload['sub'] == 'tenant-1'
    assert payload['type'] == 'chat'
    assert payload['sid'] == 'web-1'
