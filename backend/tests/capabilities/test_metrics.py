"""Sprint 13.1 — capability execution metrics + observability."""
import pytest

from app.mission.capabilities import capability_manager  # noqa: F401  register builtins
from app.capabilities.registry import CapabilityRegistry, capability_registry
from app.capabilities.executor import CapabilityExecutorLifecycle
from app.capabilities.core.models import CapabilityContext, CapabilityDiagnostics


def _ctx():
    return CapabilityContext(
        mission_id="m", graph_id="g", execution_id="e", node_id="n", runtime_state={}
    )


def test_record_metrics_success_and_failure():
    reg = CapabilityRegistry()
    reg.record_metrics("x.cap", success=True, latency_ms=100.0)
    reg.record_metrics("x.cap", success=True, latency_ms=200.0)
    reg.record_metrics("x.cap", success=False, latency_ms=300.0)
    m = reg.metrics()["x.cap"]
    assert m.execution_count == 3
    assert m.failure_count == 1
    assert m.average_latency == 200.0  # (100+200+300)/3
    assert m.health_score == round((2 / 3) * 100, 1)
    assert m.last_execution is not None


def test_registry_status_keeps_restriction_and_observation_separate(monkeypatch):
    registry = CapabilityRegistry()
    capability = capability_registry.get('planner.plan')
    monkeypatch.setattr(capability, 'health_status', 'unknown')
    monkeypatch.setattr(capability, 'health_check', lambda: pytest.fail('Catalogue must not probe'))
    registry.register(capability)
    status, = registry.get_all_status()
    assert status.health == 'unknown'
    assert status.availability == 'unknown'
    assert status.authorization == 'restricted'
    assert status.maturity == 'legacy'
    assert status.runtime_status == 'never_run'
    assert status.metrics.health_score is None
    assert registry.health() == {'planner.plan': 'unknown'}
    monkeypatch.setattr(capability, 'enabled', False)
    monkeypatch.setattr(capability, 'health_status', 'healthy')
    status, = registry.get_all_status()
    assert status.availability == 'disabled' and status.health == 'healthy'


def test_lifecycle_reports_running_and_settles(monkeypatch):
    cap = capability_registry.get('registry.models')
    original = cap.execute

    def observe_running(context, diagnostics):
        status = next(s for s in capability_registry.get_all_status() if s.manifest.id == cap.id)
        assert status.runtime_status == 'running'
        return original(context, diagnostics)

    monkeypatch.setattr(cap, 'execute', observe_running)
    assert CapabilityExecutorLifecycle(authorize=lambda *_: None).execute(cap, _ctx()).success
    status = next(s for s in capability_registry.get_all_status() if s.manifest.id == cap.id)
    assert status.runtime_status == 'idle'


@pytest.mark.parametrize('outcome', ['completed', 'failed', 'cancelled'])
def test_runtime_stream_is_counted_at_consumption(outcome):
    cap = capability_registry.get('runtime.generate')
    before = capability_registry.metrics().get(cap.id)
    count = before.execution_count if before else 0
    failures = before.failure_count if before else 0

    def chunks():
        yield 'synthetic'
        if outcome == 'failed':
            raise RuntimeError('fixture failure')

    stream = cap._tracked_stream(chunks())
    assert next(stream) == 'synthetic'
    assert next(s for s in capability_registry.get_all_status() if s.manifest.id == cap.id).runtime_status == 'running'
    if outcome == 'cancelled':
        stream.close()
    elif outcome == 'failed':
        with pytest.raises(RuntimeError):
            next(stream)
    else:
        assert list(stream) == []
    status = next(s for s in capability_registry.get_all_status() if s.manifest.id == cap.id)
    assert status.runtime_status == 'idle'
    assert status.metrics.execution_count == count + (outcome != 'cancelled')
    assert status.metrics.failure_count == failures + (outcome == 'failed')


def test_lifecycle_records_metrics():
    cap = capability_registry.get("registry.models")
    before = capability_registry.metrics().get("registry.models")
    before_count = before.execution_count if before else 0
    fixture_lifecycle = CapabilityExecutorLifecycle(authorize=lambda capability, context: None)
    fixture_lifecycle.execute(cap, _ctx())
    after = capability_registry.metrics()["registry.models"]
    assert after.execution_count == before_count + 1
    assert after.average_latency >= 0


def test_metrics_endpoint(authenticated_client):
    r = authenticated_client.get("/api/capabilities/metrics")
    assert r.status_code == 200
    body = r.json()
    assert "metrics" in body and "count" in body


def test_capabilities_endpoint_includes_health_and_metrics(authenticated_client):
    r = authenticated_client.get("/api/capabilities")
    assert r.status_code == 200
    caps = r.json()["capabilities"]
    assert len(caps) > 0
    # Each capability entry carries health + metrics keys (metrics may be None
    # if never executed).
    for entry in caps:
        assert "health" in entry
        assert "metrics" in entry
