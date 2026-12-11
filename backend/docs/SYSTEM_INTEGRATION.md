# System Integration

This document outlines the architectural boundaries and integration philosophy for the JARVIS AI Operating System as of Sprint 16.

## Subsystem Philosophy
JARVIS operates as a cohesive AI Operating System rather than a collection of scripts. It follows strict boundaries to ensure robustness and extensibility.

- **Mission**: Owns lifecycle and orchestrates the transition from goal to execution.
- **Athena**: Owns intelligence. Evaluates intent, determines capability scores, and dynamically routes traffic to the optimal model based on constraints.
- **Planner**: Owns planning. Transforms intents into dependency graphs.
- **Executor**: Owns execution. Runs tools and monitors state.
- **Runtime**: Owns capability endpoints. Encapsulates all tools (Core and MCP) behind a uniform registry contract.
- **Reflection**: Owns learning. Generates new behaviors and improves future execution based on history.

## The Nexus
The `CapabilityManager` is the singular nexus through which all capabilities are executed.
Direct bypasses (e.g., executing `runtime.generate` manually in `MissionController`) are strictly forbidden. The system relies on the dependency graph created by Athena and the Planner to orchestrate execution, and uses `CapabilityManager` to execute each node.

## Extensibility
Integrations are driven entirely by standard contracts (`RegistryCapability`, `ToolCall`, `ExecutionResult`). No feature-specific integrations are permitted at the kernel level.
External systems integrate via the **Model Context Protocol (MCP)** which bridges external capabilities seamlessly into the Capability Registry.
