"""Operator actions from the owned desktop pipe, never renderer or HTTP commands."""

from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.mcp.manager import mcp_manager
from app.mcp.transport import StdioMCPTransport
from app.security.capability_policy import approve_voice_session, revoke_voice_session
from app.security.conversation import owns_session


class VoiceCommand(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')

    action: Literal['approve-input', 'approve-voice', 'revoke']
    session_id: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    credential: Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{64}$')]


def apply_voice_command(command: VoiceCommand) -> None:
    if not owns_session(command.session_id, command.credential):
        raise PermissionError('Voice session not owned')
    if command.action == 'revoke':
        revoke_voice_session(command.session_id, command.credential)
        return

    client = mcp_manager.get_client('omnivoice')
    if (client is None or client.server_identity != ('OmniVoice Studio', '1.27.2')
            or type(client.transport) is not StdioMCPTransport):
        raise PermissionError('Reviewed OmniVoice Studio connection unavailable')
    if command.action == 'approve-voice':
        approve_voice_session(session_id=command.session_id, credential=command.credential,
                              client=client, guarded_output=True, seconds=900)
        return

    endpoint = urlsplit((client.transport.env or {}).get('OMNIVOICE_API_URL', ''))
    if (endpoint.scheme != 'http' or endpoint.hostname != '127.0.0.1' or endpoint.port is None
            or endpoint.username is not None or endpoint.password is not None
            or endpoint.path not in ('', '/') or endpoint.fragment or endpoint.query):
        raise PermissionError('OmniVoice must use the reviewed IPv4 loopback configuration')

    # The older input-only command never authorizes synthesis.
    approve_voice_session(session_id=command.session_id, credential=command.credential,
                          client=client, seconds=900)
