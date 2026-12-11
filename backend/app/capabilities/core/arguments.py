from collections.abc import Callable, Collection
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ArgumentError(ValueError):
    """Invalid capability input; retrying the same payload cannot fix it."""


class OutputReference(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    source: str = Field(alias="$output")
    path: list[str | int] = Field(default_factory=list, max_length=16)


def _map_references(value: Any, bind: Callable[[OutputReference], Any]) -> Any:
    if isinstance(value, dict):
        if "$output" in value:
            try:
                reference = OutputReference.model_validate(value)
            except ValidationError:
                raise ArgumentError("Malformed capability output reference") from None
            return bind(reference)
        return {key: _map_references(item, bind) for key, item in value.items()}
    if isinstance(value, list):
        return [_map_references(item, bind) for item in value]
    return value


def translate_references(arguments: dict[str, Any], node_ids: dict[str, str]) -> dict[str, Any]:
    def translate(ref: OutputReference) -> dict[str, Any]:
        if ref.source not in node_ids:
            raise ArgumentError("Capability output reference has a missing dependency")
        return {"$output": node_ids[ref.source], "path": ref.path}

    return {key: _map_references(value, translate) for key, value in arguments.items()}


def validate_references(arguments: dict[str, Any], dependencies: Collection[str]) -> None:
    def check(ref: OutputReference) -> None:
        if ref.source not in dependencies:
            raise ArgumentError("Capability output reference must name a declared dependency")

    for value in arguments.values():
        _map_references(value, check)


def resolve_arguments(arguments: dict[str, Any], outputs: dict[str, Any]) -> dict[str, Any]:
    def resolve(ref: OutputReference) -> Any:
        try:
            value = outputs[ref.source]
            for key in ref.path:
                if isinstance(key, int) and isinstance(value, list) and key >= 0:
                    value = value[key]
                elif isinstance(key, str) and isinstance(value, dict):
                    value = value[key]
                else:
                    raise KeyError
            return value
        except (KeyError, IndexError):
            raise ArgumentError("Capability output reference did not resolve") from None

    return {key: _map_references(value, resolve) for key, value in arguments.items()}


def validate_arguments(values: dict[str, Any], model: type[BaseModel]) -> dict[str, Any]:
    try:
        return model.model_validate(values, strict=True).model_dump(mode="json")
    except ValidationError as exc:
        # Field names and Pydantic error codes are useful; raw inputs are not safe diagnostics.
        errors = [f"{error['loc'][0]}: {error['type']}" if error['loc'] and error['loc'][0] in model.model_fields
                  else error['type'] for error in exc.errors(include_input=False)]
        raise ArgumentError(f"Invalid capability arguments ({', '.join(errors)})") from None
