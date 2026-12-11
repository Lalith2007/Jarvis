from pydantic import BaseModel
from typing import Optional


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    transport: str = "text"
    interrupted_context: Optional[str] = None


class ChatResponse(BaseModel):
    response: str
    mission_id: str | None = None
    session_id: str | None = None
