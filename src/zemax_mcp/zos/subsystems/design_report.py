"""One immutable, private report from an owned sequential copy at existing focus."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

from pydantic import Field, model_validator

from zemax_mcp.errors import BackendError
from zemax_mcp.report_html import chart, details, heatmap, render, table, text

from . import engineering, review, yield_study
from .analysis import AnalysisSubsystem
from .audit import Policy, audit
from .camera_analysis import CameraAnalysis
from .candidates import loaded
from .diagnostics import Diagnostics, require
from .exchange import _destination, _stage
from .report_optics import Line, average_half, display_curves, layout
from .review_models import Measurement, Model, Spec, schema
from .settings_lde import SettingsLDEOperations
from .snapshots import Data, Snapshots


class Report(Model):
    filePath: str = Field(min_length=1, max_length=1024)
    label: str = Field(default="Sequential design", max_length=120)
    frequency: float | None = Field(
        default=None,
        gt=0,
        le=1000,
        description="Explicit override. Default: Nyquist/2 or mean MTF50.",
    )
    pixelPitchUm: float | None = Field(default=None, gt=0, le=10000)
    halfFocusMm: float = Field(default=0.05, ge=1e-6, le=10)
    spec: Spec | None = None
    policy: Policy = Field(default_factory=Policy)
    baselineId: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    tolerance: yield_study.Study | None = None
    thermal: engineering.Thermal | None = None

    @model_validator(mode="after")
    def matching(self) -> Report:
        if self.baselineId and not self.spec:
            raise ValueError("comparison requires spec")
        for study in (self.tolerance, self.thermal):
            if study and study.spec != self.spec:
                raise ValueError("study spec must match report spec")
        return self


SPECS = {
    "design_report": (
        "Private standalone optical review HTML including prescription. New local file only.",
        "analysis",
        {"request": schema(Report)},
        ("request",),
    )
}


def _points(a: AnalysisSubsystem, c: Data, i: int, w: int, airy: float) -> tuple[str, float | None]:
    hx, hy = review.normalized(c, i)
    pupil = [(0.0, 0.0)] + [
        (x / 6, y / 6) for x in range(-6, 7) for y in range(-6, 7) if 0 < x * x + y * y <= 36
    ]
    rays = a.batch_ray_trace(rays=[[hx, hy, x, y] for x, y in pupil], wavelength=w)["results"]
    require(len(rays) == len(pupil), "incomplete spot trace")
    valid = [r for r in rays if r["success"] and not r["error_code"] and not r["vignette_code"]]
    require(bool(valid), "no valid spot rays")
    x, y = [sum(r[k] for r in valid) / len(valid) for k in ("x", "y")]
    pts = [(1000 * (r["x"] - x), 1000 * (r["y"] - y)) for r in valid]
    r = rays[0]
    angle = (
        math.degrees(math.atan2(math.hypot(r["l"], r["m"]), abs(r["n"]))) if r in valid else None
    )
    return chart(
        f"F{i} · centroid X/Y (µm)",
        {f"{len(valid)}/{len(rays)} valid rays": pts},
        scatter=True,
        airy=airy,
    ), angle


def _grid(panels: list[str]) -> str:
    return '<div class="grid">' + "".join(panels) + "</div>"


def _comparison(v: Snapshots, s: Any, q: Report, result: Data) -> str:
    if not q.baselineId or not q.spec:
        return "No baseline selected."
    with loaded(v, q.baselineId) as base:

        def context(lens: Any) -> list[Any]:
            d = lens.SystemData
            return [
                review.coordinates(lens),
                str(d.Aperture.ApertureType),
                d.Aperture.ApertureValue,
                d.Environment.Temperature,
                d.Environment.Pressure,
            ]

        require(context(s) == context(base), "baseline has incompatible optical settings")
        other = review.run(base, v.backend._api, v.backend.ownership, q.spec)
    rows = []
    for old, new in zip(other["requirements"], result["requirements"], strict=True):
        delta = new["margin"] - old["margin"] if old["complete"] and new["complete"] else None
        rows.append(
            dict(
                id=new["id"],
                unit=new["unit"],
                baseline=old["actual"],
                current=new["actual"],
                marginChange=delta,
                previous=old["verdict"],
                now=new["verdict"],
            )
        )
    return (
        "Baseline "
        + text(q.baselineId)
        + " · worst samples can differ. Positive margin change is better."
        + table(rows, "id unit baseline current marginChange previous now")
    )


def generate(v: Snapshots, *, request: Data) -> Data:
    q = Report.model_validate(request)
    target = _destination("design_report", q.filePath, ".html")
    source = v.backend._require_system()
    owner = v.backend.ownership
    api = v.backend._api
    missing: list[str] = []
    sections: dict[str, str] = {}

    def panel(label: str, fn: Callable[[], str]) -> str:
        try:
            return fn()
        except (BackendError, KeyError, ValueError, ArithmeticError, ImportError) as exc:
            if any(
                k in str(exc).lower()
                for k in (
                    "cleanup",
                    "release analysis",
                    "original state",
                    "original optical",
                    "close failed",
                )
            ):
                raise
            missing.append(label)
            return f'<p class="warning">{text(label)} unavailable. Check settings or extras.</p>'

    with review.isolated(source, owner) as (s, original):
        c = review.coordinates(s)
        fs = c["fields"]
        cfg = c["configuration"]
        require(
            not s.IsProjectDirectory
            and c["lensUnits"] == "Millimeters"
            and not c["afocal"]
            and c["frequencyUnits"] == "CyclesPerMillimeter"
            and c["fieldType"] == "Angle",
            "requires non-project focal mm system with angle fields and cycles/mm",
        )
        require(
            1 <= len(fs) <= 6
            and len(c["waves"]) <= 16
            and s.LDE.NumberOfSurfaces <= 64
            and all(f["x"] == 0 and f["y"] >= 0 and not f["ignore"] for f in fs),
            "requires 1-6 active +Y fields, <=16 waves and <=64 surfaces",
        )
        require(
            q.policy.configuration in (None, cfg)
            and (not q.spec or q.spec.configurations in (None, [cfg])),
            "report covers active configuration only",
        )
        wave = next(i for i, r in enumerate(c["waves"], 1) if r["primary"])
        ids = list(range(1, len(fs) + 1))
        a = AnalysisSubsystem(lambda: s, api)
        cam = CameraAnalysis(lambda: s, api)
        first = Diagnostics(lambda: s, api).first_order()
        sections["Design identification"] = (
            f"<b>{text(q.label)}</b> · {datetime.now(UTC).isoformat()} · "
            f"configuration {cfg} · {text(c['aiming'])} aiming · existing focus<br>"
            f"OpticStudio {text(v.engine())} · {original.fingerprint}"
            + table([first], "efl real_working_f_number paraxial_image_height")
            + f"mm. Primary wave {wave}: {text(c['waves'][wave - 1]['um'])} µm. Fields in degrees."
            + table(fs, "x y weight")
            + details(c)
        )
        report = review.run(s, api, owner, q.spec) if q.spec else {}
        verdict = report.get("verdict", "UNKNOWN")
        sections["Optical specifications"] = (
            table(report["requirements"], "id metric unit bounds actual margin worstSample verdict")
            + details(q.spec.model_dump())
            + details(report)
            if q.spec
            else "Not supplied. Diagnostic plots do not define acceptance limits."
        )

        sections["Lens layout"] = panel("Vector layout", lambda: layout(s, a, c, wave))
        airy = 1.22 * c["waves"][wave - 1]["um"] * abs(first["real_working_f_number"])
        require(math.isfinite(airy) and airy > 0, "invalid Airy reference")
        curves: dict[int, dict[str, Line]] = {}
        rows = SettingsLDEOperations(lambda: s, api).lde_summary()["surfaces"]
        sections["Prescription table"] = (
            "LDE summary · mm · plano = 1e20 · excludes comments and higher-order parameters."
            + table(
                rows, "surface_number type radius thickness material semi_diameter conic is_stop"
            )
        )
        spots = []
        angles = []
        mtfs = []
        focus = []
        maps = []
        field_curves: dict[str, list[tuple[float, float]]] = {"Sagittal": [], "Tangential": []}

        def spot(i: int) -> str:
            figure, angle = _points(a, c, i, wave, airy)
            if angle is None:
                missing.append(f"Chief F{i}")
            else:
                angles.append((fs[i - 1]["y"], angle))
            return figure

        def mtf(i: int) -> str:
            m = Measurement(
                metric="mtf",
                method="fft",
                sampling=3,
                frequency=1.0,
                frequencyUnit="cycles/mm",
                directions=["S", "T"],
                wavelength="primary",
            )
            lines = review.curve(s, a, m, i, wave, c, full_series=True)
            curves[i] = lines
            shown, caption = display_curves(lines)
            return chart(f"F{i} · cycles/mm → modulation · {caption}", shown)

        def through(i: int, freq: float) -> str:
            data = cam.focus(frequency=freq, field=i, wavelength=wave, delta_focus=q.halfFocusMm)
            return chart(
                f"F{i} · {freq:.5g} cycles/mm · focus offset (mm) → modulation",
                {
                    k: list(zip(data["focus"], r["modulation"], strict=True))
                    for k, r in data["curves"].items()
                },
            )

        def wave_map(i: int) -> str:
            return heatmap(cam.wavefront(field=i, wavelength=wave), f"F{i} · exit pupil")

        for i in ids:
            spots.append(panel(f"Spot F{i}", partial(spot, i)))
            mtfs.append(panel(f"MTF F{i}", partial(mtf, i)))

            maps.append(
                panel(
                    f"Wavefront F{i}",
                    partial(wave_map, i),
                )
            )
        pitch = q.spec.camera.pixelPitchUm if q.spec and q.spec.camera else None
        if q.pixelPitchUm and pitch:
            require(q.pixelPitchUm == pitch, "conflicting pixel pitch values")
        pitch = q.pixelPitchUm or pitch
        freq = q.frequency
        method = "Explicit override"
        if freq is None:
            if pitch:
                freq = 250 / pitch
                method = f"Nyquist/2 · {pitch:g} µm pitch"
            else:
                method = "Mean MTF50 · equal weight across all fields and S/T"
                if len(curves) == len(ids):
                    freq = average_half(
                        [line for field in curves.values() for line in field.values()]
                    )
        if freq is not None and not 0.001 <= freq <= 10000:
            freq = None
        if freq is not None:
            for i in ids:
                for key, line in curves.get(i, {}).items():
                    x, y = zip(*line, strict=True)
                    if x[0] <= freq <= x[-1]:
                        field_curves[key].append(
                            (fs[i - 1]["y"], review.interpolate(list(x), list(y), freq))
                        )
                    else:
                        missing.append(f"MTF F{i} {key} outside domain")
                focus.append(panel(f"Focus F{i}", partial(through, i, freq)))
        sections["Spot diagrams"] = (
            "Primary · centroid · dashed Airy radius ≈ 1.22 λ times real working F/# "
            "(circular pupil, common nominal reference)." + _grid(spots)
        )
        sections["MTF curves"] = (
            "FFT · primary wavelength · 128 x 128. First S/T 0.2 crossings; "
            "full native range when a crossing is absent." + _grid(mtfs)
        )
        if freq is None:
            missing.extend(["MTF vs field", "Through-focus MTF"])
            reason = text(method) + ": frequency unavailable. No extrapolation or fixed fallback."
            sections["MTF vs. field"] = sections["Through-focus MTF"] = reason
        else:
            sections["MTF vs. field"] = text(method) + panel(
                "MTF vs field",
                lambda: chart(
                    f"Y angle (°) → modulation at {freq:.5g} cycles/mm",
                    {k: sorted(line) for k, line in field_curves.items()},
                ),
            )
            sections["Through-focus MTF"] = (
                f"{method} · {freq:.5g} cycles/mm · primary FFT, 11 planes." + _grid(focus)
            )
        sections["Wavefront maps"] = (
            "Primary wavelength · 32 x 32 · tilt retained · individual scales." + _grid(maps)
        )

        def curvature() -> str:
            lines = review.curve(
                s, a, Measurement(metric="distortion"), 1, wave, c, full_series=True
            )
            return _grid(
                [
                    chart(
                        "Y angle (°) → focus shift (mm)",
                        {k: lines[k] for k in ("Tan Shift", "Sag Shift")},
                    ),
                    chart(
                        "Y angle (°) → F tan θ distortion (%)", {"Distortion": lines["Distortion"]}
                    ),
                ]
            )

        sections["Field curvature and distortion"] = panel("Primary curvature", curvature)
        sections["Relative illumination"] = panel(
            "Illumination",
            lambda: chart(
                "Y angle (°) → relative illumination (fraction)",
                review.curve(
                    s, a, Measurement(metric="relative_illumination"), 1, wave, c, full_series=True
                ),
            ),
        )
        sections["Chief-ray angle"] = panel(
            "Chief-ray angle",
            lambda: chart(
                "Y angle (°) → unsigned angle to local image Z (°)", {"Primary": sorted(angles)}
            ),
        )
        checks = audit(s, api, owner, q.policy)
        findings = [r for r in checks["checks"] if r["status"] != "PASS"]
        sections["Manufacturing audit"] = (
            f"{len(findings)} findings or unevaluated checks. Sampled screening only."
            + table(
                findings, "id surface field status measured comparison threshold severity action"
            )
            + details(checks)
        )
        sections["Tolerance results"] = "Not requested. No manufacturing yield inferred."
        if q.tolerance:
            trials = yield_study.study(s, api, owner, q.tolerance)
            sections["Tolerance results"] = (
                "Uniform thickness draws · full spec, not native criterion yield."
                + table(
                    [trials["summary"]],
                    "attempted valid passed failed unresolved yield wilson95 verdict",
                )
                + details(trials)
            )
        sections["Thermal results"] = "Not requested. No thermal acceptance inferred."
        if q.thermal:
            engineering.supported(s, api, owner)
            hot = engineering.thermal(s, api, owner, q.thermal)
            temps = [
                dict(
                    temperatureC=r["temperatureC"],
                    travelMm=r["travelMm"],
                    withinTravel=r["withinTravel"],
                    fixed=r["fixed"]["verdict"],
                    compensated=r["compensated"]["verdict"],
                )
                for r in hot["rows"]
            ]
            sections["Thermal results"] = (
                chart(
                    "Temperature (°C) → compensation travel (mm)",
                    {"Quick focus": sorted((r["temperatureC"], r["travelMm"]) for r in temps)},
                )
                + table(temps, "temperatureC travelMm withinTravel fixed compensated")
                if temps
                else "UNKNOWN"
            ) + details(hot)
        sections["Comparison and final verdict"] = (
            _comparison(v, s, q, report)
            + f"<h3>Nominal optical specification: {text(verdict)}</h3>"
            "Only supplied requirements govern this verdict. Review audit, "
            "coverage, thermal and yield independently. No design promoted."
            + details({"unavailable": missing})
        )
        require(
            s.MCE.CurrentConfiguration == cfg
            and review.identity(s).fingerprint == original.fingerprint,
            "report context changed",
        )
    html = render(sections, verdict, missing).encode("utf8")
    require(len(html) <= 16 << 20, "report too large")
    with _stage("design_report", target) as path:
        path.write_bytes(html)
    return {
        "filePath": str(target),
        "bytes": len(html),
        "sections": list(sections),
        "unavailable": missing,
        "nominalVerdict": verdict,
        "evaluationFrequency": freq,
        "frequencyMethod": method,
        "airyRadiusUm": airy,
        "fingerprint": original.fingerprint,
    }
