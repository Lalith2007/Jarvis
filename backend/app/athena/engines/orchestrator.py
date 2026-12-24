import re

from app.agents.hermes.models import PromptContext
from app.athena.models import (AthenaDecision, CapabilityRecommendation, IntentClass,
                               ComplexityClass, ExecutionStrategy, ModelRecommendation)
from app.athena.engines.intent import IntentEngine
from app.athena.engines.complexity import ComplexityEngine
from app.athena.engines.capability import CapabilityEngine
from app.athena.engines.memory import MemoryEngine
from app.athena.engines.risk import RiskEngine
from app.athena.engines.ranking import ModelRankingEngine
from app.athena.engines.policy import PolicyEngine
from app.athena.workflow import ModelStep
from app.capabilities.builtin.repository_cap import DOCUMENT_NAMES
from app.config.settings import settings
from app.providers.qualification import QualificationProbe
from app.providers.registry import provider_registry
from app.security.model_workflow import workflow_authorization


class AthenaOrchestrator:
    """
    Deterministic-first Chief Intelligence Layer for JARVIS.
    """

    def __init__(self):
        self.intent_engine = IntentEngine()
        self.complexity_engine = ComplexityEngine()
        self.capability_engine = CapabilityEngine()
        self.memory_engine = MemoryEngine()
        self.risk_engine = RiskEngine()
        self.ranking_engine = ModelRankingEngine()
        self.policy_engine = PolicyEngine()

    def plan_qualification(self, context: PromptContext, probe: QualificationProbe) -> AthenaDecision:
        """An operator probe selects one candidate to test, not an eligible chat route."""
        if context.user_query != probe.prompt:
            raise ValueError('Qualification prompt denied')
        decision = self.analyze(context)
        if (decision.policy_rejection or [cap.capability for cap in decision.recommended_capabilities] != ['runtime.generate']
                or decision.recommended_capabilities[0].arguments or decision.recommended_capabilities[0].dependencies):
            raise PermissionError('Qualification plan denied')
        decision.recommended_models = [ModelRecommendation(model=probe.model_id, score=1.0,
                                                           reason='Owner-approved synthetic qualification only.')]
        decision.decision_trace.append('One exact model assigned for synthetic qualification; no fallback.')
        return decision

    def analyze(self, context: PromptContext, *, hosted_text: bool = False) -> AthenaDecision:
        # Wake prompt instructions are system context, not user intent or tool requests.
        is_wake = context.metadata.get("mission_type") == "wake_greeting"
        goal = "Respond to a wake event" if is_wake else context.user_query
        response_style = 'spoken' if is_wake or context.metadata.get('transport') == 'voice' else 'text'
        trace = []
        
        # 1. Intent Classification
        intent, intent_conf = self.intent_engine.evaluate(goal)
        trace.append(f"Intent classified: {intent.value} (conf: {intent_conf:.2f})")
        
        # 2. Complexity Estimation
        complexity, comp_conf = self.complexity_engine.evaluate(goal)
        trace.append(f"Complexity estimated: {complexity.value} (conf: {comp_conf:.2f})")
        
        # 3. Capability Selection
        capabilities, cap_conf = self.capability_engine.evaluate(goal, intent)
        trace.append(f"Capabilities selected: {len(capabilities)} recommendations (conf: {cap_conf:.2f})")
        
        # 4. Memory Planning
        memory_plan, mem_conf = self.memory_engine.evaluate(goal, intent)
        trace.append(f"Memory planned: {memory_plan.strategy.value} (conf: {mem_conf:.2f})")
        
        # 5. Risk Analysis
        risk, risk_conf = self.risk_engine.evaluate(goal, intent, complexity)
        trace.append(f"Risk analyzed: {risk} (conf: {risk_conf:.2f})")
        
        # 6. Model Ranking
        models, model_conf = self.ranking_engine.evaluate(intent, complexity, risk,
                                                          input_estimate=512 + len(goal.encode("utf-8")))
        if models:
            trace.append(f"Models ranked: {models[0].model} primary (conf: {model_conf:.2f})")
        else:
            trace.append("No eligible generation model.")
        
        # Overall deterministic confidence is the lowest of the stages
        overall_confidence = min(intent_conf, comp_conf, cap_conf, mem_conf, risk_conf, model_conf)
        
        # Budgets
        token_budget = 4000 if complexity in [ComplexityClass.trivial, ComplexityClass.low] else 16000
        latency_budget_ms = 5000.0 if complexity == ComplexityClass.expert else 2000.0
        cost_budget = 0.05
        max_parallelism = 4
        
        # 7. Policy Evaluation
        approved, reason = self.policy_engine.evaluate(risk, capabilities, token_budget)
        trace.append(f"Policy evaluated: {approved} - {reason}")
        policy_rejection = None
        if not approved:
            # If policy rejects, we wipe capabilities to block execution graph,
            # except we must keep runtime.generate so it can report the rejection.
            capabilities = [c for c in capabilities if c.capability == "runtime.generate"]
            policy_rejection = (
                f"This request was blocked by policy ({reason}). "
                "I will not proceed with ungrounded generation."
            )
            
        # 8. Execution Strategy. Initially restricted to text-only, ungrounded analytical requests.
        model_workflow = []
        if (not hosted_text and approved and settings.MODEL_WORKFLOW_ENABLED and settings.NVIDIA_DISCOVERY_ENABLED
                and response_style == 'text' and intent in (IntentClass.analysis, IntentClass.planning)
                and complexity in (ComplexityClass.high, ComplexityClass.expert)
                and [cap.capability for cap in capabilities] == ['runtime.generate']
                and not capabilities[0].dependencies and not capabilities[0].arguments):
            allowed = workflow_authorization.eligible(context.metadata.get('session_id'))
            qualified = {model.id for model in provider_registry.qualified()}
            picks = list(dict.fromkeys(rec.model_id for rec in models if rec.model_id in allowed & qualified))
            if len(picks) >= 3:
                first, second, reviewer = picks[:3]
                model_workflow = [ModelStep(stage='proposal', model_id=first),
                                  ModelStep(stage='alternative', model_id=second),
                                  ModelStep(stage='review', model_id=reviewer, after=('proposal', 'alternative')),
                                  ModelStep(stage='synthesis', model_id=first, after=('proposal', 'alternative', 'review'))]
                trace.append('Selected independent proposals, review and synthesis.')
        strategy = ExecutionStrategy.sequential
        if model_workflow or any(cap.parallelizable for cap in capabilities):
            strategy = ExecutionStrategy.parallel
        trace.append(f"Execution strategy selected: {strategy.value}")
        
        # 9. LLM Fallback (Optional)
        if overall_confidence < settings.ATHENA_CONFIDENCE_THRESHOLD:
            trace.append(f"Confidence {overall_confidence:.2f} < threshold {settings.ATHENA_CONFIDENCE_THRESHOLD}. No model-based planning fallback executed.")
            
        decision = AthenaDecision(
            intent=intent,
            task_type="heuristic",
            complexity=complexity,
            estimated_cost=0.0,
            estimated_latency=150.0,
            confidence=overall_confidence,
            memory_plan=memory_plan,
            execution_strategy=strategy,
            recommended_capabilities=capabilities,
            recommended_models=models,
            model_workflow=model_workflow,
            requires_parallel_execution=(strategy == ExecutionStrategy.parallel),
            requires_reflection=memory_plan.reflection_required or bool(model_workflow),
            requires_memory=memory_plan.retrieval_required or memory_plan.write_required,
            requires_tools=len(capabilities) > 0,
            risk_level=risk,
            reasoning_summary="Deterministic planning; see confidence and policy trace.",
            response_style=response_style,
            policy_rejection=policy_rejection,
            token_budget=token_budget,
            latency_budget_ms=latency_budget_ms,
            cost_budget=cost_budget,
            maximum_parallelism=max_parallelism,
            decision_trace=trace
        )
        
        local_command = re.match(r'(read|search) repository(?:\s|$)', goal.strip(), re.IGNORECASE)
        if local_command and not hosted_text and not is_wake and response_style == 'text' and approved:
            names = '|'.join(DOCUMENT_NAMES)
            reading = local_command[1].lower() == 'read'
            command = re.fullmatch(rf'read repository ({names})' if reading else
                                   rf'search repository ({names})(?: and ({names}))? for ([^\r\n]{{1,80}})',
                                   goal.strip(), re.IGNORECASE)
            # Malformed local commands stop at argument validation, not at a provider fallback.
            arguments = {'documents': [command[1].lower()]} if command else {}
            if command and not reading:
                if command[2]:
                    arguments['documents'].append(command[2].lower())
                arguments['search'] = command[3].strip()
            decision.task_type = 'repository_display'
            decision.recommended_capabilities = [CapabilityRecommendation(
                capability='repository.read', confidence=1.0, priority='high',
                reason='Explicit read or search of a named repository document.', estimated_latency=5.0,
                estimated_cost=0.0, required=True, parallelizable=False, arguments=arguments)]
            decision.recommended_models = []
            decision.execution_strategy = ExecutionStrategy.sequential
            decision.requires_parallel_execution = False
            decision.requires_reflection = decision.requires_memory = False
            decision.memory_plan.retrieval_required = decision.memory_plan.write_required = False
            decision.memory_plan.reflection_required = False
            decision.requires_tools = True
            decision.decision_trace.append('Explicit repository read: no generation or conversation retrieval.')
        if hosted_text:
            from app.llm.hosted_conversation import BOLT_MODEL

            permitted = (approved and response_style == 'text' and not is_wake and not local_command
                         and intent in (IntentClass.conversation, IntentClass.unknown)
                         and complexity in (ComplexityClass.trivial, ComplexityClass.low)
                         and [cap.capability for cap in capabilities] == ['runtime.generate']
                         and not capabilities[0].dependencies and not capabilities[0].arguments)
            decision.task_type = 'hosted_text'
            decision.recommended_models = ([ModelRecommendation(model=BOLT_MODEL, score=1.0,
                                           reason='Exact routine text route; broker authorization required.')]
                                           if permitted else [])
            decision.policy_rejection = None  # An out-of-scope mission stops before graph execution.
            decision.requires_memory = False
            decision.memory_plan.retrieval_required = False
            decision.memory_plan.write_required = False
            decision.requires_reflection = permitted
            trace.append('Hosted routine text plan admitted.' if permitted else 'Outside hosted routine text scope.')
            decision.decision_trace = trace

        from app.platform.publisher import EventPublisher
        EventPublisher.publish(
            subsystem="athena",
            event_type="AthenaDecision",
            payload={"decision": decision.model_dump() if hasattr(decision, "model_dump") else {}}
        )

        return decision

athena = AthenaOrchestrator()
