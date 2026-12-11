import json
import random
import time
from threading import Barrier

import pytest
from pydantic import BaseModel, ConfigDict, Field

from app.mission.graph import MissionGraph, MissionNode, NodeStatus, NodeType
from app.capabilities.registry import capability_registry
from app.capabilities.core.base import BaseCapability
from app.capabilities.core.models import (
    CapabilityManifest, CapabilityCategory, CapabilityConfig,
    CapabilityContext, CapabilityDiagnostics, CapabilityResult
)
from app.mission.engine import graph_execution_manager

# Register mock capabilities for testing

class MockSuccessCapability(BaseCapability):
    def __init__(self):
        super().__init__(
            CapabilityManifest(id="test.success", name="Mock Success", version="1.0", author="Test", description="Mock", category=CapabilityCategory.CUSTOM),
            CapabilityConfig()
        )
    def initialize(self, ctx): pass
    def validate(self, ctx): pass
    def cleanup(self, ctx): pass
    def health_check(self): return "healthy"
    def estimate_cost(self, ctx): return 0.0
    def estimate_latency(self, ctx): return 0.0
    
    def execute(self, ctx: CapabilityContext, diag: CapabilityDiagnostics) -> CapabilityResult:
        time.sleep(0.01)
        val = ctx.runtime_state.get("test.success", {}).get("val", ctx.runtime_state.get("val", 0)) + 1
        return CapabilityResult(success=True, status="success", result={"val": val})

class MockFailCapability(BaseCapability):
    def __init__(self):
        super().__init__(
            CapabilityManifest(id="test.fail", name="Mock Fail", version="1.0", author="Test", description="Mock", category=CapabilityCategory.CUSTOM),
            CapabilityConfig()
        )
    def initialize(self, ctx): pass
    def validate(self, ctx): pass
    def cleanup(self, ctx): pass
    def health_check(self): return "healthy"
    def estimate_cost(self, ctx): return 0.0
    def estimate_latency(self, ctx): return 0.0
    
    def execute(self, ctx: CapabilityContext, diag: CapabilityDiagnostics) -> CapabilityResult:
        time.sleep(0.01)
        raise ValueError("Intentional failure")

class MockTimeoutCapability(BaseCapability):
    def __init__(self):
        super().__init__(
            CapabilityManifest(id="test.timeout", name="Mock Timeout", version="1.0", author="Test", description="Mock", category=CapabilityCategory.CUSTOM),
            CapabilityConfig()
        )
    def initialize(self, ctx): pass
    def validate(self, ctx): pass
    def cleanup(self, ctx): pass
    def health_check(self): return "healthy"
    def estimate_cost(self, ctx): return 0.0
    def estimate_latency(self, ctx): return 0.0
    
    def execute(self, ctx: CapabilityContext, diag: CapabilityDiagnostics) -> CapabilityResult:
        time.sleep(0.5)
        return CapabilityResult(success=True, status="timeout_mocked", result={"status": "timeout_mocked"})

capability_registry.register(MockSuccessCapability())
capability_registry.register(MockFailCapability())
capability_registry.register(MockTimeoutCapability())

@pytest.fixture
def base_graph(monkeypatch):
    from app.capabilities.executor import CapabilityExecutorLifecycle
    from app.mission import capabilities

    def require_fixture_id(capability_id, context=None):
        if capability_id not in {'test.success', 'test.fail', 'test.timeout', 'test.flakey', 'test.typed'}:
            raise PermissionError('Not a graph fixture capability')

    monkeypatch.setattr(capabilities, 'require_approved_id', require_fixture_id)
    monkeypatch.setattr(capabilities, 'capability_lifecycle', CapabilityExecutorLifecycle(
        authorize=lambda capability, context: require_fixture_id(capability.id),
    ))
    return MissionGraph(graph_id="test_graph")

def test_sequential_execution(base_graph):
    # A -> B -> C
    node_a = MissionNode(id="A", type=NodeType.TOOL, capability="test.success", payload={"val": 0})
    node_b = MissionNode(id="B", type=NodeType.TOOL, capability="test.success", dependencies=["A"])
    node_c = MissionNode(id="C", type=NodeType.TOOL, capability="test.success", dependencies=["B"])
    
    base_graph.nodes = {"A": node_a, "B": node_b, "C": node_c}
    
    result = graph_execution_manager.execute(base_graph, "test_mission")
    
    assert base_graph.nodes["A"].status == NodeStatus.COMPLETED
    assert base_graph.nodes["B"].status == NodeStatus.COMPLETED
    assert base_graph.nodes["C"].status == NodeStatus.COMPLETED
    
    assert base_graph.nodes["A"].result["val"] == 1
    assert base_graph.nodes["B"].result["val"] == 2
    assert base_graph.nodes["C"].result["val"] == 3
    assert base_graph.successful_nodes == 3

