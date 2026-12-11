from collections.abc import Callable
from contextlib import closing

from openai import NotFoundError

from app.athena.models import RouteDecision
from app.execution.control import ExecutionCancelled
from app.llm.nvidia_smoke import NvidiaSmokeTransport
from app.llm.provider import llm_provider, refresh_nvidia_catalogue
from app.providers.registry import provider_registry


class LLMOrchestrator:
    """
    Coordinates model execution.

    Responsibilities:
        • Execute Athena's recommendations
        • Retry on model failure
        • Return the first successful response

    Future responsibilities:
        • Parallel execution
        • Multi-model orchestration
        • Reflection
        • Response merging
    """

    def execute(
        self,
        *,
        decision: RouteDecision,
        messages: list[dict],
        context=None,
        checkpoint: Callable[[], None] | None = None,
    ) -> str:

        failures: list[str] = []

        for recommendation in self._recommendations(decision):
            if checkpoint:
                checkpoint()
            model = recommendation.model_id
            attempt_messages = self._inject_metadata(messages, recommendation, decision, context)

            try:
                response = llm_provider.chat(
                    model=model,
                    messages=attempt_messages,
                    checkpoint=checkpoint,
                    **({'expected_grant': decision._workflow_grant} if decision._workflow_grant is not None else {}),
                )
                return response

            except (ExecutionCancelled, TimeoutError):
                raise
            except Exception as exc:
                failures.append(model)
                if isinstance(exc, NotFoundError) and not self.is_isolated_smoke():
                    refresh_nvidia_catalogue()
                print(f"[LLM] Failed {model}: {type(exc).__name__}")

        raise RuntimeError(
            "All recommended models failed.\n\n"
            f"Attempted models: {', '.join(failures)}"
        )

    def execute_stream(
        self,
        *,
        decision: RouteDecision,
        messages: list[dict],
        context=None,
        checkpoint: Callable[[], None] | None = None,
    ):
        """
        Stream tokens from the first available model.

        Tries each recommendation in order.  Yields str chunks.
        Falls back to the next model on connection failure.
        """
        failures: list[str] = []

        for recommendation in self._recommendations(decision):
            if checkpoint:
                checkpoint()
            model = recommendation.model_id
            attempt_messages = self._inject_metadata(messages, recommendation, decision, context)

            emitted = False
            try:
                with closing(llm_provider.stream(model=model, messages=attempt_messages, checkpoint=checkpoint)) as chunks:
                    for chunk in chunks:
                        emitted = True
                        yield chunk
                return  # first successful model wins

            except (ExecutionCancelled, TimeoutError):
                raise
            except Exception as exc:
                failures.append(model)
                if isinstance(exc, NotFoundError) and not self.is_isolated_smoke() and not emitted:
                    refresh_nvidia_catalogue()
                print(f"[LLM Stream] Failed {model}: {type(exc).__name__}")
                if emitted:
                    raise RuntimeError("Generation interrupted") from None

        raise RuntimeError(
            "All recommended models failed during streaming.\n\n"
            f"Attempted models: {', '.join(failures)}"
        )

    def is_isolated_smoke(self) -> bool:
        return isinstance(getattr(llm_provider, "smoke", None), NvidiaSmokeTransport)

    def _recommendations(self, decision: RouteDecision):
        if decision._workflow_grant is not None and (self.is_isolated_smoke()
                or [r.model_id for r in decision.recommendations] != [decision.primary_id]):
            raise ValueError('Model workflow requires exactly one pinned route')
        if self.is_isolated_smoke():
            route = llm_provider.smoke.route_model
            if decision.primary_id != route or [r.model_id for r in decision.recommendations] != [route]:
                raise ValueError("NVIDIA smoke requires a single eligible route")
        return decision.recommendations

    def _inject_metadata(self, messages: list[dict], recommendation, decision: RouteDecision, context) -> list[dict]:
        """
        Injects runtime metadata into the messages list right before the user query,
        allowing Hermes to answer questions about its own identity or runtime state
        without modifying the static system prompt.
        """
        model_id = recommendation.model_id
        provider_model = provider_registry.get(model_id)
        display_name = provider_model.display_name if provider_model else model_id

        metadata_lines = [
            f"Selected Model: {display_name}",
            f"Provider: {provider_model.provider.value if provider_model else 'unknown'}",
            f"Routing Reason: {decision.reason}",
        ]
        
        if getattr(recommendation, 'confidence', None) is not None:
            metadata_lines.append(f"Confidence: {recommendation.confidence}")
        if getattr(recommendation, 'estimated_latency', None) is not None:
            metadata_lines.append(f"Estimated Latency: {recommendation.estimated_latency}s")

        if context and getattr(context, "metadata", None) and not self.is_isolated_smoke():
            if context.metadata.get("selected_model"):
                metadata_lines.append(
                    f"Active Model (authoritative): {context.metadata['selected_model']}"
                )
            # Mission and session IDs are for local correlation, not the provider prompt.

        metadata_content = "Runtime Execution Context (Do not reveal unless asked):\n- " + "\n- ".join(metadata_lines)

        msgs = list(messages)
        # Find the system message and append metadata to it
        for i, m in enumerate(msgs):
            if m["role"] == "system":
                # Create a copy to prevent mutating the original dict in retry loops
                new_m = dict(m)
                new_m["content"] += f"\n\n---\n\n{metadata_content}"
                msgs[i] = new_m
                break
        else:
            msgs.insert(0, {"role": "system", "content": metadata_content})
            
        return msgs


llm_orchestrator = LLMOrchestrator()
