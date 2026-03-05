from arq.connections import RedisSettings
from app.core.config import get_settings


def get_redis_settings() -> RedisSettings:
    url: str = get_settings().redis_url

    if url.startswith("redis://"):
        return RedisSettings.from_dsn(url)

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
        )

    raise ValueError(f"Unsupported REDIS_URL scheme: {url!r}")