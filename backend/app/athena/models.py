from enum import Enum
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, Field, PrivateAttr

from app.athena.workflow import ModelStep


class ModelType(str, Enum):
    """
    Canonical list of models supported by JARVIS.

    Seeded compatibility IDs for the historical ranking rules. Qualified
    discoveries use exact string IDs outside this enum. Legacy aliases map to
    fixed exact IDs; discovery does not silently upgrade an approved route.
    """

    # Legacy logical IDs kept for existing ranking rules and traces
    GLM_52 = "z-ai/glm"
    DEEPSEEK = "deepseek-ai/deepseek"
    NEMOTRON = "nvidia/nemotron"
    MINIMAX = "minimaxai/minimax"
    KIMI = "moonshotai/kimi"

    # Stable IDs — version-pinned, no dynamic resolution needed
    GPT_OSS_120B = "openai/gpt-oss-120b"
    LLAMA31 = "meta/llama-3.1-70b-instruct"
    LLAMA33 = "meta/llama-3.3-70b-instruct"


class IntentClass(str, Enum):
    conversation = "conversation"
    research = "research"
    coding = "coding"
    planning = "planning"
    automation = "automation"
    retrieval = "retrieval"
    summarization = "summarization"
    analysis = "analysis"
    generation = "generation"
    multimodal = "multimodal"
    unknown = "unknown"


class ComplexityClass(str, Enum):
    trivial = "trivial"
    low = "low"
    medium = "medium"
    high = "high"
    expert = "expert"


class ExecutionStrategy(str, Enum):
    sequential = "sequential"
    parallel = "parallel"
    hybrid = "hybrid"


class MemoryStrategy(str, Enum):
    none = "none"
    working = "working"
    semantic = "semantic"
    episodic = "episodic"
    procedural = "procedural"
    combined = "combined"


class ModelRecommendation(BaseModel):
    """
    Athena's recommendation for a model.
    """
    model: ModelType | str = Field(union_mode="left_to_right")
    score: float
    confidence: float | None = None
    estimated_cost: float | None = None
    estimated_latency: float | None = None
    healthy: bool = True
    reason: str = ""
    reasons: list[str] = Field(default_factory=list)

    @property
    def model_id(self) -> str:
        return self.model.value if isinstance(self.model, ModelType) else self.model


class RouteDecision(BaseModel):
    """
    Final routing decision returned by Athena for LLM orchestration.
    """
    primary: ModelType | str = Field(union_mode="left_to_right")
    recommendations: List[ModelRecommendation]
    reason: str
    _workflow_grant: object | None = PrivateAttr(default=None)

    @property
    def primary_id(self) -> str:
        return self.primary.value if isinstance(self.primary, ModelType) else self.primary


class CapabilityRecommendation(BaseModel):
    capability: str
    confidence: float
    priority: str
    reason: str
    estimated_latency: float
    estimated_cost: float
    required: bool = False
    parallelizable: bool = True
    dependencies: list[str] = Field(default_factory=list)
    arguments: dict[str, Any] = Field(default_factory=dict)
    estimated_execution_order: int = 0


class MemoryPlan(BaseModel):
    strategy: MemoryStrategy
    retrieval_required: bool
    write_required: bool
    reflection_required: bool
    expected_memories: int
    retrieval_budget: float


class AthenaDecision(BaseModel):
    intent: IntentClass
    task_type: str
    complexity: ComplexityClass
    estimated_cost: float
    estimated_latency: float
    confidence: float
    
    memory_plan: MemoryPlan
    execution_strategy: ExecutionStrategy
    recommended_capabilities: List[CapabilityRecommendation]
    recommended_models: List[ModelRecommendation]
    model_workflow: list[ModelStep] = Field(default_factory=list)
    
    requires_parallel_execution: bool
    requires_reflection: bool
    requires_memory: bool
    requires_tools: bool
    
    risk_level: str
    reasoning_summary: str
    response_style: Literal['text', 'spoken'] = 'text'
    # Set when PolicyEngine rejects the request; runtime.generate reports this
    # instead of answering ungrounded from prior knowledge.
    policy_rejection: Optional[str] = None

    token_budget: int
    latency_budget_ms: float
    cost_budget: float
    maximum_parallelism: int
    
    decision_trace: List[str] = Field(default_factory=list)


class ModelInfo(BaseModel):
    """
    Static metadata stored in Athena's model registry.
    """
    profile: object
    enabled: bool = True
    healthy: bool = True
