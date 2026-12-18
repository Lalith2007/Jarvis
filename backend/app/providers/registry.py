from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import Lock
from time import time

from app.athena.models import ModelType
from app.config.settings import settings
from app.providers.catalogue import CatalogueEntry, QualificationObservation, load_catalogue, save_catalogue
from app.providers.models import (
    ProviderCapability,
    ProviderModel,
    ProviderType,
)


@dataclass(frozen=True)
class Qualification:
    declaration: tuple
    capabilities: frozenset[ProviderCapability]
    latency_ms: float
    expires_at: float
    remaining_requests: int
    identity: object = field(default_factory=object, repr=False)


def _declaration(entry: CatalogueEntry) -> tuple:
    return entry.family, entry.version, entry.context_window, entry.declared_capabilities


class ProviderRegistry:
    """
    Central registry of all models available to JARVIS.

    This registry is the single source of truth for
    provider/model metadata.

    Athena, the LLM orchestrator, and future routing
    policies will consume this registry instead of
    hardcoding model information.
    """

    def __init__(self):
        self._models: dict[str, ProviderModel] = {}
        self._catalogue: dict[str, CatalogueEntry] = {}
        self._catalogue_path: Path | None = None
        self._catalogue_lock = Lock()
        self._qualifications: dict[str, Qualification] = {}

        self._register_defaults()

    def _register_defaults(self) -> None:

        # GLM-5.2 — Z.ai's "Long-Horizon" flagship
        # 753B MoE | 40B active | 1M lossless context | IndexShare architecture
        # 58.6% SWE-bench Pro (beats GPT-5.5), 2.9× FLOPs reduction at 1M ctx
        self.register(
            ProviderModel(
                id="z-ai/glm",
                provider=ProviderType.NVIDIA,
                display_name="GLM-5.2",
                context_window=1_000_000,
                capabilities=[
                    ProviderCapability.CHAT,
                    ProviderCapability.REASONING,
                    ProviderCapability.CODING,
                    ProviderCapability.TOOLS,
                    ProviderCapability.LONG_CONTEXT,
                    ProviderCapability.STREAMING,
                    ProviderCapability.AGENT_SWARM,
                ],
                metadata={
                    "architecture": "Mixture-of-Experts (MoE)",
                    "total_params": "753B",
                    "active_params_per_token": "40B",
                    "attention": "IndexShare (reuses router every 4 layers)",
                    "flops_reduction_at_1m_ctx": "2.9×",
                    "thinking_effort_levels": ["low", "high", "max"],
                    "swe_bench_pro_score": 0.586,
                    "primary_strength": "Monorepo & long-horizon agentic coding",
                    "hardware_fit": "Industrial cluster",
                    "license": "Open weights",
                },
            )
        )

        # DeepSeek V4 Pro — Math & logic heavyweight
        # 1.6T MoE | 49B active | 1M ctx (384K output) | 10% KV cache footprint
        # 80.6% SWE-bench Verified, 93.5% LiveCodeBench
        self.register(
            ProviderModel(
                id="deepseek-ai/deepseek",
                provider=ProviderType.NVIDIA,
                display_name="DeepSeek V4 Pro",
                context_window=1_000_000,
                capabilities=[
                    ProviderCapability.CHAT,
                    ProviderCapability.CODING,
                    ProviderCapability.REASONING,
                    ProviderCapability.TOOLS,
                    ProviderCapability.LONG_CONTEXT,
                    ProviderCapability.STREAMING,
                ],
                metadata={
                    "architecture": "Mixture-of-Experts (MoE)",
                    "total_params": "1.6T",
                    "active_params_per_token": "49B",
                    "attention": "Hybrid attention — KV cache reduced to 10% vs standard",
                    "max_output_tokens": 384_000,
                    "swe_bench_verified_score": 0.806,
                    "livecodebench_score": 93.5,
                    "primary_strength": "Clean code generation, algorithms, mathematics",
                    "hardware_fit": "Multi-node industrial cluster",
                    "license": "Open weights",
                },
            )
        )

        # GPT-OSS 120B — OpenAI's efficient chain-of-thought model
        # 117B MoE | 5.1B active | 128K ctx | runs on single H100
        # Full CoT access, parity with o4-mini on logic tasks, Apache 2.0
        self.register(
            ProviderModel(
                id="openai/gpt-oss-120b",
                provider=ProviderType.NVIDIA,
                display_name="GPT-OSS 120B",
                context_window=128_000,
                capabilities=[
                    ProviderCapability.CHAT,
                    ProviderCapability.REASONING,
                    ProviderCapability.TOOLS,
                    ProviderCapability.STREAMING,
                ],
                metadata={
                    "architecture": "Mixture-of-Experts (MoE)",
                    "total_params": "117B",
                    "active_params_per_token": "5.1B",
                    "chain_of_thought": "Full CoT token access (unfiltered)",
                    "reasoning_effort_modes": ["low", "medium", "high"],
                    "trained_via": "Distillation from o3/o4 + RL",
                    "benchmark": "Parity with o4-mini on logic tasks",
                    "primary_strength": "Deep logic, planning, full chain-of-thought debugging",
                    "hardware_fit": "Single H100 GPU",
                    "license": "Apache 2.0",
                },
            )
        )

        # Nemotron 3 Ultra — NVIDIA's throughput-first enterprise model
        # 550B MoE-Mamba hybrid | 55B active | 1M ctx | speculative decoding
        # 5.9× throughput vs GLM-5.2; linear scaling (Mamba); Blackwell native
        self.register(
            ProviderModel(
                id="nvidia/nemotron",
                provider=ProviderType.NVIDIA,
                display_name="Nemotron Ultra",
                context_window=1_000_000,
                capabilities=[
                    ProviderCapability.CHAT,
                    ProviderCapability.REASONING,
                    ProviderCapability.LONG_CONTEXT,
                    ProviderCapability.STREAMING,
                    ProviderCapability.AGENT_SWARM,
                ],
                metadata={
                    "architecture": "MoE-Mamba Hybrid (Mamba2 + sparse attention)",
                    "total_params": "550B",
                    "active_params_per_token": "55B",
                    "scaling": "Linear (Mamba) — no quadratic slowdown at 1M ctx",
                    "speculative_decoding": True,
                    "throughput_vs_glm52": "5.9×",
                    "intelligence_index_score": 48,
                    "quantization": "NVFP4 native — 5× throughput on Blackwell GPUs",
                    "primary_strength": "High-volume throughput, fast orchestration",
                    "hardware_fit": "Blackwell GPU data centers / large enterprise clusters",
                    "license": "Linux Foundation Open MDW (fully open: weights + data + cookbooks)",
                },
            )
        )

        # MiniMax M3 — Native multimodal all-in-one
        # 428B MoE | ~23B active | 1M ctx | MSA (MiniMax Sparse Attention)
        # Frontier tool-calling fluidity; linear self-evolving alignment
        self.register(
            ProviderModel(
                id="minimaxai/minimax",
                provider=ProviderType.NVIDIA,
                display_name="MiniMax M3",
                context_window=1_000_000,
                capabilities=[
                    ProviderCapability.CHAT,
                    ProviderCapability.LONG_CONTEXT,
                    ProviderCapability.REASONING,
                    ProviderCapability.TOOLS,
                    ProviderCapability.VISION,
                    ProviderCapability.MULTIMODAL,
                    ProviderCapability.STREAMING,
                ],
                metadata={
                    "architecture": "Mixture-of-Experts (MoE)",
                    "total_params": "428B",
                    "active_params_per_token": "~23B",
                    "attention": "MiniMax Sparse Attention (MSA)",
                    "multimodal_inputs": ["text", "image", "video"],
                    "tool_use": "Frontier-level — avoids Always-Call trap; disciplined API loops",
                    "alignment": "Self-evolving continuous learning (reduces hallucination over time)",
                    "primary_strength": "Tool orchestration, API integration, multimodal analysis",
                    "hardware_fit": "Multi-GPU enterprise node",
                    "license": "Open weights",
                },
            )
        )

        # Llama 3.3 70B — stable text model; keep the request ID in ModelType.
        self.register(
            ProviderModel(
                id=ModelType.LLAMA33.value,
                provider=ProviderType.NVIDIA,
                display_name="Llama 3.3 70B",
                context_window=128_000,
                capabilities=[
                    ProviderCapability.CHAT,
                    ProviderCapability.STREAMING,
                ],
                metadata={
                    "architecture": "Dense Transformer",
                    "total_params": "70B",
                    "active_params_per_token": "70B",
                    "primary_strength": "Universal compatibility, stable fine-tuning, multilingual NLP",
                    "hardware_fit": "Consumer / prosumer rigs (llama.cpp, Ollama, vLLM)",
                    "ecosystem": "Largest open-source community; runs on virtually all runtimes",
                    "license": "Meta Llama Community License",
                },
            )
        )

        self.register(
            ProviderModel(
                id=ModelType.LLAMA31.value,
                provider=ProviderType.NVIDIA,
                display_name="Llama 3.1 70B",
                context_window=128_000,
                capabilities=[ProviderCapability.CHAT, ProviderCapability.STREAMING],
                metadata={"primary_strength": "General text and conversation"},
            )
        )

        # Historical ranking seed. New exact Kimi deployments qualify via discovery,
        # just like deployments from previously unknown vendors.
        self.register(
            ProviderModel(
                id="moonshotai/kimi",
                provider=ProviderType.NVIDIA,
                display_name="Kimi (Moonshot AI)",
                # 256 K tokens via Multi-Head Latent Attention (MLA)
                context_window=256_000,
                capabilities=[
                    ProviderCapability.CHAT,
                    ProviderCapability.CODING,
                    ProviderCapability.REASONING,
                    ProviderCapability.VISION,
                    ProviderCapability.TOOLS,
                    ProviderCapability.LONG_CONTEXT,
                    ProviderCapability.STREAMING,
                    ProviderCapability.MULTIMODAL,
                    ProviderCapability.AGENT_SWARM,
                ],
                metadata={
                    # Architecture
                    "architecture": "Mixture-of-Experts (MoE)",
                    "total_params": "1T",
                    "active_params_per_token": "32B",
                    "num_experts": 384,
                    "experts_per_token": 8,
                    "shared_experts_per_token": 1,
                    "num_layers": 61,
                    "attention": "Multi-Head Latent Attention (MLA)",
                    # Capabilities
                    "supported_languages": ["Python", "Rust", "Go"],
                    "max_sub_agents": 300,
                    "max_parallel_steps": 4000,
                    "session_stability_hours": 13,
                    "throughput_gain_pct": 185,
                    "ui_generation": True,
                    "native_vision_encoder": "Moon ViT (400M params)",
                    # Benchmarks
                    "hle_with_tools_score": 0.54,
                    "hallucination_rate": "low",
                    # Inference modes
                    "inference_modes": ["Thinking Mode", "Instant Mode"],
                },
            )
        )

    def register(
        self,
        model: ProviderModel,
    ) -> None:

        self._models[model.id] = model

    def get(
        self,
        model_id: str,
    ) -> ProviderModel | None:

        model = self._models.get(model_id)
        if model is not None:
            return model
        return self._qualified_model(model_id)

    def _qualified_model(self, model_id: str) -> ProviderModel | None:
        entry = self._catalogue.get(model_id)
        qualification = self._qualifications.get(model_id)
        if entry is None or qualification is None or not self._is_qualified(entry, qualification):
            return None
        return ProviderModel(id=model_id, provider=ProviderType.NVIDIA, display_name=model_id,
                             context_window=entry.context_window, capabilities=sorted(qualification.capabilities),
                             avg_latency_ms=qualification.latency_ms)

    def all(
        self,
    ) -> list[ProviderModel]:

        return list(self._models.values())

    def enabled(
        self,
    ) -> list[ProviderModel]:

        return [
            model
            for model in self._models.values()
            if model.enabled
        ]

    def healthy(
        self,
    ) -> list[ProviderModel]:

        return [
            model
            for model in self._models.values()
            if model.enabled
            and model.healthy
        ]

    def eligible_for_generation(self, model_id: str, *, multimodal: bool = False) -> bool:
        if settings.DESKTOP_LOCAL_ONLY and not settings.DESKTOP_FIXTURE:
            return False
        model = self.get(model_id)
        if model is None or model.provider != ProviderType.NVIDIA or not model.enabled or not model.healthy:
            return False
        required = ProviderCapability.MULTIMODAL if multimodal else ProviderCapability.CHAT
        if model_id in self._models:
            exact = self.legacy_exact_id(model_id)
            if settings.NVIDIA_DISCOVERY_ENABLED:
                verified = self._qualified_model(exact)
                if verified is None or required not in verified.capabilities:
                    return False
            elif self._catalogue:
                entry = self._catalogue.get(exact)
                if entry is None or not entry.available:
                    return False
        return required in model.capabilities

    @staticmethod
    def legacy_exact_id(model_id: str) -> str:
        return {
            "z-ai/glm": "z-ai/glm-5.2", "deepseek-ai/deepseek": "deepseek-ai/deepseek-v4-pro",
            "nvidia/nemotron": "nvidia/nemotron-3-ultra-550b-a55b", "minimaxai/minimax": "minimaxai/minimax-m3",
            "moonshotai/kimi": "moonshotai/kimi-k2.6",
        }.get(model_id, model_id)

    @classmethod
    def for_hosted_observation(cls, entry: CatalogueEntry) -> 'ProviderRegistry':
        """Private snapshot only. Never promote an observation or refresh its timestamp."""
        registry = cls()
        registry._catalogue = {entry.id: entry}
        return registry

    def open_catalogue(self, path: Path) -> None:
        with self._catalogue_lock:
            try:
                self._catalogue = load_catalogue(path)
            except FileNotFoundError:
                pass
            self._catalogue_path = path

    def record_catalogue(self, discovered: dict[str, CatalogueEntry]) -> None:
        with self._catalogue_lock:
            updated = {model_id: entry.model_copy(update={"available": False})
                       for model_id, entry in self._catalogue.items() if model_id not in discovered}
            for model_id, entry in discovered.items():
                old = self._catalogue.get(model_id)
                unchanged = old is not None and old.available and _declaration(old) == _declaration(entry)
                updated[model_id] = entry.model_copy(update={"observations": old.observations if unchanged else ()})
            self._publish_catalogue(updated)
            self._qualifications = {model_id: grant for model_id, grant in self._qualifications.items()
                                    if model_id in discovered and _declaration(discovered[model_id]) == grant.declaration}

    def _publish_catalogue(self, updated: dict[str, CatalogueEntry]) -> None:
        if self._catalogue_path is not None:
            save_catalogue(self._catalogue_path, updated)
        self._catalogue = updated

    def discovered(self) -> dict[str, CatalogueEntry]:
        return self._catalogue.copy()

    @staticmethod
    def _is_qualified(entry: CatalogueEntry, qualification: Qualification | None) -> bool:
        return (qualification is not None and qualification.remaining_requests > 0
                and entry.available and time() < qualification.expires_at
                and _declaration(entry) == qualification.declaration)

    def qualify(self, reviewed: CatalogueEntry, *, verified_capabilities: frozenset[ProviderCapability],
                latency_ms: float, expires_at: float, request_budget: int, owner_authorized: bool,
                require_current_snapshot: bool = False) -> None:
        """Called only by a trusted offline operator; catalogue metadata cannot qualify a model."""
        with self._catalogue_lock:
            current = self._catalogue.get(reviewed.id)
            if (owner_authorized is not True or current is None or not current.available
                    or _declaration(current) != _declaration(reviewed)
                    or (require_current_snapshot and current is not reviewed)
                    or type(request_budget) is not int or not 0 <= request_budget <= 100
                    or not time() < expires_at <= time() + 86400 or not 0 < latency_ms <= 300_000
                    or ProviderCapability.CHAT not in verified_capabilities):
                raise ValueError("Model qualification denied")
            observation = QualificationObservation(verified_at=int(time()), capabilities=tuple(sorted(verified_capabilities)),
                                                   latency_ms=latency_ms)
            observed = current.model_copy(update={"observations": (*current.observations[-3:], observation)})
            self._publish_catalogue({**self._catalogue, current.id: observed})
            if request_budget:
                self._qualifications[current.id] = Qualification(_declaration(current), verified_capabilities,
                                                                  latency_ms, expires_at, request_budget)

    def pin_workflow(self, assignments: list[str]) -> dict[str, object]:
        """Pin the current grants without consuming them; Runtime still checks every dispatch."""
        with self._catalogue_lock:
            pins = {}
            for model_id, count in Counter(assignments).items():
                entry, grant = self._catalogue.get(model_id), self._qualifications.get(model_id)
                if (self.legacy_exact_id(model_id) != model_id or entry is None or grant is None
                        or not self._is_qualified(entry, grant) or grant.remaining_requests < count):
                    raise PermissionError('Workflow model qualification unavailable')
                pins[model_id] = grant.identity
            return pins

    def take_qualified_attempt(self, model_id: str, estimated_input: int, *, expected_grant: object | None = None) -> bool:
        exact = self.legacy_exact_id(model_id)
        with self._catalogue_lock:
            entry = self._catalogue.get(exact)
            grant = self._qualifications.get(exact)
            if (expected_grant is None and grant is None and not settings.NVIDIA_DISCOVERY_ENABLED
                    and model_id in self._models):
                return False  # Existing configured provider compatibility lane.
            if (entry is None or grant is None or not self._is_qualified(entry, grant)
                    or (expected_grant is not None and grant.identity is not expected_grant)
                    or estimated_input > min(entry.context_window or 4096, 16_384) - 128):
                raise ValueError("Qualified model request denied")
            self._qualifications[exact] = replace(grant, remaining_requests=grant.remaining_requests - 1)
            return True

    def qualified(self) -> list[ProviderModel]:
        return [model for model_id in self._catalogue
                if (model := self._qualified_model(model_id)) is not None]


provider_registry = ProviderRegistry()
