# from supabase import create_client
# from app.core.config import get_settings
# import os
#
# settings = get_settings()
#
# supabase = create_client(
#     settings.supabase_url,
#     settings.supabase_key
# )
#
# # ✅ use env (consistent with rest of app)
# BUCKET = settings.supabase_bucket
#
# # -------------------------------------------------
# # ✅ UPLOAD (PRODUCTION FIX)
# # -------------------------------------------------
# def upload_file(file_obj, filename: str):
#     file_bytes = file_obj.read()
#
#     if not file_bytes:
#         raise RuntimeError("Empty file cannot be uploaded")
#
#     try:
#         res = supabase.storage.from_(BUCKET).upload(
#             filename,
#             file_bytes,
#             file_options={
#                 "content-type": "application/octet-stream"
#             }
#         )
#
#         if hasattr(res, "error") and res.error:
#             raise RuntimeError(f"Supabase upload failed: {res.error}")
#
#         print(f"✅ Uploaded: {filename}")
#         return res
#
#     except Exception as e:
#         error_text = str(e)
#
#         # File already exists -> update existing file
#         if "Duplicate" in error_text or "409" in error_text:
#             print(f"♻️ File exists, updating: {filename}")
#
#             res = supabase.storage.from_(BUCKET).update(
#                 filename,
#                 file_bytes,
#                 file_options={
#                     "content-type": "application/octet-stream"
#                 }
#             )
#
#             if hasattr(res, "error") and res.error:
#                 raise RuntimeError(
#                     f"Supabase update failed: {res.error}"
#                 )
#
#             print(f"✅ Updated: {filename}")
#             return res
#
#         raise
#
# # -------------------------------------------------
# # ✅ DOWNLOAD (SAFE)
# # -------------------------------------------------
# def download_file(path: str, local_file: str):
#     try:
#         data = supabase.storage.from_(BUCKET).download(path)
#
#         if not data:
#             raise RuntimeError("Downloaded file is empty")
#
#         os.makedirs(os.path.dirname(local_file), exist_ok=True)
#
#         with open(local_file, "wb") as f:
#             f.write(data)
#
#
#         print(f"✅ Downloaded: {path}")
#
#     except Exception as e:
#         raise RuntimeError(f"Download failed: {path} | {str(e)}")

from supabase import create_client
from app.core.config import get_settings
import os

settings = get_settings()

supabase = create_client(
    settings.supabase_url,
    settings.supabase_key
)

# ✅ use env (consistent with rest of app)
BUCKET = settings.supabase_bucket


# -------------------------------------------------
# ✅ UPLOAD (FIXED)
# -------------------------------------------------
def upload_file(file_obj, filename: str):
    file_bytes = file_obj.read()

    if not file_bytes:
        raise RuntimeError("Empty file cannot be uploaded")

    res = supabase.storage.from_(BUCKET).upload(
        filename,
        file_bytes,   # 🔥 IMPORTANT: send bytes
        file_options={"content-type": "application/octet-stream"}
    )

    if hasattr(res, "error") and res.error:
        raise RuntimeError(f"Supabase upload failed: {res.error}")

    print(f"✅ Uploaded: {filename}")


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