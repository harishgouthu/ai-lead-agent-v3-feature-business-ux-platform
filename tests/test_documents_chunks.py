from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.db.models import ContentTypeEnum, RoleEnum
from app.routers.documents import list_document_chunks


class _Result:
    def __init__(self, scalar=None, rows=None):
        self._scalar = scalar
        self._rows = rows or []

    def scalar_one_or_none(self):
        return self._scalar

    def scalar_one(self):
        return self._scalar

    def scalars(self):
        return self

    def all(self):
        return self._rows


@pytest.mark.asyncio
async def test_list_document_chunks_returns_paginated_chunks():
    chunks = [
        SimpleNamespace(
            id=11,
            document_id=1,
            client_id="tenant-1",
            chunk_index=0,
            content_type=ContentTypeEnum.general,
            section_title=None,
            page_number=1,
            language="en",
            token_count=30,
            created_at=datetime.now(),
            deleted_at=None,
        )
    ]

    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                _Result(scalar=SimpleNamespace(id=1, client_id="tenant-1")),  # document
                _Result(scalar=1),  # total count
                _Result(rows=chunks),  # paginated rows
            ]
        )
    )

    user = SimpleNamespace(role=RoleEnum.owner, client_id="tenant-1")

    # ✅ Pass skip and limit explicitly (avoid Query object issue)
    out = await list_document_chunks(
        document_id=1,
        skip=0,
        limit=50,
        db=db,
        user=user,
    )

    assert out.total == 1
    assert len(out.items) == 1
    assert out.items[0].id == 11


@pytest.mark.asyncio
async def test_list_document_chunks_returns_404_for_missing_document():
    db = SimpleNamespace(
        execute=AsyncMock(return_value=_Result(scalar=None))
    )

    user = SimpleNamespace(role=RoleEnum.owner, client_id="tenant-1")

    with pytest.raises(HTTPException) as exc:
        await list_document_chunks(
            document_id=99,
            skip=0,
            limit=50,
            db=db,
            user=user,
        )

    assert exc.value.status_code == 404