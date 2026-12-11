# Runtime Pipeline

The JARVIS Runtime Pipeline represents the deterministic sequence of execution from user input to completed action.

## Pipeline Flow

1. **User Request**
   - The user inputs a goal or command via the frontend UI.
2. **Hermes**
   - Receives the request.
   - Wraps the request with system context.
   - Forwards to the Mission Controller.
3. **Mission Controller**
   - Creates the `Mission` and `ExecutionContext` objects.
   - Calls `MissionGraphBuilder.build()`.
4. **Athena (via GraphBuilder)**
   - Analyzes the request intent.
   - Selects the optimal model.
   - Identifies required capabilities.
   - Passes data to Planner.
5. **Planner (via GraphBuilder)**
   - Generates a Directed Acyclic Graph (DAG) of capability dependencies.
6. **Graph Execution Manager**
   - Validates the graph structure.
   - Submits independent nodes to the `CapabilityManager` for execution.
   - Resolves dependencies and cascades results.
7. **Capability Manager**
   - Acts as the single execution facade for all tools (Core and MCP).
   - Validates arguments.
   - Triggers the underlying `Executor`.
8. **Runtime (Executor)**
   - Invokes the specific code block or MCP remote server.
   - Gathers results.
9. **Reflection**
   - (Future phase) Analyzes execution results and mutates capability parameters for optimization.
10. **Delivery Layer**
    - The final output propagates back up the graph to the Mission Controller.
    - Final `ToolResult` is delivered to the user via Hermes.

## Invariants
- Execution nodes NEVER call each other directly.
- The `CapabilityManager` must be used to invoke any capability.
- Capability inputs MUST be fully resolved from previous graph nodes before execution begins.
