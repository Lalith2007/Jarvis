import json
import uuid
from datetime import datetime
from hashlib import sha256
import time
from typing import TYPE_CHECKING

from app.agent.service import agent
from app.config.settings import settings
from app.formatters.markdown import markdown
from app.llm.service import llm
from app.llm.prompts.loader import prompt_loader
from app.memory.conversation.service import conversation
from app.platform.publisher import EventPublisher
from app.storage.service import storage
from app.runtime.result import NO_ELIGIBLE_MODEL
from app.delivery import delivery_layer, DeliveryPayload
from app.utils.voice_trace import VoiceTrace
from app.wake.context import build_wake_context

if TYPE_CHECKING:
    from app.llm.hosted_text import DesktopTypedInput, HostedTextSession, HostedTextTurn


class Hermes:
    """
    Hermes — stateless request coordinator.

    Hermes does not own state. Conversation state is owned by MemoryService.
    Hermes receives a complete PromptContext and generates a response.
    """

    def __init__(self):
        self.llm = llm

    def chat(
        self,
        user_query: str,
        session_id: str | None = None,
    ) -> tuple[str, str]:
        """
        Execute the full Hermes pipeline synchronously.

        Returns (response, session_id).
        """

        session_id = session_id or str(uuid.uuid4())

        # ── HermesReceivedRequest ─────────────────────────────────────
        EventPublisher.publish(
            subsystem="hermes",
            event_type="HermesReceivedRequest",
            session_id=session_id,
        )

        # ── Execute agent (Mission → Planner → Executor → Runtime) ────
        # Agent.run() internally calls MissionController which emits
        # MissionCreated, MissionStarted, and MissionCompleted events.
        agent_result = agent.run(user_query, session_id=session_id)

        result = agent_result.tool_result
        response = str(result.output) if result is not None else "Mission execution failed."

        # ── Persist conversation ──────────────────────────────────────
        if result is not None and result.success and not (result.metadata or {}).get('local_repository_read'):
            self._record_turn(session_id, user_query, response)
        return response, session_id

    @staticmethod
    def _record_turn(session_id: str, user_query: str, response: str) -> None:
        conversation.add_turn(session_id, user_query, response)
        if settings.STORE_CHAT_TRANSCRIPTS:
            session_path = sha256(session_id.encode()).hexdigest()
            storage.append(
                f"jarvis/conversations/{session_path}/{datetime.now().date()}.md",
                markdown.conversation(user=user_query, assistant=response),
            )

    def hosted_text(self, session: 'HostedTextSession', credential: str, submission: 'DesktopTypedInput',
                    cancel_event=None):
        """Private ingress for a trusted native text submitter; ordinary chat cannot select it."""
        with session.accept(credential, submission) as turn:
            yield from self.chat_stream(turn.text, session_id=turn.owner, cancel_event=cancel_event,
                                        hosted=(session, turn))

    def chat_stream(
        self,
        user_query: str,
        session_id: str | None = None,
        cancel_event=None,
        transport: str = "text",
        interrupted_context: str | None = None,
        *, hosted: 'tuple[HostedTextSession, HostedTextTurn] | None' = None,
    ):
        """
        Streaming variant.  Yields text chunks then saves the full
        response to conversation memory when done.

        This is a synchronous generator — run it in asyncio.to_thread()
        when calling from an async FastAPI endpoint.
        """

        session_id = session_id or str(uuid.uuid4())

        if interrupted_context:
            goal = (
                f"[INTERRUPTED RESPONSE]\n{interrupted_context}\n\n"
                f"[USER INTERRUPTION]\nThe user interrupted with: {user_query}\n\n"
                "Decide how to handle this interruption. You may continue the previous response, "
                "replace it with a new answer, merge both, or start fresh. "
                "Respond naturally as if in a real conversation."
            )
        else:
            goal = user_query

        EventPublisher.publish(
            subsystem="hermes",
            event_type="HermesReceivedRequest",
            session_id=session_id,
            payload={"interrupted": interrupted_context is not None},
        )

        is_voice = (transport == "voice")
        if is_voice:
            VoiceTrace.log("Hermes", status="started", session_id=session_id)
            VoiceTrace.log("Athena", status="started", session_id=session_id)

        # Execute mission pipeline (blocking but fast — stream runs in background)
        metadata = {"transport": transport}
        if interrupted_context:
            metadata["interrupted"] = True

        athena_start = time.time()
        agent_result = agent.run(goal, session_id=session_id, stream=True, metadata=metadata,
                                 cancel_event=cancel_event, hosted_turn=hosted[1] if hosted else None)
        
        if is_voice:
            VoiceTrace.log("Athena", status="success", latency_ms=(time.time() - athena_start) * 1000, session_id=session_id)
            VoiceTrace.log("Mission Graph", status="started", session_id=session_id)
        
        stream_id = None
        if agent_result.tool_used and agent_result.tool_result is not None:
            # metadata should be a dict matching StreamResult schema
            res = agent_result.tool_result.metadata
            if isinstance(res, dict) and res.get("is_stream"):
                stream_id = res.get("stream_id")
        
        full_response_parts: list[str] = []
        
        if stream_id:
            from app.runtime.stream import stream_registry
            with stream_registry.consume(stream_id) as chunks:
                if chunks is None:
                    yield DeliveryPayload(type="error", content="Streaming failed: handle not found.")
                    return
                for chunk in chunks:
                    if cancel_event and cancel_event.is_set():
                        break
                    full_response_parts.append(chunk)
                    yield DeliveryPayload(type="chunk", content=chunk, mission_id=agent_result.mission_id)
        else:
            # The graph may return a finalized non-streaming result or fail before generation.
            result = agent_result.tool_result
            if result is None or not result.success:
                known_errors = (NO_ELIGIBLE_MODEL, 'Requested repository document is unavailable.')
                message = result.output if result is not None and result.output in known_errors else 'Mission execution failed'
                yield DeliveryPayload(type='error', content=message)
                return
            response = str(result.output)
            full_response_parts.append(response)
            yield DeliveryPayload(type="chunk", content=response, mission_id=agent_result.mission_id)

        if cancel_event and cancel_event.is_set():
            # Abort persistence if client disconnected early
            if is_voice:
                VoiceTrace.log("Mission Graph", status="cancelled", session_id=session_id)
            return

        if is_voice:
            VoiceTrace.log("Mission Graph", status="success", session_id=session_id)
            VoiceTrace.log("Delivery Layer", status="started", session_id=session_id)

        # Persist after streaming completes
        full_response = "".join(full_response_parts)

        is_hidden = metadata.get("hidden", False) if metadata else False
        if hosted:
            hosted[0].remember(hosted[1], full_response)
        elif not is_hidden and not (agent_result.tool_result.metadata or {}).get('local_repository_read'):
            self._record_turn(session_id, user_query, full_response)

        if is_voice:
            yield delivery_layer.speak(session_id=session_id, mission_id=agent_result.mission_id,
                                       text=full_response, cancel_event=cancel_event)

    SKIP_GREETING_SENTINEL = "[SKIP_GREETING]"

    def handle_wake(
        self,
        session_id: str | None = None,
        cancel_event=None,
        client_type: str = "desktop",
    ):
        """
        Autonomous wake greeting pipeline — delegates to WakeController.
        """
        from app.wake.controller import wake_controller
        yield from wake_controller.execute_wake(
            session_id=session_id,
            client_type=client_type,
            cancel_event=cancel_event,
        )


hermes = Hermes()
