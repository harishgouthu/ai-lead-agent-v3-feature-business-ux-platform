import pytest
from pydantic import ValidationError

from app.schemas.chat import ChatRequest, ChatTokenRequest
from app.schemas.document import DocumentUploadRequest


def test_chat_request_rejects_blank_message() -> None:
    with pytest.raises(ValidationError):
        ChatRequest(message="   ", session_external_id="sess-1")


def test_chat_request_rejects_blank_session_external_id() -> None:
    with pytest.raises(ValidationError):
        ChatRequest(message="hello", session_external_id="  ")


def test_chat_token_rejects_blank_session_external_id() -> None:
    with pytest.raises(ValidationError):
        ChatTokenRequest(session_external_id="")


def test_document_upload_rejects_blank_client_id() -> None:
    with pytest.raises(ValidationError):
        DocumentUploadRequest(client_id="   ")
