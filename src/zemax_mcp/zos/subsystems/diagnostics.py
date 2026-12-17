"""Non-mutating camera measurements. All native access stays on the ZOS worker."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from zemax_mcp.errors import BackendError

Result = dict[str, Any]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise BackendError("camera_diagnostics", message)


def finite(value: float) -> float:
    require(math.isfinite(value), "non-finite native value or input")
    return float(value)


def context(system: Any) -> Result:
    waves = system.SystemData.Wavelengths
    primary = next(
        (i for i in range(1, waves.NumberOfWavelengths + 1) if waves.GetWavelength(i).IsPrimary),
        None,
    )
    require(primary is not None, "missing primary wavelength")
    return {
        "lens_units": str(system.SystemData.Units.LensUnits),
        "configuration": int(system.MCE.CurrentConfiguration),
        "primary_wavelength": primary,
        "needs_save": bool(system.NeedsSave),
    }


def sequential(system: Any) -> Any:
    require(str(system.Mode) == "Sequential", "sequential system required")
    return system


class Diagnostics:
    def __init__(self, system: Callable[[], Any], api: Callable[[], Any]) -> None:
        self.system = system
        self.api = api

    def first_order(self) -> Result:
        s = sequential(self.system())
        require(not s.SystemData.Aperture.AFocalImageSpace, "focal system required")
        keys = (
            "efl",
            "paraxial_working_f_number",
            "real_working_f_number",
            "paraxial_image_height",
            "paraxial_magnification",
        )
        values = s.LDE.GetFirstOrderData()
        return {**context(s), **dict(zip(keys, map(finite, values), strict=True))}

    def pupil(self) -> Result:
        s = sequential(self.system())
        kind, value, epd, en, xpd, ex, apod, factor = s.LDE.GetPupil()
        return {
            **context(s),
            "aperture_type": str(kind),
            "aperture_value": finite(value),
            "entrance_pupil_diameter": finite(epd),
            "entrance_pupil_position": finite(en),
            "exit_pupil_diameter": finite(xpd),
            "exit_pupil_position": finite(ex),
            "position_convention": "OpticStudio System Data signed positions",
            "apodization_type": str(apod),
            "apodization_factor": finite(factor),
        }

    @staticmethod
    def row(s: Any, surface: int | None, obj: int | None) -> tuple[Any, int, str]:
        require(
            (surface is None) != (obj is None),
            "specify exactly one of surfaceNumber and objectNumber",
        )
        if surface is not None:
            editor = sequential(s).LDE
            require(
                1 <= surface < editor.NumberOfSurfaces, "invalid physical surface or image number"
            )
            return editor, surface, "surface_number"
        require(str(s.Mode) == "NonSequential", "non-sequential system required")
        if obj is None or not 1 <= obj <= s.NCE.NumberOfObjects:
            raise BackendError("camera_diagnostics", "invalid object number")
        return s.NCE, obj, "object_number"

    def matrix(
        self, *, surface_number: int | None = None, object_number: int | None = None
    ) -> Result:
        s = self.system()
        editor, i, key = self.row(s, surface_number, object_number)
        ok, *components = (
            editor.GetGlobalMatrix(i) if surface_number is not None else editor.GetMatrix(i)
        )
        require(bool(ok) and len(components) == 12, "native transform unavailable")
        v = list(map(finite, components))
        return {
            **context(s),
            key: i,
            "rotation": [v[:3], v[3:6], v[6:9]],
            "origin": v[9:],
            "convention": "global = rotation @ local + origin (column vectors)",
        }

    def indices(
        self, *, surface_number: int | None = None, object_number: int | None = None
    ) -> Result:
        s = self.system()
        editor, i, key = self.row(s, surface_number, object_number)
        row = editor.GetSurfaceAt(i) if surface_number is not None else editor.GetObjectAt(i)
        material = str(row.Material or "").strip()
        require(material.upper() not in {"MIRROR", "ABSORB", "IDEAL"}, "not a transmissive medium")
        waves = s.SystemData.Wavelengths
        n = int(waves.NumberOfWavelengths)
        require(1 <= n <= 256, "invalid wavelength count")
        from System import Array, Double  # type: ignore[import-not-found]

        buffer = Array.CreateInstance(Double, n)
        count = editor.GetIndex(i, n, buffer)
        require(count == n and all(x > 0 for x in buffer), "missing or signed native index data")
        ok, name, nd, _, _ = editor.GetGlass(i)
        require(bool(ok) or not material, "unresolved optical material")
        return {
            **context(s),
            key: i,
            "material": str(name) if ok else "AIR",
            "catalog_nd": finite(nd) if ok else None,
            "wavelengths_um": [finite(waves.GetWavelength(j).Wavelength) for j in range(1, n + 1)],
            "indices": list(map(finite, buffer)),
        }

    def evaluate(
        self,
        *,
        operand_type: str,
        int1: int = 0,
        int2: int = 0,
        data1: float = 0,
        data2: float = 0,
        data3: float = 0,
        data4: float = 0,
        data5: float = 0,
        data6: float = 0,
    ) -> Result:
        s = sequential(self.system())
        require(operand_type in ("EFFL", "CTVA", "REAY"), "only EFFL, CTVA and REAY are allowed")
        before = context(s)
        wave = int2 or int(before["primary_wavelength"])
        data = tuple(map(finite, (data1, data2, data3, data4, data5, data6)))
        if operand_type == "CTVA":
            require(
                int2 == 0 and 1 <= int1 < s.LDE.NumberOfSurfaces - 1,
                "CTVA requires a thickness surface only",
            )
            wave = 0
        else:
            require(
                1 <= wave <= s.SystemData.Wavelengths.NumberOfWavelengths, "invalid wave number"
            )
        if operand_type == "REAY":
            require(1 <= int1 < s.LDE.NumberOfSurfaces, "invalid REAY surface")
            require(
                max(map(abs, data[:2])) <= 1 and math.hypot(*data[2:4]) <= 1 and not any(data[4:]),
                "invalid normalized field/pupil or unused parameters",
            )
        else:
            require(
                not any(data) and (operand_type != "EFFL" or int1 == 0), "unexpected operand data"
            )
        kind = getattr(self.api().Editors.MFE.MeritOperandType, operand_type)
        rows = s.MFE.NumberOfOperands
        value = finite(s.MFE.GetOperandValue(kind, int1, wave, *data))
        require(
            context(s) == before and rows == s.MFE.NumberOfOperands,
            "unexpected native state change",
        )
        return {**before, "operand_type": operand_type, "int1": int1, "int2": wave, "value": value}


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    ops = Diagnostics(system, api)
    return {
        "get_first_order_data": ops.first_order,
        "get_pupil": ops.pupil,
        "get_global_matrix": ops.matrix,
        "get_refractive_indices": ops.indices,
        "evaluate_operand": ops.evaluate,
    }
