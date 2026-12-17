"""Preview native adjustments on copies; optionally keep a verified new .zos."""

from __future__ import annotations

import math
import shutil
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.enums import enum_name
from zemax_mcp.zos.protocol import ApplicationOwnership

from .diagnostics import Result, context, finite
from .exchange import _destination, _run, _scratch, _set, _stage, _tool


def _execute(op: str, tool: Any) -> None:
    try:
        _run(op, tool)
    except Exception:
        if tool.IsRunning:
            if tool.CanCancel:
                tool.Cancel()
            if tool.IsRunning:
                tool.WaitWithTimeout(5.0)
            if tool.IsRunning:
                raise BackendError(
                    op, "native operation did not stop; verify session before retrying"
                ) from None
        raise


_OUTPUT = {
    "filePath": {
        "type": "string",
        "description": "New absolute .zos path, or omit to preview without saving.",
    }
}
_NUMBER = {"type": "integer", "minimum": 1, "description": "One-based physical surface"}
SPECS = {
    "quick_adjust": (
        "Adjust a fixed Standard thickness or radius for radial image spot size on a copy.",
        "optimization",
        {
            **_OUTPUT,
            "surfaceNumber": _NUMBER,
            "parameter": {
                "type": "string",
                "enum": ["Thickness", "Radius"],
                "default": "Thickness",
            },
        },
        ("surfaceNumber",),
    ),
    "find_best_asphere": (
        "Compare variable-radius air/glass surfaces on a copy using the current spot merit.",
        "optimization",
        {
            **_OUTPUT,
            "firstSurface": _NUMBER,
            "lastSurface": _NUMBER,
            "asphereType": {
                "type": "string",
                "enum": ["Conic", "Polynomial_4thOrder"],
                "default": "Conic",
            },
        },
        ("firstSurface", "lastSurface"),
    ),
    "convert_asphere_types": (
        "Convert Even/Extended Asphere on a copy; check sag and RMS with fixed base conic.",
        "sequential",
        {
            **_OUTPUT,
            "surfaceNumber": _NUMBER,
            "asphereType": {
                "type": "string",
                "enum": ["EvenAsphere", "ExtendedAsphere"],
                "description": "Target representation",
            },
        },
        ("surfaceNumber", "asphereType"),
    ),
    "ray_aiming_wizard": (
        "Compare current and wizard-recommended ray aiming. Apply to a copy only.",
        "settings",
        _OUTPUT,
        (),
    ),
}


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise BackendError("native_design", message)


def _aim(s: Any) -> Result:
    k = s.SystemData.RayAiming
    data: Result = {
        "RayAiming": enum_name(k.RayAiming),
        "Method": enum_name(k.Method),
        "NumStepsCacheSetup": int(k.NumStepsCacheSetup),
    }
    for key in (
        "UseRayAimingCache",
        "UseRobustRayAiming",
        "ScalePupilShiftFactorsByField",
        "AutomaticallyCalculatePupilShiftsIsChecked",
        "UseEnhancedRayAiming",
        "UseAdvancedConvergence",
        "UseFallBackSearchDuringCacheSetup",
    ):
        data[key] = bool(getattr(k, key))
    for key in ("PupilShiftX", "PupilShiftY", "PupilShiftZ", "PupilCompressX", "PupilCompressY"):
        data[key] = finite(getattr(k, key))
    return data


def _state(s: Any) -> Result:
    return {
        **context(s),
        "aiming": _aim(s),
        "surfaces": int(s.LDE.NumberOfSurfaces),
        "file": str(s.SystemFile),
        "operands": int(s.MFE.NumberOfOperands),
    }


def _physical(s: Any, i: int) -> Any:
    _require(type(i) is int and 1 <= i < s.LDE.NumberOfSurfaces - 1, "invalid physical surface")
    return s.LDE.GetSurfaceAt(i)


def _sags(s: Any, i: int, radius: float) -> list[float]:
    values = []
    for step in range(65):
        ok, z, _ = s.LDE.GetSag(i, radius * step / 64, 0.0)
        _require(bool(ok), "sag unavailable across original semi-diameter")
        values.append(finite(z))
    return values


