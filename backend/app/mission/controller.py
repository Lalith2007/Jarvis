import logging
import threading
import time
from datetime import datetime
from typing import TYPE_CHECKING

from app.capabilities.core.grounding import GROUNDING_CAPABILITY_IDS
from app.execution.control import ExecutionCancelled, ExecutionControl
from app.execution.manager import execution_manager
from app.execution.models import ExecutionContext
from app.mission.events import MissionEventType
from app.mission.graph import MissionGraph, MissionNode, NodeStatus, NodeType
from app.mission.models import (
    Mission,
    MissionPriority,
    MissionStatus,
)
from app.mission.builder import mission_graph_builder
from app.runtime.result import NO_ELIGIBLE_MODEL
from app.mission.engine import graph_execution_manager
from app.mission.service import mission_service
from app.tools.models import ToolResult
from app.providers.qualification import MAX_OUTPUT_TOKENS, QualificationEvidence, QualificationProbe

if TYPE_CHECKING:
    from app.llm.hosted_text import HostedTextTurn

logger = logging.getLogger(__name__)


class MissionController:
    """
    Operating System Kernel of JARVIS.

    Every mission enters the backend here.

    The controller owns the lifecycle.

    It delegates planning and execution to the Pipeline.
    It does not perform them itself.
    """

    def create(
        self,
        goal: str,
        session_id: str | None = None,
        metadata: dict | None = None,
        *, priority: MissionPriority = MissionPriority.NORMAL,
    ) -> tuple[Mission, ExecutionContext]:

        from app.platform.publisher import EventPublisher

        mission = mission_service.create(goal, session_id=session_id, priority=priority)
        mission._control = ExecutionControl()
        if metadata:
            mission.metadata.update(metadata)
            
        execution = execution_manager.create(goal)
        execution.parent_mission_id = mission.id
        if metadata:
            execution.metadata.update(metadata)

        if session_id:
            execution.metadata["session_id"] = session_id

        mission_service.add_execution(
            mission,
            execution.mission_id,
        )
        mission.execution_id = execution.mission_id

        EventPublisher.publish(
            subsystem="mission",
            event_type="MissionCreated",
            mission_id=mission.id,
            session_id=session_id,
            execution_id=execution.mission_id,
        )

        return mission, execution

    def run_qualification(self, probe: QualificationProbe, prompt: str, maximum: int) -> QualificationEvidence:
        if prompt != probe.prompt or maximum != MAX_OUTPUT_TOKENS or not probe.authorized() or probe.evidence is not None:
            raise PermissionError('Qualification mission denied')
        mission, execution = self.create(prompt, metadata={'persist_memory': False, 'mission_type': 'qualification'})
        mission._qualification_probe = probe
        try:
            result, _ = self.execute(mission, execution)
            if not result.success or probe.evidence is None:
                raise RuntimeError('Qualification mission failed')
            return probe.evidence
        finally:
            mission._qualification_probe = None

    def run(
        self,
        goal: str,
        session_id: str | None = None,
        stream: bool = False,
        metadata: dict | None = None,
        cancel_event: threading.Event | None = None,
        *, hosted_turn: 'HostedTextTurn | None' = None,
    ) -> tuple[ToolResult, ExecutionContext]:
        if hosted_turn is not None and (hosted_turn.owner != session_id or hosted_turn.text != goal
                                        or not stream or metadata != {'transport': 'text'}):
            raise PermissionError('Hosted mission input denied')
        mission, execution = self.create(goal, session_id=session_id, metadata=metadata)
        return self.execute(mission, execution, stream=stream, cancel_event=cancel_event, hosted_turn=hosted_turn)

    def execute(
        self, mission: Mission, execution: ExecutionContext, *, stream: bool = False,
        cancel_event: threading.Event | None = None, hosted_turn: 'HostedTextTurn | None' = None,
    ) -> tuple[ToolResult, ExecutionContext]:
        from app.runtime.service import runtime_service
        from app.runtime.stream import stream_registry

        control = mission._control
        assert control is not None
        with control.condition:
            if control.started:
                raise ValueError("Mission execution has already been claimed")
            control.started = True
            control.disconnect = cancel_event
        session_id = mission.session_id
        is_background = mission.metadata.get("is_background", False)
        schedule_at = mission.metadata.get("schedule_at")
        # Queued missions have no stream consumer. Generate a finalized result instead.
        mission.metadata["stream"] = stream and not (is_background or schedule_at)

        try:
            self._phase(mission, MissionStatus.ANALYZING)
            with control.operation():
                execution_manager.start(execution)
                self._publish_control(mission, "MissionStarted")
                execution.runtime_session = runtime_service.create_session()
                self._publish_control(mission, MissionEventType.PLANNING.value)
                graph = (mission_graph_builder.build(mission) if hosted_turn is None
                         else mission_graph_builder.build(mission, hosted_turn=hosted_turn))

            decision = graph.athena_decision or {}
            if (decision.get('recommended_models') == [] and not decision.get('policy_rejection')
                    and decision.get('task_type') != 'repository_display'):
                result = self._settle(mission, execution, NO_ELIGIBLE_MODEL, False)
                return result, execution

            if is_background or schedule_at:
                scheduled = datetime.fromisoformat(schedule_at.replace("Z", "+00:00")) if schedule_at else None
                self._phase(mission, MissionStatus.QUEUED if scheduled else MissionStatus.EXECUTING)
                # Acknowledged background work does not depend on the HTTP connection.
                control.disconnect = None

                def _background_worker() -> None:
                    try:
                        if scheduled:
                            delay = max(0, (scheduled - datetime.now(scheduled.tzinfo)).total_seconds())
                            control.cancel_requested.wait(delay)
                        result = self._run_graph(mission, graph)
                        self._settle_result(mission, execution, graph, result)
                    except ExecutionCancelled:
                        self._settle(mission, execution, "Mission cancelled", False)
                    except Exception as exc:
                        logger.warning("Background mission failed (%s)", type(exc).__name__)
                        self._settle(mission, execution, "Mission execution failed", False)

                threading.Thread(target=_background_worker, daemon=True).start()
                return ToolResult(success=True, output=f"Mission queued for background execution. ID: {mission.id}"), execution

            result = self._run_graph(mission, graph)
            if isinstance(result, dict) and result.get("is_stream"):
                stream_id = result["stream_id"]
                with control.condition:
                    if not control.cancelled:
                        stream_registry.bind(stream_id, lambda outcome, text: self._finish_stream(
                            mission, execution, graph, session_id, outcome, text,
                        ), control=control)
                        mission._stream_id = stream_id
                        return ToolResult(success=True, output="<stream>", metadata=result), execution
                stream_registry.discard(stream_id)
                raise ExecutionCancelled
            return self._settle_result(mission, execution, graph, result), execution
        except ExecutionCancelled:
            return self._settle(mission, execution, "Mission cancelled", False), execution
        except Exception as exc:
            logger.warning("Mission pipeline error (%s)", type(exc).__name__)
            return self._settle(mission, execution, "Mission pipeline failed", False), execution

    @staticmethod
    def _phase(mission: Mission, status: MissionStatus) -> None:
        control = mission._control
        assert control is not None
        with control.condition:
            control.checkpoint()
            if not mission_service.update_status(mission, status):
                raise ExecutionCancelled

    def _run_graph(self, mission: Mission, graph: MissionGraph):
        self._phase(mission, MissionStatus.EXECUTING)
        self._publish_control(mission, MissionEventType.EXECUTING.value)
        return graph_execution_manager.execute(
            graph, mission.id, session_id=mission.session_id, publish_terminal=False, control=mission._control,
        )

    def _settle_result(self, mission: Mission, execution: ExecutionContext, graph: MissionGraph, result) -> ToolResult:
        if (graph.athena_decision or {}).get('task_type') == 'repository_display':
            if result is None:
                return self._settle(mission, execution, 'Requested repository document is unavailable.', False)
            parts = []
            for entry in result['files']:
                label = entry['name'] + (' (truncated)' if entry['truncated'] else '')
                body = '\n'.join('    ' + line for line in entry['content'].splitlines())
                parts.append(f'{label}\n\n{body}')
            settled = self._settle(mission, execution, '\n\n'.join(parts), True)
            settled.metadata = {'local_repository_read': True}
            return settled
        response = (self._grounding_failure_message(graph) or "Mission execution failed") if result is None else ""
        tool_result_obj = ToolResult(success=False, output=response)
        if result is not None:
            if isinstance(result, dict) and "response" in result:
                response = result["response"]
                tool_result_obj = ToolResult(success=True, output=response)
            elif hasattr(result, "output"):
                response = result.output
                tool_result_obj = (
                    result
                    if isinstance(result, ToolResult)
                    else ToolResult(
                        success=getattr(result, "success", True), output=response
                    )
                )
            elif hasattr(result, "result"):
                res_val = result.result
                response = str(res_val)
                tool_result_obj = ToolResult(
                    success=getattr(result, "success", True), output=response
                )
            else:
                response = str(result)
                tool_result_obj = ToolResult(success=True, output=response)

        return self._settle(mission, execution, str(response), tool_result_obj.success)

    def _settle(self, mission: Mission, execution: ExecutionContext, response: str, success: bool) -> ToolResult:
        self._cleanup_runtime(execution)
        control = mission._control
        assert control is not None
        with control.condition:
            mission._stream_id = None
            if control.cancelled:
                if mission_service.cancel(mission):
                    execution_manager.cancel(execution)
                    self._publish_control(mission, "MissionCancelled")
                return ToolResult(success=False, output="Mission cancelled")
            if success:
                self.complete(mission, execution, response, mission.session_id)
            else:
                self.fail(mission, execution, response, mission.session_id)
            return ToolResult(success=success, output=response)

    @staticmethod
    def _publish_control(mission: Mission, event_type: str) -> None:
        from app.platform.publisher import EventPublisher

        EventPublisher.publish(subsystem="mission", event_type=event_type, mission_id=mission.id,
                               session_id=mission.session_id, execution_id=mission.execution_id)

    def control(self, mission: Mission, action: str) -> tuple[str, int] | None:
        control = mission._control
        if control is None:
            return None
        with control.condition:
            if mission.status == MissionStatus.CANCELLED and action == "cancel":
                return mission.status.value, 0
            if mission.status in (MissionStatus.COMPLETED, MissionStatus.FAILED, MissionStatus.CANCELLED):
                return None
            if action == "cancel":
                if not control.cancel_requested.is_set():
                    control.request_cancel()
                    mission_service.update_status(mission, MissionStatus.CANCELLING)
                    self._publish_control(mission, "MissionCancelling")
                stream_id = mission._stream_id
            elif control.cancelled:
                return None
            elif action == "pause" and not control.paused:
                mission._resume_status = mission.status
                control.paused = True
                mission_service.update_status(mission, MissionStatus.WAITING)
                self._publish_control(mission, "MissionPaused")
                return "paused", control.in_flight
            elif action == "resume" and control.paused:
                assert mission._resume_status is not None
                control.paused = False
                mission_service.update_status(mission, mission._resume_status)
                mission._resume_status = None
                control.condition.notify_all()
                self._publish_control(mission, "MissionResumed")
                return "resumed", control.in_flight
            else:
                return None
        if stream_id is not None:
            from app.runtime.stream import stream_registry

            # The claiming worker closes an active generator itself.
            stream_registry.discard(stream_id)
        with control.condition:
            return mission.status.value, control.in_flight

    @staticmethod
    def _cleanup_runtime(execution: ExecutionContext) -> None:
        if execution.runtime_session:
            from app.runtime.service import runtime_service

            session = execution.runtime_session
            execution.runtime_session = None
            runtime_service.cleanup_session(session)

    def _finish_stream(
        self, mission: Mission, execution: ExecutionContext, graph: MissionGraph,
        session_id: str | None, outcome: str, text: str,
    ) -> None:
        control = mission._control
        assert control is not None
        runtime_node = next(node for node in graph.nodes.values() if node.capability == "runtime.generate")
        runtime_node.result = text if outcome == "completed" and not control.cancelled else None
        if outcome == "cancelled":
            control.request_cancel()
            runtime_node.status = NodeStatus.CANCELLED
            self._settle(mission, execution, "Mission cancelled", False)
            return
        if outcome == "failed":
            runtime_node.status = NodeStatus.FAILED
            self._settle(mission, execution, "Generation failed", False)
            return
        try:
            control.checkpoint(wait_for_resume=False)
            if (graph.athena_decision or {}).get("requires_reflection"):
                from app.mission.capabilities import capability_manager

                self._phase(mission, MissionStatus.REFLECTING)
                node = MissionNode(
                    id=f"{graph.graph_id}:reflection",
                    type=NodeType.AGGREGATOR,
                    capability="mission.reflect",
                    metadata={"mission_id": mission.id, "execution_id": execution.mission_id,
                              "session_id": session_id},
                )
                deadline = time.monotonic() + node.timeout
                with control.operation(deadline):
                    capability_manager.execute(node, graph=graph, control=control, deadline=deadline)
                control.checkpoint(deadline, wait_for_resume=False)
            if not self._settle(mission, execution, text, True).success:
                raise ExecutionCancelled
        except ExecutionCancelled:
            runtime_node.status = NodeStatus.CANCELLED
            runtime_node.result = None
            self._settle(mission, execution, "Mission cancelled", False)
            raise
        except Exception as exc:
            logger.warning("Stream finalization failed (%s)", type(exc).__name__)
            self._settle(mission, execution, "Stream finalization failed", False)
            raise RuntimeError("Stream finalization failed") from None

    def _grounding_failure_message(self, graph) -> str | None:
        """
        If a required grounding capability failed or was cancelled (so
        runtime.generate never produced grounded output), return an explicit
        refusal listing the sources that could not be retrieved.  Returns None
        when there is no grounding failure to report.
        """
        failed = [
            node.capability
            for node in graph.nodes.values()
            if node.capability in GROUNDING_CAPABILITY_IDS
            and node.status in (NodeStatus.FAILED, NodeStatus.CANCELLED, NodeStatus.SKIPPED)
        ]
        if not failed:
            return None
        return (
            "I was unable to retrieve the authoritative system information "
            "required to answer this question. The following data sources did "
            f"not return results: {', '.join(sorted(set(failed)))}. "
            "I will not fabricate this information from prior knowledge."
        )

    def complete(
        self,
        mission: Mission,
        execution: ExecutionContext,
        response: str,
        session_id: str | None = None,
    ) -> None:

        from app.platform.publisher import EventPublisher

        if not mission_service.complete(mission, response=response):
            return
        execution_manager.complete(execution)

        EventPublisher.publish(
            subsystem="mission",
            event_type="MissionCompleted",
            mission_id=mission.id,
            session_id=session_id,
            execution_id=execution.mission_id,
        )

    def fail(
        self,
        mission: Mission,
        execution: ExecutionContext,
        response: str,
        session_id: str | None = None,
    ) -> None:

        from app.platform.publisher import EventPublisher

        if not mission_service.fail(mission, response=response):
            return
        execution_manager.fail(execution)

        EventPublisher.publish(
            subsystem="mission",
            event_type="MissionFailed",
            mission_id=mission.id,
            session_id=session_id,
            execution_id=execution.mission_id,
            severity="error",
        )


mission_controller = MissionController()
