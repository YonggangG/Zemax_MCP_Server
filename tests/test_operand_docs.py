from __future__ import annotations

import json
from collections.abc import Callable
from enum import Enum
from types import SimpleNamespace
from typing import Any

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems import operand_docs

Operations = dict[str, Callable[..., Any]]


def _handlers(enum: Any) -> Operations:
    mfe = SimpleNamespace(MeritOperandType=enum)
    api = SimpleNamespace(Editors=SimpleNamespace(MFE=mfe))
    # The required system deliberately has no editor: these handlers only query metadata.
    return operand_docs.build_operation_map(object, lambda: api)


@pytest.fixture
def ops() -> Operations:
    return _handlers(
        Enum(
            "MeritOperandType",
            "ZPLM EFFL EFLX OPDX OPDM OPDC RSCE RSCH RSRE RSRH MTFT MTFA MTFS GMTT "
            "CTVA CTGT CTLT ETVA REAX REAY RWCE P1VA",
        )
    )


def test_help_uses_installed_names_and_returns_independent_snapshots(ops: Operations) -> None:
    help_for = ops["operand_help"]
    result = help_for(operand_type=" effl ")
    assert result["operand_type"] == "EFFL"
    assert result["documentation"] == "curated"
    assert "effective focal length" in result["description"]
    assert "wavelength" in result["parameters"]["int2"]
    assert result["example"] == {"operandType": "EFFL", "int2": 1, "target": 50.0}
    assert result["related_operands"] == ["EFLX"]
    json.dumps(result, allow_nan=False)
    result["parameters"].clear()
    result["example"].clear()
    assert help_for("EFFL")["parameters"]["int2"]
    assert help_for("EFFL")["example"]["int2"] == 1
    # Even a curated operand must be present in this version of the API.
    with pytest.raises(BackendError, match="EFLY"):
        help_for("EFLY")


def test_mnemonic_only_is_not_fabricated(ops: Operations) -> None:
    result = ops["operand_help"]("p1va")
    assert result["documentation"] == "mnemonic_only"
    assert result["description"] is result["example"] is None
    assert result["parameters"] == {}
    assert result["related_operands"] == []
    assert ops["search_operands"]("P1", category="other")["results"][0]["operand_type"] == "P1VA"


@pytest.mark.parametrize(
    ("name", "text", "parameter", "label"),
    [
        ("OPDC", "chief ray", "data3", "Px"),
        ("OPDM", "pupil mean", "data4", "Py"),
        ("OPDX", "tilt removed", "int2", "Wave"),
        ("CTVA", "Center thickness", "int1", "Surf"),
        ("RSCE", "centroid", "data1", "Hx"),
        ("RSCH", "chief ray", "int1", "Ring"),
        ("RSRE", "centroid", "int1", "Samp"),
        ("MTFT", "tangential", "data1", "Field"),
        ("MTFS", "sagittal", "data2", "Freq"),
    ],
)
def test_curated_families(
    ops: Operations, name: str, text: str, parameter: str, label: str
) -> None:
    result = ops["operand_help"](name)
    assert text in result["description"]
    assert label in result["parameters"][parameter]
    assert parameter in result["example"]
    assert result["related_operands"] and name not in result["related_operands"]


def test_search_filters_ranking_and_limits(ops: Operations) -> None:
    search = ops["search_operands"]
    result = search(query=" FOCAL LENGTH ", category="First-Order", max_results=1)
    assert result["category"] == "first_order"
    assert result["count"] == 1 and result["total_matches"] == 2 and result["truncated"]
    assert result["results"][0]["operand_type"] == "EFFL"
    assert search("*")["count"] == 20
    assert search("spot", category="mtf")["results"] == []
    assert search("THIC")["total_matches"] == 4
    assert search("MTF", category="MTF")["results"][0]["operand_type"] == "MTFA"
    result = search("opd*", category="Wavefront")
    assert [entry["operand_type"] for entry in result["results"]] == ["OPDC", "OPDM", "OPDX"]
    assert not result["truncated"]
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("limit", [True, False, 0, -1, 101, 1.0, "2", None])
def test_invalid_limit(ops: Operations, limit: Any) -> None:
    with pytest.raises(BackendError, match="max_results"):
        ops["search_operands"]("a", max_results=limit)


@pytest.mark.parametrize(
    ("operation", "arguments", "message"),
    [
        ("operand_help", {"operand_type": " "}, "operand_type"),
        ("operand_help", {"operand_type": "THIC"}, "CTVA"),
        ("operand_help", {"operand_type": "Parse"}, "unknown"),
        ("search_operands", {"query": " "}, "query"),
        ("search_operands", {"query": 1}, "query"),
        ("search_operands", {"query": "a", "category": ""}, "category"),
        ("search_operands", {"query": "a", "category": "bogus"}, "category"),
    ],
)
def test_invalid_input(
    ops: Operations, operation: str, arguments: dict[str, Any], message: str
) -> None:
    with pytest.raises(BackendError, match=message) as error:
        ops[operation](**arguments)
    assert error.value.operation == operation


def test_clr_reflection_uses_clr_type_not_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    enum = SimpleNamespace(GetNames=object(), FAKE=1, Parse=object())
    clr_type = object()

    def get_names(value: object) -> list[str]:
        assert value is clr_type
        return ["EFFL", "ZPLM"]

    modules = {
        "clr": SimpleNamespace(GetClrType=lambda value: clr_type if value is enum else None),
        "System": SimpleNamespace(Enum=SimpleNamespace(GetNames=get_names)),
    }
    monkeypatch.setattr(operand_docs, "import_module", modules.__getitem__)
    result = _handlers(enum)["search_operands"]("*")
    assert [entry["operand_type"] for entry in result["results"]] == ["EFFL", "ZPLM"]


def test_missing_enum_and_namespace_fallback() -> None:
    ops = operand_docs.build_operation_map(object, object)
    with pytest.raises(BackendError, match="MeritOperandType"):
        ops["operand_help"]("EFFL")
    with pytest.raises(BackendError, match="no operand names"):
        _handlers({})["search_operands"]("*")
    enum = SimpleNamespace(EFFL=0, P2VA=1, ToString=object(), value__=0)
    assert _handlers(enum)["search_operands"]("*")["total_matches"] == 2