def _equivalence(before: list[float], after: list[float], old_rms: float, new_rms: float) -> float:
    peak = max(abs(a - b) for a, b in zip(before, after, strict=True))
    _require(peak <= 1e-6, "sampled sag mismatch exceeds 1 nm")
    _require(abs(old_rms - new_rms) <= 1e-6, "on-axis RMS difference exceeds 1 nm")
    return peak


def _eligible(s: Any, first: int, last: int) -> list[int]:
    _require(
        1 <= first < last < s.LDE.NumberOfSurfaces - 1 and last - first < 16,
        "select 2..16 physical surfaces",
    )
    candidates = []
    for i in range(first, last + 1):
        row = _physical(s, i)
        a, b = (str(s.LDE.GetSurfaceAt(j).Material or "").strip().upper() for j in (i - 1, i))
        if (
            str(row.Type) == "Standard"
            and row.Conic == 0
            and str(row.ConicCell.Solve) == "Fixed"
            and str(row.RadiusCell.Solve) == "Variable"
            and bool(a) != bool(b)
            and "MIRROR" not in (a, b)
        ):
            candidates.append(i)
    _require(len(candidates) >= 2, "need at least two eligible variable-radius air/glass surfaces")
    return candidates


def _merit(s: Any) -> float:
    # Never invoke macros, file-writing operands or DLL operands while evaluating a copy.
    editor = s.MFE
    _require(1 <= editor.NumberOfOperands <= 5000, "expected a bounded spot merit function")
    allowed = {
        "BLNK",
        "DMFS",
        "TRCX",
        "TRCY",
        "TRAX",
        "TRAY",
        "RSCE",
        "RSCH",
        "EFFL",
        "CTVA",
        "MNCG",
        "MXCG",
        "MNEG",
        "MNCA",
        "MXCA",
        "MNEA",
    }
    kinds = {str(editor.GetOperandAt(i).Type) for i in range(1, editor.NumberOfOperands + 1)}
    _require(
        kinds <= allowed and bool(kinds & {"TRCX", "TRCY", "TRAX", "TRAY", "RSCE", "RSCH"}),
        "use a sequential RMS spot merit without custom or unsupported operands",
    )
    return finite(editor.CalculateMeritFunction())


