from threading import Event
from typing import TYPE_CHECKING

from app.agent.models import AgentResult
from app.mission.controller import mission_controller

if TYPE_CHECKING:
    from app.llm.hosted_text import HostedTextTurn


class Agent:
    """
    Primary entry point into the JARVIS backend.

    Hermes communicates only with Agent.

    Agent delegates the complete request lifecycle
    to the Mission Controller.
    """

    def run(
        self,
        query: str,
        session_id: str | None = None,
        stream: bool = False,
        metadata: dict | None = None,
        cancel_event: Event | None = None,
        *, hosted_turn: 'HostedTextTurn | None' = None,
    ) -> AgentResult:

        result, execution = mission_controller.run(
            query,
            session_id=session_id,
            stream=stream,
            metadata=metadata,
            cancel_event=cancel_event,
            hosted_turn=hosted_turn,
        )

        if result is None:
            return AgentResult(
                tool_used=False,
                metadata=execution.metadata,
                mission_id=execution.parent_mission_id,
            )

        return AgentResult(
            tool_used=True,
            tool_result=result,
            metadata=execution.metadata,
            mission_id=execution.parent_mission_id,
        )


agent = Agent()
