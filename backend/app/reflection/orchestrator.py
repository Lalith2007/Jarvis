import logging
from typing import Any, Dict
from app.platform.publisher import EventPublisher
from app.mission.graph import MissionGraph
from app.reflection.core.models import ReflectionResult, ReflectionMetrics, MissionSummary
from app.reflection.engines import (
    MissionAnalyzer, PerformanceAnalyzer, FailureAnalyzer, 
    ResourceAnalyzer, CapabilityAnalyzer, LearningEngine
)

logger = logging.getLogger(__name__)

class ReflectionOrchestrator:
    """
    Coordinates the reflection pipeline. Always runs strictly read-only and swallows exceptions.
    """
    def __init__(self):
        self.mission_analyzer = MissionAnalyzer()
        self.performance_analyzer = PerformanceAnalyzer()
        self.failure_analyzer = FailureAnalyzer()
        self.resource_analyzer = ResourceAnalyzer()
        self.capability_analyzer = CapabilityAnalyzer()
        self.learning_engine = LearningEngine()

    def reflect(self, mission_id: str, session_id: str | None, mission_dict: Dict[str, Any], graph: MissionGraph) -> ReflectionResult | None:
        try:
            EventPublisher.publish(
                subsystem="reflection",
                event_type="ReflectionStarted",
                mission_id=mission_id,
                session_id=session_id
            )
            
            steps = []
            
            # Deterministic, sequential pipeline
            analyzers = [
                self.mission_analyzer,
                self.performance_analyzer,
                self.failure_analyzer,
                self.resource_analyzer,
                self.capability_analyzer
            ]
            
            for analyzer in analyzers:
                step = analyzer.analyze(mission_dict, graph)
                steps.append(step)
                
            learning_step = self.learning_engine.analyze(mission_dict, graph, steps)
            steps.append(learning_step)
            
            # Aggregate all lessons and suggestions
            all_lessons = []
            all_suggestions = []
            metrics_dict = {}
            
            for step in steps:
                for lesson in step.lessons:
                    all_lessons.append(lesson)
                    EventPublisher.publish(
                        subsystem="reflection",
                        event_type="LessonGenerated",
                        mission_id=mission_id,
                        session_id=session_id,
                        payload=lesson.model_dump()
                    )
                    
                for suggestion in step.suggestions:
                    all_suggestions.append(suggestion)
                    EventPublisher.publish(
                        subsystem="reflection",
                        event_type="SuggestionGenerated",
                        mission_id=mission_id,
                        session_id=session_id,
                        payload=suggestion.model_dump()
                    )
                
                metrics_dict.update(step.metrics)
                
            metrics = ReflectionMetrics(**metrics_dict)
            summary = MissionSummary(
                mission_id=mission_id,
                session_id=session_id,
                success=graph.failed_nodes == 0,
                total_nodes=len(graph.nodes),
                successful_nodes=graph.successful_nodes,
                failed_nodes=graph.failed_nodes
            )
            
            result = ReflectionResult(
                mission_id=mission_id,
                summary=summary,
                metrics=metrics,
                steps=steps,
                lessons=all_lessons,
                suggestions=all_suggestions
            )
            
            # Save lessons only within the owning conversation, never the shared legacy pool.
            if (session_id and (all_lessons or all_suggestions)
                    and (graph.athena_decision or {}).get('task_type') != 'hosted_text'):
                import threading

                threading.Thread(
                    target=self._store_reflection_memory,
                    args=(mission_id, session_id, all_lessons, all_suggestions),
                    daemon=True,
                ).start()

            from app.mission.service import mission_service

            mission = mission_service.get_owned(mission_id, session_id)
            if mission is not None:
                mission._reflection_summary = summary.model_dump(include={
                    "success", "total_nodes", "successful_nodes", "failed_nodes",
                })
                model_steps = [{"stage": node.model_step.stage, "model_id": node.model_step.model_id,
                                "status": node.status.value, "elapsed_ms": node.execution_time_ms}
                               for node in graph.nodes.values() if node.model_step is not None]
                if model_steps:
                    mission._reflection_summary['model_steps'] = model_steps
            EventPublisher.publish(
                subsystem="reflection",
                event_type="ReflectionCompleted",
                mission_id=mission_id,
                session_id=session_id
            )
            return result
            
        except Exception as exc:
            logger.warning("Reflection failed (%s)", type(exc).__name__)
            EventPublisher.publish(
                subsystem="reflection",
                event_type="ReflectionFailed",
                mission_id=mission_id,
                session_id=session_id,
                severity="error"
            )
            return None

    def report(self, mission_id: str, session_id: str | None) -> dict | None:
        from app.delivery.receipts import delivery_receipts
        from app.mission.service import mission_service

        mission = mission_service.get_owned(mission_id, session_id)
        if mission is None or session_id is None:
            return None
        # Join late transport facts on read. No re-analysis, lesson writes, or
        # wait for a delivery acknowledgment on the execution worker.
        return {
            "mission_id": mission_id,
            "execution_reflection": mission._reflection_summary,
            "delivery_outcomes": delivery_receipts.final_outcomes(mission_id, session_id),
        }

    def _store_reflection_memory(self, mission_id: str, session_id: str | None, lessons, suggestions) -> None:
        """Persist reflection lessons for the owning conversation (best-effort)."""
        if not session_id or not (lessons or suggestions):
            return
        try:
            from app.memory.engine import memory_engine
            from app.memory.core.models import MemoryRecord, MemoryType, MemoryImportance

            def _text(x):
                return getattr(x, "text", None) or getattr(x, "description", None) or str(x)

            body = "\n".join(
                [f"- Lesson: {_text(l)}" for l in lessons]
                + [f"- Suggestion: {_text(s)}" for s in suggestions]
            )
            memory_engine.store(
                MemoryRecord(
                    type=MemoryType.PROCEDURAL,
                    session_id=session_id,
                    importance=MemoryImportance.NORMAL,
                    title=f"Reflection: mission {mission_id[:8]}",
                    summary=f"{len(lessons)} lessons, {len(suggestions)} suggestions.",
                    content=body,
                    tags=["reflection", "learned"],
                    source="reflection",
                )
            )
        except Exception as exc:  # reflection is always best-effort
            logger.debug("reflection memory store skipped (%s)", type(exc).__name__)


reflection_orchestrator = ReflectionOrchestrator()
