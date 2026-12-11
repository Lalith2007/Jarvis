from app.agents.hermes.models import PromptContext
from app.athena.engines.orchestrator import athena
from app.athena.models import ModelType
from app.config.settings import settings
from app.providers.registry import provider_registry


def recommend(query: str) -> list[ModelType]:
    return [r.model for r in athena.analyze(PromptContext(system_prompt="", user_query=query)).recommended_models]


def test_configured_default_is_a_fallback_preference(monkeypatch):
    monkeypatch.setattr(settings, "DEFAULT_MODEL", ModelType.LLAMA33.value)
    monkeypatch.setattr(settings, "LLM_MODEL_OVERRIDE", None)
    chat = recommend("Hello.")
    code = recommend("Implement a Python function to sort a list.")
    assert len(chat) > 1 and len(code) > 1
    assert code[0] != ModelType.LLAMA33
    assert ModelType.LLAMA33 in code[1:]


def test_explicit_override_preserves_capability_and_health_filters(monkeypatch):
    monkeypatch.setattr(settings, "LLM_MODEL_OVERRIDE", ModelType.LLAMA31.value)
    assert recommend("Hello.") == [ModelType.LLAMA31]
    entry = provider_registry.get(ModelType.LLAMA31.value)
    monkeypatch.setattr(entry, "healthy", False)
    assert recommend("Hello.") == []
    monkeypatch.setattr(settings, "LLM_MODEL_OVERRIDE", "unknown")
    assert recommend("Hello.") == []
