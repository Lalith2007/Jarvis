import pytest


@pytest.mark.parametrize('service', ('athena', 'planner', 'executor', 'memory'))
def test_compatibility_status_does_not_claim_services_are_healthy(authenticated_client, service):
    response = authenticated_client.get(f'/api/{service}/status')
    assert response.status_code == 200
    assert response.json() == {'service': service, 'status': 'unknown'}


def test_route_review_only_suggests_newer_exact_same_vendor_family(authenticated_client, monkeypatch):
    from app.providers import registry
    from app.providers.catalogue import parse_models
    import json

    models = registry.ProviderRegistry()
    monkeypatch.setattr(registry, 'provider_registry', models)
    old = {'id': 'vendor/model-2', 'family': 'model', 'version': '2.9'}
    models.record_catalogue(parse_models(json.dumps({'data': [old]}).encode(), 10))
    rows = [{**old, 'id': 'vendor/model-10', 'version': '2.10'},
            {**old, 'id': 'other/model-11', 'version': '2.11'},
            {**old, 'id': 'vendor/preview', 'version': 'latest'},
            {**old, 'id': 'vendor/older', 'version': '2.8'}]
    models.record_catalogue(parse_models(json.dumps({'data': rows}).encode(), 20))
    response = authenticated_client.get('/api/athena/model-catalogue/review', params={'model': old['id']})
    assert response.status_code == 200
    assert response.json() == {'model': 'vendor/model-2', 'listed': False, 'last_seen': 10,
                               'observations': [], 'review_candidates': ['vendor/model-10']}
    assert not models.qualified()
    assert authenticated_client.get('/api/athena/model-catalogue/review', params={'model': 'vendor/model'}).status_code == 404


def test_diagnostics_do_not_infer_subsystem_health(authenticated_client):
    response = authenticated_client.get('/api/diagnostics/system')
    assert response.status_code == 200
    statuses = response.json()['subsystems']
    for service in ('eventbus', 'memory', 'voice', 'reflection'):
        assert statuses[service]['status'] == 'unknown'
