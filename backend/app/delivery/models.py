from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field


class TransportMode(str, Enum):
    TEXT = "text"
    VOICE = "voice"
    IMAGE = "image"
    VIDEO = "video"


class DeliveryRequest(BaseModel):
    """
    Represents a request to deliver content via a specific transport.
    The Delivery Layer creates this, but it does NOT execute capabilities.
    """
    transport: TransportMode
    payload: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DeliveryPayload(BaseModel):
    """
    The final payload sent to the client over the transport.
    """
    type: Literal["chunk", "error", "done", "skip", "audio_unavailable"] | TransportMode
    content: Any = None
    session_id: str | None = None
    mission_id: str | None = None
    delivery_id: str | None = None
    interrupted: bool = Field(default=False, exclude=True)
