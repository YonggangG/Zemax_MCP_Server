"""Explicit expansion modules shared by the catalog and serialized backend."""

from __future__ import annotations

from collections.abc import Callable
from types import ModuleType
from typing import Any

from . import (
    audit,
    camera26,
    engineering,
    enterprise,
    exchange,
    folds,
    geometry,
    image_simulation,
    native_design,
    native_files,
    native_nsc,
    nsc_diagnostics,
    optics,
    optomech,
    quality,
    review,
    tolerances,
    yield_study,
)

MODULES: tuple[ModuleType, ...] = (
    camera26,
    enterprise,
    quality,
    review,
    geometry,
    tolerances,
    yield_study,
    optics,
    optomech,
    nsc_diagnostics,
    audit,
    engineering,
    exchange,
    folds,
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
