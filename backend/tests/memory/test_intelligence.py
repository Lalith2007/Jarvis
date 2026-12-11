"""Sprint 13.3 — Memory intelligence: consolidation + reflection storage."""
from app.mission.capabilities import capability_manager  # noqa: F401 register builtins
from app.capabilities.registry import capability_registry
from app.capabilities.executor import capability_lifecycle
from app.capabilities.core.models import CapabilityContext, CapabilityDiagnostics
from app.memory.engine import MemoryEngine
from app.memory.core.models import MemoryType, MemoryRecord, MemoryQuery


def _ctx(state):
    return CapabilityContext(
        mission_id="m", graph_id="g", execution_id="e", node_id="n", runtime_state=state
    )


def test_new_memory_types_exist():
    assert MemoryType.SEMANTIC.value == "semantic"
    assert MemoryType.WORKING.value == "working"


def test_consolidate_capability_registered():
    assert "memory.consolidate" in capability_registry.ids()


def test_consolidation_distills_working_into_summary(tmp_path):
    from app.memory import capabilities as memcaps

    from app.memory.storage.local import LocalMemoryStorage

    engine = MemoryEngine(LocalMemoryStorage(str(tmp_path / 'memory.json')))
    for i in range(3):
        engine.store(MemoryRecord(type=MemoryType.WORKING, title=f"note {i}", content=f"working item {i}"))

    # Point the capability at the isolated engine.
    orig = memcaps.memory_engine
    memcaps.memory_engine = engine
    try:
        cap = memcaps.MemoryConsolidateCapability()
        result = cap.execute(_ctx({"topic": ""}), CapabilityDiagnostics())
    finally:
        memcaps.memory_engine = orig

    assert result.success
    assert result.result["consolidated"] == 3
    assert result.result["summary_id"] is not None
    # A long-term SUMMARY now exists; working memories were retired.
    summaries = engine.search(MemoryQuery(query="", types=[MemoryType.SUMMARY], limit=10)).results
    assert len(summaries) >= 1
    remaining_working = engine.search(MemoryQuery(query="", types=[MemoryType.WORKING], limit=10)).results
    assert len(remaining_working) == 0


def test_reflection_stores_memory_only_for_owning_session(tmp_path, monkeypatch):
    from app.reflection.orchestrator import reflection_orchestrator
    from app.memory.storage.local import LocalMemoryStorage

    engine = MemoryEngine(LocalMemoryStorage(str(tmp_path / 'memory.json')))
    monkeypatch.setattr('app.memory.engine.memory_engine', engine)

    class _Lesson:
        text = "Grounding capabilities must precede runtime.generate."

    reflection_orchestrator._store_reflection_memory("mission-xyz12345", "owner", [_Lesson()], [])
    reflection_orchestrator._store_reflection_memory("mission-unscoped", None, [_Lesson()], [])
    query = MemoryQuery(query="grounding", types=[MemoryType.PROCEDURAL], limit=10, session_id="owner")
    found = engine.search(query).results
    assert len(found) == 1 and "reflection" in found[0].tags
    for other in (None, "guest"):
        assert engine.search(query.model_copy(update={"session_id": other})).results == []
        assert not engine.retrieve(found[0].memory_id, session_id=other).found
        assert not engine.delete(found[0].memory_id, session_id=other)
    assert engine.retrieve(found[0].memory_id, session_id="owner").found
