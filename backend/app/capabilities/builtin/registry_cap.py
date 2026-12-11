from app.capabilities.core.base import BaseCapability
from app.capabilities.core.models import (
    CapabilityManifest, CapabilityCategory, CapabilityConfig,
    CapabilityContext, CapabilityDiagnostics, CapabilityResult
)
from app.providers.registry import provider_registry

class RegistryCapability(BaseCapability):
    def __init__(self):
        manifest = CapabilityManifest(
            id="registry.models",
            name="Model Registry Reader",
            version="1.0.0",
            author="System",
            description="Lists all available AI models registered in JARVIS.",
            category=CapabilityCategory.TOOL,
            permissions=["read:models"],
        )
        config = CapabilityConfig()
        super().__init__(manifest, config)

    def initialize(self, context: CapabilityContext) -> None:
        pass

    def validate(self, context: CapabilityContext) -> None:
        pass

    def execute(self, context: CapabilityContext, diagnostics: CapabilityDiagnostics) -> CapabilityResult:
        models = provider_registry.all()
        model_list = [
            {
                "id": m.id,
                "display_name": m.display_name,
                "provider": m.provider.value,
                "context_window": m.context_window,
                "enabled": m.enabled,
                "healthy": m.healthy,  # Registry signal, not a remote probe.
                "eligible": provider_registry.eligible_for_generation(m.id),
                "capabilities": [cap.value for cap in m.capabilities],
            }
            for m in models
        ]
        discovered = provider_registry.discovered()
        eligible = [model.id for model in provider_registry.qualified()
                    if provider_registry.eligible_for_generation(model.id)]
        # This goes into model context; do not copy the full provider catalogue into the prompt.
        catalogue = {'advertised_count': sum(row.available for row in discovered.values()),
                     'qualified_eligible_count': len(eligible), 'qualified_eligible_sample': eligible[:9]}
        return CapabilityResult(
            success=True,
            status="completed",
            result={"models": model_list, "count": len(model_list), "catalogue": catalogue},
        )

    def cleanup(self, context: CapabilityContext) -> None:
        pass

    def health_check(self) -> str:
        return "healthy"

    def estimate_cost(self, context: CapabilityContext) -> float:
        return 0.0

    def estimate_latency(self, context: CapabilityContext) -> float:
        return 1.0
