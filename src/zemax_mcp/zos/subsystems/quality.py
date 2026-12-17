"""Bounded native image quality analyses, without changing the original system."""

from __future__ import annotations

import math
import re
from typing import Any

from ..adapters.analysis_runner import AnalysisRunner
from .camera_analysis import CameraAnalysis
from .diagnostics import Result, finite, require, sequential

_WAVE = {"wavelength": {"type": "integer", "minimum": 1, "default": 1}}
_FIELD = {**_WAVE, "field": {"type": "integer", "minimum": 1, "default": 1}}
_FREQ = {"type": "number", "minimum": 0.01, "maximum": 1000}


def _spec(
    desc: str, args: Result, required: tuple[str, ...] = ()
) -> tuple[str, str, Result, tuple[str, ...]]:
    return desc, "advanced-analysis", args, required


SPECS = {
    "mtf_map": _spec(
        "FFT average MTF over a 7 by 5 angular field centered at field 1; cycles/mm.",
        {
            **_WAVE,
            "frequency": _FREQ,
            "width": {"type": "number", "default": 10},
            "height": {"type": "number", "default": 6},
        },
        ("frequency",),
    ),
    "huygens_mtf_vs_field": _spec(
        "Native Huygens modulation along +Y for two increasing frequencies in cycles/mm.",
        {**_WAVE, "frequency1": _FREQ, "frequency2": _FREQ},
        ("frequency1", "frequency2"),
    ),
    "rms_vs_field": _spec("Centroid RMS spot radius in micrometers versus +Y field angle.", _WAVE),
    "rms_vs_focus": _spec(
        "Centroid RMS spot radius in micrometers versus focus shift in mm.",
        {
            **_WAVE,
            "minimumFocus": {"type": "number", "default": -0.1},
            "maximumFocus": {"type": "number", "default": 0.1},
        },
    ),
    "zernike_coefficients": _spec(
        "37 Standard Zernike terms in waves at the image, full circular pupil.", _FIELD
    ),
    "zernike_vs_field": _spec(
        "One Standard Zernike term in waves versus +Y field angle.",
        {**_WAVE, "term": {"type": "integer", "minimum": 1, "maximum": 37, "default": 4}},
    ),
    "psf_cross_section": _spec("Normalized FFT PSF central X section in micrometers.", _FIELD),
    "line_edge_spread": _spec(
        "Incoherent FFT X line or edge response versus Y position in micrometers.",
        {**_FIELD, "spread": {"type": "string", "enum": ["line", "edge"], "default": "line"}},
    ),
}


def _fit(text: str) -> Result:
    residual = re.search(r"RMS fit error\s*:\s*(\S+) waves", text)
    rows = re.findall(r"^\s*Z\s+(\d+)\s+(\S+)\s*:", text, re.M)
    if (
        not residual
        or "Using Zernike Standard polynomials" not in text
        or [int(i) for i, _ in rows] != list(range(1, 38))
    ):
        raise ValueError("expected English 37-term Standard fit with residual")
    return {
        "basis": "Standard",
        "units": "waves",
        "obscuration": 0.0,
        "rms_fit_error": finite(float(residual[1])),
        "terms": [{"term": int(i), "coefficient": finite(float(v))} for i, v in rows],
    }


def _scan(text: str, term: int) -> Result:
    lines = [z.split() for z in text.splitlines() if z.strip()]
    require(
        "Zernike Standard Polynomial" in text and "Field in degrees" in text and "in waves" in text,
        "unrecognized Standard scan",
    )
    # Fit the same 37 terms as the single-field tool, even for low-order output.
    rows = [
        row for row in lines if len(row) == 38 and re.fullmatch(r"[+-]?[0-9.]+[Ee][+-]?\d+", row[0])
    ]
    require(len(rows) == 11, "incomplete Zernike field scan")
    return {
        "basis": "Standard",
        "fit_terms": 37,
        "term": term,
        "units": "waves",
        "field_degrees": [finite(float(z[0])) for z in rows],
        "coefficients": [finite(float(z[term])) for z in rows],
    }


def _map(results: Any) -> Result:
    require(results.NumberOfDataGrids == 1, "missing MTF grid")
    g = results.GetDataGrid(0)
    require(g.Nx == 7 and g.Ny == 5, "unexpected map dimensions")
    v = g.Values
    values = [
        [finite(v[i, j]) if math.isfinite(v[i, j]) else None for j in range(7)] for i in range(5)
    ]
    require(values[2][3] is not None, "no valid center")
    return {
        "x_degrees": [finite(g.MinX + j * g.Dx) for j in range(7)],
        "y_degrees": [finite(g.MinY + i * g.Dy) for i in range(5)],
        "values": values,
        "valid_mask": [[v is not None for v in row] for row in values],
        "units": "modulation",
    }


def _series(results: Any, x_unit: str, y_unit: str, count: int = 1) -> Result:
    require(results.NumberOfDataSeries == count, "unexpected native curve count")
    curves = []
    for i in range(count):
        g = results.GetDataSeries(i)
        labels = list(g.SeriesLabels)
        raw = g.XData.Data
        require(2 <= len(raw) <= 1024 and 1 <= len(labels) <= 64, "unexpected native series size")
        x = list(map(finite, raw))
        y = g.YData.Data
        require(
            y.GetLength(0) == len(x) and y.GetLength(1) == len(labels), "series dimensions disagree"
        )
        columns = [[finite(y[j, k]) for j in range(len(x))] for k in range(len(labels))]
        curves.append(
            {
                "x": x,
                "y_columns": columns,
                "labels": labels,
                "description": str(g.Description)[:256],
            }
        )
    return {
        "series": curves,
        "x_units": x_unit,
        "y_units": y_unit,
        "sampling_kind": "native display samples",
    }


