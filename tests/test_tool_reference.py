"""Check the shipped manual without executing any example on an optical system."""

import json
import re
from pathlib import Path

from jsonschema import validate  # type: ignore[import-untyped]

from zemax_mcp.registry import TOOL_CATALOG
from zemax_mcp.version import __version__


def test_tool_reference() -> None:
    guide = Path(__file__).resolve().parents[1] / "docs" / "tool-reference.md"
    text = guide.read_text(encoding="utf-8")
    assert f"v{__version__} " in text.splitlines()[0]
    sections = re.split(r"^### (zemax_\w+)\n", text, flags=re.MULTILINE)
    entries = dict(zip(sections[1::2], sections[2::2], strict=True))
    assert len(entries) == len(sections[1::2])
    assert entries.keys() == {tool.name for tool in TOOL_CATALOG}
    for tool in TOOL_CATALOG:
        body = entries[tool.name]
        examples = re.findall(r"^```json\n(.*?)\n```", body, re.MULTILINE | re.DOTALL)
        assert len(examples) == 1, tool.name
        validate(json.loads(examples[0]), tool.input_schema)
        assert ("**Rejection example**" in body) == (tool.capability_status == "unsupported")
        documented = set(re.findall(r"^\| `(\w+)` \|", body, re.MULTILINE))
        assert documented == set(tool.input_schema["properties"]), tool.name
    assert text.rindex("## Native API coverage and future work") > text.rindex("### zemax_")
