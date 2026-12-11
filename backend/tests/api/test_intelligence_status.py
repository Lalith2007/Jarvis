import pytest


@pytest.mark.parametrize('service', ('athena', 'planner', 'executor', 'memory'))
def test_compatibility_status_does_not_claim_services_are_healthy(authenticated_client, service):
    response = authenticated_client.get(f'/api/{service}/status')
    assert response.status_code == 200
    assert response.json() == {'service': service, 'status': 'unknown'}


def test_diagnostics_do_not_infer_subsystem_health(authenticated_client):
    response = authenticated_client.get('/api/diagnostics/system')
    assert response.status_code == 200
    statuses = response.json()['subsystems']
    for service in ('eventbus', 'memory', 'voice', 'reflection'):
        assert statuses[service]['status'] == 'unknown'
