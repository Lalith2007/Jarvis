import concurrent.futures
import logging
import time
from datetime import datetime
from typing import Any

from app.capabilities.core.arguments import ArgumentError
from app.execution.control import ExecutionCancelled, ExecutionControl
from app.mission.capabilities import capability_manager
from app.mission.events import MissionEventType
from app.mission.graph import MissionGraph, MissionNode, NodeStatus
from app.platform.publisher import EventPublisher

logger = logging.getLogger(__name__)
_MAX_WORKERS = 10


class GraphExecutionManager:
    """Schedule a validated mission DAG. CapabilityManager owns execution."""

    def execute(
        self, graph: MissionGraph, mission_id: str, session_id: str | None = None, *,
        publish_terminal: bool = True, control: ExecutionControl | None = None,
    ) -> Any:
        node_deps = graph.validate_for_execution()
        if any(node.model_step is not None for node in graph.nodes.values()):
            capability_manager.reserve_model_workflow(graph, mission_id, session_id)
        control = control or ExecutionControl()
        start_time = time.monotonic()
        if publish_terminal:
            self._publish(MissionEventType.MISSION_STARTED, mission_id, session_id)

        pending = set(graph.nodes)
        completed: set[str] = set()
        failed = False
        with concurrent.futures.ThreadPoolExecutor(max_workers=_MAX_WORKERS) as executor:
            futures: dict[concurrent.futures.Future[bool], str] = {}
            while pending or futures:
                if not failed:
                    for node_id in sorted(pending):
                        if len(futures) == _MAX_WORKERS:
                            break
                        if not node_deps[node_id].issubset(completed):
                            continue
                        with control.condition:
                            if control.cancelled or (control.paused and futures):
                                break
                            try:
                                control.checkpoint()
                            except ExecutionCancelled:
                                break
                            node = graph.nodes[node_id]
                            node.metadata["session_id"] = session_id
                            node.status = NodeStatus.QUEUED
                            self._publish(MissionEventType.NODE_QUEUED, mission_id, session_id,
                                          node_id=node.id, capability=node.capability)
                            pending.remove(node_id)
                            future = executor.submit(self._execute_node_with_retries, node, mission_id, session_id,
                                                     graph, control)
                            futures[future] = node_id

                if not futures:
                    # No runnable work and nodes still pending: fail instead of reporting completion.
                    failed = True
                    break
                done, _ = concurrent.futures.wait(futures, return_when=concurrent.futures.FIRST_COMPLETED)
                for future in sorted(done, key=futures.__getitem__):
                    node_id = futures.pop(future)
                    if future.result():
                        completed.add(node_id)
                        graph.successful_nodes += 1
                    else:
                        failed = True
                        if graph.nodes[node_id].status == NodeStatus.FAILED:
                            graph.failed_nodes += 1
                # Drain already dispatched work on failure so its final state is recorded.

        with control.condition:
            cancelled = control.cancelled
            for node_id in sorted(pending):
                graph.nodes[node_id].status = NodeStatus.CANCELLED if cancelled else NodeStatus.SKIPPED
                self._publish(MissionEventType.NODE_CANCELLED if cancelled else MissionEventType.NODE_SKIPPED,
                              mission_id, session_id, node_id=node_id,
                              reason="cancelled" if cancelled else "graph_failed" if graph.failed_nodes else "graph_stalled")
            graph.graph_duration_ms = (time.monotonic() - start_time) * 1000
            succeeded = not cancelled and not failed and completed == graph.nodes.keys()
            if publish_terminal:
                event = MissionEventType.CANCELLED if cancelled else (
                    MissionEventType.MISSION_COMPLETED if succeeded else MissionEventType.MISSION_FAILED)
                self._publish(event, mission_id, session_id)
        if not succeeded:
            for node_id in completed:
                self._discard_stream(graph.nodes[node_id], graph.nodes[node_id].result)
            return None

        synthesis = next((node for node in graph.nodes.values()
                          if node.model_step is not None and node.model_step.stage == 'synthesis'), None)
        if synthesis is not None:
            return synthesis.result  # Reflection measures this workflow; it is not the user response.

        # Prefer the canonical terminal node. Use ID as the tie-break for multiple leaves.
        prerequisites = set().union(*node_deps.values())
        priority = {"mission.reflect": 0, "runtime.generate": 1}
        chosen = min(graph.nodes.keys() - prerequisites,
                     key=lambda node_id: (priority.get(graph.nodes[node_id].capability, 2), node_id))
        return graph.nodes[chosen].result

    def _execute_node_with_retries(
        self, node: MissionNode, mission_id: str, session_id: str | None, graph: MissionGraph, control: ExecutionControl,
    ) -> bool:
        start_time = time.monotonic()
        deadline = start_time + node.timeout
        for attempt in range(1, node.retry_count + 2):
            result = None
            try:
                with control.operation(deadline):
                    node.status = NodeStatus.RUNNING
                    node.started_at = node.started_at or datetime.now()
                    self._publish(MissionEventType.NODE_STARTED, mission_id, session_id, node_id=node.id, attempt=attempt)
                    result = capability_manager.execute(node, graph=graph, control=control, deadline=deadline)
                with control.condition:
                    control.checkpoint(deadline, wait_for_resume=False)
                    elapsed = (time.monotonic() - start_time) * 1000
                    node.execution_time_ms = node.capability_latency = elapsed
                    node.completed_at = datetime.now()
                    node.result = result
                    node.status = NodeStatus.COMPLETED
                    self._publish(MissionEventType.NODE_COMPLETED, mission_id, session_id,
                                  node_id=node.id, execution_time_ms=elapsed)
                    return True
            except Exception as exc:
                self._discard_stream(node, result)
                if control.cancelled or isinstance(exc, ExecutionCancelled):
                    node.status = NodeStatus.CANCELLED
                    node.completed_at = datetime.now()
                    self._publish(MissionEventType.NODE_CANCELLED, mission_id, session_id, node_id=node.id)
                    return False
                timed_out = isinstance(exc, TimeoutError) or time.monotonic() >= deadline
                logger.warning("Mission node failed (%s)%s", type(exc).__name__, " after timeout" if timed_out else "")
                if timed_out or isinstance(exc, (ArgumentError, PermissionError)) or attempt > node.retry_count:
                    node.status = NodeStatus.FAILED
                    node.completed_at = datetime.now()
                    self._publish(MissionEventType.NODE_FAILED, mission_id, session_id,
                                  node_id=node.id, reason="timeout" if timed_out else "execution_failed", attempt=attempt)
                    return False
                continue

        return False

    @staticmethod
    def _discard_stream(node: MissionNode, result: Any) -> None:
        if node.capability == "runtime.generate" and isinstance(result, dict) and result.get("is_stream"):
            from app.runtime.stream import stream_registry

            stream_registry.discard(result["stream_id"])
            node.result = None

    @staticmethod
    def _publish(event: MissionEventType, mission_id: str, session_id: str | None, **payload: Any) -> None:
        EventPublisher.publish(
            subsystem="mission", event_type=event.value, mission_id=mission_id, session_id=session_id,
            severity="error" if event in (MissionEventType.NODE_FAILED, MissionEventType.MISSION_FAILED) else "info",
            payload=payload,
        )


graph_execution_manager = GraphExecutionManager()
