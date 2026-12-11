"""Compile the closed scalar subset accepted for approved read-only MCP tools."""

import re

from pydantic import BaseModel, ConfigDict, Field, create_model

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
_TYPES = {"string": str, "integer": int, "number": float, "boolean": bool}


def compile_input_schema(schema: dict) -> type[BaseModel] | None:
    # Do not accept a weaker interpretation of an unsupported server contract.
    if (set(schema) - {"type", "properties", "required", "additionalProperties", "description", "title"}
            or schema.get("type") != "object" or schema.get("additionalProperties") is not False):
        return None
    props = schema.get("properties")
    required = schema.get("required", [])
    if (not isinstance(props, dict) or len(props) > 16 or not isinstance(required, list)
            or any(not isinstance(name, str) for name in required) or set(required) != props.keys()
            or len(required) != len(props)):
        return None
    fields = {}
    for name, spec in props.items():
        if (not _NAME.fullmatch(name) or name.startswith("model_") or hasattr(BaseModel, name)
                or not isinstance(spec, dict) or set(spec) - {"type", "description", "title"}):
            return None
        kind = spec.get("type")
        if not isinstance(kind, str) or kind not in _TYPES:
            return None
        fields[name] = (_TYPES[kind], Field(max_length=4096) if kind == "string" else ...)
    return create_model("MCPInputs", __config__=ConfigDict(strict=True, extra="forbid", allow_inf_nan=False), **fields)
