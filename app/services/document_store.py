# from pathlib import Path
#
# from app.core.config import get_settings
#
#
# class DocumentStore:
#     def __init__(self) -> None:
#         self.base = get_settings().data_dir / 'documents'
#         self.base.mkdir(parents=True, exist_ok=True)
#
#     def tenant_dir(self, client_id: str) -> Path:
#         path = self.base / client_id
#         path.mkdir(parents=True, exist_ok=True)
#         return path
#
#     def safe_path(self, client_id: str, filename: str) -> Path:
#         """Build a tenant-scoped safe path, preventing traversal."""
#         tenant_root = self.tenant_dir(client_id).resolve()
#         safe_name = Path(filename).name
#         if safe_name in {'', '.', '..'}:
#             raise ValueError('Invalid filename')
#         destination = (tenant_root / safe_name).resolve()
#         if tenant_root not in destination.parents and destination != tenant_root:
#             raise ValueError('Invalid filename path')
#         return destination
#
#     async def save(self, client_id: str, filename: str, content: bytes) -> Path:
#         path = self.safe_path(client_id, filename)
#         path.write_bytes(content)
#         return path
#
#
# document_store = DocumentStore()


from __future__ import annotations

"""
services/document_store.py — Tenant-Scoped Document File Storage

Handles saving uploaded documents to the local filesystem, scoped per tenant.

Design decisions:
  - Each tenant gets an isolated directory: {data_dir}/documents/{client_id}/
  - Path traversal prevention via resolve() + parent check
  - Duplicate filenames get a UUID suffix to avoid silent overwrites
  - Async write via asyncio.to_thread (blocking I/O off event loop)
  - base_dir created lazily on first use (not at import time)
    to avoid side effects during testing and startup

Usage:
    from app.services.document_store import document_store

    path = await document_store.save(client_id, filename, content)
    path = document_store.safe_path(client_id, filename)
"""

import asyncio
import logging
import re
import uuid
from pathlib import Path

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Characters not allowed in stored filenames
_UNSAFE_CHARS = re.compile(r"[^\w\.\-]")
# Max filename length (filesystem safe)
_MAX_FILENAME_LENGTH = 200


