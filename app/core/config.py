# from functools import lru_cache
# from pathlib import Path
#
# from pydantic import Field
# from pydantic import model_validator
# from pydantic_settings import BaseSettings, SettingsConfigDict
#
#
# ROOT_DIR = Path(__file__).resolve().parents[2]
# ENV_FILE = ROOT_DIR / '.env'
#
#
# class Settings(BaseSettings):
#     """Application settings loaded from environment."""
#
#     model_config = SettingsConfigDict(
#         env_file=ENV_FILE,
#         case_sensitive=False,
#         extra='ignore',
#     )
#
#     app_name: str = Field(default='AI Lead Conversion Platform')
#     environment: str = Field(default='development')
#     database_url: str = Field(default='sqlite+aiosqlite:///./data/dev.db')
#     secret_key: str
#     access_token_expire_minutes: int = Field(default=15)
#     refresh_token_expire_days: int = Field(default=7)
#     chat_token_expire_minutes: int = Field(default=5)
#     algorithm: str = Field(default='HS256')
#
#     groq_api_key: str = Field(default='')
#     groq_model: str = Field(default='llama-3.1-8b-instant')
#
#     redis_url: str = Field(default='redis://localhost:6379/0')
#     rate_limit_per_minute: int = Field(default=30)
#     cors_allowed_origins: list[str] = Field(default_factory=lambda: ['http://localhost:3000'])
#     trusted_hosts: list[str] = Field(
#         default_factory=lambda: ["localhost", "127.0.0.1", "test", "testserver"]
#     )
#
#     whatsapp_verify_token: str = Field(default='')
#     whatsapp_app_secret: str = Field(default='')
#     whatsapp_access_token: str = Field(default='')
#     whatsapp_phone_number_id: str = Field(default='')
#
#     admin_email: str = Field(default='admin@example.com')
#     admin_password: str = Field(default='change-me')
#
#     smtp_host: str = Field(default='localhost')
#     smtp_port: int = Field(default=25)
#     smtp_user: str = Field(default='')
#     smtp_password: str = Field(default='')
#
#     data_dir: Path = Field(default=Path('./data'))
#     max_index_cache: int = Field(default=50)
#
#     faiss_index_path: str = Field(default="./data/vector_store", alias="FAISS_INDEX_PATH")
#     upload_dir: str = Field(default="./data/documents", alias="UPLOAD_DIR")
#
#     SESSION_TIMEOUT_HOURS: int = Field(default=24)
#
#     @model_validator(mode='after')
#     def validate_production_security(self) -> 'Settings':
#         self.environment = self.environment.lower()
#         valid_envs = {"development", "staging", "production", "test"}
#         if self.environment not in valid_envs:
#             raise ValueError(f"ENVIRONMENT must be one of: {', '.join(sorted(valid_envs))}.")
#
#         if self.environment != 'production':
#             return self
#
#         weak_secrets = {
#             'change-this-to-long-random-string',
#             'change-me',
#             'change-me-in-production',
#             'secret',
#         }
#         if len(self.secret_key) < 32 or self.secret_key.lower() in weak_secrets:
#             raise ValueError('SECRET_KEY must be a strong random value in production (>=32 chars).')
#
#         if self.admin_password.lower() in {'change-me', 'password', 'admin'}:
#             raise ValueError('ADMIN_PASSWORD must not use a default value in production.')
#
#         if self.database_url.startswith("sqlite"):
#             raise ValueError("DATABASE_URL must use a production-grade database engine in production.")
#
#         for origin in self.cors_allowed_origins:
#             low = origin.lower()
#             if "localhost" in low or low.startswith("http://"):
#                 raise ValueError(
#                     "CORS_ALLOWED_ORIGINS must not contain localhost or non-HTTPS origins in production."
#                 )
#
#         if not self.trusted_hosts or "*" in self.trusted_hosts:
#             raise ValueError("TRUSTED_HOSTS must be explicitly configured in production.")
#
#         required_secret_fields = {
#             "groq_api_key": self.groq_api_key,
#             "whatsapp_verify_token": self.whatsapp_verify_token,
#             "whatsapp_app_secret": self.whatsapp_app_secret,
#             "whatsapp_access_token": self.whatsapp_access_token,
#             "smtp_password": self.smtp_password,
#         }
#         weak_tokens = {
#             "", "change-me", "secret", "dummy_for_now",
#             "from-meta-developer-console", "your-app-password", "get-from-console.groq.com",
#         }
#         for field_name, field_value in required_secret_fields.items():
#             if str(field_value).strip().lower() in weak_tokens:
#                 raise ValueError(f"{field_name.upper()} must be set to a non-placeholder secret in production.")
#
#         return self
#
#
# @lru_cache
# def get_settings() -> Settings:
#     return Settings()

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic import model_validator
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
    invite_token_expire_hours: int = Field(default=48)
    algorithm: str = Field(default='HS256')

    groq_api_key: str = Field(default='')
    groq_model: str = Field(default='llama-3.1-8b-instant')

    redis_url: str = Field(default='redis://localhost:6379/0')
    rate_limit_per_minute: int = Field(default=30)
    cors_allowed_origins: list[str] = Field(default_factory=lambda: ['http://localhost:3000'])
    trusted_hosts: list[str] = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "test", "testserver"]
    )

    whatsapp_verify_token: str = Field(default='')
    whatsapp_app_secret: str = Field(default='')
    whatsapp_access_token: str = Field(default='')
    whatsapp_phone_number_id: str = Field(default='')

    admin_email: str = Field(default='admin@example.com')
    admin_password: str = Field(default='change-me')

    # ── Brevo (email service) ─────────────────────────────────────────────────
    brevo_api_key: str = Field(default='')
    brevo_sender_email: str = Field(default='noreply@yourdomain.com')
    brevo_sender_name: str = Field(default='AI Lead Platform')

    # Frontend base URL — used to build invite/reset links in emails
    frontend_url: str = Field(default='http://localhost:3000')

    data_dir: Path = Field(default=Path('./data'))
    max_index_cache: int = Field(default=50)

    faiss_index_path: str = Field(default="./data/vector_store", alias="FAISS_INDEX_PATH")
    upload_dir: str = Field(default="./data/documents", alias="UPLOAD_DIR")

    SESSION_TIMEOUT_HOURS: int = Field(default=24)

    @model_validator(mode='after')
    def validate_production_security(self) -> 'Settings':
        self.environment = self.environment.lower()
        valid_envs = {"development", "staging", "production", "test"}
        if self.environment not in valid_envs:
            raise ValueError(f"ENVIRONMENT must be one of: {', '.join(sorted(valid_envs))}.")

        if self.environment != 'production':
            return self

        weak_secrets = {
            'change-this-to-long-random-string',
            'change-me',
            'change-me-in-production',
            'secret',
        }
        if len(self.secret_key) < 32 or self.secret_key.lower() in weak_secrets:
            raise ValueError('SECRET_KEY must be a strong random value in production (>=32 chars).')

        if self.admin_password.lower() in {'change-me', 'password', 'admin'}:
            raise ValueError('ADMIN_PASSWORD must not use a default value in production.')

        if self.database_url.startswith("sqlite"):
            raise ValueError("DATABASE_URL must use a production-grade database engine in production.")

        for origin in self.cors_allowed_origins:
            low = origin.lower()
            if "localhost" in low or low.startswith("http://"):
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS must not contain localhost or non-HTTPS origins in production."
                )

        if not self.trusted_hosts or "*" in self.trusted_hosts:
            raise ValueError("TRUSTED_HOSTS must be explicitly configured in production.")

        weak_tokens = {
            "", "change-me", "secret", "dummy_for_now",
            "from-meta-developer-console", "your-app-password", "get-from-console.groq.com",
        }

        required_secret_fields = {
            "groq_api_key": self.groq_api_key,
            "whatsapp_verify_token": self.whatsapp_verify_token,
            "whatsapp_app_secret": self.whatsapp_app_secret,
            "whatsapp_access_token": self.whatsapp_access_token,
            "brevo_api_key": self.brevo_api_key,
        }
        for field_name, field_value in required_secret_fields.items():
            if str(field_value).strip().lower() in weak_tokens:
                raise ValueError(
                    f"{field_name.upper()} must be set to a non-placeholder secret in production."
                )

        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()

