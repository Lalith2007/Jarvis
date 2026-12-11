import pytest
from fastapi.testclient import TestClient

from app.capabilities.builtin import register_builtins


@pytest.fixture
def authenticated_client(monkeypatch):
    from main import app

    monkeypatch.setenv("JARVIS_API_TOKEN", "fixture-token")
    with TestClient(app, headers={"Authorization": "Bearer fixture-token"}) as client:
        yield client

@pytest.fixture(autouse=True, scope="session")
def setup_builtins():
    """Ensure built-in capabilities are registered for tests.
    
    Since we removed register_builtins() from CapabilityManager.__init__ to avoid 
    circular dependencies, and test cases don't run the FastAPI lifespan, we must
    register them here before tests run.
    """
    register_builtins()