def test_parallel_execution(base_graph):
    # A -> B
    # A -> C
    # B,C -> D
    node_a = MissionNode(id="A", type=NodeType.TOOL, capability="test.success", payload={"val": 0})
    node_b = MissionNode(id="B", type=NodeType.TOOL, capability="test.success", dependencies=["A"])
    node_c = MissionNode(id="C", type=NodeType.TOOL, capability="test.success", dependencies=["A"])
    node_d = MissionNode(id="D", type=NodeType.TOOL, capability="test.success", dependencies=["B", "C"])
    
    base_graph.nodes = {"A": node_a, "B": node_b, "C": node_c, "D": node_d}
    
    result = graph_execution_manager.execute(base_graph, "test_mission")
    
    assert base_graph.nodes["D"].status == NodeStatus.COMPLETED
    # A=1, B=2, C=2, D gets val=2 and increments to 3
    assert base_graph.nodes["D"].result["val"] == 3
    assert base_graph.successful_nodes == 4

def test_dependency_output_cannot_overwrite_control_fields(base_graph, monkeypatch):
    def execute(ctx, diagnostics):
        if ctx.node_id == 'source':
            value = {'goal': 'untrusted', 'stream': True}
        else:
            assert ctx.runtime_state['goal'] == 'owner goal' and ctx.runtime_state['stream'] is False
            assert ctx.runtime_state['test.success'] == {'goal': 'untrusted', 'stream': True}
            value = 'finished'
        return CapabilityResult(success=True, status='completed', result=value)

    monkeypatch.setattr(capability_registry.get('test.success'), 'execute', execute)
    base_graph.nodes = {
        'source': MissionNode(id='source', type=NodeType.TOOL, capability='test.success'),
        'target': MissionNode(id='target', type=NodeType.TOOL, capability='test.success',
                              dependencies=['source'], payload={'goal': 'owner goal', 'stream': False}),
    }
    assert graph_execution_manager.execute(base_graph, 'test_mission') == 'finished'


def test_failure_propagation(base_graph):
    # A -> B (fails) -> C
    node_a = MissionNode(id="A", type=NodeType.TOOL, capability="test.success")
    node_b = MissionNode(id="B", type=NodeType.TOOL, capability="test.fail", dependencies=["A"])
    node_c = MissionNode(id="C", type=NodeType.TOOL, capability="test.success", dependencies=["B"])
    
    base_graph.nodes = {"A": node_a, "B": node_b, "C": node_c}
    
    result = graph_execution_manager.execute(base_graph, "test_mission")
    
    assert base_graph.nodes["A"].status == NodeStatus.COMPLETED
    assert base_graph.nodes["B"].status == NodeStatus.FAILED
    assert base_graph.nodes["C"].status == NodeStatus.SKIPPED
    
    assert base_graph.failed_nodes == 1
    assert result is None

@pytest.mark.parametrize(
    ('dependencies', 'message'),
    [({'A': ['missing'], 'B': []}, 'missing dependency'),
     ({'A': ['B'], 'B': ['A']}, 'cycle'),
     ({'A': ['A'], 'B': []}, 'cycle'),
     ({'A': ['B', 'B'], 'B': []}, 'duplicate dependency')],
)
def test_invalid_graph_rejected_before_any_worker(base_graph, monkeypatch, dependencies, message):
    from app.mission.capabilities import capability_manager

    def unexpected(*args, **kwargs):
        pytest.fail('Invalid graph dispatched a worker')

    monkeypatch.setattr(capability_manager, 'execute', unexpected)
    base_graph.nodes = {
        node_id: MissionNode(id=node_id, type=NodeType.TOOL, capability='test.success', dependencies=deps)
        for node_id, deps in dependencies.items()
    }
    with pytest.raises(ValueError, match=message):
        graph_execution_manager.execute(base_graph, 'test_mission')
    assert all(node.status == NodeStatus.PENDING for node in base_graph.nodes.values())


def test_parallel_siblings_are_accounted_for_after_failure(base_graph, monkeypatch):
    from app.mission.capabilities import capability_manager

    together = Barrier(2, timeout=3)

    def execute(node, **kwargs):
        assert node.id in ('A', 'B')
        together.wait()
        if node.id == 'A':
            raise RuntimeError('fixture failure')
        return 'finished'

    monkeypatch.setattr(capability_manager, 'execute', execute)
    base_graph.nodes = {
        name: MissionNode(id=name, type=NodeType.TOOL, capability='test.success', dependencies=deps)
        for name, deps in [('A', []), ('B', []), ('C', ['A', 'B'])]
    }
    assert graph_execution_manager.execute(base_graph, 'test_mission') is None
    assert [node.status.value for node in base_graph.nodes.values()] == ['failed', 'completed', 'skipped']
    assert (base_graph.successful_nodes, base_graph.failed_nodes) == (1, 1)


