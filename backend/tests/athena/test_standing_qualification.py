from time import time

from app.providers.catalogue import CatalogueEntry
from app.providers.qualification import QualificationEvidence, StandingQualification
from app.providers.registry import ProviderRegistry


def test_standing_policy_evaluates_new_models_within_confirmed_quota_only(tmp_path):
    registry = ProviderRegistry()
    path = tmp_path / 'private' / 'nvidia.json'
    registry.open_catalogue(path)
    new, bad, paid = (CatalogueEntry(id=name, discovered_at=1) for name in ('vendor/new', 'vendor/bad', 'vendor/paid'))
    registry.record_catalogue({entry.id: entry for entry in (new, bad, paid)})
    new, bad, paid = (registry.discovered()[entry.id] for entry in (new, bad, paid))
    policy = StandingQualification(expires_at=time() + 120, requests=2, generation_requests_per_pass=1,
                                   confirm_current_free_quota=lambda model: model != paid.id)
    calls = []

    def fixture_runtime(model, prompt, maximum):
        assert '21 plus 21' in prompt and maximum == 128
        calls.append(model)
        return QualificationEvidence(model, model, '42' if model == new.id else 'wrong', 50, 2)

    result = policy.evaluate(registry, [paid, bad, new], run_runtime_mission=fixture_runtime)
    assert calls == [bad.id, new.id]
    assert result == {bad.id: 'failed_evidence', new.id: 'qualified_chat'}
    assert [model.id for model in registry.qualified()] == [new.id]
    assert policy.evaluate(registry, [new, bad], run_runtime_mission=fixture_runtime) == {}
    restored = ProviderRegistry()
    restored.open_catalogue(path)
    assert restored.discovered()[new.id].observations[0].latency_ms == 50
    assert restored.qualified() == []  # Durable evidence is not spending authority.


def test_refresh_during_probe_never_qualifies_departed_identity():
    registry = ProviderRegistry()
    model = CatalogueEntry(id='vendor/model', discovered_at=1)
    other = CatalogueEntry(id='vendor/other', discovered_at=1)
    registry.record_catalogue({model.id: model, other.id: other})
    policy = StandingQualification(expires_at=time() + 120, requests=1, generation_requests_per_pass=1,
                                   confirm_current_free_quota=lambda _: True)

    def fixture_runtime(model_id, prompt, maximum):
        registry.record_catalogue({other.id: other})
        registry.record_catalogue({model.id: model, other.id: other})
        return QualificationEvidence(model_id, model_id, '42', 50, 2)

    assert policy.evaluate(registry, [registry.discovered()[model.id]], run_runtime_mission=fixture_runtime) == {
        model.id: 'failed',
    }
    assert registry.qualified() == []
