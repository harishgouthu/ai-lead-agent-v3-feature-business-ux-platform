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
        "module_file": __file__,  # changed from "module"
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
        "module_file": "/app/app/utils/supabase_storage.py"  # changed from "module"
    },
)
def upload_file(file_obj, filename: str):

    file_bytes = file_obj.read()

    if not file_bytes:
        raise RuntimeError(
            f"Empty file cannot be uploaded: {filename}"
        )

    print("=" * 80)
    print(f"BUCKET   : {BUCKET}")
    print(f"FILENAME : {filename}")
    print(f"SIZE     : {len(file_bytes)} bytes")
    print("=" * 80)

    try:

        # -------------------------------------------------
        # CREATE NEW FILE
        # -------------------------------------------------
        result = supabase.storage.from_(BUCKET).upload(
            path=filename,
            file=file_bytes,
            file_options={
                "content-type": "application/octet-stream",
                "upsert": False,
            },
        )

        print(f"✅ Uploaded: {filename}")
        print(f"RESULT: {result}")

        # Verify file exists immediately
        try:
            folder = "/".join(filename.split("/")[:-1])

            files = supabase.storage.from_(BUCKET).list(folder)

            print(f"📂 VERIFY LIST ({folder})")
            print(files)

        except Exception as verify_error:
            print(
                f"⚠️ Verification failed: {verify_error}"
            )

        return result

    except Exception as e:

        error_text = str(e)

        print(f"UPLOAD ERROR: {error_text}")

        # -------------------------------------------------
        # FILE ALREADY EXISTS -> UPDATE
        # -------------------------------------------------
        if (
            "Duplicate" in error_text
            or "409" in error_text
            or "already exists" in error_text.lower()
        ):

            print(
                f"♻️ Existing file detected. Updating: {filename}"
            )

            result = supabase.storage.from_(BUCKET).update(
                path=filename,
                file=file_bytes,
                file_options={
                    "content-type": "application/octet-stream"
                },
            )

            print(f"✅ Updated: {filename}")
            print(f"RESULT: {result}")

            try:
                folder = "/".join(filename.split("/")[:-1])

                files = supabase.storage.from_(BUCKET).list(folder)

                print(f"📂 VERIFY LIST ({folder})")
                print(files)

            except Exception as verify_error:
                print(
                    f"⚠️ Verification failed: {verify_error}"
                )

            return result

        print("❌ SUPABASE STORAGE FAILURE")
        print(f"BUCKET={BUCKET}")
        print(f"PATH={filename}")

        raise
# -------------------------------------------------
# ✅ DOWNLOAD (SAFE)
# -------------------------------------------------
def download_file(path: str, local_file: str):
    try:
        data = supabase.storage.from_(BUCKET).download(path)

        if not data:
            raise RuntimeError("Downloaded file is empty")

        os.makedirs(os.path.dirname(local_file), exist_ok=True)

        with open(local_file, "wb") as f:
            f.write(data)

        print(f"✅ Downloaded: {path}")

    except Exception as e:
        raise RuntimeError(f"Download failed: {path} | {str(e)}")