"""
Sprint 13.2 — MCP tool -> BaseCapability adapter (hermetic, fake transport).

Verifies discovered MCP tools become registered capabilities executable through
the same lifecycle as built-ins, and are hot-unloaded on server removal.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import time

import pytest

from app.capabilities.core.arguments import ArgumentError
from app.mcp.transport import MCPTransport
from app.mcp.manager import mcp_manager
from app.mcp.models import MCPServerConfig, MCPConnectionStatus
from app.capabilities.registry import capability_registry
from app.mission.capabilities import capability_manager
from app.mission.controller import mission_controller
from app.mission.graph import MissionGraph, MissionNode, NodeType
from app.security.capability_policy import approve_read_only_mcp, revoke_mcp_approval
from app.security.conversation import new_session

ECHO_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["text"],
               "properties": {"text": {"type": "string"}}}


class FakeMCPTransport(MCPTransport):
    """In-process fake MCP server speaking JSON-RPC."""

    def __init__(self):
        super().__init__(endpoint="fake")

    def connect(self):
        self.status = MCPConnectionStatus.READY
        return True

    def send(self, data: str, message_id: str | None = None, wait_for_response: bool = True, timeout: float = 10.0) -> str:
        req = json.loads(data)
        method, rid = req.get("method"), req.get("id")
        if method == "initialize":
            return json.dumps({"id": rid, "result": {"protocolVersion": "1.0"}})
        if method == "tools/list":
            return json.dumps({"id": rid, "result": {"tools": [
                {"name": "echo", "description": "Echo text", "inputSchema": ECHO_SCHEMA},
                {"name": "add", "description": "Add numbers", "inputSchema": {"a": {"type": "number"}, "b": {"type": "number"}}},
            ]}})
        if method == "tools/call":
            p = req.get("params", {})
            return json.dumps({"id": rid, "result": {"echoed": p.get("arguments"), "tool": p.get("name")}})
        if method == "ping":
            return json.dumps({"id": rid, "result": "pong"})
        return json.dumps({"id": rid, "error": {"message": f"unknown method {method}"}})


@pytest.fixture
def echo_adapter():
    transport = FakeMCPTransport()
    cfg = MCPServerConfig(name="fakemcp", transport="stdio", command="unused")
    mcp_manager.connect(cfg, transport=transport)

    # Wait for background thread to register tools
    for _ in range(20):
        if len(mcp_manager._tool_caps.get("fakemcp", [])) == 2:
            break
        time.sleep(0.05)

    cap_ids = mcp_manager._tool_caps.get("fakemcp", [])
    # Both tools became capabilities with the mcp.<server>.<tool> convention.
    assert set(cap_ids) == {"mcp.fakemcp.echo", "mcp.fakemcp.add"}
    for cid in cap_ids:
        assert cid in capability_registry.ids()

    try:
        yield capability_registry.get("mcp.fakemcp.echo"), transport
    finally:
        mcp_manager.remove_server("fakemcp")
        assert "mcp.fakemcp.echo" not in capability_registry.ids()
        assert "mcp.fakemcp.add" not in capability_registry.ids()


def test_discovery_alone_cannot_authorize_mcp(echo_adapter):
    capability, _ = echo_adapter
    node = MissionNode(id='echo', type=NodeType.TOOL, capability=capability.id, arguments={'text': 'hi'})
    with pytest.raises(PermissionError):
        capability_manager.execute(node)
    assert capability.health_check() == 'healthy'


def test_catalogue_does_not_run_adapter_health_hook(echo_adapter, monkeypatch):
    capability, _ = echo_adapter

    def unexpected_probe():
        pytest.fail('Catalogue invoked an unapproved adapter health hook')

    monkeypatch.setattr(capability, 'health_check', unexpected_probe)
    assert capability_registry.health()[capability.id] == 'unknown'
    status = next(row for row in capability_registry.get_all_status() if row.manifest.id == capability.id)
    assert status.health == 'unknown' and status.availability == 'ready'
    assert status.authorization == 'owner_approval_required' and status.maturity == 'external_adapter'


def test_scoped_mcp_operation_requires_typed_binding_exact_inputs_and_identity(echo_adapter, monkeypatch):
    from app.execution.control import ExecutionCancelled
    from app.mission.graph import NodeStatus
    from app.security import capability_policy

    capability, _ = echo_adapter
    session, _ = new_session()
    mission, _ = mission_controller.create('Synthetic read', session_id=session)
    approve_read_only_mcp(capability, mission_id=mission.id, session_id=session, seconds=60,
                          expected_schema=ECHO_SCHEMA, inputs={'text': 'hi'})
    node = MissionNode(id='echo', type=NodeType.TOOL, capability=capability.id,
                       arguments={'text': {'$output': 'source', 'path': ['label']}}, dependencies=['source'],
                       payload={'arguments': {'text': 'must not override'}},
                       metadata={'session_id': session, 'mission_id': mission.id})
    source = MissionNode(id='source', type=NodeType.TOOL, capability='registry.models',
                         status=NodeStatus.COMPLETED, result={'label': 'hi'})
    graph = MissionGraph(graph_id='fixture', nodes={'echo': node, 'source': source})

    def execute():
        return capability_manager.execute(node, graph, control=mission._control)

    try:
        assert execute()['output']['echoed'] == {'text': 'hi'}
        assert capability_registry.metrics()[capability.id].execution_count >= 1
        source.result = {'label': 'outside scope'}
        with pytest.raises(PermissionError):
            execute()
        source.result = {'label': 7}
        with pytest.raises(ArgumentError):
            execute()
        source.result = {'label': 'hi'}
        node.metadata['session_id'] = new_session()[0]
        with pytest.raises(PermissionError):
            execute()
        node.metadata['session_id'] = session
        with monkeypatch.context() as patch:
            patch.setitem(mcp_manager._clients, 'fakemcp', object())
            with pytest.raises(PermissionError):
                execute()
        with monkeypatch.context() as patch:
            patch.setattr(capability._tool, 'name', 'different_operation')
            with pytest.raises(PermissionError):
                execute()
        with monkeypatch.context() as patch:
            patch.setattr(capability._client, 'transport', FakeMCPTransport())
            with pytest.raises(PermissionError):
                execute()
        grant = capability_policy._MCP_GRANTS[(mission.id, capability.id)]
        with monkeypatch.context() as patch:
            patch.setattr(capability_policy, 'time', type('Clock', (), {'monotonic': lambda: grant.expires}))
            with pytest.raises(PermissionError):
                execute()
    finally:
        assert revoke_mcp_approval(mission.id, capability.id, session)
    with pytest.raises(ExecutionCancelled):
        execute()


@pytest.mark.parametrize('schema', [
    {'type': 'object', 'properties': {}},
    {'type': 'object', 'properties': {}, 'additionalProperties': False, '$ref': 'https://example.invalid/x'},
    {'type': 'object', 'properties': {'text': {'type': 'string', 'minLength': 2}},
     'required': ['text'], 'additionalProperties': False},
])
def test_unsupported_mcp_contracts_fail_closed(schema):
    from app.mcp.schema import compile_input_schema

    assert compile_input_schema(schema) is None


def test_revocation_during_mcp_call_discards_late_output(echo_adapter, monkeypatch):
    from app.mission.builder import mission_graph_builder
    from app.mission.models import MissionStatus

    capability, transport = echo_adapter
    session, _ = new_session()
    mission, execution = mission_controller.create('Synthetic read', session_id=session)
    approve_read_only_mcp(capability, mission_id=mission.id, session_id=session, seconds=60,
                          expected_schema=ECHO_SCHEMA, inputs={'text': 'hi'})
    node = MissionNode(id='echo', type=NodeType.TOOL, capability=capability.id, arguments={'text': 'hi'},
                       metadata={'mission_id': mission.id})
    monkeypatch.setattr(mission_graph_builder, 'build', lambda _: MissionGraph(graph_id='fixture', nodes={'echo': node}))
    started, release = Event(), Event()
    send = transport.send

    def blocked(data, **kwargs):
        if json.loads(data)['method'] == 'tools/call':
            started.set()
            assert release.wait(3)
        return send(data, **kwargs)

    monkeypatch.setattr(transport, 'send', blocked)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(mission_controller.execute, mission, execution)
        try:
            assert started.wait(2)
            assert revoke_mcp_approval(mission.id, capability.id, session)
            assert mission.status == MissionStatus.CANCELLING
        finally:
            release.set()
        assert not future.result(timeout=3)[0].success
    assert mission.status == MissionStatus.CANCELLED
    assert node.result is None


def test_mcp_call_response_identity_and_error_are_checked(echo_adapter, monkeypatch):
    capability, transport = echo_adapter
    client = capability._client
    ids = []

    def mismatched(data, *, message_id, **kwargs):
        ids.append(message_id)
        return json.dumps({'id': 'other', 'result': {'private': 'not this call'}})

    monkeypatch.setattr(transport, 'send', mismatched)
    for _ in range(2):
        response = client.call_tool('echo', {'text': 'hi'})
        assert response.error == {'message': 'MCP response identity mismatch'}
        assert response.result is None
    assert len(set(ids)) == 2


def test_legacy_register_server_still_works():
    mcp_manager.register_server("LegacyMCP", "http://localhost:9999", ["tool_usage"])
    client = mcp_manager.get_client("LegacyMCP")
    assert client is not None
    assert client.get_status() == MCPConnectionStatus.READY
    mcp_manager.remove_server("LegacyMCP")
    assert mcp_manager.get_client("LegacyMCP") is None
