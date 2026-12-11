from app.capabilities.core.base import BaseCapability
from app.capabilities.core.models import (
    CapabilityManifest, CapabilityCategory, CapabilityConfig,
    CapabilityContext, CapabilityDiagnostics, CapabilityResult
)


class ReflectorCapability(BaseCapability):
    def __init__(self):
        manifest = CapabilityManifest(
            id="mission.reflect",
            name="Mission Reflector",
            version="1.0.0",
            author="System",
            description="Evaluates execution.",
            category=CapabilityCategory.REFLECTION,
            permissions=["reflect"],
        )
        config = CapabilityConfig()
        super().__init__(manifest, config)

    def initialize(self, context: CapabilityContext) -> None:
        pass

    def validate(self, context: CapabilityContext) -> None:
        pass

    def execute(self, context: CapabilityContext, diagnostics: CapabilityDiagnostics) -> CapabilityResult:
        graph = context.runtime_state.get("_graph_ref")
        if not graph:
            return CapabilityResult(
                success=False,
                status="failed",
                errors=["MissionGraph reference missing in capability context. Cannot reflect."]
            )
            
        from app.reflection.orchestrator import reflection_orchestrator
        
        result = reflection_orchestrator.reflect(
            mission_id=context.mission_id,
            session_id=context.session_id,
            mission_dict={}, # We don't have full mission object, reflection primarily uses graph anyway
            graph=graph
        )
        
        if result:
            return CapabilityResult(
                success=True,
                status="completed",
                result=result.model_dump()
            )
        else:
            return CapabilityResult(
                success=False,
                status="failed",
                errors=["Reflection failed to produce a result."]
            )

    def cleanup(self, context: CapabilityContext) -> None:
        pass

    def health_check(self) -> str:
        return "healthy"

    def estimate_cost(self, context: CapabilityContext) -> float:
        return 0.0

    def estimate_latency(self, context: CapabilityContext) -> float:
        return 10.0
