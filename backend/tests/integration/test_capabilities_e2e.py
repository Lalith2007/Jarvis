from app.capabilities.registry import capability_registry


def test_diagnostics_system_endpoint_schema(authenticated_client):
    """
    Validates that the new diagnostics endpoint returns a structurally 
    sound payload that matches the operational requirement.
    """
    response = authenticated_client.get("/api/diagnostics/system")
    assert response.status_code == 200
    
    data = response.json()
    assert data["runtime_state"] == "online"
    
    # Subsystems check
    assert "subsystems" in data
    assert "voice" in data["subsystems"]
    assert "eventbus" in data["subsystems"]
    
    # Statistics check
    assert "statistics" in data
    assert "capabilities" in data["statistics"]
    assert "mcp" in data["statistics"]
    assert "models" in data["statistics"]
    
    # Capabilities payload
    assert "capabilities" in data
    assert isinstance(data["capabilities"], list)
    
    # Ensure all capabilities map to CapabilityStatus schemas
    if len(data["capabilities"]) > 0:
        cap = data["capabilities"][0]
        assert "manifest" in cap
        assert "health" in cap
        assert "provider" in cap
        assert "is_mcp" in cap

def test_capabilities_health_metrics(setup_builtins):
    """
    Validate that registry is successfully exposing health statuses.
    """
    statuses = capability_registry.get_all_status()
    assert len(statuses) > 0
    
    for cap in statuses:
        assert cap.health in ['unknown', 'healthy', 'degraded', 'offline', 'failed']
        assert hasattr(cap.manifest, "id")
        assert cap.provider in ["JARVIS Core", "MCP Server"]
