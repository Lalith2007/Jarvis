from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from threading import RLock
from typing import Dict, List, Any
from weakref import WeakSet

from app.capabilities.core.base import BaseCapability
from app.capabilities.core.models import CapabilityManifest, CapabilityMetrics, CapabilityStatus


_LEGACY = {'mission.analyze', 'athena.route', 'planner.plan', 'executor.execute'}
_LIMITED = {'calendar.create', 'email.compose', 'vision.describe'}
_IMPLEMENTED = {
    'mission.reflect', 'runtime.generate', 'registry.models', 'registry.capabilities', 'repository.read',
    'memory.retrieve', 'memory.store', 'memory.consolidate', 'obsidian.note', 'vault.search',
    'computer.filesystem', 'computer.terminal', 'computer.process', 'computer.clipboard',
    'browser.navigate', 'browser.extract', 'browser.interact', 'browser.capture',
    'research.gather', 'python.execute', 'github.commit', 'social.post', 'vision.ocr',
}


class CapabilityRegistry:
    """
    Centralized Capability Registry for JARVIS.
    Supports discovery, dependency resolution, version tracking, health
    reporting, and per-capability execution metrics (Sprint 13.1 observability).
    """
    def __init__(self):
        self._capabilities: Dict[str, BaseCapability] = {}
        self._metrics: Dict[str, CapabilityMetrics] = {}
        self._activity_lock = RLock()
        self._running: Counter[BaseCapability] = Counter()
        self._started: WeakSet[BaseCapability] = WeakSet()

    def register(self, capability: BaseCapability) -> None:
        """
        Registers a capability, validating its dependencies.
        """
        manifest = capability.manifest
        
        # Dependency Validation: missing dependencies
        for dep in manifest.dependencies:
            if dep not in self._capabilities:
                raise ValueError(f"Missing dependency: {dep} required by {manifest.id}")
                
        # Future: version compatibility validation (pseudo implementation for now)
        # e.g., dep might specify "network@>=1.0.0"
        
        self._capabilities[manifest.id] = capability
        
        # Emit event
        from app.platform.publisher import EventPublisher
        EventPublisher.publish(
            subsystem="capabilities",
            event_type="CapabilityRegistered",
            payload={"capability_id": manifest.id, "version": manifest.version}
        )

        # Validate cyclic dependencies across all registered capabilities
        self._validate_no_cycles()

    def _validate_no_cycles(self):
        visited = set()
        path = set()

        def visit(node_id: str):
            if node_id in path:
                raise ValueError(f"Cyclic dependency detected involving {node_id}")
            if node_id in visited:
                return
                
            path.add(node_id)
            if node_id in self._capabilities:
                for dep in self._capabilities[node_id].manifest.dependencies:
                    visit(dep)
            path.remove(node_id)
            visited.add(node_id)

        for cap_id in self._capabilities:
            visit(cap_id)

    def unregister(self, capability_id: str) -> None:
        if capability_id in self._capabilities:
            del self._capabilities[capability_id]
            # Emit event
            from app.platform.publisher import EventPublisher
            EventPublisher.publish(
                subsystem="capabilities",
                event_type="CapabilityDisabled",
                payload={"capability_id": capability_id}
            )

    def reload(self) -> None:
        """
        Hot-reload capabilities (mock implementation for plugins).
        """
        self._capabilities.clear()

    def discover(self) -> None:
        """
        Discover capabilities from disk (mock implementation for plugins).
        """
        pass

    def list(self) -> List[CapabilityManifest]:
        """
        List all registered capability manifests.
        """
        return [cap.manifest for cap in self._capabilities.values()]

    def ids(self) -> List[str]:
        """Return all registered capability IDs."""
        return list(self._capabilities.keys())

    def health(self) -> Dict[str, str]:
        """
        Return cached health without invoking adapter hooks from catalogue routes.
        """
        return {cap.id: cap.health_status for cap in self._capabilities.copy().values()}

    @contextmanager
    def running(self, capability: BaseCapability):
        with self._activity_lock:
            self._running[capability] += 1
            self._started.add(capability)
        try:
            yield
        finally:
            with self._activity_lock:
                self._running[capability] -= 1
                if not self._running[capability]:
                    del self._running[capability]

    def record_metrics(
        self, capability_id: str, success: bool, latency_ms: float, cost: float = 0.0
    ) -> None:
        """
        Update rolling execution metrics for a capability. Called by the
        capability lifecycle after every execution (success or failure).
        """
        with self._activity_lock:
            m = self._metrics.setdefault(capability_id, CapabilityMetrics())
            n = m.execution_count
            m.execution_count = n + 1
            if not success:
                m.failure_count += 1
            m.average_latency = (m.average_latency * n + latency_ms) / (n + 1)
            m.average_cost = (m.average_cost * n + cost) / (n + 1)
            m.last_execution = datetime.now(timezone.utc)
            ok = m.execution_count - m.failure_count
            m.health_score = round((ok / m.execution_count) * 100, 1)

    def metrics(self) -> Dict[str, CapabilityMetrics]:
        """Return execution metrics keyed by capability id."""
        with self._activity_lock:
            return {key: metrics.model_copy() for key, metrics in self._metrics.items()}

    def get(self, capability_id: str) -> BaseCapability:
        if capability_id not in self._capabilities:
            raise ValueError(f"Capability '{capability_id}' not found.")
        return self._capabilities[capability_id]
        
    def get_all_status(self) -> List[CapabilityStatus]:
        """Return the complete runtime status for all registered capabilities."""
        from app.mcp.capability import MCPToolCapability
        from app.security.capability_policy import catalogue_authorization

        statuses = []
        with self._activity_lock:
            for cap in self._capabilities.copy().values():
                is_mcp = isinstance(cap, MCPToolCapability)
                metrics = self._metrics.get(cap.id)
                statuses.append(CapabilityStatus(
                    manifest=cap.manifest,
                    health=cap.health_status,
                    availability=cap.availability if cap.enabled else 'disabled',
                    authorization=catalogue_authorization(cap),
                    maturity=('external_adapter' if is_mcp else 'legacy' if cap.id in _LEGACY else
                              'limited' if cap.id in _LIMITED else 'implemented' if cap.id in _IMPLEMENTED else 'unreviewed'),
                    mode='fixture' if cap.fixture else 'normal',
                    metrics=metrics.model_copy() if metrics else CapabilityMetrics(),
                    is_mcp=is_mcp,
                    provider='MCP Server' if is_mcp else 'JARVIS Core',
                    runtime_status='running' if self._running[cap] else 'idle' if cap in self._started else 'never_run',
                ))
        return statuses

    def export_state(self) -> Dict[str, Any]:
        """
        Serialize the registry state.
        """
        return {
            "capabilities": [cap.manifest.model_dump() for cap in self._capabilities.values()]
        }

# Global singleton
capability_registry = CapabilityRegistry()
