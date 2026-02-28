from pathlib import Path

from app.core.config import get_settings


class DocumentStore:
    def __init__(self) -> None:
        self.base = get_settings().data_dir / 'documents'
        self.base.mkdir(parents=True, exist_ok=True)

    def tenant_dir(self, client_id: str) -> Path:
        path = self.base / client_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def safe_path(self, client_id: str, filename: str) -> Path:
        """Build a tenant-scoped safe path, preventing traversal."""
        tenant_root = self.tenant_dir(client_id).resolve()
        safe_name = Path(filename).name
        if safe_name in {'', '.', '..'}:
            raise ValueError('Invalid filename')
        destination = (tenant_root / safe_name).resolve()
        if tenant_root not in destination.parents and destination != tenant_root:
            raise ValueError('Invalid filename path')
        return destination

    async def save(self, client_id: str, filename: str, content: bytes) -> Path:
        path = self.safe_path(client_id, filename)
        path.write_bytes(content)
        return path


document_store = DocumentStore()
