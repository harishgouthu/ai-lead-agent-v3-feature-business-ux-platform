from pydantic import BaseModel


class ChatRequest(BaseModel):
    message: str
    session_external_id: str
    channel: str = 'web'


class ChatResponse(BaseModel):
    response: str
