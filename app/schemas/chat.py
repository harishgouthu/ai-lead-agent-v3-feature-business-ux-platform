from pydantic import BaseModel


class ChatRequest(BaseModel):
    message: str
    session_external_id: str
    channel: str = 'web'


class ChatResponse(BaseModel):
    response: str


class ChatTokenRequest(BaseModel):
    session_external_id: str


class ChatTokenResponse(BaseModel):
    chat_token: str
    token_type: str = 'chat'
    expires_in_seconds: int