class DocumentStore:
    """
    Tenant-scoped local document store.
    All paths are resolved and validated to prevent directory traversal.
    """

    def __init__(self) -> None:
        # Lazy — don't access settings or filesystem at class definition time
        self._base: Path | None = None

    @property
    def base(self) -> Path:
        """Lazily resolve and create base directory on first access."""
        if self._base is None:
            self._base = get_settings().data_dir / "documents"
            self._base.mkdir(parents=True, exist_ok=True)
        return self._base

    def tenant_dir(self, client_id: str) -> Path:
        """
        Return the resolved directory for a tenant, creating it if needed.
        client_id is validated to contain only safe characters.
        """
        if not client_id or not client_id.strip():
            raise ValueError("client_id must not be empty.")

        # Prevent traversal via client_id (e.g. "../other_tenant")
        safe_client_id = Path(client_id).name
        if safe_client_id != client_id or not safe_client_id:
            raise ValueError(f"Invalid client_id: {client_id!r}")

        path = (self.base / safe_client_id).resolve()

        # Verify resolved path is still inside base
        if self.base.resolve() not in path.parents and path != self.base.resolve():
            raise ValueError(f"client_id escapes base directory: {client_id!r}")

        path.mkdir(parents=True, exist_ok=True)
        return path

    def _sanitize_filename(self, filename: str) -> str:
        """
        Sanitize filename for safe filesystem storage.
        - Extract basename only (strip any path components)
        - Replace unsafe characters with underscores
        - Enforce max length
        - Reject empty, dot-only, or reserved names
        """
        # Extract basename — prevent path components in filename
        name = Path(filename).name.strip()

        if not name or name in {".", ".."}:
            raise ValueError(f"Invalid filename: {filename!r}")

        # Split name and extension
        stem, _, ext = name.rpartition(".")
        if not stem:
            # No extension (e.g. "Makefile")
            stem, ext = name, ""

        # Replace unsafe chars
        stem = _UNSAFE_CHARS.sub("_", stem)
        ext = _UNSAFE_CHARS.sub("_", ext)

        safe_name = f"{stem}.{ext}" if ext else stem

        # Enforce max length (preserve extension)
        if len(safe_name) > _MAX_FILENAME_LENGTH:
            trim_to = _MAX_FILENAME_LENGTH - len(ext) - 1
            safe_name = f"{stem[:trim_to]}.{ext}" if ext else stem[:_MAX_FILENAME_LENGTH]

        return safe_name

    def safe_path(self, client_id: str, filename: str) -> Path:
        """
        Build a validated, tenant-scoped path for a filename.
        Prevents directory traversal via both client_id and filename.

        Raises:
            ValueError — if client_id or filename is invalid or escapes tenant dir
        """
        tenant_root = self.tenant_dir(client_id).resolve()
        safe_name = self._sanitize_filename(filename)
        destination = (tenant_root / safe_name).resolve()

        # Final traversal check — resolved destination must be inside tenant root
        if tenant_root not in destination.parents and destination != tenant_root:
            raise ValueError(f"Filename escapes tenant directory: {filename!r}")

        return destination

    def _unique_path(self, client_id: str, filename: str) -> Path:
        """
        Return a path that doesn't conflict with an existing file.
        If the target path already exists, inserts a short UUID suffix before
        the extension to prevent silent overwrites.

        e.g. "report.pdf" → "report_a3f9c2b1.pdf"
        """
        base_path = self.safe_path(client_id, filename)

        if not base_path.exists():
            return base_path

        # Insert UUID suffix before extension
        suffix = uuid.uuid4().hex[:8]
        stem = base_path.stem
        ext = base_path.suffix  # includes the dot, e.g. ".pdf"
        unique_name = f"{stem}_{suffix}{ext}"

        logger.debug(
            "Filename collision — using unique name: original=%s unique=%s client_id=%s",
            filename, unique_name, client_id,
        )
        return self.safe_path(client_id, unique_name)

    async def save(self, client_id: str, filename: str, content: bytes) -> Path:
        """
        Save document bytes to the tenant's directory.

        - Sanitizes filename
        - Prevents overwrites via UUID suffix on collision
        - Writes in thread pool executor (blocking I/O off event loop)
        - Logs save with size for storage monitoring

        Returns:
            Path — the actual path where the file was saved (may differ from
                   input filename if a collision was resolved)

        Raises:
            ValueError — if client_id or filename is invalid
        """
        if not content:
            raise ValueError("File content must not be empty.")

        path = self._unique_path(client_id, filename)

        await asyncio.to_thread(path.write_bytes, content)

        logger.info(
            "Document saved: client_id=%s filename=%s size_bytes=%d path=%s",
            client_id, path.name, len(content), path,
        )
        return path

    def delete(self, client_id: str, filename: str) -> bool:
        """
        Delete a stored document file.
        Returns True if deleted, False if file did not exist.
        Safe — never raises on missing file.
        """
        try:
            path = self.safe_path(client_id, filename)
        except ValueError as exc:
            logger.warning("Document delete rejected invalid path: %s", exc)
            return False

        if path.exists():
            path.unlink()
            logger.info(
                "Document deleted: client_id=%s filename=%s",
                client_id, filename,
            )
            return True

        logger.debug(
            "Document delete skipped — file not found: client_id=%s filename=%s",
            client_id, filename,
        )
        return False

    def exists(self, client_id: str, filename: str) -> bool:
        """Check whether a stored document file exists."""
        try:
            return self.safe_path(client_id, filename).exists()
        except ValueError:
            return False


# ── Singleton ──────────────────────────────────────────────────────────────────

document_store = DocumentStore()