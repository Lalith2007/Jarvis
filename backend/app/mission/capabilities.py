from typing import Any

from app.capabilities.core.arguments import resolve_arguments
from app.execution.control import ExecutionControl
from app.athena.models import AthenaDecision
from app.mission.graph import MissionGraph, MissionNode, NodeStatus, NodeType
from app.capabilities.registry import capability_registry
from app.capabilities.executor import capability_lifecycle
from app.capabilities.core.models import CapabilityContext
from app.security.capability_policy import require_approved_id
from app.security.model_workflow import workflow_authorization
from app.providers.registry import provider_registry
from app.config.settings import settings


class CapabilityManager:
    """
    CapabilityManager acts as the primary facade for executing any
    capability in the system. It constructs the capability context
    and delegates to the CapabilityRegistry & Lifecycle engine.
    """
    
    def __init__(self):
        # Registration of built-ins is now deferred to app startup (e.g., lifespan in main.py)
        # to prevent circular imports during module load time.
        pass

    def reserve_model_workflow(self, graph: MissionGraph, mission_id: str, owner: str | None) -> None:
        runtime_nodes = {node.id: node for node in graph.nodes.values() if node.capability == 'runtime.generate'}
        steps = {node.id: node.model_step for node in graph.nodes.values() if node.model_step is not None}
        if not steps:
            return
        decision = AthenaDecision.model_validate(graph.athena_decision)
        if (decision.policy_rejection or decision.response_style != 'text'
                or [cap.capability for cap in decision.recommended_capabilities] != ['runtime.generate']
                or len(steps) != len(decision.model_workflow)
                or any(step not in decision.model_workflow for step in steps.values())):
            raise PermissionError('Model assignments do not match Athena plan')
        stages = {step.stage: node_id for node_id, step in steps.items()}
        expected_after = {'proposal': (), 'alternative': (), 'review': ('proposal', 'alternative'),
                          'synthesis': ('proposal', 'alternative', 'review')}
        if (not settings.MODEL_WORKFLOW_ENABLED or not settings.NVIDIA_DISCOVERY_ENABLED
                or set(steps) != set(runtime_nodes) or len(steps) != len(stages)
                or stages.keys() != expected_after.keys()
                or len({steps[stages[stage]].model_id for stage in ('proposal', 'alternative', 'review')}) != 3):
            raise PermissionError('Model workflow plan denied')
        reflection = [node for node in graph.nodes.values() if node.id not in runtime_nodes]
        if (len(reflection) != 1 or reflection[0].capability != 'mission.reflect'
                or reflection[0].dependencies != [stages['synthesis']]):
            raise PermissionError('Workflow reflection dependency denied')
        for node_id, step in steps.items():
            node = runtime_nodes[node_id]
            deps = [stages[stage] for stage in expected_after[step.stage]]
            if (node.type != NodeType.LLM or node.metadata.get('athena_decision') != graph.athena_decision
                    or step.after != expected_after[step.stage]
                    or node.payload.get('mission_id') != mission_id or node.payload.get('stream')
                    or node.retry_count or node.dependencies != deps
                    or node.arguments != {'artifacts': [{'$output': dep} for dep in deps]}):
                raise PermissionError('Model step plan denied')
        pins = provider_registry.pin_workflow([step.model_id for step in steps.values()])
        graph._model_budget = workflow_authorization.reserve(owner, mission_id, steps, pins)

    def execute(
        self, node: MissionNode, graph=None, *, control: ExecutionControl | None = None, deadline: float | None = None,
        voice_grant: object | None = None,
    ) -> Any:
        if control is not None:
            control.checkpoint(deadline)
        # Build trusted execution context separately from typed arguments.
        mission_id = node.metadata.get("mission_id") or node.payload.get("mission_id", "")
        execution_id = node.metadata.get("execution_id") or node.payload.get("execution_id", "")
        
        # We place node payload into runtime_state so capabilities have access to what they need
        runtime_state = dict(node.payload)
        # Some legacy capabilities look at context.runtime_state.get("goal") instead of node.payload
        if "goal" not in runtime_state and node.metadata.get("goal"):
             runtime_state["goal"] = node.metadata.get("goal")

        raw_budget = node.metadata.get("budget", {})
        resource_budget = raw_budget if isinstance(raw_budget, dict) else {"latency_budget_ms": raw_budget}

        # Forward the serialised AthenaDecision when the node carries it
        # (currently only runtime.generate nodes embed this).  Downstream
        # capabilities deserialise it to avoid a redundant Athena routing pass.
        raw_decision = node.metadata.get("athena_decision")
        athena_decision_obj = None
        if raw_decision:
            try:
                athena_decision_obj = AthenaDecision.model_validate(raw_decision)
            except Exception:
                pass

        context = CapabilityContext(
            control=control,
            deadline=deadline,
            voice_grant=voice_grant,
            session_id=node.metadata.get("session_id"),
            mission_id=mission_id,
            graph_id=node.metadata.get("graph_id", ""),
            execution_id=execution_id,
            node_id=node.id,
            athena_decision=athena_decision_obj,
            memory_plan=None,
            resource_budget=resource_budget,
            runtime_state=runtime_state,
            approved_resources=[]
        )
        
        require_approved_id(node.capability, context)
        capability = capability_registry.get(node.capability)
        outputs = {
            dep_id: graph.nodes[dep_id].result for dep_id in node.dependencies
            if graph is not None and dep_id in graph.nodes and graph.nodes[dep_id].status == NodeStatus.COMPLETED
        }
        context.arguments = resolve_arguments(node.arguments, outputs)
        legacy_grounding = node.capability == 'runtime.generate' and node.model_step is None
        if graph is not None and not node.arguments and (capability.argument_model is None or legacy_grounding):
            # Reflection and standard Runtime grounding still read results by capability name.
            # Typed joins use only explicit node-ID bindings, never implicit last-writer-wins keys.
            for dep_id, result in outputs.items():
                context.runtime_state.setdefault(graph.nodes[dep_id].capability, result)
        if node.model_step is not None:
            if graph is None or graph._model_budget is None or capability.id != 'runtime.generate':
                raise PermissionError('No live authorization for model step')
            context.model_grant = graph._model_budget.claim(context.session_id, mission_id, node.id, node.model_step)
            context.model_grant_deadline = graph._model_budget.expires_at
            context.model_step = node.model_step

        if node._qualification_probe is not None:
            if (capability.id != 'runtime.generate' or context.session_id is not None or node.dependencies
                    or node.retry_count or node.model_step is not None or node.payload.get('stream')
                    or node.payload.get('goal') != node._qualification_probe.prompt or athena_decision_obj is None
                    or athena_decision_obj.policy_rejection
                    or [r.model_id for r in athena_decision_obj.recommended_models] != [node._qualification_probe.model_id]
                    or not node._qualification_probe.authorized()):
                raise PermissionError('Qualification mission denied')
            context.qualification_probe = node._qualification_probe

        if node._hosted_turn is not None:
            from app.llm.hosted_conversation import BOLT_MODEL

            turn = node._hosted_turn
            if (capability.id != 'runtime.generate' or node.dependencies or node.arguments or node.retry_count
                    or node.model_step is not None or node._qualification_probe is not None
                    or not node.payload.get('stream') or node.payload.get('goal') != turn.text
                    or context.session_id != turn.owner or athena_decision_obj is None
                    or athena_decision_obj.task_type != 'hosted_text' or athena_decision_obj.policy_rejection
                    or [rec.model_id for rec in athena_decision_obj.recommended_models] != [BOLT_MODEL]):
                raise PermissionError('Hosted text plan denied')
            context.hosted_turn = turn
            node._hosted_turn = None  # A mission node cannot reuse an admitted turn.
        elif athena_decision_obj is not None and athena_decision_obj.task_type == 'hosted_text':
            raise PermissionError('Hosted text admission missing')

        # Attach the live graph reference to context for reflection and debugging
        if graph is not None:
            context.runtime_state["_graph_ref"] = graph
        
        # Execute the capability strictly through the lifecycle
        result = capability_lifecycle.execute(capability, context)
        
        if result.success:
            return result.result
        else:
            raise Exception(f"Capability {node.capability} failed: {result.errors}")


capability_manager = CapabilityManager()
