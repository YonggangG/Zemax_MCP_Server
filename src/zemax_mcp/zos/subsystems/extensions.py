"""Opt-in native variants of existing catalog tools."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from ..adapters.analysis_runner import AnalysisRunner
from .diagnostics import Result, finite, require, sequential


def trace(
    system: Any,
    api: Any,
    rays: Sequence[Sequence[float]],
    mode: str,
    start: int | None,
    target: int,
    wave: int,
    ray_type: str,
    jones: Sequence[float] | None,
) -> Result:
    sequential(system)
    require(
        mode in ("direct", "polarized", "directPolarized") and ray_type == "Real",
        "unsupported ray mode or type",
    )
    direct = mode != "polarized"
    pol = mode != "direct"
    require(1 <= wave <= system.SystemData.Wavelengths.NumberOfWavelengths, "invalid wavelength")
    last = system.LDE.NumberOfSurfaces - 1
    target = last if target == -1 else target
    require(
        1 <= target <= last
        and ((start is not None and 1 <= start < target) if direct else start is None),
        "invalid surface range",
    )
    require(pol or jones is None, "Jones input requires polarized mode")
    states = list(map(finite, jones if jones is not None else [1.0, 0.0, 0.0, 0.0]))
    require(
        len(states) == 4
        and min(states[:2]) >= 0
        and math.isclose(math.hypot(*states[:2]), 1.0, abs_tol=1e-8),
        "expected normalized Jones amplitudes and phases in degrees",
    )
    validated = []
    for ray in rays:
        require(
            len(ray) == (6 if direct else 4),
            "direct rays require XYZLMN; normalized rays require Hx Hy Px Py",
        )
        xyz = list(map(finite, ray))
        if direct:
            require(
                math.isclose(math.hypot(*xyz[3:]), 1.0, abs_tol=1e-8), "unit direction required"
            )
        else:
            require(max(map(abs, xyz)) <= 1 and math.hypot(*xyz[2:]) <= 1, "invalid normalized ray")
        validated.append(xyz)
    tool = system.Tools.OpenBatchRayTrace()
    require(tool is not None, "batch ray trace unavailable")
    data = None
    try:
        real = api.Tools.RayTrace.RaysType.Real
        if not pol:
            data = tool.CreateDirectUnpol(len(rays), real, start, target)
        elif direct:
            data = tool.CreateDirectPol(len(rays), real, *states, start, target)
        else:
            data = tool.CreateNormPol(len(rays), real, *states, target)
        for xyz in validated:
            require(
                bool(data.AddRay(wave, *xyz, *([] if direct else [0.0] * 6))), "native ray rejected"
            )
        tool.RunAndWaitForCompletion()
        require(bool(data.HasResultData) and bool(data.StartReadingResults()), "no batch results")
        keys = (
            ["success", "ray_number", "error_code"]
            + (["vignette_code"] if direct else [])
            + ["x", "y", "z", "l", "m", "n"]
        )
        keys += (
            ["ex_real", "ex_imag", "ey_real", "ey_imag", "ez_real", "ez_imag"]
            if pol
            else ["l2", "m2", "n2"]
        )
        keys.append("intensity")
        rows = []
        for _ in validated:
            raw = data.ReadNextResultFull() if pol else data.ReadNextResult()
            require(bool(raw[0]), "incomplete batch")
            row = dict(zip(keys, raw, strict=True))
            for key, value in row.items():
                if isinstance(value, float) and not math.isfinite(value):
                    require(bool(row["error_code"]), "nonfinite ray result")
                    row[key] = None
            rows.append(row)
        return {
            "ray_count": len(rows),
            "requested_ray_count": len(rays),
            "results": rows,
            "ray_type": ray_type,
            "mode": mode,
            "start_surface": start,
            "to_surface": target,
            "wavelength": wave,
            "jones": states if pol else None,
        }
    finally:
        AnalysisRunner.close_resources(data, tool)


def native_glass(system: Any, catalog: str, material: str) -> Result:
    require(bool(material.strip()) and "," not in catalog, "one catalog and material required")
    tool = system.Tools.OpenMaterialsCatalog()
    require(tool is not None, "native materials catalog unavailable")
    try:
        name = catalog.upper().removesuffix(".AGF") + ".AGF"
        catalogs = {str(c).upper(): c for c in tool.GetAllCatalogs()}
        require(name in catalogs, "unknown catalog")
        tool.SelectedCatalog = catalogs[name]
        require(
            str(tool.SelectedCatalog).upper() == name and material in tool.GetAllMaterials(),
            "catalog/material unavailable",
        )
        tool.SelectedMaterial = material
        require(str(tool.SelectedMaterial) == material, "material selection failed")
        table = tool.GetInternalTransmissionData()
        require(
            table is not None and 0 < table.NumberOfPoints <= 512,
            "missing or oversized transmission table",
        )
        values = []
        for i in range(1, table.NumberOfPoints + 1):
            row = table.GetDataPoint(i)
            require(
                row.Wavelength > 0 and row.Thickness > 0 and 0 <= row.Transmission <= 1,
                "invalid transmission data",
            )
            values.append(
                {
                    "wavelength_um": finite(row.Wavelength),
                    "thickness_mm": finite(row.Thickness),
                    "transmission": finite(row.Transmission),
                }
            )
        return {
            "catalog": name,
            "material": material,
            "nd": finite(tool.Nd),
            "vd": finite(tool.Vd),
            "internal_transmission": values,
        }
    finally:
        tool.Close()
