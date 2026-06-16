from __future__ import annotations
import logging
import os
import uuid
from typing import BinaryIO

from supabase import create_client
from app.core.config import get_settings

logger = logging.getLogger(__name__)

# ─────────────────────────────────────
# SETTINGS
# ─────────────────────────────────────
settings = get_settings()

print("\n" + "=" * 80)
print("STORAGE MODULE LOADED")
print("MODULE FILE       :", __file__)
print("PROCESS ID        :", os.getpid())
print("SUPABASE_URL      :", settings.supabase_url)
print("SUPABASE_BUCKET   :", settings.supabase_bucket)
print("=" * 80 + "\n")

logger.warning(
    "storage_module_loaded",
    extra={
        "module": __file__,
        "pid": os.getpid(),
        "supabase_bucket": settings.supabase_bucket,
    },
)

# ─────────────────────────────────────
# SUPABASE CLIENT
# ─────────────────────────────────────
if not settings.supabase_url or not settings.supabase_key:
    raise ValueError("Supabase not configured properly")

supabase = create_client(
    settings.supabase_url,
    settings.supabase_key,
)

BUCKET = settings.supabase_bucket or "ai-lead-agent"

print(f"ACTIVE BUCKET = {BUCKET}")

logger.warning(
    "supabase_storage_initialized",
    extra={
        "bucket": BUCKET,
        "module": "/app/app/utils/storage.py",
    },
)
# ─────────────────────────────────────
# UPLOAD FILE
# ─────────────────────────────────────
def upload_file(file_obj: BinaryIO, filename: str) -> str:
    """
    Upload file to Supabase Storage.

    Returns:
        public URL of uploaded file
    """

    # 🔐 Generate unique path (prevents overwrite)
    unique_name = f"uploads/{uuid.uuid4()}_{filename}"

    try:
        # read file content
        file_bytes = file_obj.read()

        if not file_bytes:
            raise ValueError("Empty file content")

        # upload
        supabase.storage.from_(BUCKET).upload(
            unique_name,
            file_bytes,
            file_options={
                "content-type": "application/octet-stream"
            }
        )

        # get public URL
        public_url = supabase.storage.from_(BUCKET).get_public_url(unique_name)

        logger.info(
            "Supabase upload success",
            extra={
                "path": unique_name,
                "size": len(file_bytes),
            }
        )

        return public_url

    except Exception as e:
        logger.exception("Supabase upload failed")
        raise RuntimeError("Failed to upload file to Supabase") from e


# ─────────────────────────────────────
# DELETE FILE (OPTIONAL)
# ─────────────────────────────────────
def delete_file(file_url: str) -> None:
    """
    Delete file from Supabase (optional).
    Safe — logs only on failure.
    """

    try:
        # extract path from URL
        # example:
        # https://xxx.supabase.co/storage/v1/object/public/bucket/uploads/file.pdf

        if "/uploads/" not in file_url:
            return

        path = file_url.split("/uploads/")[-1]
        path = f"uploads/{path}"

        supabase.storage.from_(BUCKET).remove([path])

        logger.info("Supabase delete success", extra={"path": path})

    except Exception:
        logger.exception("Supabase delete failed (non-critical)")