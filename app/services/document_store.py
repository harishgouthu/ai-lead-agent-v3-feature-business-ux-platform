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

    async def save(self, client_id: str, filename: str, content: bytes) -> Path:
        path = self.tenant_dir(client_id) / filename
        path.write_bytes(content)
        return path


document_store = DocumentStore()
