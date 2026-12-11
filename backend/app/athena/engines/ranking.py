"""
ModelRankingEngine — Athena's benchmark-driven model routing.

Routing philosophy
──────────────────
1. Match to the model with the proven best benchmark for the task.
2. Append GPT-OSS 120B as Universal Fallback 1.
3. Append MiniMax M3 as Universal Fallback 2.
4. All other registered models appear as additional fallbacks.
5. _health_order() re-ranks by live latency/health data when available.

Benchmark reference
───────────────────
GLM-5.2         → 58.6% SWE-bench Pro  (monorepo / long-horizon agentic coding)
DeepSeek V4 Pro → 93.5% LiveCodeBench  (clean code, math, algorithms)
GPT-OSS 120B    → o4-mini parity       (logic, planning, full chain-of-thought)
Nemotron Ultra  → 5.9× throughput      (speed-first, high-volume, orchestration)
MiniMax M3      → Frontier tool loops   (API integration, multimodal)
Kimi K2.6       → 54% HLE w/ tools     (agent swarms, aesthetic UI, multimodal vision)
Llama 3.3 70B   → Dense baseline       (universal fallback, fine-tuning, multilingual)
"""
from typing import List, Tuple

from app.athena.models import ComplexityClass, IntentClass, ModelRecommendation, ModelType
from app.config.settings import settings
from app.providers.models import ProviderCapability
from app.providers.registry import provider_registry


def eligible_recommendations(recommendations: list[ModelRecommendation], *, multimodal: bool = False) -> list[ModelRecommendation]:
    override = settings.LLM_MODEL_OVERRIDE
    configured = override if override is not None else settings.DEFAULT_MODEL
    eligible = [r for r in recommendations if provider_registry.eligible_for_generation(r.model_id, multimodal=multimodal)]
    if configured is None:
        return eligible
    try:
        model = ModelType(configured)
    except ValueError:
        model = configured
    if not provider_registry.eligible_for_generation(configured, multimodal=multimodal):
        return [] if override is not None else eligible
    configured_rec = next((r for r in eligible if r.model == model), None)
    if configured_rec is None:
        configured_rec = ModelRecommendation(model=model, score=1.0 if override is not None else 0.0,
                                             reason="Operator-configured model.")
    if override is not None:
        return [configured_rec]
    if not eligible or eligible[0].model != model:
        return [*eligible[:1], configured_rec, *(r for r in eligible[1:] if r.model != model)]
    return eligible

# ──────────────────────────────────────────────────────────────────────────────
# Universal Fallbacks
# GPT-OSS 120B is UF-1: full CoT, single-GPU, Apache 2.0 — always available.
# MiniMax M3 is UF-2: native multimodal, frontier tool-calling — broad coverage.
# ──────────────────────────────────────────────────────────────────────────────
_UNIVERSAL_FALLBACK_1 = ModelRecommendation(
    model=ModelType.GPT_OSS_120B,
    score=0.75,
    reason="General reasoning fallback; availability is not guaranteed.",
    estimated_latency=1800.0,
    estimated_cost=0.012,
)

_UNIVERSAL_FALLBACK_2 = ModelRecommendation(
    model=ModelType.MINIMAX,
    score=0.72,
    reason="Universal Fallback 2: native multimodal, frontier tool-calling, 1M context.",
    estimated_latency=1200.0,
    estimated_cost=0.004,
)


def _universal_fallbacks(
    exclude: set[ModelType] | None = None,
) -> list[ModelRecommendation]:
    """Return universal fallbacks, skipping any already in the primary list."""
    exclude = exclude or set()
    out = []
    if _UNIVERSAL_FALLBACK_1.model not in exclude:
        out.append(_UNIVERSAL_FALLBACK_1)
    if _UNIVERSAL_FALLBACK_2.model not in exclude:
        out.append(_UNIVERSAL_FALLBACK_2)
    return out


