import os
from secrets import compare_digest
from typing import Mapping


def api_token_status(headers: Mapping[str, str]) -> int:
    token = os.getenv("JARVIS_API_TOKEN")
    if not token or not token.strip():
        return 503
    auth = headers.get("authorization", "")
    provided = auth[7:] if auth.lower().startswith("bearer ") else headers.get("x-api-token", "")
    return 200 if compare_digest(provided.encode(), token.encode()) else 401