@pytest.mark.parametrize('action', ['pause', 'cancel'])
def test_control_at_parallel_dispatch_boundary(base_graph, monkeypatch, action):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from app.execution.control import ExecutionControl
    from app.mission.capabilities import capability_manager

    control = ExecutionControl()
    started = Barrier(3, timeout=3)
    release, follower_started = Event(), Event()

    def execute(node, **kwargs):
        if node.id == 'C':
            follower_started.set()
        else:
            started.wait()
            assert release.wait(3)
        return node.id

    monkeypatch.setattr(capability_manager, 'execute', execute)
    base_graph.nodes = {
        name: MissionNode(id=name, type=NodeType.TOOL, capability='test.success', dependencies=deps)
        for name, deps in [('A', []), ('B', []), ('C', ['A', 'B'])]
    }
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(graph_execution_manager.execute, base_graph, 'test_mission', control=control)
        try:
            started.wait()
            with control.condition:
                assert control.in_flight == 2
                if action == 'pause':
                    control.paused = True
                else:
                    control.request_cancel()
            release.set()
            assert not follower_started.wait(0.15)
        finally:
            release.set()
            with control.condition:
                control.paused = False
                control.condition.notify_all()
        assert future.result(timeout=3) == ('C' if action == 'pause' else None)
    assert follower_started.is_set() == (action == 'pause')
    assert control.in_flight == 0
    expected = NodeStatus.COMPLETED if action == 'pause' else NodeStatus.CANCELLED
    assert all(node.status == expected for node in base_graph.nodes.values())


def test_node_exceeding_budget_cannot_publish_result(base_graph):
    first = MissionNode(id='A', type=NodeType.TOOL, capability='test.timeout', timeout=0.01)
    follower = MissionNode(id='B', type=NodeType.TOOL, capability='test.success', dependencies=['A'])
    base_graph.nodes = {'A': first, 'B': follower}
    assert graph_execution_manager.execute(base_graph, 'test_mission') is None
    assert first.status == NodeStatus.FAILED
    assert first.result is None
    assert follower.status.value == 'skipped'


def test_multiple_leaf_result_is_deterministic(base_graph):
    base_graph.nodes = {
        node_id: MissionNode(id=node_id, type=NodeType.TOOL, capability='test.success', payload={'val': value})
        for node_id, value in [('Z', 27), ('A', 0)]
    }
    assert graph_execution_manager.execute(base_graph, 'test_mission') == {'val': 1}


@pytest.mark.parametrize('missing_dependency', [False, True])
def test_builder_keeps_athena_dependencies(monkeypatch, missing_dependency):
    from app.mission.builder import athena, mission_graph_builder
    from app.mission.service import mission_service

    analyze = athena.analyze

    def plan(context):
        decision = analyze(context)
        decision.recommended_capabilities.reverse()
        if missing_dependency:
            decision.recommended_capabilities[0].dependencies.append('test.missing')
        return decision

    monkeypatch.setattr(athena, 'analyze', plan)
    mission = mission_service.create('What models are available?')
    if missing_dependency:
        with pytest.raises(ValueError, match='missing dependency'):
            mission_graph_builder.build(mission)
    else:
        graph = mission_graph_builder.build(mission)
        nodes = {node.capability: node for node in graph.nodes.values()}
        assert nodes['registry.models'].id in nodes['runtime.generate'].dependencies


def test_failed_background_mission_releases_runtime_session(monkeypatch):
    from app.mission.capabilities import capability_manager
    from app.mission.controller import mission_controller
    from app.mission.models import MissionStatus
    from app.mission.service import mission_service
    from app.runtime.service import runtime_service
    from threading import Event

    finished = Event()
    original_cleanup = runtime_service.cleanup_session

    def execute(node, **kwargs):
        raise PermissionError('fixture denial')

    def cleanup(session):
        original_cleanup(session)
        finished.set()

    monkeypatch.setattr(capability_manager, 'execute', execute)
    monkeypatch.setattr('app.runtime.service.runtime_service.cleanup_session', cleanup)
    result, execution = mission_controller.run('What models are available?', metadata={'is_background': True})
    assert result.success
    assert finished.wait(3), 'Background worker did not release runtime session'
    mission = next(m for m in mission_service.all() if m.execution_id == execution.mission_id)
    assert mission.status == MissionStatus.FAILED
    assert not mission.result.success
    assert execution.runtime_session is None


