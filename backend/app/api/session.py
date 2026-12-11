from typing import Annotated

from fastapi import Depends, Header, HTTPException

from app.security.conversation import SESSION_TOKEN_HEADER, new_session, owns_session

SessionCredential = Annotated[str, Header(alias=SESSION_TOKEN_HEADER)]


def conversation_scope(
    session_id: Annotated[str | None, Header(alias="X-Jarvis-Session-Id")] = None,
    credential: SessionCredential = "",
) -> str | None:
    if session_id is None and not credential:
        return None
    if session_id is None or not owns_session(session_id, credential):
        raise HTTPException(status_code=404, detail="Conversation not found")
    return session_id


ConversationScope = Annotated[str | None, Depends(conversation_scope)]


def open_or_resume_session(session_id: str | None, credential: str) -> tuple[str, str]:
    if session_id is None:
        return new_session()
    if not owns_session(session_id, credential):
        raise HTTPException(status_code=404, detail="Conversation not found")
    return session_id, credential
