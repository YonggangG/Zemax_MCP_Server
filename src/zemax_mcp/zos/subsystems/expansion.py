"""Explicit expansion modules shared by the catalog and serialized backend."""

from __future__ import annotations

from collections.abc import Callable
from types import ModuleType
from typing import Any

from . import (
    exchange,
    geometry,
    image_simulation,
    native_design,
    native_files,
    native_nsc,
    nsc_diagnostics,
    optics,
    quality,
    tolerances,
)

MODULES: tuple[ModuleType, ...] = (
    quality,
    geometry,
    tolerances,
    optics,
    nsc_diagnostics,
    exchange,
    image_simulation,
    native_design,
    native_files,
    native_nsc,
)


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    operations: dict[str, Callable[..., Any]] = {}
    for module in MODULES:
        handlers = module.build_operation_map(system, api, ownership)
        if set(handlers) != set(module.SPECS) or operations.keys() & handlers.keys():
            raise RuntimeError(f"Inconsistent operation map for {module.__name__}")
        operations.update(handlers)
    return operations
