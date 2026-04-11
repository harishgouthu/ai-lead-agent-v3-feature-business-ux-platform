from arq.connections import RedisSettings
from app.core.config import get_settings


def get_redis_settings() -> RedisSettings:
    url: str = get_settings().redis_url

    # 🔥 ELITE++ stability config (CRITICAL)
    base_config = dict(
        conn_timeout=10,          # connection timeout
        conn_retries=5,           # retry attempts
        conn_retry_delay=1,       # delay between retries
        max_connections=10,       # connection pool size
    )

    # ─────────────────────────────────────
    # redis:// (no SSL)
    # ─────────────────────────────────────
    if url.startswith("redis://"):
        return RedisSettings.from_dsn(
            url,
            **base_config,
        )

    # ─────────────────────────────────────
    # rediss:// (SSL — Upstash)
    # ─────────────────────────────────────
    if url.startswith("rediss://"):
        without_scheme = url[len("rediss://"):]

        if "@" in without_scheme:
            credentials, hostport = without_scheme.rsplit("@", 1)
            password = credentials.split(":", 1)[1] if ":" in credentials else credentials
        else:
            hostport = without_scheme
            password = None

        host, port_str = hostport.rsplit(":", 1) if ":" in hostport else (hostport, "6379")

        return RedisSettings(
            host=host,
            port=int(port_str),
            password=password,
            ssl=True,

            # 🔥 ELITE++ additions
            **base_config,
        )

    raise ValueError(f"Unsupported REDIS_URL scheme: {url!r}")