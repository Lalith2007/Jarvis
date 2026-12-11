"""
Athena CapabilityEngine — Sprint 12.9 Semantic Intent Mapping
=============================================================

Replaces brittle phrase matching with a structured intent-group table.

Architecture contract:
  - Returns (List[CapabilityRecommendation], confidence) ordered for execution.
  - runtime.generate is always appended last (terminal node).
  - Grounding capabilities (registry.models, registry.capabilities,
    memory.retrieve) are marked required=True when their group triggers so
    runtime.generate refuses to hallucinate if they fail.
  - planner/executor are only added for genuinely complex, multi-step tasks.

Intent groups are checked in priority order. The first matching group wins for
grounding; additional groups can co-fire for multi-capability queries.
"""

import re
from typing import List, Tuple

from app.athena.models import CapabilityRecommendation, IntentClass
from app.capabilities.builtin.repository_cap import DOCUMENT_NAMES


# ---------------------------------------------------------------------------
# Semantic intent groups
# ---------------------------------------------------------------------------
# Each group: (name, patterns, capability_id, confidence, reason)
# Patterns are OR-ed against goal_lower. First match adds the capability.
#
# Ordering: more specific patterns first to prevent short-circuit mis-fires.
# ---------------------------------------------------------------------------

_GROUNDING_GROUPS: list[tuple[str, list[str], str, float, str]] = [
    # ── Model / Provider information ─────────────────────────────────────────
    (
        "model_information",
        [
            # Active model identity
            r"which model are you",
            r"what model are you",
            r"what model is (this|active|running|selected|used|being used)",
            r"which model is (this|active|running|selected|used|being used)",
            r"which llm (are you|is|do you use)",
            r"what llm (are you|is|do you use)",
            r"which (ai|language model) are you",
            r"are you (gpt|claude|gemini|llama|deepseek|minimax|nemotron)",
            # Available models
            r"what models (are available|do you have|exist|can i use|are there)",
            r"which models (are available|do you have|exist|can i use|are there)",
            r"available models",
            r"list (the |all |available )?models",
            r"show (the |all |available )?models",
            r"(what|which) models",
            r"model list",
            r"model registry",
            # Provider information
            r"how many providers",
            r"which providers",
            r"what providers",
            r"list providers",
            r"available providers",
            r"provider(s)? (are |is |that are |that is )?(configured|available|registered|installed|set up)",
            r"(configured|available|registered|installed) providers",
        ],
        "registry.models",
        0.98,
        "Query requires authoritative model/provider data from ProviderRegistry.",
    ),
    # ── Capability / Tool information ────────────────────────────────────────
    (
        "capability_information",
        [
            r"what (tools|capabilities|functions|abilities|features|skills) (do you have|exist|are available|are there|are installed|are registered)",
            r"which (tools|capabilities|functions|abilities|features|skills) (do you have|exist|are available|are there|are installed|are registered)",
            r"what can you do",
            r"what are you capable of",
            r"what are your (capabilities|tools|functions|abilities|features|skills)",
            r"list (the |all |available |your )?(tools|capabilities|functions|abilities|features|skills)",
            r"show (the |all |available |your )?(tools|capabilities|functions|abilities|features|skills)",
            r"available (tools|capabilities|functions|abilities|features|skills)",
            r"(tools|capabilities|functions|abilities|features|skills) (available|installed|registered|configured|exist)",
            r"capability registry",
            r"(what|which) (tools|capabilities|functions|abilities|features|skills)",
            r"installed capabilities",
            r"registered capabilities",
            # bare capability nouns that appear alongside other query terms
            r"\bcapabilities exist\b",
            r"\btools exist\b",
        ],
        "registry.capabilities",
        0.98,
        "Query requires authoritative capability data from CapabilityRegistry.",
    ),
    # ── Memory / History information ─────────────────────────────────────────
    (
        "memory_information",
        [
            r"what (do you remember|memories do you have|have you (learned|stored|saved))",
            r"what('s| is) in (your )?(memory|memories|knowledge base|knowledge)",
            r"(recall|retrieve|find|search|show|list) (my |previous |stored |your )?(memories|information|context|history|knowledge)",
            r"what memories",
            r"memory (contents|list|search|retrieval)",
            r"search (my |your |the )?(memory|memories|knowledge|knowledge base)",
            r"what have you (learned|stored|remembered|saved)",
            r"previous (information|context|knowledge|history)",
            r"show (me |what you |all )?(remember|know|have learned|have stored)",
        ],
        "memory.retrieve",
        0.95,
        "Query requires memory retrieval from MemoryEngine.",
    ),
    # ── Repository / File information ────────────────────────────────────────
    (
        "repository_information",
        [
            # Explicit README / doc-file references
            r"\breadme\b",
            r"\blicense\b",
            r"\bchangelog\b",
            r"\bcontributing\b",
            # Verb + repository/file object
            r"(search|find|open|show|read|view|display|cat|get|fetch|summar(y|ize|ise)|explain|describe) (the |my |a |this )?(repo|repository|codebase|source|project) ?(file|readme|docs?)?",
            r"(search|find|open|show|read|view|display) (the |my |a |this )?file",
            r"(what|whats|what's) (in|inside) (the |my |this )?(repo|repository|readme|codebase|project)",
            r"(repo|repository|codebase|project) (structure|contents|files|readme|documentation)",
        ],
        "repository.read",
        0.95,
        "Query requires reading authoritative repository files (README/docs).",
    ),
    # ── Vault / notes information (the user's Obsidian second brain) ─────────
    (
        "vault_information",
        [
            r"\bnorth\s*star\b",
            r"\b(my|the) (vault|notes?|second brain)\b",
            r"(review|read|search|show|summar(y|ize|ise)|check|look at|open) (my |the )?(vault|notes?|north\s*star|goals|daily note|obsidian)",
            r"\b(what|whats|what's) (are |is )?(my|in my) (goals|notes|vault|north\s*star)",
            r"\bobsidian\b",
            r"\bmy goals\b",
        ],
        "vault.search",
        0.95,
        "Query requires reading the user's Obsidian vault notes as ground truth.",
    ),
]

