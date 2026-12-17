"""Bounded, read-only focal analyses with native readback and detached results."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from itertools import pairwise
from typing import Any

from zemax_mcp.zos.adapters.analysis_runner import AnalysisRunner

from .diagnostics import Result, context, finite, require, sequential

_METHODS = {
    "fft": "FftThroughFocusMtf",
    "huygens": "HuygensThroughFocusMtf",
    "geometric": "GeometricThroughFocusMtf",
}


def _grid_report(text: str, grid: int) -> Result:
    header = "i j X-Field Y-Field R-Field Predicted X Predicted Y Real X Real Y Distortion"
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    require(
        "Listing of Grid Distortion Data" in lines
        and "Units are Millimeters." in lines
        and "Field units are degrees" in lines
        and lines.count(header) == 1,
        "requires English grid report in degrees and mm",
    )
    start = lines.index(header) + 1
    radius = grid + 1
    side = 2 * radius + 1
    stop = start + side**2
    require(
        len(lines) > stop and lines[stop].startswith("Maximum distortion:"),
        "incomplete or unrecognized distortion grid",
    )
    points = []
    for index, line in enumerate(lines[start:stop]):
        tokens = line.split()
        require(
            len(tokens) == 10 and tokens[-1].endswith("%") and "," not in line,
            "invalid distortion row or decimal separator",
        )
        i, j = divmod(index, side)
        require(tokens[:2] == [str(i - radius), str(j - radius)], "unexpected grid indices")
        x, y, r, px, py, rx, ry, dist = [finite(float(t)) for t in [*tokens[2:9], tokens[9][:-1]]]
        points.append(
            {
                "i": i - radius,
                "j": j - radius,
                "field": [x, y],
                "radial_field": r,
                "predicted": [px, py],
                "real": [rx, ry],
                "distortion_percent": dist,
            }
        )
    return {
        "shape": [side, side],
        "points": points,
        "field_units": "degrees",
        "image_units": "mm",
        "source": "native text (rounded)",
    }


def _wavefront(results: Any, size: int) -> Result:
    require(results.NumberOfDataGrids == 1, "one pupil grid required")
    grid = results.GetDataGrid(0)
    require(grid.Nx == grid.Ny == size, "unexpected wavefront size")
    raw = grid.Values
    rows: list[list[float | None]] = []
    mask: list[list[bool]] = []
    for i in range(size):
        values = [float(raw[i, j]) for j in range(size)]
        mask.append([math.isfinite(v) for v in values])
        rows.append([v if math.isfinite(v) else None for v in values])
    count = sum(sum(row) for row in mask)
    require(count > 0, "no valid pupil samples")
    # The listing runs top-down and prints invalid pupil cells as zero. Use it
    # for a cross-check only; the native numerical grid owns the validity mask.
    text = AnalysisRunner.extract_text(results, max_characters=400_000)
    listing = [line.split() for line in text.splitlines() if len(line.split()) == size]
    require(
        len(listing) == size and "waves" in text and "Surface: Image" in text,
        "unrecognized wavefront listing",
    )
    checked = 0
    for i in range(size):
        for j, v in enumerate(rows[i]):
            if v is not None:
                require(
                    math.isclose(float(listing[size - 1 - i][j]), v, rel_tol=1e-6, abs_tol=1e-10),
                    "wavefront grid and listing disagree",
                )
                checked += 1
    return {
        "units": "waves",
        "shape": [size, size],
        "values": rows,
        "valid_mask": mask,
        "valid_samples": count,
        "listing_matches": checked,
        "axis_convention": "native grid coordinates, rows Y increasing, columns X increasing",
        "x": [finite(grid.MinX + j * grid.Dx) for j in range(size)],
        "y": [finite(grid.MinY + i * grid.Dy) for i in range(size)],
    }


def _focus(results: Any, delta: float, frequency: float) -> Result:
    require(results.NumberOfDataSeries == 1, "one through-focus series required")
    series = results.GetDataSeries(0)
    labels = list(series.SeriesLabels)
    require(
        len(labels) == 2 and set(labels) == {"Tangential", "Sagittal"},
        "unsupported through-focus series labels",
    )
    data = series.XData.Data
    require(3 <= len(data) <= 2000, "unexpected number of focus points")
    x = list(map(finite, data))
    require(
        math.isclose(x[0], -delta)
        and math.isclose(x[-1], delta)
        and all(b > a for a, b in pairwise(x)),
        "native focus range mismatch",
    )
    text = AnalysisRunner.extract_text(results, max_characters=2000)
    match = re.search(r"Spatial frequency:\s*([0-9.]+) cycles per mm", text)
    require(
        bool(match and math.isclose(float(match[1]), frequency, abs_tol=5.1e-5))
        and "Modulation is relative" in text,
        "expected modulation at selected frequency",
    )
    curves = {}
    matrix = series.YData.Data
    require(
        matrix.GetLength(0) == len(x) and matrix.GetLength(1) == 2,
        "inconsistent native focus dimensions",
    )
    for column, label in enumerate(labels):
        values = [finite(matrix[i, column]) for i in range(len(x))]
        peak = values.index(max(values))
        curves[label] = {
            "modulation": values,
            "peak_focus": x[peak],
            "peak_modulation": values[peak],
            "boundary_peak": peak in (0, len(x) - 1),
        }
    return {
        "focus": x,
        "curves": curves,
        "point_count": len(x),
        "sampling_kind": "native display curve (may be interpolated)",
        "focus_units": "mm",
        "frequency_units": "cycles/mm",
        "field_label": str(series.Description),
    }


class CameraAnalysis:
    def __init__(self, system: Callable[[], Any], api: Callable[[], Any]) -> None:
        self.system = system
        self.api = api

    def run(
        self,
        name: str,
        wavelength: int,
        field: int | None,
        settings: Result,
        extract: Callable[[Any], Result],
    ) -> Result:
        s = sequential(self.system())
        before = context(s)
        require(
            not s.SystemData.Aperture.AFocalImageSpace and before["lens_units"] == "Millimeters",
            "requires focal system in millimeters",
        )
        require(
            (0 if name in _METHODS.values() else 1)
            <= wavelength
            <= s.SystemData.Wavelengths.NumberOfWavelengths,
            "invalid wavelength",
        )
        if field is not None:
            require(1 <= field <= s.SystemData.Fields.NumberOfFields, "invalid field")

        def configure(k: Any) -> None:
            if wavelength:
                k.Wavelength.SetWavelengthNumber(wavelength)
            else:
                k.Wavelength.UseAllWavelengths()
            if field is not None:
                k.Field.SetFieldNumber(field)
            if name in {"WavefrontMap", "ZernikeStandardCoefficients"}:
                k.Surface.UseImageSurface()
                require(k.Surface.GetSurfaceNumber() == 0, "image selector readback failed")
            if name == "FftMtfMap":
                k.ReferenceField.SetFieldNumber(1)
                require(k.ReferenceField.GetFieldNumber() == 1, "reference field readback failed")
            for key, value in settings.items():
                original = getattr(k, key)
                if isinstance(value, str) and not isinstance(original, str):
                    value = getattr(type(original), value)
                    settings[key] = value
                setattr(k, key, value)
            require(k.Wavelength.GetWavelengthNumber() == wavelength, "wavelength readback failed")
            require(field is None or k.Field.GetFieldNumber() == field, "field readback failed")
            for key, value in settings.items():
                actual = getattr(k, key)
                # 2025 R1.01 returns an unnamed FFT type 5 for modulation.
                # The native report must independently confirm modulation below.
                if name == "FftThroughFocusMtf" and key == "Type" and str(actual) == "5":
                    continue
                require(actual == value, f"native {key} readback failed")

        # Opening a native analysis marks even a saved lens dirty on build 250115.
        # Never save or reset the original to suppress this side effect.
        count = s.TheApplication.NumberOfOpticalSystems
        scratch = s.CopySystem()
        require(
            scratch is not None and scratch.SystemID != s.SystemID, "no isolated copy available"
        )
        try:
            state = context(scratch)
            require(
                all(state[k] == before[k] for k in before if k != "needs_save"),
                "copy has different optical settings",
            )
            runner = AnalysisRunner(scratch, self.api())
            result = runner.run(
                name, configure=configure, factory_name="New_" + name, extract=extract
            )
        finally:
            closed = scratch.Close(False)
            require(
                bool(closed) and count == s.TheApplication.NumberOfOpticalSystems,
                "failed to release analysis copy",
            )
            require(context(s) == before, "original optical state changed during analysis")
        return {
            **before,
            "analysis_type": name,
            "field": field,
            "wavelength": wavelength,
            "settings": {
                k: v if isinstance(v, (int, float, bool)) else str(v) for k, v in settings.items()
            },
            **result,
        }

    def focus(
        self,
        *,
        frequency: float,
        delta_focus: float = 0.05,
        number_of_steps: int = 11,
        method: str = "fft",
        field: int = 1,
        wavelength: int = 0,
        sampling: int = 3,
    ) -> Result:
        s = sequential(self.system())
        require(str(s.SystemData.Units.MTFUnits) == "CyclesPerMillimeter", "requires cycles/mm")
        require(
            method in _METHODS and 0.001 <= frequency <= 10000 and 1e-6 <= delta_focus <= 10,
            "invalid method, frequency or half-range",
        )
        require(
            3 <= number_of_steps <= 51 and number_of_steps % 2 == 1 and 1 <= sampling <= 3,
            "use 3..51 odd planes and sampling 1..3",
        )
        require(method != "huygens" or sampling == 3, "Huygens requires sampling 3 (128 x 128)")
        analysis = self.api().Analysis
        size = 32 << (sampling - 1)
        sample = getattr(analysis.SampleSizes, f"S_{size}x{size}")
        settings: Result = {
            "Frequency": frequency,
            "DeltaFocus": delta_focus,
            "NumberOfSteps": number_of_steps,
            "UsePolarization": False,
            "UseDashes": False,
        }
        if method == "huygens":
            settings.update(
                Type=analysis.Settings.Mtf.HuygensMtfTypes.Modulation,
                PupilSampleSize=sample,
                ImageSampleSize=sample,
                ImageDelta=0.0,
                Configuration=int(s.MCE.CurrentConfiguration),
            )
        else:
            settings["SampleSize"] = sample
            if method == "fft":
                settings["Type"] = analysis.Settings.Mtf.MtfTypes.Modulation
            else:
                settings.update(MultiplyByDiffractionLimit=False, ScatterRays=False)
        return self.run(
            _METHODS[method],
            wavelength,
            field,
            settings,
            lambda r: _focus(r, delta_focus, frequency),
        )

    def wavefront(
        self,
        *,
        field: int = 1,
        wavelength: int = 1,
        sampling: int = 1,
        remove_tilt: bool = False,
        reference_to_primary: bool = False,
        surface_number: int = -1,
    ) -> Result:
        require(surface_number == -1 and 1 <= sampling <= 3, "image only (-1); sampling 1..3")
        size = 32 << (sampling - 1)
        analysis = self.api().Analysis
        settings = {
            "Sampling": getattr(analysis.SampleSizes, f"S_{size}x{size}"),
            "ReferenceToPrimary": reference_to_primary,
            "RemoveTilt": remove_tilt,
            "UseExitPupil": True,
            "Subaperture_X": 0.0,
            "Subaperture_Y": 0.0,
            "Subaperture_R": 1.0,
            "Rotation": analysis.Settings.Rotations.Rotate_0,
            "Polarization": getattr(analysis.Settings.Polarizations, "None"),
        }
        return self.run("WavefrontMap", wavelength, field, settings, lambda r: _wavefront(r, size))

    def distortion(
        self,
        *,
        field_width: float,
        grid_number: int = 3,
        aspect: float = 1.0,
        method: int = 0,
        wavelength: int = 1,
    ) -> Result:
        s = sequential(self.system())
        require(str(s.SystemData.Fields.GetFieldType()) == "Angle", "requires angle fields")
        require(
            1 <= grid_number <= 7
            and 0 < field_width <= 120
            and 0.1 <= aspect <= 3.0
            and method in (0, 1),
            "unsupported grid number, width, aspect or method",
        )
        settings = {
            "GridNumber": grid_number,
            "FieldWidth": field_width,
            "Aspect": aspect,
            "Method": method,
            "RotateText": 0,
            "SymmetricMagnification": False,
            "ScaleFactor": 1.0,
        }
        return self.run(
            "GridDistortion",
            wavelength,
            None,
            settings,
            lambda r: _grid_report(AnalysisRunner.extract_text(r), grid_number),
        )


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    ops = CameraAnalysis(system, api)
    return {
        "through_focus_mtf": ops.focus,
        "wavefront_map": ops.wavefront,
        "grid_distortion": ops.distortion,
    }
