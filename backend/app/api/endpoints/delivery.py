from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from app.api.session import ConversationScope
from app.delivery.receipts import Outcome, delivery_receipts
from app.mission.service import mission_service
from app.platform.publisher import EventPublisher
from app.utils.voice_trace import VoiceTrace

router = APIRouter(prefix="/mission/{mission_id}/delivery", tags=["delivery"])


class DeliveryAck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Outcome


def resolve(mission_id: str, delivery_id: str, session_id: str | None, outcome: Outcome | None = None):
    mission = mission_service.get_owned(mission_id, session_id)
    if mission is None or session_id is None:
        raise HTTPException(404, "Delivery not found")
    try:
        result = delivery_receipts.read_or_ack(delivery_id, session_id, mission_id, outcome)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    if result is None:
        raise HTTPException(404, "Delivery not found")
    receipt, changed = result
    if receipt['kind'] == 'audio' and outcome is not None:
        VoiceTrace.log('Playback acknowledgment', outcome, session_id=session_id,
                       mission_id=mission_id, delivery_id=delivery_id)
    if changed:
        EventPublisher.publish(subsystem="delivery", event_type="DeliveryAcknowledged", session_id=session_id,
                               mission_id=mission_id, payload=receipt)
        if outcome == "played" and mission.metadata.get("mission_type") == "wake_greeting":
            from app.wake.session import wake_session_registry

            wake_session_registry.get_manager("desktop", session_id).record_greeting()
    return receipt


@router.get("/{delivery_id}")
def read_delivery(mission_id: str, delivery_id: str, session_id: ConversationScope):
    return resolve(mission_id, delivery_id, session_id)


@router.post("/{delivery_id}/ack")
def acknowledge_delivery(mission_id: str, delivery_id: str, session_id: ConversationScope, ack: DeliveryAck):
    return resolve(mission_id, delivery_id, session_id, ack.outcome)