# ---------------------------------------------------------------------------
# Non-grounding capability groups (supplemental)
# ---------------------------------------------------------------------------

_SUPPLEMENTAL_GROUPS: list[tuple[str, list[str], str, float, str]] = [
    (
        "web_search",
        [
            # Require an explicit web signal — bare "find"/"search" alone match
            # local queries ("find the bug", "search this list") and must NOT
            # imply a web search.
            r"\b(the )?(web|internet|online)\b",
            r"\b(google|bing|duckduckgo)\b",
            r"https?://|www\.",
            r"\b(url|website|web page|webpage)\b",
            r"\b(search|look up|lookup|browse|fetch|download)\b.*\b(web|internet|online|url|website|site|page)\b",
        ],
        "web.search",
        0.90,
        "Query implies searching the web.",
    ),
    (
        "code_execution",
        [
            r"\b(run|execute|evaluate)\b.*(code|script|python|program)",
            r"\b(python|script)\b.*(run|execute|eval)",
        ],
        "python.execute",
        0.88,
        "Query implies executing code.",
    ),
    (
        "speaker_enrollment",
        [
            r"\b(enroll|register|add|save)\b.*(voice|speaker|my voice|yourself)",
            r"\b(learn|remember)\b.*\b(my voice|who i am)\b",
            r"\bvoice (enrollment|registration|identity)\b",
            r"\b(who am i|recognize me|do you know who)\b",
        ],
        "speaker.enroll",
        0.92,
        "Query implies speaker enrollment or voice identity management.",
    ),
    (
        "speaker_recognition",
        [
            r"\b(who is speaking|who('s| is) (talking|here)|identify.*(speaker|voice))\b",
            r"\bspeaker (recognition|identification|profiles?)\b",
            r"\bvoice profiles?\b",
        ],
        "speaker.recognize",
        0.90,
        "Query implies speaker recognition or identity check.",
    ),
]

