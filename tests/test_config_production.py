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


def test_production_rejects_sqlite_database_url():
    with pytest.raises(ValueError, match='DATABASE_URL must use a production-grade database engine'):
        Settings(
            environment='production',
            secret_key='x' * 40,
            admin_password='StrongPassword-123',
            database_url='sqlite+aiosqlite:///./data/dev.db',
            cors_allowed_origins=['https://app.example.com'],
            trusted_hosts=['api.example.com'],
        )


def test_production_rejects_insecure_cors_origin():
    with pytest.raises(ValueError, match='CORS_ALLOWED_ORIGINS must not contain localhost or non-HTTPS origins'):
        Settings(
            environment='production',
            secret_key='x' * 40,
            admin_password='StrongPassword-123',
            database_url='postgresql+asyncpg://user:pass@db:5432/app',
            cors_allowed_origins=['http://example.com'],
            trusted_hosts=['api.example.com'],
        )


def test_production_rejects_wildcard_trusted_hosts():
    with pytest.raises(ValueError, match='TRUSTED_HOSTS must be explicitly configured in production'):
        Settings(
            environment='production',
            secret_key='x' * 40,
            admin_password='StrongPassword-123',
            database_url='postgresql+asyncpg://user:pass@db:5432/app',
            cors_allowed_origins=['https://app.example.com'],
            trusted_hosts=['*'],
        )