@pytest.mark.parametrize('invalid', [False, True])
def test_typed_dependency_bindings_validate_before_initialization(base_graph, invalid, monkeypatch):
    class Selection(BaseModel):
        model_config = ConfigDict(strict=True, extra='forbid')
        count: int = Field(gt=0)

    class Input(BaseModel):
        model_config = ConfigDict(strict=True, extra='forbid')
        filters: Selection
        other: Selection
        label: str = 'default'
        note: str | None = None

    class TypedFixture(MockSuccessCapability):
        argument_model = Input

        def __init__(self):
            super().__init__()
            self.manifest.id = 'test.typed'
            self.initialized = []

        def initialize(self, ctx):
            assert 'test.success' not in ctx.runtime_state  # Same-capability branches must not flatten into payload.
            self.initialized.append(ctx.arguments)

        def execute(self, ctx, diagnostics):
            return CapabilityResult(success=True, status='completed', result=ctx.arguments)

    def branch(ctx, diagnostics):
        return CapabilityResult(success=True, status='completed', result={'val': 1 if ctx.node_id == 'source' else 2})

    monkeypatch.setattr(capability_registry.get('test.success'), 'execute', branch)
    cap = TypedFixture()
    capability_registry.register(cap)
    try:
        base_graph.nodes = {
            'source': MissionNode(id='source', type=NodeType.TOOL, capability='test.success'),
            'other': MissionNode(id='other', type=NodeType.TOOL, capability='test.success'),
            'target': MissionNode(id='target', type=NodeType.TOOL, capability='test.typed', dependencies=['source', 'other'],
                                  arguments={'filters': {'count': {'$output': 'source', 'path': ['missing' if invalid else 'val']}},
                                             'other': {'count': {'$output': 'other', 'path': ['val']}}}),
        }
        result = graph_execution_manager.execute(base_graph, 'test_mission')
        if invalid:
            assert result is None and cap.initialized == []
        else:
            assert result == {'filters': {'count': 1}, 'other': {'count': 2}, 'label': 'default', 'note': None}
            assert cap.initialized == [result]
    finally:
        capability_registry.unregister('test.typed')


def test_retry_policy(base_graph):
    # Register a flakey capability
    attempts = 0
    class MockFlakeyCapability(BaseCapability):
        def __init__(self):
            super().__init__(
                CapabilityManifest(id="test.flakey", name="Mock Flakey", version="1.0", author="Test", description="Mock", category=CapabilityCategory.CUSTOM),
                CapabilityConfig()
            )
        def initialize(self, ctx): pass
        def validate(self, ctx): pass
        def cleanup(self, ctx): pass
        def health_check(self): return "healthy"
        def estimate_cost(self, ctx): return 0.0
        def estimate_latency(self, ctx): return 0.0
        
        def execute(self, ctx: CapabilityContext, diag: CapabilityDiagnostics) -> CapabilityResult:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise ValueError("Flakey fail")
            return CapabilityResult(success=True, status="finally_success", result={"status": "finally_success"})
        
    capability_registry.register(MockFlakeyCapability())
    
    node = MissionNode(id="A", type=NodeType.TOOL, capability="test.flakey", retry_count=3)
    base_graph.nodes = {"A": node}
    
    result = graph_execution_manager.execute(base_graph, "test_mission")
    
    assert node.status == NodeStatus.COMPLETED
    assert node.result["status"] == "finally_success"
    assert attempts == 3

def test_serialization_round_trip(base_graph):
    node = MissionNode(id="A", type=NodeType.TOOL, capability="test.success")
    base_graph.nodes = {"A": node}
    
    # dict roundtrip
    d = base_graph.to_dict()
    assert d["graph_id"] == base_graph.graph_id
    reconstructed_dict = MissionGraph.from_dict(d)
    assert reconstructed_dict.nodes["A"].id == "A"
    
    # json roundtrip
    j = base_graph.to_json()
    reconstructed_json = MissionGraph.from_json(j)
    assert reconstructed_json.nodes["A"].capability == "test.success"

def test_100_node_stress_test(base_graph):
    # Build a random DAG with 100 nodes
    nodes = {}
    
    for i in range(100):
        node_id = f"node_{i}"
        
        # Pick 0-3 random dependencies from earlier nodes to ensure DAG
        deps = []
        if i > 0:
            num_deps = random.randint(0, min(i, 3))
            if num_deps > 0:
                deps = random.sample([f"node_{j}" for j in range(i)], num_deps)
                
        node = MissionNode(
            id=node_id, 
            type=NodeType.TOOL, 
            capability="test.success",
            dependencies=deps
        )
        nodes[node_id] = node
        
    base_graph.nodes = nodes
    
    graph_execution_manager.execute(base_graph, "test_stress")
    
    assert base_graph.successful_nodes == 100
    for node in base_graph.nodes.values():
        assert node.status == NodeStatus.COMPLETED