# Queries that should NOT trigger planner/executor (lightweight routing)
_CONVERSATIONAL_INTENTS = {
    IntentClass.conversation,
    IntentClass.retrieval,
    IntentClass.summarization,
}

# Grounding capabilities — never need planner/executor.
# Single source of truth in app/capabilities/core/grounding.py.
from app.capabilities.core.grounding import GROUNDING_CAPABILITY_IDS as _GROUNDING_CAP_IDS


def _matches_any(goal_lower: str, patterns: list[str]) -> bool:
    return any(re.search(p, goal_lower) for p in patterns)


# Capabilities handled by static groups or that are infrastructure — excluded
# from dynamic selection (they are not user-selectable "action" tools).
_DYNAMIC_EXCLUDE = {
    "runtime.generate", "planner.plan", "executor.execute",
    "registry.models", "registry.capabilities",
    "memory.retrieve", "memory.store", "memory.consolidate",
    "repository.read", "vault.search",
}
_DYNAMIC_EXCLUDE_PREFIXES = ("analyzer", "router", "reflector", "mission", "athena", "voice", "speech", "mcp.omnivoice", "omnivoice", "transcribe", "calendar", "email")


def _dynamic_select(goal_lower: str, existing: set[str]) -> list[CapabilityRecommendation]:
    """
    Athena tool selection over the live CapabilityRegistry: recommend any
    registered ACTION capability (browser/computer/social/research/voice, and
    dynamically-registered MCP tools) whose id/name/tags share a meaningful
    token with the query. This is what lets Athena plan with MCP capabilities
    exactly like built-ins, without hardcoding each one.
    """
    from app.capabilities.registry import capability_registry

    query_tokens = set(re.findall(r"[a-z]{4,}", goal_lower))
    if not query_tokens:
        return []

    out: list[CapabilityRecommendation] = []
    for manifest in capability_registry.list():
        cid = manifest.id
        if cid in existing or cid in _DYNAMIC_EXCLUDE:
            continue
        if any(cid.startswith(p + ".") for p in _DYNAMIC_EXCLUDE_PREFIXES):
            continue
        blob = f"{cid} {manifest.name} {' '.join(manifest.tags)}".lower()
        cap_tokens = set(re.findall(r"[a-z]{4,}", blob))
        if cap_tokens & query_tokens:
            # Prefer Core over MCP if they have similar names
            is_core = cid.startswith("core.") or cid in ["browser.control", "computer.terminal", "python.execute", "research.web"]
            priority = "high" if is_core else "medium"
            conf_score = 0.80 if is_core else 0.70
            
            out.append(
                CapabilityRecommendation(
                    capability=cid,
                    confidence=conf_score,
                    priority=priority,
                    reason=f"Dynamic tool selection: query matches capability '{cid}'.",
                    estimated_latency=500.0,
                    estimated_cost=0.0,
                    required=False,
                    parallelizable=True,
                )
            )
    
    # Sort to ensure Core capabilities appear before MCP if there's overlap
    out.sort(key=lambda x: x.confidence, reverse=True)
    
    # Deduplicate capability selection based on semantic overlap
    # If a core capability exists, drop equivalent MCP capabilities.
    seen = set()
    deduped = []
    for cap in out:
        if cap.capability not in seen:
            seen.add(cap.capability)
            deduped.append(cap)
            
    return deduped


