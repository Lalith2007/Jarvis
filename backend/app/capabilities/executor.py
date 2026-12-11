import time
import logging
from collections.abc import Callable
from datetime import datetime, timezone

from app.capabilities.core.base import BaseCapability
from app.capabilities.core.models import CapabilityContext, CapabilityResult, CapabilityDiagnostics
from app.capabilities.core.arguments import ArgumentError, validate_arguments
from app.execution.control import ExecutionCancelled
from app.platform.publisher import EventPublisher
from app.security.capability_policy import authorize_capability


logger = logging.getLogger(__name__)


class CapabilityExecutorLifecycle:
    """
    Manages the strict lifecycle of capability execution.
    """
    
    def __init__(self, authorize: Callable[[BaseCapability, CapabilityContext], None] = authorize_capability):
        self._authorize = authorize

    def execute(self, capability: BaseCapability, context: CapabilityContext) -> CapabilityResult:
        self._authorize(capability, context)
        if capability.argument_model is not None:
            context = context.model_copy(update={"arguments": validate_arguments(context.arguments, capability.argument_model)})
        elif context.arguments:
            raise ArgumentError("Capability does not declare a typed input schema")
        context.checkpoint()
        from app.capabilities.registry import capability_registry

        with capability_registry.running(capability):
            return self._run(capability, context)

    def _run(self, capability: BaseCapability, context: CapabilityContext) -> CapabilityResult:
        diagnostics = CapabilityDiagnostics(
            initialized_at=datetime.now(timezone.utc)
        )
        # Defined up front so metrics recording works even if initialize/validate raises.
        start_time = time.time()

        EventPublisher.publish(
            subsystem="capabilities",
            event_type="CapabilityInitialized",
            payload={"capability_id": capability.id, "mission_id": context.mission_id}
        )
        
        try:
            # 1. Initialize
            capability.initialize(context)
            diagnostics.execution_trace.append("Initialized successfully.")
            
            # 2. Validate
            context.checkpoint()
            capability.validate(context)
            diagnostics.execution_trace.append("Validation passed.")
            
            # 3. Execute
            context.checkpoint()
            # Approval or registration can change while initialization is in flight.
            self._authorize(capability, context)
            diagnostics.started_at = datetime.now(timezone.utc)
            EventPublisher.publish(
                subsystem="capabilities",
                event_type="CapabilityStarted",
                payload={"capability_id": capability.id, "mission_id": context.mission_id}
            )
            
            start_time = time.time()
            result: CapabilityResult = capability.execute(context, diagnostics)
            execution_time = time.time() - start_time
            
            # 4. Metrics & Diagnostics
            result.execution_time = execution_time
            diagnostics.completed_at = datetime.now(timezone.utc)
            diagnostics.execution_trace.append(f"Execution completed in {execution_time:.3f}s.")
            result.diagnostics = diagnostics
            
            EventPublisher.publish(
                subsystem="capabilities",
                event_type="CapabilityCompleted",
                payload={"capability_id": capability.id, "mission_id": context.mission_id, "success": result.success}
            )

            if result.status != 'streaming':  # Runtime records the actual stream, not the handle.
                self._record_metrics(capability, result.success, execution_time * 1000)
            return result

        except (ExecutionCancelled, TimeoutError, PermissionError):
            raise
        except Exception as e:
            error_type = type(e).__name__
            diagnostics.exceptions.append(error_type)
            diagnostics.execution_trace.append(f"Execution failed ({error_type})")
            logger.warning("Capability %s failed (%s)", capability.id, error_type)

            EventPublisher.publish(
                subsystem="capabilities",
                event_type="CapabilityFailed",
                mission_id=context.mission_id,
                session_id=context.session_id,
                payload={"capability_id": capability.id, "reason": "execution_failed"},
            )

            self._record_metrics(capability, False, (time.time() - start_time) * 1000)
            return CapabilityResult(
                success=False,
                status="failed",
                errors=[str(e)],
                diagnostics=diagnostics
            )
            
        finally:
            # 5. Cleanup (always runs)
            try:
                capability.cleanup(context)
                diagnostics.execution_trace.append("Cleanup successful.")
            except Exception as e:
                error_type = type(e).__name__
                logger.warning("Capability %s cleanup failed (%s)", capability.id, error_type)
                diagnostics.execution_trace.append(f"Cleanup failed ({error_type})")

            # 6. Health Check (post-execution)
            try:
                # Cleanup owns resources; a post-run health probe is optional new work.
                if context.control is not None:
                    with context.control.condition:
                        context.control.checkpoint(context.deadline, wait_for_resume=False)
                        if context.control.paused:
                            raise ExecutionCancelled
                self._authorize(capability, context)
                health = capability.health_check()
                if health != capability.health_status:
                    capability.health_status = health
                    EventPublisher.publish(
                        subsystem="capabilities",
                        event_type="CapabilityHealthChanged",
                        payload={"capability_id": capability.id, "status": health}
                    )
            except (ExecutionCancelled, TimeoutError, PermissionError):
                pass
            except Exception as e:
                logger.warning("Capability %s health check failed (%s)", capability.id, type(e).__name__)

    @staticmethod
    def _record_metrics(capability: BaseCapability, success: bool, latency_ms: float) -> None:
        """Record execution metrics in the registry (Sprint 13.1 observability)."""
        try:
            from app.capabilities.registry import capability_registry
            capability_registry.record_metrics(capability.id, success, latency_ms)
        except Exception as exc:  # metrics must never break execution
            logger.debug("metrics recording skipped for %s: %s", capability.id, exc)

capability_lifecycle = CapabilityExecutorLifecycle()
