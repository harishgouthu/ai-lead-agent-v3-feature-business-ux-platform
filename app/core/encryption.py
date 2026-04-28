from cryptography.fernet import Fernet
from app.core.config import get_settings


def _get_cipher() -> Fernet:
    """
    Returns Fernet cipher instance using app encryption key.
    """

    settings = get_settings()

    if not settings.encryption_key:
        raise ValueError("ENCRYPTION_KEY is not configured")

    return Fernet(settings.encryption_key.encode())


def encrypt_token(raw_token: str) -> str:
    """
    Encrypt raw WhatsApp access token before storing in DB.
    """

    if not raw_token:
        raise ValueError("Token cannot be empty")

    cipher = _get_cipher()

    encrypted = cipher.encrypt(
        raw_token.encode()
    )

    return encrypted.decode()


def decrypt_token(encrypted_token: str) -> str:
    """
    Decrypt stored WhatsApp access token before API usage.
    """

    if not encrypted_token:
        raise ValueError("Encrypted token cannot be empty")

    cipher = _get_cipher()

    decrypted = cipher.decrypt(
        encrypted_token.encode()
    )

    return decrypted.decode()