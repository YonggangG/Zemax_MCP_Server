"""Read-only merit operand lookup. The installed enum determines availability."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.enums import enum_names
from zemax_mcp.zos.subsystems.mce_mfe import _enum_namespace


@dataclass(frozen=True)
class _Doc:
    category: str
    description: str
    parameters: Mapping[str, str]
    example: Mapping[str, float]
    related: tuple[str, ...]


_WAVE = "Wave: one-based wavelength number"
_POLY = f"{_WAVE}, or 0 for polychromatic"
_FIELD = {"data1": "Hx: normalized field X", "data2": "Hy: normalized field Y"}
_RAY = {
    "int2": _WAVE,
    **_FIELD,
    "data3": "Px: normalized pupil X",
    "data4": "Py: normalized pupil Y",
}
_SAMPLE = {"int2": 1, "data1": 0.0, "data2": 0.0, "data3": 0.0, "data4": 0.7}


def _documentation() -> dict[str, _Doc]:
    docs = {
        "EFFL": _Doc(
            "first_order",
            "Paraxial effective focal length of the system in lens units.",
            {"int2": _WAVE},
            {"int2": 1, "target": 50.0},
            ("EFLA", "EFLX", "EFLY"),
        ),
        "EFLA": _Doc(
            "first_order",
            "Effective focal length in air for a surface and its following surface.",
            {"int1": "Surf: first surface number", "int2": _WAVE},
            {"int1": 1, "int2": 1, "target": 50.0},
            ("EFFL", "EFLX", "EFLY"),
        ),
    }
    for axis in ("X", "Y"):
        docs[f"EFL{axis}"] = _Doc(
            "first_order",
            f"Effective focal length of a surface group in its local {axis} plane at the "
            "primary wavelength.",
            {"int1": "Surf1: first surface number", "int2": "Surf2: last surface number"},
            {"int1": 1, "int2": 2, "target": 50.0},
            ("EFFL", "EFLA", "EFLX", "EFLY"),
        )
        docs[f"REA{axis}"] = _Doc(
            "ray_trace",
            f"Local {axis} coordinate of a real ray at a surface, in lens units.",
            {"int1": "Surf: surface number", **_RAY},
            {"int1": 1, **_SAMPLE},
            ("REAX", "REAY", "REAR"),
        )
    for name, description in {
        "CTVA": "Center thickness following a surface (the THIC setting in the MCE).",
        "CTGT": "Penalize center thickness below the target minimum.",
        "CTLT": "Penalize center thickness above the target maximum.",
        "ETVA": "Edge thickness following a surface.",
        "ETGT": "Penalize edge thickness below the target minimum.",
        "ETLT": "Penalize edge thickness above the target maximum.",
    }.items():
        docs[name] = _Doc(
            "thickness",
            description,
            {"int1": "Surf: surface number", "target": "Thickness in lens units"},
            {"int1": 1, "target": 2.0},
            ("CTVA", "CTGT", "CTLT", "ETVA", "ETGT", "ETLT"),
        )
    for name, reference in {
        "OPDC": "relative to the chief ray",
        "OPDM": "relative to the pupil mean",
        "OPDX": "with the pupil mean and tilt removed",
    }.items():
        description = f"Optical path difference (OPD) in waves {reference}."
        if name != "OPDC":
            description += (
                " Group multiple pupil samples by field and wavelength; do not use alone."
            )
        docs[name] = _Doc("wavefront", description, _RAY, _SAMPLE, ("OPDC", "OPDM", "OPDX"))
    for prefix, category, quantity in (
        ("RS", "spot", "RMS spot radius in lens units"),
        ("RW", "wavefront", "RMS wavefront error in waves"),
    ):
        family = tuple(prefix + suffix for suffix in ("CE", "CH", "RE", "RH"))
        for name in family:
            reference = "centroid" if name.endswith("E") else "chief ray"
            gaussian = name[2] == "C"
            method = "Gaussian quadrature" if gaussian else "a rectangular pupil grid"
            sampling = "Ring: number of pupil rings" if gaussian else "Samp: grid size per quadrant"
            docs[name] = _Doc(
                category,
                f"{quantity} about the {reference}, using {method}.",
                {"int1": sampling, "int2": _POLY, **_FIELD},
                {"int1": 3, "int2": 0, "data1": 0.0, "data2": 0.5},
                family,
            )
    for prefix, method in (("MTF", "Diffraction"), ("GMT", "Geometric"), ("MTH", "Huygens")):
        for suffix, response in (
            ("T", "tangential"),
            ("S", "sagittal"),
            ("A", "mean of both axes"),
        ):
            docs[prefix + suffix] = _Doc(
                "mtf",
                f"{method} modulation transfer function (MTF) at one frequency: {response}.",
                {
                    "int1": "Samp: sampling level",
                    "int2": _POLY,
                    "data1": "Field: one-based field number",
                    "data2": "Freq: spatial frequency in system MTF units",
                },
                {"int1": 2, "int2": 0, "data1": 1, "data2": 50.0, "target": 0.5},
                (prefix + "T", prefix + "S", prefix + "A", "MTF" + suffix),
            )
    return docs


_DOCS = _documentation()
_CATEGORIES = sorted({doc.category for doc in _DOCS.values()} | {"other"})


def _names(api: Any, operation: str) -> set[str]:
    enum = _enum_namespace(api, "MFE", "MeritOperandType", operation)
    try:
        if hasattr(enum, "GetNames"):
            # pythonnet's enum class lacks IsEnum; dir() also exposes System.Enum methods.
            clr_type = import_module("clr").GetClrType(enum)
            names = {str(name) for name in import_module("System").Enum.GetNames(clr_type)}
        elif isinstance(enum, Mapping) or hasattr(enum, "__members__"):
            names = set(enum_names(enum))
        else:
            # Plain namespaces used by offline backends have no enum metadata.
            names = {name for name in dir(enum) if re.fullmatch(r"[A-Z][A-Z0-9]{3}", name)}
    except (ImportError, AttributeError, TypeError, ValueError) as exc:
        raise BackendError(operation, "cannot enumerate MeritOperandType") from exc
    if not names:
        raise BackendError(operation, "MeritOperandType exposes no operand names")
    return names


def _summary(name: str) -> dict[str, Any]:
    doc = _DOCS.get(name)
    return {
        "operand_type": name,
        "category": doc.category if doc else "other",
        "description": doc.description if doc else None,
        "documentation": "curated" if doc else "mnemonic_only",
    }


def _text(value: str, field: str, operation: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BackendError(operation, f"{field} must be a non-empty string")
    return value.strip()


def build_operation_map(
    require_system: Callable[[], Any], api: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    """Bind the metadata queries without opening or changing any editor."""

    def operand_help(operand_type: str) -> dict[str, Any]:
        operation = "operand_help"
        name = _text(operand_type, "operand_type", operation).upper()
        require_system()
        names = _names(api(), operation)
        if name not in names:
            hint = (
                "; THIC belongs to the MCE, see CTVA for center thickness" if name == "THIC" else ""
            )
            raise BackendError(operation, f"unknown merit operand {name!r}{hint}")
        doc = _DOCS.get(name)
        return {
            **_summary(name),
            "parameters": dict(doc.parameters) if doc else {},
            "example": {"operandType": name, **doc.example} if doc else None,
            "related_operands": [n for n in doc.related if n != name and n in names] if doc else [],
        }

    def search_operands(
        query: str, max_results: int = 20, category: str | None = None
    ) -> dict[str, Any]:
        operation = "search_operands"
        query = _text(query, "query", operation)
        if type(max_results) is not int or not 1 <= max_results <= 100:
            raise BackendError(operation, "max_results must be an integer in 1..100")
        if category is not None:
            category = _text(category, "category", operation).casefold()
            category = re.sub(r"[ -]+", "_", category)
            if category not in _CATEGORIES:
                raise BackendError(operation, f"category must be one of: {', '.join(_CATEGORIES)}")
        require_system()
        needle = query.casefold()
        matches = []
        for name in _names(api(), operation):
            entry = _summary(name)
            if category is not None and category != entry["category"]:
                continue
            code = name.casefold()
            if needle.endswith("*"):
                if not code.startswith(needle[:-1]):
                    continue
            elif needle not in code and needle not in (entry["description"] or "").casefold():
                continue
            matches.append(entry)
        # Prefer exact matches, then mnemonic prefixes, then other matches alphabetically.
        key = needle.removesuffix("*").upper()
        matches.sort(
            key=lambda e: (
                e["operand_type"] != key,
                not e["operand_type"].startswith(key),
                e["operand_type"],
            )
        )
        results = matches[:max_results]
        return {
            "query": query,
            "category": category,
            "categories": list(_CATEGORIES),
            "total_matches": len(matches),
            "count": len(results),
            "truncated": len(matches) > len(results),
            "results": results,
        }

    return {"operand_help": operand_help, "search_operands": search_operands}
