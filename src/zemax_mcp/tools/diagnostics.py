"""MCP errors carry the same safe diagnostic in text and structuredContent."""

from __future__ import annotations

import logging
import math
import uuid
from typing import Any

from jsonschema import Draft202012Validator  # type: ignore[import-untyped]
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, InputRequiredResult, TextContent

from ..diagnostic_errors import explain
from ..registry import TOOL_CATALOG

_SPECS = {s.name: s for s in TOOL_CATALOG}
_VALIDATORS = {s.name: Draft202012Validator(s.input_schema) for s in TOOL_CATALOG}
_LOG = logging.getLogger(__name__)


def _issue(name: str, stage: str, code: str, message: str, hint: str) -> CallToolResult:
    ref = uuid.uuid4().hex[:12]
    error = dict(tool=name, stage=stage, code=code, message=message, hint=hint, reference=ref)
    _LOG.warning("zemax failure %s %s %s %s", ref, name, stage, code)
    text = f"[{code}] {name} ({stage}): {message} Next: {hint} Ref: {ref}"
    return CallToolResult(
        is_error=True,
        structured_content={"error": error},
        content=[TextContent(type="text", text=text)],
    )


def _check(name: str, arguments: dict[str, Any]) -> CallToolResult | None:
    # The dynamic SDK signature alone would coerce strings/bools and drop extra
    # arguments. Enforce the existing published schema *before* any side effects.
    err = next(_VALIDATORS[name].iter_errors(arguments), None)
    if err is not None:
        # Use schema-sourced field names only, never an unrecognized object key.
        path = list(err.absolute_path)
        root = path[0] if path else None
        prop = root if root in _SPECS[name].input_schema["properties"] else "arguments"
        if len(path) > 1 and isinstance(path[1], int):
            prop = f"{prop}[{path[1]}]"
        key = err.validator
        expected = err.validator_value
        if key == "required":
            missing = [k for k in expected if k not in err.instance]
            reason = "missing required: " + ", ".join(missing[:8])
        elif key == "additionalProperties":
            reason = "unexpected property; check case-sensitive camelCase names"
        elif key in {
            "maximum",
            "minimum",
            "exclusiveMaximum",
            "exclusiveMinimum",
            "enum",
            "type",
            "maxItems",
            "minItems",
            "maxLength",
            "minLength",
            "uniqueItems",
        }:
            reason = f"expected {key} {expected}"[:260]
        else:
            reason = f"does not meet the {key} constraint"
        return _issue(
            name,
            "validation",
            "INVALID_ARGUMENT",
            f"{prop}: {reason}",
            "Check the published input schema and retry with corrected arguments.",
        )
    stack: list[Any] = [arguments]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)
        elif isinstance(v, float) and not math.isfinite(v):
            return _issue(
                name,
                "validation",
                "INVALID_ARGUMENT",
                "Non-finite number.",
                "Use finite JSON numbers.",
            )
    return None


class DiagnosticServer(MCPServer[Any]):
    """Keep the SDK success contract; translate execution failures once per call."""

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Any = None
    ) -> CallToolResult | InputRequiredResult:
        if name not in _SPECS:
            return _issue(
                "unknown",
                "lookup",
                "UNKNOWN_TOOL",
                "Tool not registered.",
                "Refresh tools/list and use a published name.",
            )
        problem = _check(name, arguments)
        if problem is not None:
            return problem
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            # MCP v2 wraps backend exceptions, even expected optical preconditions.
            cause = exc.__cause__ or exc
            return _issue(name, "execution", *explain(cause, _SPECS[name].dispatch_operation))
