from typing import Optional
import logging

from app.capabilities.registry import capability_registry
from app.delivery.models import DeliveryRequest, TransportMode

logger = logging.getLogger(__name__)

class TransportResolver:
    """
    Responsible for mapping a TransportMode to a registered capability ID.
    Relies on dynamic discovery using the Capability Registry rather than hardcoded IDs.
    """

    def resolve(self, request: DeliveryRequest) -> Optional[str]:
        if request.transport == TransportMode.TEXT:
            return None

        for manifest in capability_registry.list():
            # First look for a capability explicitly tagged for this transport
            if f"transport:{request.transport.value}" in manifest.tags:
                return manifest.id
                
            # Heuristic fallback for voice: Look for capabilities in VOICE category or known MCP voice providers
            if request.transport == TransportMode.VOICE:
                if manifest.category.value == "Voice":
                    return manifest.id
                if manifest.id.startswith("mcp.") and ("generate_speech" in manifest.id or "tts" in manifest.id):
                    return manifest.id
                    
            # Add future transport fallbacks here (e.g. IMAGE -> generate_image)
                
        logger.warning(f"No capability found for transport mode: {request.transport}")
        return None

transport_resolver = TransportResolver()
