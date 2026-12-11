import time
import uuid
from typing import TYPE_CHECKING, List

from app.agents.hermes.models import PromptContext
from app.athena.engines.orchestrator import athena
from app.mission.graph import MissionGraph, MissionNode, NodeType
from app.capabilities.core.arguments import translate_references
from app.mission.models import Mission
from app.athena.models import AthenaDecision
from app.utils.voice_trace import VoiceTrace

if TYPE_CHECKING:
    from app.llm.hosted_text import HostedTextTurn


class MissionGraphBuilder:
    """
    Constructs the Mission Execution Graph dynamically from a given Mission,
    driven strictly by the AthenaDecision.
    """
    
    def build(self, mission: Mission, *, hosted_turn: 'HostedTextTurn | None' = None) -> MissionGraph:
        graph_id = mission.graph_id or str(uuid.uuid4())
        
        # Shared configuration
        base_payload = {
            "mission_id": mission.mission_id,
            "execution_id": mission.execution_id,
            "goal": mission.goal,
            "stream": mission.metadata.get("stream", False),
        }
        
        # 1. Invoke Athena Orcherstrator for Strategic Planning
        context = PromptContext(
            mission_id=mission.mission_id,
            goal=mission.goal,
            system_prompt="You are Athena Intelligence Engine.",
            user_query=mission.goal,
            metadata={"mission_type": mission.metadata.get("mission_type"), "transport": mission.metadata.get("transport"),
                      "session_id": mission.session_id},
        )
        probe = mission._qualification_probe
        if hosted_turn is not None:
            decision = athena.analyze(context, hosted_text=True)
        elif mission.metadata.get('mission_type') == 'wake_greeting':
            scope = {'session_id': mission.session_id, 'mission_id': mission.id}
            started = time.monotonic()
            VoiceTrace.log('Athena', 'started', **scope)
            try:
                decision = athena.analyze(context)
            except Exception as exc:
                VoiceTrace.log('Athena', 'failed', latency_ms=(time.monotonic() - started) * 1000, error=exc, **scope)
                raise
            VoiceTrace.log('Athena', 'success', latency_ms=(time.monotonic() - started) * 1000, **scope)
        else:
            decision: AthenaDecision = (athena.analyze(context) if probe is None
                                        else athena.plan_qualification(context, probe))

        # System missions (wake greeting, etc.) opt out of memory
        if probe is not None or not mission.metadata.get("persist_memory", True) or decision.model_workflow:
            decision.requires_memory = False
            decision.memory_plan.retrieval_required = False
            decision.memory_plan.write_required = False
            decision.requires_reflection = bool(decision.model_workflow)
        
        nodes = {}
        node_counter = 1
        
        def create_node(capability: str, node_type: NodeType, deps: List[str], metadata: dict = None) -> MissionNode:
            nonlocal node_counter
            node_id = f"node_{graph_id}_{node_counter}"
            node_counter += 1
            node = MissionNode(
                id=node_id,
                type=node_type,
                capability=capability,
                payload=base_payload.copy(),
                dependencies=deps,
                metadata=metadata or {}
            )
            nodes[node_id] = node
            return node
            
        # Ensure deterministic construction mapping
        cap_to_node_id = {}
        decision_dict = decision.model_dump()
        
        # 3. Memory Retrieval Node
        if decision.requires_memory and decision.memory_plan.retrieval_required:
            mem_node = create_node("memory.retrieve", NodeType.MEMORY, [])
            cap_to_node_id["memory.retrieve"] = mem_node.id
        
        # Allocate IDs first so dependency binding does not depend on Athena's list order.
        planned_dependencies: dict[str, list[str]] = {}
        for cap in decision.recommended_capabilities:
            # Skip duplicate memory.retrieve if added by the plan logic above
            if cap.capability == "memory.retrieve" and "memory.retrieve" in cap_to_node_id:
                continue
                
            node_type = NodeType.TOOL
            node_metadata: dict = {"budget": decision.latency_budget_ms}
            
            if cap.capability == "runtime.generate":
                node_metadata["athena_decision"] = decision_dict
                
            if cap.capability in cap_to_node_id:
                raise ValueError("Athena plan has duplicate capabilities")
            node = create_node(capability=cap.capability, node_type=node_type, deps=[], metadata=node_metadata)
            node.arguments = cap.arguments
            node._qualification_probe = probe
            if cap.capability == 'runtime.generate':
                node._hosted_turn = hosted_turn
            cap_to_node_id[cap.capability] = node.id
            planned_dependencies[node.id] = cap.dependencies

        for node_id, deps in planned_dependencies.items():
            if any(dep not in cap_to_node_id for dep in deps):
                raise ValueError("Athena plan has a missing dependency")
            nodes[node_id].dependencies = [cap_to_node_id[dep] for dep in deps]
            nodes[node_id].arguments = translate_references(nodes[node_id].arguments, cap_to_node_id)
            
        # 4b. Ensure memory.retrieve is a dependency of runtime.generate so it
        # never becomes an orphan leaf that the engine picks as the final result.
        if "memory.retrieve" in cap_to_node_id and "runtime.generate" in cap_to_node_id:
            gen_node = nodes[cap_to_node_id["runtime.generate"]]
            mem_id = cap_to_node_id["memory.retrieve"]
            if mem_id not in gen_node.dependencies:
                gen_node.dependencies.append(mem_id)

        if decision.model_workflow:
            synthesis = nodes[cap_to_node_id['runtime.generate']]
            stage_nodes = {}
            for step in decision.model_workflow:
                node = synthesis if step.stage == 'synthesis' else create_node(
                    'runtime.generate', NodeType.LLM, [], {'athena_decision': decision_dict})
                node.type = NodeType.LLM
                node.model_step = step
                node.payload['stream'] = False  # Complete all model work before delivery/reflection.
                node.dependencies.extend(stage_nodes[stage].id for stage in step.after)
                node.arguments = {'artifacts': [{'$output': stage_nodes[stage].id} for stage in step.after]}
                stage_nodes[step.stage] = node
            base_payload['stream'] = False

        # 5. Add Reflection Node
        if decision.requires_reflection and not base_payload["stream"]:
            if "runtime.generate" not in cap_to_node_id:
                raise ValueError("Reflection requires a runtime.generate dependency")
            reflect_node = create_node("mission.reflect", NodeType.AGGREGATOR, [cap_to_node_id["runtime.generate"]])
            cap_to_node_id["mission.reflect"] = reflect_node.id

        graph = MissionGraph(graph_id=graph_id, nodes=nodes)
        graph.athena_decision = decision_dict
        return graph

mission_graph_builder = MissionGraphBuilder()
