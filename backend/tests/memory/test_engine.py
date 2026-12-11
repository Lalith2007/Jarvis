import pytest
import os
import tempfile
from unittest.mock import patch, ANY
from app.memory.engine import MemoryEngine
from app.memory.storage.local import LocalMemoryStorage
from app.memory.core.models import MemoryRecord, MemoryQuery
from app.memory.capabilities import MemoryReadCapability, MemoryWriteCapability
from app.capabilities.core.base import CapabilityContext, CapabilityDiagnostics

def test_memory_engine_events():
    # Mock EventPublisher
    with patch("app.platform.publisher.EventPublisher.publish") as mock_publish:
        with tempfile.TemporaryDirectory() as temp_dir:
            storage = LocalMemoryStorage(file_path=os.path.join(temp_dir, "mem.json"))
            engine = MemoryEngine(storage=storage)
            
            # Test Store Event
            r1 = MemoryRecord(title="Test", content="Test")
            engine.store(r1)
            mock_publish.assert_any_call(
                subsystem="memory",
                event_type="MemoryStored",
                payload={"memory_id": r1.memory_id}
            )
            
            # Test Search Event
            q = MemoryQuery(query="Test")
            engine.search(q)
            mock_publish.assert_any_call(
                subsystem="memory",
                event_type="MemorySearchCompleted",
                payload={"total_results": 1, "execution_time_ms": ANY}
            )

def test_persistent_records_keep_scope_and_are_private(tmp_path):
    path = tmp_path / 'memory.json'
    storage = LocalMemoryStorage(file_path=str(path))
    owner = MemoryRecord(content='Synthetic durable fact', session_id='synthetic-owner')
    storage.store(owner)
    with pytest.raises(ValueError):
        storage.store(owner.model_copy(update={'session_id': 'synthetic-guest'}))
    with pytest.raises(ValueError):
        storage.update(owner.model_copy(update={'user_id': 'different-user'}))
    # Caller-owned Python objects do not hold mutable references into persisted state.
    owner.content = 'Changed outside storage'
    assert storage.retrieve(owner.memory_id).content == 'Synthetic durable fact'
    assert not path.stat().st_mode & 0o077
    reopened = MemoryEngine(storage=LocalMemoryStorage(file_path=str(path)))
    assert reopened.retrieve(owner.memory_id, session_id='synthetic-owner').found
    assert not reopened.retrieve(owner.memory_id, session_id='synthetic-guest').found
    assert reopened.search(MemoryQuery(query='durable', session_id='synthetic-guest')).results == []


def test_memory_capabilities():
    # Patch global engine to use temp storage
    with tempfile.TemporaryDirectory() as temp_dir:
        storage = LocalMemoryStorage(file_path=os.path.join(temp_dir, "mem.json"))
        temp_engine = MemoryEngine(storage=storage)
        
        with patch("app.memory.capabilities.memory_engine", temp_engine):
            # Mock diagnostics
            mock_diag = CapabilityDiagnostics(id="123", capability_id="mem")
            
            # 1. Write Capability
            write_cap = MemoryWriteCapability()
            ctx_write = CapabilityContext(
                mission_id="mission_1",
                graph_id="g1",
                execution_id="e1",
                node_id="n1",
                session_id="synthetic-owner",
                runtime_state={"content": "Capability test content", "title": "Cap Title", "tags": ["cap"]}
            )
            write_res = write_cap.execute(ctx_write, mock_diag)
            assert write_res.success is True
            assert write_res.status == "success"
            
            # 2. Read Capability
            read_cap = MemoryReadCapability()
            ctx_read = CapabilityContext(
                mission_id="mission_1",
                graph_id="g1",
                execution_id="e1",
                node_id="n2",
                session_id="synthetic-owner",
                runtime_state={"query": "Capability test"}
            )
            read_res = read_cap.execute(ctx_read, mock_diag)
            assert read_res.success is True
            assert read_res.status == "success"
            assert len(read_res.result["results"]) == 1
            assert read_res.result["results"][0]["title"] == "Cap Title"

            ctx_read.session_id = "another-owner"
            foreign = read_cap.execute(ctx_read, mock_diag)
            assert foreign.success and foreign.result["results"] == []
            ctx_read.session_id = None
            unscoped = read_cap.execute(ctx_read, mock_diag)
            assert unscoped.success and unscoped.result["results"] == []