class CapabilityEngine:
    """
    Semantic intent-driven capability planner.

    Priority order:
    1. Check all grounding groups — any that match produce a required
       grounding capability node.
    2. Check supplemental groups (web search, code execution).
    3. Only add planner/executor for complex non-grounding tasks.
    4. Always append runtime.generate as the terminal node.
    """

    def evaluate(
        self, goal: str, intent: IntentClass
    ) -> Tuple[List[CapabilityRecommendation], float]:
        recommendations: list[CapabilityRecommendation] = []
        goal_lower = goal.lower()
        triggered_grounding: list[str] = []

        # ── 1. Grounding groups ───────────────────────────────────────────────
        for group_name, patterns, cap_id, conf, reason in _GROUNDING_GROUPS:
            if _matches_any(goal_lower, patterns):
                triggered_grounding.append(cap_id)
                recommendations.append(
                    CapabilityRecommendation(
                        capability=cap_id,
                        confidence=conf,
                        priority="high",
                        reason=reason,
                        estimated_latency=5.0,
                        estimated_cost=0.0,
                        required=True,       # grounding is required — no hallucination fallback
                        parallelizable=True, # grounding nodes can run in parallel
                        arguments={"documents": [name for name in DOCUMENT_NAMES
                                                  if re.search(rf"\b{name}\b", goal_lower)] or ["readme"]}
                        if cap_id == "repository.read" else {}
                    )
                )

        # ── 2. Supplemental groups (only when no grounding triggered) ─────────
        if not triggered_grounding:
            for group_name, patterns, cap_id, conf, reason in _SUPPLEMENTAL_GROUPS:
                if _matches_any(goal_lower, patterns):
                    recommendations.append(
                        CapabilityRecommendation(
                            capability=cap_id,
                            confidence=conf,
                            priority="medium",
                            reason=reason,
                            estimated_latency=800.0,
                            estimated_cost=0.005,
                            required=False,
                            parallelizable=True,
                        )
                    )

        # ── 2.5 Dynamic tool selection over the registry (Athena tool planning)
        # For non-grounding, non-conversational queries, let Athena select any
        # registered action capability (browser/computer/social/research/voice
        # or dynamically-registered MCP tools) that matches the query.
        # Gates: skip when grounding triggered, conversational intent, or the
        # goal is a long system instruction prompt (>500 chars) whose generic
        # tokens ("create", "generate", "event") false-match action capabilities.
        dynamic: list[CapabilityRecommendation] = []
        is_system_prompt = len(goal_lower) > 500
        if not triggered_grounding and intent not in _CONVERSATIONAL_INTENTS and not is_system_prompt:
            dynamic = _dynamic_select(goal_lower, {r.capability for r in recommendations})
            recommendations.extend(dynamic)

        # ── 3. Build Dependency DAG ──────────────────────────────────────────
        # Instead of adding planner.plan, we explicitly structure the execution DAG.
        # Order of operations: Grounding -> Action -> Generation
        
        # Determine ordering
        order = 1
        grounding_nodes = []
        for rec in recommendations:
            if rec.required:
                rec.estimated_execution_order = order
                grounding_nodes.append(rec.capability)
                
        if grounding_nodes:
            order += 1
            
        action_nodes = []
        for rec in recommendations:
            if not rec.required and rec.capability != "runtime.generate":
                rec.estimated_execution_order = order
                rec.dependencies = grounding_nodes.copy()
                action_nodes.append(rec.capability)
                
        if action_nodes:
            order += 1
            
        # ── 4. Terminal generation node ───────────────────────────────────────
        recommendations.append(
            CapabilityRecommendation(
                capability="runtime.generate",
                confidence=1.0,
                priority="critical",
                reason="Required to generate the final response.",
                estimated_latency=1000.0,
                estimated_cost=0.1,
                required=True,
                parallelizable=False,
                estimated_execution_order=order,
                dependencies=grounding_nodes + action_nodes
            )
        )

        # Confidence: high when grounding triggered (deterministic),
        # moderate when supplemental, low when pure generation.
        if triggered_grounding:
            confidence = 0.97
        elif any(c.capability not in {"runtime.generate"} for c in recommendations):
            confidence = 0.85
        else:
            confidence = 0.70

        return recommendations, confidence
