from datetime import datetime
from enum import Enum
from graphlib import CycleError, TopologicalSorter
from typing import Any

from pydantic import BaseModel, Field, PrivateAttr

from app.athena.workflow import ModelStep

from app.capabilities.core.arguments import validate_references


class NodeType(str, Enum):
    LLM = "llm"
    MEMORY = "memory"
    TOOL = "tool"
    PLANNER = "planner"
    RUNTIME = "runtime"
    AGGREGATOR = "aggregator"


class NodeStatus(str, Enum):
    PENDING = "pending"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


class MissionNode(BaseModel):
    id: str
    type: NodeType
    status: NodeStatus = NodeStatus.PENDING
    dependencies: list[str] = Field(default_factory=list)
    
    # Capability-driven execution
    capability: str
    payload: dict[str, Any] = Field(default_factory=dict)
    arguments: dict[str, Any] = Field(default_factory=dict)
    configuration: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    model_step: ModelStep | None = None
    _qualification_probe: Any = PrivateAttr(default=None)
    _hosted_turn: Any = PrivateAttr(default=None)
    
    # Lifecycle
    created_at: datetime = Field(default_factory=datetime.now)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    
    # Metrics
    queue_time_ms: float = 0.0
    execution_time_ms: float = 0.0
    capability_latency: float = 0.0
    
    # Control
    retry_count: int = Field(default=0, ge=0)
    timeout: float = Field(default=60.0, gt=0, allow_inf_nan=False)  # seconds
    
    # Output
    result: Any | None = None


class MissionGraph(BaseModel):
    graph_id: str
    schema_version: str = "1.0"
    graph_version: str = "1.0"

    nodes: dict[str, MissionNode] = Field(default_factory=dict)
    _model_budget: Any = PrivateAttr(default=None)

    # The AthenaDecision that produced this graph — serialised as dict to avoid
    # circular imports.  runtime.generate consumes this to skip the second
    # Athena routing pass (unified Athena authority).
    athena_decision: dict[str, Any] | None = None

    # Metrics
    graph_duration_ms: float = 0.0
    successful_nodes: int = 0
    failed_nodes: int = 0
    
    def validate_for_execution(self) -> dict[str, set[str]]:
        if not self.nodes:
            raise ValueError("Mission graph is empty")
        dependencies: dict[str, set[str]] = {}
        for node_id, node in self.nodes.items():
            if node_id != node.id or node.status != NodeStatus.PENDING:
                raise ValueError("Mission graph requires matching IDs and fresh nodes")
            deps = set(node.dependencies)
            if len(deps) != len(node.dependencies):
                raise ValueError("Mission graph has a duplicate dependency")
            if deps.difference(self.nodes):
                raise ValueError("Mission graph has a missing dependency")
            validate_references(node.arguments, deps)
            dependencies[node_id] = deps
        try:
            TopologicalSorter(dependencies).prepare()
        except CycleError:
            raise ValueError("Mission graph has a dependency cycle") from None
        return dependencies

    # Persistence
    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()
        
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MissionGraph":
        return cls.model_validate(data)
        
    def to_json(self) -> str:
        return self.model_dump_json()
        
    @classmethod
    def from_json(cls, json_str: str) -> "MissionGraph":
        return cls.model_validate_json(json_str)

