from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT_DIR / '.env'


class Settings(BaseSettings):
    """Application settings loaded from environment."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        case_sensitive=False,
        extra='ignore',
    )

    app_name: str = Field(default='AI Lead Conversion Platform')
    environment: str = Field(default='development')
    database_url: str = Field(default='sqlite+aiosqlite:///./data/dev.db')
    secret_key: str
    access_token_expire_minutes: int = Field(default=15)
    refresh_token_expire_days: int = Field(default=7)
    chat_token_expire_minutes: int = Field(default=5)
    algorithm: str = Field(default='HS256')

    groq_api_key: str = Field(default='')
    groq_model: str = Field(default='llama-3.1-8b-instant')

    redis_url: str = Field(default='redis://localhost:6379/0')
    rate_limit_per_minute: int = Field(default=30)
    cors_allowed_origins: list[str] = Field(default_factory=lambda: ['http://localhost:3000'])

    whatsapp_verify_token: str = Field(default='')
    whatsapp_app_secret: str = Field(default='')
    whatsapp_access_token: str = Field(default='')
    whatsapp_phone_number_id: str = Field(default='')

    admin_email: str = Field(default='admin@example.com')
    admin_password: str = Field(default='change-me')

    smtp_host: str = Field(default='localhost')
    smtp_port: int = Field(default=25)
    smtp_user: str = Field(default='')
    smtp_password: str = Field(default='')

    data_dir: Path = Field(default=Path('./data'))
    max_index_cache: int = Field(default=50)

    FAISS_INDEX_PATH: str = Field(default="./data/vector_store")
    UPLOAD_DIR: str = Field(default="./data/documents")

    JWT_SECRET_KEY: str = Field(default="change-me-in-production")
    JWT_ALGORITHM: str = Field(default="HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=30)
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7)
    CHAT_TOKEN_EXPIRE_MINUTES: int = Field(default=60)

    LLM_MODEL: str = Field(default="gpt-4o-mini")
    EMBEDDING_MODEL: str = Field(default="text-embedding-ada-002")

    WHATSAPP_APP_SECRET: str = Field(default="")
    WHATSAPP_VERIFY_TOKEN: str = Field(default="")
    WHATSAPP_ACCESS_TOKEN: str = Field(default="")
    WHATSAPP_PHONE_NUMBER_ID: str = Field(default="")

    SESSION_TIMEOUT_HOURS: int = Field(default=24)


@lru_cache
def get_settings() -> Settings:
    return Settings()
