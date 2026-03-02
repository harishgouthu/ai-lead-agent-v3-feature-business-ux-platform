import pytest

from app.core.config import Settings


def test_production_rejects_weak_secret_key():
    with pytest.raises(ValueError, match='SECRET_KEY must be a strong random value'):
        Settings(
            environment='production',
            secret_key='change-me',
            admin_password='StrongPassword-123',
        )


def test_production_rejects_default_admin_password():
    with pytest.raises(ValueError, match='ADMIN_PASSWORD must not use a default value'):
        Settings(
            environment='production',
            secret_key='x' * 40,
            admin_password='admin',
        )


def test_non_production_allows_dev_defaults():
    settings = Settings(
        environment='development',
        secret_key='change-me',
        admin_password='change-me',
    )
    assert settings.environment == 'development'
