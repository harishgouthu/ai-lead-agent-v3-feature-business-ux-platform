from app.core.security import create_access_token, decode_token


def test_token_roundtrip():
    token = create_access_token('1')
    payload = decode_token(token)
    assert payload['sub'] == '1'