class _Design:
    def __init__(
        self, system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
    ) -> None:
        self.system = system
        self.api = api
        self.ownership = ownership

    def _rms(self, s: Any) -> float:
        # Separate diagnostic, not the native wizard or optimizer merit.
        wave = context(s)["primary_wavelength"]
        return finite(
            s.MFE.GetOperandValue(
                self.api().Editors.MFE.MeritOperandType.RSCE, 4, wave, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
            )
        )

    def _preview(
        self,
        op: str,
        file_path: str | None,
        action: Callable[[Any], tuple[Result, Callable[[Any], None]]],
    ) -> Result:
        _require(self.ownership() == ApplicationOwnership.OWNED, "owned standalone required")
        source = self.system()
        _require(
            str(source.Mode) == "Sequential" and not source.IsProjectDirectory,
            "non-project sequential lens required",
        )
        data = source.SystemData
        _require(
            str(data.Units.LensUnits) == "Millimeters"
            and not data.Aperture.AFocalImageSpace
            and str(data.Fields.GetFieldType()) == "Angle",
            "requires focal mm lens with angle fields",
        )
        m = source.MCE
        _require(
            m.NumberOfConfigurations == 1
            and all(
                str(m.GetOperandAt(i).Type) == "MOFF" for i in range(1, m.NumberOfOperands + 1)
            ),
            "multi-configuration control is not supported",
        )
        _require(
            3 <= source.LDE.NumberOfSurfaces <= 128
            and data.Fields.NumberOfFields <= 32
            and data.Wavelengths.NumberOfWavelengths <= 24,
            "system exceeds native preview bounds",
        )
        destination = _destination(op, file_path, ".zos") if file_path is not None else None
        if destination:
            _require(
                not destination.with_suffix(".ZDA").exists(), "stale destination sidecar exists"
            )
        original = _state(source)
        with _stage(op, destination) if destination else nullcontext(None) as staged:
            try:
                # Close native systems before removing their temporary .ZDA files.
                with TemporaryDirectory(dir=staged.parent if staged else None) as tmp:
                    trial = Path(tmp) / "trial.zos"
                    with _scratch(op, source, source.CopySystem()) as s:
                        _require(_aim(s) == original["aiming"], "copy lost aiming settings")
                        result, verify = action(s)
                        verify(s)
                        if staged is not None:
                            s.SaveAs(str(trial))
                            _require(
                                not s.NeedsSave and Path(s.SystemFile) == trial, "SaveAs failed"
                            )
                            _destination(op, str(trial), ".zos", existing=True)
                            with trial.open("rb") as src, staged.open("xb") as dst:
                                shutil.copyfileobj(src, dst)
                            check = Path(tmp) / "check.zos"
                            shutil.copyfile(staged, check)
                            s.LoadFile(str(check), False)
                            _require(Path(s.SystemFile) == check, "failed to reopen output")
                            verify(s)
            finally:
                _require(_state(source) == original, "active lens state changed during preview")
        return {
            **result,
            "active_system_unchanged": True,
            "output_file": str(destination) if destination else None,
            "reopened": destination is not None,
        }

    def adjust(
        self, *, surface_number: int, parameter: str = "Thickness", file_path: str | None = None
    ) -> Result:
        op = "quick_adjust"

        def action(s: Any) -> tuple[Result, Callable[[Any], None]]:
            row = _physical(s, surface_number)
            _require(
                parameter in ("Radius", "Thickness") and str(row.Type) == "Standard",
                "expected Standard radius or thickness",
            )
            _require(
                str(getattr(row, parameter + "Cell").Solve) == "Fixed",
                "adjusted cell must be fixed",
            )
            start = finite(getattr(row, parameter))
            old = self._rms(s)
            with _tool(op, s.Tools.OpenQuickAdjust()) as t:
                t.SetEvaluateSurfaceImage()
                _set(
                    t,
                    op,
                    AdjustSurface=surface_number,
                    SurfaceParameter=getattr(type(t.SurfaceParameter), parameter),
                    Criterion=type(t.Criterion).SpotSizeRadial,
                )
                _require(t.EvaluateSurface == 0, "image selector rejected")
                _execute(op, t)
            final = finite(getattr(_physical(s, surface_number), parameter))
            new = self._rms(s)
            _require(
                abs(final) < 1e10 and (parameter != "Thickness" or final > 0),
                "nonphysical trial value",
            )

            def verify(lens: Any) -> None:
                _require(
                    math.isclose(
                        getattr(_physical(lens, surface_number), parameter), final, abs_tol=1e-10
                    )
                    and math.isclose(self._rms(lens), new, abs_tol=1e-8),
                    "adjustment not retained",
                )

            return {
                "surface_number": surface_number,
                "parameter": parameter,
                "before_mm": start,
                "after_mm": final,
                "criterion": "SpotSizeRadial",
                "on_axis_rms_before_mm": old,
                "on_axis_rms_after_mm": new,
            }, verify

        return self._preview(op, file_path, action)

    def wizard(self, *, file_path: str | None = None) -> Result:
        op = "ray_aiming_wizard"

        def action(s: Any) -> tuple[Result, Callable[[Any], None]]:
            old = _aim(s)
            with _tool(op, s.Tools.OpenRayAimingWizard()) as t:
                _execute(op, t)
                recommendation = t.GetRecommendedSettings()
                _require(recommendation is not None, "no recommendation")
                method = enum_name(recommendation.RayAiming)
                t.ApplyRecommendedSettings()
            new = _aim(s)
            _require(new["RayAiming"] == method, "wizard recommendation not applied")

            def verify(lens: Any) -> None:
                _require(_aim(lens) == new, "aiming settings not retained")

            return {
                "original": old,
                "recommended": new,
                "changed": [k for k in old if old[k] != new[k]],
            }, verify

        return self._preview(op, file_path, action)

    def find(
        self,
        *,
        first_surface: int,
        last_surface: int,
        asphere_type: str = "Conic",
        file_path: str | None = None,
    ) -> Result:
        op = "find_best_asphere"

        def action(s: Any) -> tuple[Result, Callable[[Any], None]]:
            _require(asphere_type in ("Conic", "Polynomial_4thOrder"), "unsupported search type")
            candidates = _eligible(s, first_surface, last_surface)
            start = _merit(s)
            _require(start > 0, "positive starting merit required")
            with _tool(op, s.Tools.OpenFindBestAsphere()) as t:
                _set(
                    t,
                    op,
                    FirstSurface=first_surface,
                    LastSurface=last_surface,
                    AsphereType=getattr(type(t.AsphereType), asphere_type),
                )
                _require(bool(t.IsValid), "native search settings invalid")
                _execute(op, t)
                surface = int(t.BestSurface)
                best = finite(t.BestMeritFunction)
                _require(
                    surface in candidates
                    and math.isclose(start, t.StartMeritFunction, rel_tol=1e-6)
                    and 0 <= best < start,
                    "no verified improving candidate",
                )

            def verify(lens: Any) -> None:
                r = _physical(lens, surface)
                changed = (
                    finite(r.Conic) != 0
                    if asphere_type == "Conic"
                    else str(r.Type) == "EvenAspheric"
                    and finite(
                        self.api()
                        .Editors.LDE.ISurfaceNthEvenOrderTerms(r.SurfaceData)
                        .GetNthEvenOrderTerm(4)
                    )
                    != 0
                )
                _require(
                    changed and math.isclose(_merit(lens), best, abs_tol=1e-10, rel_tol=1e-5),
                    "winner or merit not reproduced",
                )

            return {
                "eligible_surfaces": candidates,
                "asphere_type": asphere_type,
                "best_surface": surface,
                "initial_merit": start,
                "best_merit": best,
                "recalculated_merit": _merit(s),
                "reoptimizes_existing_variables": True,
            }, verify

        return self._preview(op, file_path, action)

    def convert(
        self, *, surface_number: int, asphere_type: str, file_path: str | None = None
    ) -> Result:
        op = "convert_asphere_types"

        def action(s: Any) -> tuple[Result, Callable[[Any], None]]:
            r = _physical(s, surface_number)
            kind = str(r.Type)
            targets = {"EvenAspheric": "ExtendedAsphere", "ExtendedAsphere": "EvenAsphere"}
            _require(
                targets.get(kind) == asphere_type, "select the other Even/Extended representation"
            )
            _require(
                str(r.RadiusCell.Solve) == str(r.ConicCell.Solve) == "Fixed",
                "fixed radius and conic required",
            )
            radius = finite(r.SemiDiameter)
            base = finite(r.Radius)
            conic = finite(r.Conic)
            _require(
                radius > 0 and base != 0 and (1 + conic) * (radius / base) ** 2 < 1,
                "invalid base surface domain",
            )
            before = _sags(s, surface_number, radius)
            old = self._rms(s)
            with _tool(op, s.Tools.OpenConvertAsphereTypes()) as t:
                t.IsAutomatic = False  # Write-only on build 250115.
                _set(
                    t,
                    op,
                    Surface=surface_number,
                    AsphereType=getattr(type(t.AsphereType), asphere_type),
                    NumberOfTerms=8,
                    ExcludeSecondOrderTerm=True,
                    AllowRadiusVariation=False,
                    AllowConicVariation=False,
                )
                _execute(op, t)
                residual = finite(t.ResidualRMSError)
            expected = "EvenAspheric" if asphere_type == "EvenAsphere" else asphere_type

            def verify(lens: Any) -> None:
                converted = _physical(lens, surface_number)
                _require(
                    str(converted.Type) == expected
                    and math.isclose(converted.Radius, base)
                    and math.isclose(converted.Conic, conic, abs_tol=1e-12),
                    "wrong representation or base surface",
                )
                _equivalence(before, _sags(lens, surface_number, radius), old, self._rms(lens))

            new = self._rms(s)
            peak = _equivalence(before, _sags(s, surface_number, radius), old, new)
            return {
                "surface_number": surface_number,
                "original_type": kind,
                "converted_type": expected,
                "native_residual_rms": residual,
                "checked_radius_mm": radius,
                "radial_samples": len(before),
                "max_sag_error_mm": peak,
                "on_axis_rms_before_mm": old,
                "on_axis_rms_after_mm": new,
            }, verify

        return self._preview(op, file_path, action)


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    ops = _Design(system, api, ownership)
    return {
        "quick_adjust": ops.adjust,
        "ray_aiming_wizard": ops.wizard,
        "find_best_asphere": ops.find,
        "convert_asphere_types": ops.convert,
    }
