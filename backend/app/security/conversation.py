"""Issue per-conversation credentials independently of the local API token."""

import hmac
import secrets
from uuid import UUID, uuid4

SESSION_TOKEN_HEADER = "X-Jarvis-Session-Token"
_SIGNING_KEY = secrets.token_bytes(32)


def _credential(session_id: str) -> str:
    return hmac.digest(_SIGNING_KEY, UUID(session_id).bytes, "sha256").hex()


def new_session() -> tuple[str, str]:
    session_id = str(uuid4())
    return session_id, _credential(session_id)


def owns_session(session_id: str, credential: str) -> bool:
    # IDs may be visible in telemetry and are not secrets. Only the separate token grants access.
    if len(session_id) != 36 or len(credential) != 64:
        return False
    try:
        parsed = UUID(session_id)
        return (parsed.version == 4 and str(parsed) == session_id
                and hmac.compare_digest(_credential(session_id).encode(), credential.encode()))
    except ValueError:
        return False