class ModelRankingEngine:
    """
    Deterministically ranks models based on complexity and intent.
    Returns (List[ModelRecommendation], confidence_score).

    Every routing branch ends with _universal_fallbacks() appended so that
    GPT-OSS 120B (UF-1) and MiniMax M3 (UF-2) are always present unless they
    are already a primary/secondary recommendation in that branch.

    _health_order() re-ranks by live latency/health when probe data is available.
    """

    def _health_order(
        self, recommendations: List[ModelRecommendation]
    ) -> List[ModelRecommendation]:
        by_id = {m.id: m for m in provider_registry.all()}

        def key(rec: ModelRecommendation):
            m = by_id.get(rec.model_id)
            if m is None:
                return (1, 0.0, -rec.score)
            healthy_rank = 0 if m.healthy else 1
            latency = m.avg_latency_ms if m.avg_latency_ms is not None else 0.0
            return (healthy_rank, latency, -rec.score)

        return sorted(recommendations, key=key)

    def evaluate(
        self, intent: IntentClass, complexity: ComplexityClass, risk: str, *, input_estimate: int = 0,
    ) -> Tuple[List[ModelRecommendation], float]:
        recommendations, confidence = self._rank(intent, complexity, risk)
        required = {
            IntentClass.coding: ProviderCapability.CODING,
            IntentClass.analysis: ProviderCapability.REASONING,
            IntentClass.planning: ProviderCapability.REASONING,
            IntentClass.multimodal: ProviderCapability.MULTIMODAL,
        }.get(intent, ProviderCapability.REASONING if complexity in (ComplexityClass.high, ComplexityClass.expert)
              else ProviderCapability.CHAT)
        qualified = [m for m in provider_registry.qualified()
                     if required in m.capabilities and input_estimate <= (m.context_window or 4096)]
        prefer_bolt = intent == IntentClass.conversation and complexity in (ComplexityClass.trivial, ComplexityClass.low)
        qualified.sort(key=lambda model: (
            prefer_bolt and model.id != 'nvidia/nemotron-3.5-bolt-e4b',
            model.avg_latency_ms is None, model.avg_latency_ms or 0, model.id,
        ))
        discovered = [ModelRecommendation(model=m.id, score=1.0, estimated_latency=m.avg_latency_ms,
                                          reason=f"Owner-authorized; verified {required.value} capability.") for m in qualified]
        ids = {m.model_id for m in discovered}
        ranked = [*discovered, *(r for r in recommendations if provider_registry.legacy_exact_id(r.model_id) not in ids)]
        return eligible_recommendations(ranked, multimodal=intent == IntentClass.multimodal), confidence

    def _rank(self, intent: IntentClass, complexity: ComplexityClass, risk: str) -> Tuple[List[ModelRecommendation], float]:
        recommendations: list[ModelRecommendation] = []
        confidence = 0.90

        # ──────────────────────────────────────────────────────────────────────
        # MULTIMODAL — Vision/image/video input.
        # Primary: Kimi (Moon ViT 400M native vision encoder).
        # Secondary: MiniMax M3 (native multimodal — text, image, video).
        # ──────────────────────────────────────────────────────────────────────
        if intent == IntentClass.multimodal:
            recommendations = [
                ModelRecommendation(
                    model=ModelType.KIMI,
                    score=0.99,
                    reason="Native Moon ViT 400M encoder; pixel-perfect Figma→code; ingests text, image & video natively.",
                    estimated_latency=2000.0,
                    estimated_cost=0.005,
                ),
                ModelRecommendation(
                    model=ModelType.MINIMAX,
                    score=0.93,
                    reason="Native multimodal (text, image, video); MiniMax Sparse Attention on 1M ctx.",
                    estimated_latency=1200.0,
                    estimated_cost=0.004,
                ),
            ]
            used = {ModelType.KIMI, ModelType.MINIMAX}
            recommendations += _universal_fallbacks(exclude=used)
            return self._health_order(recommendations), confidence

        # ──────────────────────────────────────────────────────────────────────
        # UI/UX GENERATION — Aesthetic frontend code generation.
        # Primary: Kimi (award-winning design decisions, animations, SVG).
        # ──────────────────────────────────────────────────────────────────────
        if intent == IntentClass.generation and complexity in [
            ComplexityClass.medium, ComplexityClass.high, ComplexityClass.expert
        ]:
            recommendations = [
                ModelRecommendation(
                    model=ModelType.KIMI,
                    score=0.98,
                    reason="Aesthetic-first coding: deliberate typography, scroll animations, SVG graphics. Builds production frontends from single prompts.",
                    estimated_latency=2200.0,
                    estimated_cost=0.006,
                ),
                ModelRecommendation(
                    model=ModelType.GLM_52,
                    score=0.88,
                    reason="Strong generative fallback with 1M context for large projects.",
                    estimated_latency=2500.0,
                    estimated_cost=0.008,
                ),
            ]
            used = {ModelType.KIMI, ModelType.GLM_52}
            recommendations += _universal_fallbacks(exclude=used)
            return self._health_order(recommendations), confidence

        # ──────────────────────────────────────────────────────────────────────
        # EXPERT AGENTIC CODING — Multi-agent swarms, long-horizon autonomous tasks.
        # Primary: Kimi (300 sub-agents / 4000 steps, 54% HLE w/ tools).
        # Secondary: GLM-5.2 (58.6% SWE-bench Pro, best monorepo navigation).
        # ──────────────────────────────────────────────────────────────────────
        if complexity == ComplexityClass.expert and intent in [
            IntentClass.coding, IntentClass.automation, IntentClass.planning
        ]:
            recommendations = [
                ModelRecommendation(
                    model=ModelType.KIMI,
                    score=0.99,
                    reason="1T MoE (32B active). 54% HLE w/ tools. Coordinates 300 sub-agents / 4000 parallel steps. 12-hr session stability.",
                    estimated_latency=2500.0,
                    estimated_cost=0.008,
                ),
                ModelRecommendation(
                    model=ModelType.GLM_52,
                    score=0.96,
                    reason="58.6% SWE-bench Pro. 1M lossless context. IndexShare 2.9× FLOPs reduction. Best monorepo navigation.",
                    estimated_latency=2800.0,
                    estimated_cost=0.009,
                ),
                ModelRecommendation(
                    model=ModelType.DEEPSEEK,
                    score=0.89,
                    reason="93.5% LiveCodeBench. Generates the cleanest core logic for agents to implement.",
                    estimated_latency=2000.0,
                    estimated_cost=0.007,
                ),
            ]
            used = {ModelType.KIMI, ModelType.GLM_52, ModelType.DEEPSEEK}
            recommendations += _universal_fallbacks(exclude=used)
            return self._health_order(recommendations), confidence

        # ──────────────────────────────────────────────────────────────────────
        # MONOREPO / LONG-HORIZON CODING — Large existing codebases.
        # Primary: GLM-5.2 (58.6% SWE-bench Pro, 1M lossless ctx, IndexShare).
        # ──────────────────────────────────────────────────────────────────────
        if complexity in [ComplexityClass.high, ComplexityClass.expert] and intent == IntentClass.coding:
            recommendations = [
                ModelRecommendation(
                    model=ModelType.GLM_52,
                    score=0.98,
                    reason="58.6% SWE-bench Pro (beats GPT-5.5). 1M lossless ctx. IndexShare: 2.9× FLOPs reduction. Adjustable thinking effort.",
                    estimated_latency=2800.0,
                    estimated_cost=0.009,
                ),
                ModelRecommendation(
                    model=ModelType.DEEPSEEK,
                    score=0.93,
                    reason="93.5% LiveCodeBench. 10% KV cache — cheap at long context. 384K output tokens.",
                    estimated_latency=2000.0,
                    estimated_cost=0.007,
                ),
                ModelRecommendation(
                    model=ModelType.KIMI,
                    score=0.88,
                    reason="Strong agentic fallback with 256K MLA context and full tool use.",
                    estimated_latency=2500.0,
                    estimated_cost=0.008,
                ),
            ]
            used = {ModelType.GLM_52, ModelType.DEEPSEEK, ModelType.KIMI}
            recommendations += _universal_fallbacks(exclude=used)
            return self._health_order(recommendations), confidence

        # ──────────────────────────────────────────────────────────────────────
        # STANDARD CODING & MATHEMATICS — Clean code gen, algorithms, math.
        # Primary: DeepSeek V4 Pro (93.5% LiveCodeBench, 80.6% SWE-bench Verified).
        # ──────────────────────────────────────────────────────────────────────
        if intent == IntentClass.coding or intent == IntentClass.analysis:
            recommendations = [
                ModelRecommendation(
                    model=ModelType.DEEPSEEK,
                    score=0.97,
                    reason="Logic king: 93.5% LiveCodeBench, 80.6% SWE-bench Verified. 10% KV cache footprint — cost-efficient at 1M ctx.",
                    estimated_latency=2000.0,
                    estimated_cost=0.007,
                ),
                ModelRecommendation(
                    model=ModelType.GLM_52,
                    score=0.91,
                    reason="58.6% SWE-bench Pro; strong fallback for deep code tasks.",
                    estimated_latency=2800.0,
                    estimated_cost=0.009,
                ),
                ModelRecommendation(
                    model=ModelType.KIMI,
                    score=0.86,
                    reason="256K MLA context; multi-language (Python/Rust/Go); extended session stability.",
                    estimated_latency=2500.0,
                    estimated_cost=0.008,
                ),
            ]
            used = {ModelType.DEEPSEEK, ModelType.GLM_52, ModelType.KIMI}
            recommendations += _universal_fallbacks(exclude=used)
            return self._health_order(recommendations), confidence

        # ──────────────────────────────────────────────────────────────────────
        # DEEP LOGIC & PLANNING — Auditable reasoning, chain-of-thought, planning.
        # Primary: GPT-OSS 120B (full CoT access, o4-mini parity, configurable effort).
        # ──────────────────────────────────────────────────────────────────────
        if intent in [IntentClass.planning, IntentClass.research] and complexity in [
            ComplexityClass.high, ComplexityClass.expert
        ]:
            recommendations = [
                ModelRecommendation(
                    model=ModelType.GPT_OSS_120B,
                    score=0.98,
                    reason="Full unfiltered CoT token access. o4-mini parity. Configurable reasoning effort (low/med/high). Apache 2.0.",
                    estimated_latency=1800.0,
                    estimated_cost=0.012,
                ),
                ModelRecommendation(
                    model=ModelType.NEMOTRON,
                    score=0.91,
                    reason="550B MoE-Mamba hybrid. Built for orchestration. Linear ctx scaling at 1M tokens.",
                    estimated_latency=1500.0,
                    estimated_cost=0.010,
                ),
                ModelRecommendation(
                    model=ModelType.GLM_52,
                    score=0.87,
                    reason="Variable thinking effort; 1M context; 58.6% SWE-bench Pro.",
                    estimated_latency=2800.0,
                    estimated_cost=0.009,
                ),
            ]
            used = {ModelType.GPT_OSS_120B, ModelType.NEMOTRON, ModelType.GLM_52}
            recommendations += _universal_fallbacks(exclude=used)
            return self._health_order(recommendations), confidence

        # ──────────────────────────────────────────────────────────────────────
        # TOOL USE & AUTOMATION — API integration, multi-step tool execution.
        # Primary: MiniMax M3 (disciplined tool-calling, avoids Always-Call trap).
        # ──────────────────────────────────────────────────────────────────────
        if intent == IntentClass.automation:
            recommendations = [
                ModelRecommendation(
                    model=ModelType.MINIMAX,
                    score=0.97,
                    reason="Frontier tool-calling fluidity. Avoids Always-Call trap. Disciplined multi-step API loops. Self-evolving alignment.",
                    estimated_latency=1200.0,
                    estimated_cost=0.004,
                ),
                ModelRecommendation(
                    model=ModelType.KIMI,
                    score=0.90,
                    reason="Native tool use; 300 sub-agents; 4000 parallel steps.",
                    estimated_latency=2000.0,
                    estimated_cost=0.005,
                ),
                ModelRecommendation(
                    model=ModelType.NEMOTRON,
                    score=0.85,
                    reason="Tuned for orchestrator roles; Mamba linear scaling; fast throughput.",
                    estimated_latency=1500.0,
                    estimated_cost=0.010,
                ),
            ]
            used = {ModelType.MINIMAX, ModelType.KIMI, ModelType.NEMOTRON}
            recommendations += _universal_fallbacks(exclude=used)
            return self._health_order(recommendations), confidence

        # ──────────────────────────────────────────────────────────────────────
        # HIGH-VOLUME / SPEED-FIRST — Trivial complexity, throughput matters.
        # Primary: Nemotron Ultra (5.9× throughput, linear Mamba scaling, speculative decoding).
        # ──────────────────────────────────────────────────────────────────────
        if complexity in [ComplexityClass.trivial, ComplexityClass.low]:
            recommendations = [
                ModelRecommendation(
                    model=ModelType.NEMOTRON,
                    score=0.97,
                    reason="5.9× throughput vs GLM-5.2. Mamba linear ctx scaling. Speculative decoding (4-5 tokens/step). Blackwell NVFP4.",
                    estimated_latency=800.0,
                    estimated_cost=0.003,
                ),
                ModelRecommendation(
                    model=ModelType.MINIMAX,
                    score=0.91,
                    reason="Fast 1M-ctx model; strong general response quality for simple tasks.",
                    estimated_latency=1200.0,
                    estimated_cost=0.004,
                ),
                ModelRecommendation(
                    model=ModelType.LLAMA33,
                    score=0.82,
                    reason="Stable dense baseline for text conversations.",
                    estimated_latency=600.0,
                    estimated_cost=0.001,
                ),
            ]
            used = {ModelType.NEMOTRON, ModelType.MINIMAX, ModelType.LLAMA33}
            recommendations += _universal_fallbacks(exclude=used)
            return self._health_order(recommendations), confidence

        # ──────────────────────────────────────────────────────────────────────
        # GENERAL PURPOSE & CONVERSATION — Default routing.
        # Primary: GPT-OSS 120B (best general reasoning + full CoT + Apache 2.0).
        # Secondary: Kimi (strong agentic general model).
        # Tertiary: DeepSeek V4 Pro (cost-efficient logic fallback).
        # ──────────────────────────────────────────────────────────────────────
        recommendations = [
            ModelRecommendation(
                model=ModelType.GPT_OSS_120B,
                score=0.95,
                reason="Best general-purpose reasoning. Full CoT. o4-mini parity. Apache 2.0.",
                estimated_latency=1800.0,
                estimated_cost=0.012,
            ),
            ModelRecommendation(
                model=ModelType.KIMI,
                score=0.90,
                reason="Strong general capability; 256K MLA context; native tool use.",
                estimated_latency=2000.0,
                estimated_cost=0.005,
            ),
            ModelRecommendation(
                model=ModelType.DEEPSEEK,
                score=0.86,
                reason="Cost-efficient logic and general reasoning; 1M context.",
                estimated_latency=2000.0,
                estimated_cost=0.007,
            ),
            ModelRecommendation(
                model=ModelType.LLAMA33,
                score=0.80,
                reason="Dense stable baseline; universal runtime compatibility.",
                estimated_latency=600.0,
                estimated_cost=0.001,
            ),
        ]
        used = {ModelType.GPT_OSS_120B, ModelType.KIMI, ModelType.DEEPSEEK, ModelType.LLAMA33}
        recommendations += _universal_fallbacks(exclude=used)
        return self._health_order(recommendations), confidence
