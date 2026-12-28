"""
WakeController — permanent orchestration entry point for wake greetings.

Sits between the API layer and Hermes/Athena. Owns session management,
greeting decision parsing, and delivery orchestration. The API layer
remains transport-only.

Future wake sources (voice, keyboard, mobile, watch, automation, vision)
reuse this controller without architectural changes.
"""
from pydantic import ValidationError
import logging
import re
import time
import unicodedata
import uuid

from app.agent.service import agent
from app.config.settings import settings
from app.delivery import DeliveryPayload, delivery_layer
from app.llm.prompts.loader import prompt_loader
from app.platform.publisher import EventPublisher
from app.utils.voice_trace import VoiceTrace
from app.wake.context import build_wake_context
from app.wake.models import GreetingDecision
from app.wake.session import wake_session_registry

logger = logging.getLogger(__name__)

def _parse_greeting_decision(raw: str) -> GreetingDecision:
    return GreetingDecision.model_validate_json(raw)


class WakeController:
    """Orchestrates the complete wake greeting pipeline."""

    def execute_wake(
        self,
        session_id: str | None = None,
        client_type: str = "desktop",
        cancel_event=None,
        speaker_audio: bytes | None = None,
    ):
        """Generator yielding DeliveryPayload objects through the wake pipeline."""
        session_id = session_id or str(uuid.uuid4())
        mgr = wake_session_registry.get_manager(client_type, session_id)

        # ── Gate: greeting enabled ──
        if not settings.GREETING_ENABLED:
            VoiceTrace.log("WakeController", status="skipped", session_id=session_id,
                           details={"reason": "GREETING_ENABLED=false"})
            return

        VoiceTrace.log("WakeController", status="started", session_id=session_id,
                       next_stage="WakeSessionManager")

        # ── Session management ──
        VoiceTrace.log("WakeSessionManager", status="started", session_id=session_id)
        session = mgr.begin_or_resume()
        VoiceTrace.log("WakeSessionManager", status="success", session_id=session_id,
                       next_stage="Wake Context Builder")

        # ── Build context ──
        VoiceTrace.log("Wake Context Builder", status="started", session_id=session_id)
        wake_context = build_wake_context(session_manager=mgr, speaker_audio=speaker_audio, session_id=session_id)
        VoiceTrace.log("Wake Context Builder", status="success", session_id=session_id,
                       details={
                           "time_of_day": wake_context["time_of_day"],
                           "first_interaction": wake_context["first_interaction_of_day"],
                           "within_cooldown": wake_context["within_cooldown_window"],
                       },
                       next_stage="Hermes")

        # ── Build prompt ──
        prompt_template = prompt_loader.load("wake_greeting.md")
        context_str = "\n".join(f"- {k}: {v}" for k, v in wake_context.items())
        goal = prompt_template.replace("{context}", context_str)

        metadata = {
            "trigger": "wake_word",
            "mission_type": "wake_greeting",
            "priority": "system",
            "transport": "voice",
            "hidden": True,
            "persist_memory": False,
            "reflection": False,
            "requires_user_message": False,
            "stream": True,
        }

        EventPublisher.publish(
            subsystem="hermes",
            event_type="WakeGreetingStarted",
            session_id=session_id,
            payload={},
        )

        # ── Athena (via agent pipeline) ──
        wake_start = time.time()
        VoiceTrace.log("Hermes", status="started", session_id=session_id, next_stage="Athena")

        agent_result = agent.run(goal, session_id=session_id, stream=True, metadata=metadata, cancel_event=cancel_event)
        trace_scope = {'session_id': session_id, 'mission_id': agent_result.mission_id}

        # The Runtime iterator starts generation on consumption, not at graph admission.
        generation_started = time.monotonic()
        VoiceTrace.log('Runtime greeting', status='started', **trace_scope)
        stream_id = None
        if agent_result.tool_used and agent_result.tool_result is not None:
            res = agent_result.tool_result.metadata
            if isinstance(res, dict) and res.get("is_stream"):
                stream_id = res.get("stream_id")

        full_response_parts: list[str] = []

        if stream_id:
            from app.runtime.stream import stream_registry
            with stream_registry.consume(stream_id) as chunks:
                if chunks is None:
                    VoiceTrace.log('Runtime greeting', status='failed', **trace_scope)
                    yield DeliveryPayload(type="error", content="Stream handle not found for wake greeting")
                    return
                for chunk in chunks:
                    if cancel_event and cancel_event.is_set():
                        break
                    full_response_parts.append(chunk)
        else:
            result = agent_result.tool_result
            if result is None or not result.success:
                VoiceTrace.log('Runtime greeting', status='failed', **trace_scope)
                yield DeliveryPayload(type="error", content="Wake greeting generation failed")
                return
            response = str(result.output)
            full_response_parts.append(response)

        if cancel_event and cancel_event.is_set():
            VoiceTrace.log('Runtime greeting', status='cancelled', **trace_scope)
            return

        VoiceTrace.log('Runtime greeting', status='success',
                       latency_ms=(time.monotonic() - generation_started) * 1000, **trace_scope)
        full_response = "".join(full_response_parts)

        # ── Parse greeting decision ──
        if not full_response.strip():
            VoiceTrace.log('Greeting Decision', status='failed', **trace_scope)
            yield DeliveryPayload(type="error", content="Athena returned empty response for wake greeting")
            return

        try:
            decision = _parse_greeting_decision(full_response)
        except ValidationError:
            VoiceTrace.log('Greeting Decision', status='failed', **trace_scope)
            yield DeliveryPayload(type="error", content="Wake greeting decision was not valid")
            return
        VoiceTrace.log("Greeting Decision",
                       status="skipped" if not decision.should_greet else "generated",
                       **trace_scope)

        if not decision.should_greet:
            VoiceTrace.log("Mission Graph", status="success", session_id=session_id)
            VoiceTrace.log("Hermes", status="success", session_id=session_id)
            EventPublisher.publish(
                subsystem="hermes",
                event_type="WakeGreetingSkipped",
                session_id=session_id,
                payload={},
            )
            yield DeliveryPayload(type="skip")
            return

        VoiceTrace.log("Mission Graph", status="success", session_id=session_id,
                       next_stage="Delivery Layer")

        # Only renderer acknowledgment of completed playback consumes the cooldown.
        greeting_text = decision.greeting_text.strip()
        # No verified same-utterance owner path is active here. Reject before
        # either text or audio delivery, even when generation ignores the prompt.
        normalized = unicodedata.normalize('NFKC', greeting_text).casefold()
        if re.search(r'\bsir\b', normalized) or 'foryousiralways' in ''.join(c for c in normalized if c.isalpha()):
            yield DeliveryPayload(type='error', content='Wake greeting unavailable')
            return
        VoiceTrace.log('Finalized response', **trace_scope)
        yield DeliveryPayload(type="chunk", content=greeting_text, mission_id=agent_result.mission_id)

        yield delivery_layer.speak(session_id=session_id, mission_id=agent_result.mission_id,
                                   text=greeting_text, cancel_event=cancel_event)

        total_latency = (time.time() - wake_start) * 1000
        VoiceTrace.log("WakeController", status="completed", session_id=session_id,
                       latency_ms=total_latency)

        EventPublisher.publish(
            subsystem="hermes",
            event_type="WakeGreetingPrepared",
            session_id=session_id,
            payload={"latency_ms": round(total_latency)},
        )
        yield DeliveryPayload(type="done")


wake_controller = WakeController()
