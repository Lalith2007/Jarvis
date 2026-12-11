from app.delivery.models import DeliveryPayload, DeliveryRequest, TransportMode
from app.mission.models import Mission
from typing import Callable, List

class DeliveryLayer:
    """
    The Delivery Layer determines the desired transport based on mission metadata
    and packages the final payload into a DeliveryRequest.
    It hands authorized voice delivery to the governed provider adapter.
    """
    
    def __init__(self):
        self._augmenters: List[Callable[[DeliveryRequest, str], None]] = []
        
    def register_augmenter(self, augmenter: Callable[[DeliveryRequest, str], None]):
        self._augmenters.append(augmenter)

    def create_request(self, mission: Mission, text_response: str) -> DeliveryRequest:
        transport_str = mission.metadata.get("transport", "text")
        
        try:
            transport = TransportMode(transport_str)
        except ValueError:
            transport = TransportMode.TEXT

        payload = {"text": text_response}

        return DeliveryRequest(
            transport=transport,
            payload=payload,
            metadata={"mission_id": mission.id}
        )
        
    def speak(self, *, session_id: str, mission_id: str, text: str, cancel_event=None) -> DeliveryPayload:
        from app.execution.control import ExecutionCancelled
        from app.voice.provider import omnivoice_provider
        from app.utils.voice_trace import VoiceTrace

        try:
            audio = omnivoice_provider.synthesize(session_id, mission_id, text, cancel_event)
        except ExecutionCancelled as exc:
            VoiceTrace.log('Audio delivery', 'cancelled', mission_id=mission_id, session_id=session_id, error=exc)
            raise
        except Exception as exc:
            VoiceTrace.log('Audio delivery', 'unavailable', mission_id=mission_id, session_id=session_id, error=exc)
            return DeliveryPayload(type="audio_unavailable", mission_id=mission_id)
        return DeliveryPayload(type="voice", content=audio, mission_id=mission_id)

    def apply_augmenters(self, request: DeliveryRequest, capability_id: str):
        for augmenter in self._augmenters:
            try:
                augmenter(request, capability_id)
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning("Augmenter failed (%s)", type(e).__name__)

delivery_layer = DeliveryLayer()
