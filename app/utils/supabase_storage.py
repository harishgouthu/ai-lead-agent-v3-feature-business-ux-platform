from supabase import create_client
from app.core.config import get_settings

settings = get_settings()

supabase = create_client(
    settings.supabase_url,
    settings.supabase_key
)

BUCKET = "vector-store"


def upload_file(path: str, local_file: str):
    with open(local_file, "rb") as f:
        supabase.storage.from_(BUCKET).upload(
            path, f, {"upsert": True}
        )


def download_file(path: str, local_file: str):
    data = supabase.storage.from_(BUCKET).download(path)
    with open(local_file, "wb") as f:
        f.write(data)