class Quality(CameraAnalysis):
    def check(self, mtf: bool = False) -> None:
        s = sequential(self.system())
        require(str(s.SystemData.Fields.GetFieldType()) == "Angle", "angle fields required")
        require(
            not mtf or str(s.SystemData.Units.MTFUnits) == "CyclesPerMillimeter",
            "cycles/mm required",
        )
        require(s.SystemData.Fields.NumberOfFields <= 64, "at most 64 fields")

    def mtf_map(
        self, *, frequency: float, width: float = 10, height: float = 6, wavelength: int = 1
    ) -> Result:
        self.check(True)
        require(
            0.01 <= frequency <= 1000 and 0 < width <= 120 and 0 < height <= 120,
            "invalid map range",
        )
        return self.run(
            "FftMtfMap",
            wavelength,
            None,
            dict(
                Frequency=frequency,
                X_Field_Width=width,
                Y_Field_Width=height,
                X_Pixels=7,
                Y_Pixels=5,
                MTF_DataType="Average",
                SampleSize="S_64x64",
                UsePolarization=False,
                RemoveVignetting=True,
            ),
            _map,
        )

    def huygens(self, *, frequency1: float, frequency2: float, wavelength: int = 1) -> Result:
        self.check(True)
        require(0.01 <= frequency1 < frequency2 <= 1000, "expected two increasing frequencies")
        settings = dict(
            SampleSize="S_128x128",
            ScanType="Plus_Y",
            UsePolarization=False,
            RemoveVignetting=True,
            FieldDensity=10,
            ImageDelta=0.0,
            Freq_1=frequency1,
            Freq_2=frequency2,
            Freq_3=0.0,
            Freq_4=0.0,
            Freq_5=0.0,
            Freq_6=0.0,
        )
        return self.run(
            "HuygensMtfvsField",
            wavelength,
            None,
            settings,
            lambda r: _series(r, "relative field", "modulation", 2),
        )

    def rms(self, wavelength: int, focus: tuple[float, float] | None = None) -> Result:
        self.check()
        settings: Result = dict(
            Data="SpotRadius",
            ReferTo="Centroid",
            Method="GaussQuad",
            RayDensity="RayDens_3",
            ShowDiffractionLimit=False,
            UsePolarization=False,
        )
        if focus:
            lo, hi = focus
            require(-10 <= lo < hi <= 10, "expected increasing bounds within +/-10 mm")
            settings.update(MinimumFocus=lo, MaximumFocus=hi, FocusDensity="FocusDens_15")
        else:
            settings.update(
                Orientation="Plus_Y", RemoveVignettingFactors=True, FieldDensity="FieldDens_75"
            )
        result = self.run(
            "RMSFocus" if focus else "RMSField",
            wavelength,
            None,
            settings,
            lambda r: _series(r, "mm" if focus else "degrees", "um"),
        )
        if focus:
            x = result["series"][0]["x"]
            require(math.isclose(x[0], lo) and math.isclose(x[-1], hi), "focus bounds mismatch")
        return result

    def rms_field(self, *, wavelength: int = 1) -> Result:
        return self.rms(wavelength)

    def rms_focus(
        self, *, wavelength: int = 1, minimum_focus: float = -0.1, maximum_focus: float = 0.1
    ) -> Result:
        return self.rms(wavelength, (minimum_focus, maximum_focus))

    def fit(self, *, field: int = 1, wavelength: int = 1) -> Result:
        return self.run(
            "ZernikeStandardCoefficients",
            wavelength,
            field,
            dict(
                SampleSize="S_64x64",
                ReferenceOBDToVertex=False,
                Sx=0.0,
                Sy=0.0,
                Sr=1.0,
                MaximumNumberOfTerms=37,
            ),
            lambda r: _fit(AnalysisRunner.extract_text(r)),
        )

    def scan(self, *, term: int = 4, wavelength: int = 1) -> Result:
        self.check()
        require(1 <= term <= 37, "invalid Standard term")
        return self.run(
            "ZernikeCoefficientsVsField",
            wavelength,
            None,
            dict(
                SampleSize="S_64x64",
                FieldScanDirection="Plus_Y",
                ZernikeCoefficientType="Standard",
                Coefficients="1-37",
                FieldDensity=10,
            ),
            lambda r: _scan(AnalysisRunner.extract_text(r), term),
        )

    def section(self, *, field: int = 1, wavelength: int = 1) -> Result:
        return self.run(
            "FftPsfCrossSection",
            wavelength,
            field,
            dict(
                SampleSize="S_64x64",
                Type="X_Linear",
                RowCol=0,
                Normalize=True,
                UsePolarization=False,
            ),
            lambda r: _series(r, "um", "normalized intensity"),
        )

    def spread(self, *, field: int = 1, wavelength: int = 1, spread: str = "line") -> Result:
        require(spread in ("line", "edge"), "use line or edge")
        return self.run(
            "FftPsfLineEdgeSpread",
            wavelength,
            field,
            dict(
                SampleSize="S_64x64",
                Type="X_Linear",
                Spread=spread.title(),
                UseCoherentPSF=False,
                UsePolarization=False,
            ),
            lambda r: _series(r, "um", "normalized response"),
        )


def build_operation_map(system: Any, api: Any, ownership: Any) -> dict[str, Any]:
    q = Quality(system, api)
    return {
        "mtf_map": q.mtf_map,
        "huygens_mtf_vs_field": q.huygens,
        "rms_vs_field": q.rms_field,
        "rms_vs_focus": q.rms_focus,
        "zernike_coefficients": q.fit,
        "zernike_vs_field": q.scan,
        "psf_cross_section": q.section,
        "line_edge_spread": q.spread,
    }
