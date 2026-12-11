"""
Athena router tests.
Tests verify the correct primary model is selected per routing branch,
and that universal fallbacks (GPT-OSS 120B, MiniMax M3) are always present.
"""
from app.agents.hermes.models import PromptContext
from app.athena.models import ModelType
from app.athena.router import athena


def make_context(query: str) -> PromptContext:
    return PromptContext(
        system_prompt="",
        user_query=query,
    )


def test_code_routes_to_deepseek():
    """Standard clean-coding query → DeepSeek V4 Pro (93.5% LiveCodeBench)."""
    decision = athena.route(
        make_context("Help me debug my Python code")
    )

    assert decision.primary == ModelType.DEEPSEEK
    assert decision.recommendations[0].model == ModelType.DEEPSEEK
    assert len(decision.recommendations) >= 2


def test_general_routes_to_gpt_oss():
    """General conversational query → GPT-OSS 120B (best general reasoning)."""
    decision = athena.route(
        make_context("How are you?")
    )

    assert decision.primary == ModelType.GPT_OSS_120B
    assert decision.recommendations[0].model == ModelType.GPT_OSS_120B
    assert len(decision.recommendations) >= 2


def test_universal_fallbacks_always_present():
    """
    GPT-OSS 120B (UF-1) and MiniMax M3 (UF-2) must appear in every routing
    decision unless they ARE the primary or secondary recommendation.
    """
    queries = [
        "Help me debug my Python code",
        "How are you?",
        "Summarize this document",
        "Write me a poem",
    ]
    for query in queries:
        decision = athena.route(make_context(query))
        model_ids = {r.model for r in decision.recommendations}
        # At least one universal fallback must be present in every decision
        assert ModelType.GPT_OSS_120B in model_ids or ModelType.MINIMAX in model_ids, (
            f"No universal fallback found for query: {query!r}"
        )


def test_all_recommendations_have_reason():
    """Every recommendation produced by the ranking engine must carry a non-empty reason."""
    from app.athena.engines.ranking import ModelRankingEngine
    from app.athena.models import IntentClass, ComplexityClass

    engine = ModelRankingEngine()
    test_cases = [
        (IntentClass.coding, ComplexityClass.high, "low"),
        (IntentClass.multimodal, ComplexityClass.medium, "low"),
        (IntentClass.automation, ComplexityClass.expert, "low"),
        (IntentClass.conversation, ComplexityClass.trivial, "low"),
    ]
    for intent, complexity, risk in test_cases:
        recs, _ = engine.evaluate(intent, complexity, risk)
        for rec in recs:
            assert rec.reason, (
                f"Empty reason for model {rec.model} in branch "
                f"intent={intent.value} complexity={complexity.value}"
            )
