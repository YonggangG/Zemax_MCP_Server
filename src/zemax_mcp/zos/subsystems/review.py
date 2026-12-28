"""Read-only sequential review; all native work is scoped to one owned scratch copy."""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from itertools import pairwise
from typing import Any

from pydantic import ValidationError

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.protocol import ApplicationOwnership

from .analysis import AnalysisSubsystem
from .diagnostics import Diagnostics, finite, require, sequential
from .review_models import (
    GLOBAL,
    UNITS,
    Evidence,
    Identity,
    Measurement,
    Request,
    Result,
    Spec,
    camera_checklist,
    digest,
    evaluate,
    overall,
    schema,
)

Data = dict[str, Any]
SPECS: dict[str, tuple[str, str, Data, tuple[str, ...]]] = {
    "performance_summary": (
        "Measure selected sequential metrics at existing focus on an owned copy.",
        "analysis",
        {"request": schema(Request)},
        (),
    ),
    "verify_spec": (
        "Check inline inclusive requirements on an owned copy; incomplete evidence is UNKNOWN.",
        "analysis",
        {"spec": schema(Spec)},
        ("spec",),
    ),
}


def interpolate(x: list[float], y: list[float], target: float) -> float:
    require(
        bool(x)
        and len(x) == len(y)
        and all(math.isfinite(v) for v in x)
        and all(a < b for a, b in pairwise(x))
        and x[0] <= target <= x[-1],
        "outside native domain or invalid axis",
    )
    i = bisect_left(x, target)
    if x[i] == target:
        return finite(y[i])
    return finite(y[i - 1] + (y[i] - y[i - 1]) * (target - x[i - 1]) / (x[i] - x[i - 1]))


def coordinates(s: Any) -> Data:
    d = s.SystemData
    f = d.Fields
    w = d.Wavelengths
    fs = [f.GetField(i + 1) for i in range(f.NumberOfFields)]
    waves = [w.GetWavelength(i + 1) for i in range(w.NumberOfWavelengths)]
    return {
        "configuration": int(s.MCE.CurrentConfiguration),
        "fieldType": str(f.GetFieldType()),
        "normalization": str(f.Normalization),
        "fields": [
            {
                "x": v.X,
                "y": v.Y,
                "weight": v.Weight,
                "ignore": bool(v.Ignore),
                "vignette": [v.VDX, v.VDY, v.VCX, v.VCY, v.VAN],
            }
            for v in fs
        ],
        "waves": [
            {"um": v.Wavelength, "weight": v.Weight, "primary": bool(v.IsPrimary)} for v in waves
        ],
        "aiming": str(d.RayAiming.RayAiming),
        "afocal": bool(d.Aperture.AFocalImageSpace),
        "lensUnits": str(d.Units.LensUnits),
        "frequencyUnits": str(d.Units.MTFUnits),
    }


def identity(s: Any) -> Identity:
    rows = []
    for i in range(s.LDE.NumberOfSurfaces):
        r = s.LDE.GetSurfaceAt(i)
        rows.append(
            [
                str(getattr(r, k))
                for k in (
                    "TypeName",
                    "Radius",
                    "Thickness",
                    "Material",
                    "SemiDiameter",
                    "Conic",
                    "IsStop",
                    "Coating",
                )
            ]
        )
        tilt = r.TiltDecenterData
        rows[-1].extend(
            str(getattr(tilt, side + term))
            for side in ("BeforeSurface", "AfterSurface")
            for term in ("TiltX", "TiltY", "TiltZ", "DecenterX", "DecenterY")
        )
        rows[-1].append(str(r.ApertureData.CurrentType))
        if "Asphere" in str(r.TypeName):
            rows[-1].extend(str(r.GetCellAt(j).Value) for j in range(12, 20))
    d = s.SystemData
    return Identity(
        fingerprint=digest(
            [
                coordinates(s),
                rows,
                str(d.Aperture.ApertureValue),
                str(d.Aperture.ApertureType),
                str(d.Environment.Temperature),
                s.MCE.NumberOfConfigurations,
            ]
        ),
        configuration=s.MCE.CurrentConfiguration,
        systemId=s.SystemID,
        dirty=s.NeedsSave,
    )


@contextmanager
def isolated(s: Any, ownership: Any) -> Iterator[tuple[Any, Identity]]:
    require(ownership == ApplicationOwnership.OWNED, "owned standalone required")
    sequential(s)
    before = identity(s)
    file = s.SystemFile
    windows = s.Analyses.NumberOfAnalyses
    copy = s.CopySystem()
    require(copy is not None and copy.SystemID != s.SystemID, "distinct scratch system required")
    try:
        yield copy, before
    finally:
        if copy.Close(False) is False:
            raise BackendError("review", "copy cleanup failed")
        require(
            identity(s) == before
            and file == s.SystemFile
            and windows == s.Analyses.NumberOfAnalyses,
            "original state changed",
        )


def normalized(c: Data, index: int) -> tuple[float, float]:
    fs = c["fields"]
    f = fs[index - 1]
    require(not f["ignore"] and not any(v["ignore"] for v in fs), "ignored field")
    if c["normalization"] == "Radial":
        scale = max(math.hypot(v["x"], v["y"]) for v in fs) or 1
        return f["x"] / scale, f["y"] / scale
    require(c["normalization"] == "Rectangular", "unsupported normalization")
    return (
        f["x"] / (max(abs(v["x"]) for v in fs) or 1),
        f["y"] / (max(abs(v["y"]) for v in fs) or 1),
    )


def rays(a: AnalysisSubsystem, h: tuple[float, float], wave: int, stop: int = -1) -> list[Data]:
    pupil = [(0, 0), (0.95, 0), (-0.95, 0), (0, 0.95), (0, -0.95)]
    rows = list(
        a.batch_ray_trace(rays=[[*h, *p] for p in pupil], wavelength=wave, to_surface=stop)[
            "results"
        ]
    )
    require(
        len(rows) == len(pupil) and all(r["success"] and not r["error_code"] for r in rows),
        "failed pupil ray",
    )
    return rows


def curve(
    s: Any,
    a: AnalysisSubsystem,
    m: Measurement,
    i: int,
    w: int,
    c: Data,
    *,
    full_series: bool = False,
) -> Data:
    mtf = m.metric == "mtf"
    fft = m.method == "fft"
    dist = m.metric == "distortion"
    if mtf:
        require(c["frequencyUnits"] == "CyclesPerMillimeter", "requires image cycles/mm")
        window = s.Analyses.New_FftMtf() if fft else s.Analyses.New_HuygensMtf()
    else:
        require(
            w > 0
            and c["fieldType"] == "Angle"
            and all(f["x"] == 0 and f["y"] >= 0 for f in c["fields"]),
            "requires monochromatic +Y angles",
        )
        window = (
            s.Analyses.New_FieldCurvatureAndDistortion()
            if dist
            else s.Analyses.New_RelativeIllumination()
        )
    try:
        k = window.GetSettings().__implementation__
        k.Reset()
        a._set_selector(k.Wavelength, w, "wavelength")
        if mtf:
            k.Field.SetFieldNumber(i)
            k.MaximumFrequency = 0.0 if full_series else max(100.0, float(m.frequency or 0) * 1.25)
            k.UsePolarization = False
            size = a._sample_size(m.sampling)
            if fft:
                k.ShowDiffractionLimit = False
                k.SampleSize = size
                require(
                    k.SampleSize == size and k.Surface.GetSurfaceNumber() == 0,
                    "unexpected FFT settings",
                )
            else:
                k.Configuration = c["configuration"]
                k.PupilSampleSize = size
                k.ImageSampleSize = size
                k.ImageDelta = 0.0
                require(
                    k.Configuration == c["configuration"]
                    and k.PupilSampleSize == k.ImageSampleSize == size,
                    "unexpected Huygens settings",
                )
            require(
                str(k.Type) == "Modulation" and k.Field.GetFieldNumber() == i,
                "unexpected MTF selector",
            )
        elif dist:
            k.Distortion = a._api().Analysis.Settings.Aberrations.Distortions.F_TanTheta
        else:
            k.LogScale = False
            k.RemoveVignettingFactors = False
        require(k.Wavelength.GetWavelengthNumber() == w, "unexpected wavelength")
        window.ApplyAndWaitForCompletion()
        r = window.GetResults()
        require(r.NumberOfDataSeries == 1, "ambiguous native series")
        g = r.GetDataSeries(0)
        x = list(g.XData.Data)
        y = g.YData.Data
        labels = list(g.SeriesLabels)
        require(y.GetLength(0) == len(x) and y.GetLength(1) == len(labels), "invalid dimensions")
        if mtf:
            require(sorted(labels) == ["Sagittal", "Tangential"], "missing S/T labels")
        else:
            require("Y" in str(g.XLabel), "unexpected field axis")
        if full_series:
            require(
                1 < len(x) <= 10000 and all(u < v for u, v in pairwise(x)), "invalid curve axis"
            )
            return {
                label: [(finite(x[j]), finite(y[j, col])) for j in range(len(x))]
                for col, label in enumerate(labels)
                if label
                in ("Tangential", "Sagittal", "Tan Shift", "Sag Shift", "Distortion", "Rel. Ill")
            }
        target = float((m.frequency or 0) if mtf else c["fields"][i - 1]["y"])
        return {
            label: interpolate(x, [float(y[j, col]) for j in range(len(x))], target)
            for col, label in enumerate(labels)
            if mtf or label in ("Distortion", "Rel. Ill")
        }
    finally:
        window.Close()


def measure(s: Any, api: Callable[[], Any], c: Data, m: Measurement, i: int, w: int) -> Data:
    require(c["lensUnits"] == "Millimeters" and not c["afocal"], "requires focal mm system")
    a = AnalysisSubsystem(lambda: s, api)
    d = Diagnostics(lambda: s, api)
    name = m.metric
    require(name in UNITS, "unsupported metric")
    if m.operand:
        op = m.operand
        if op.operandType == "REAY":
            wave = op.int2 or next(j for j, v in enumerate(c["waves"], 1) if v["primary"])
            trace = a.batch_ray_trace(
                rays=[[op.data1, op.data2, op.data3, op.data4]], wavelength=wave, to_surface=op.int1
            )["results"][0]
            require(
                trace["success"] and not trace["error_code"] and not trace["vignette_code"],
                "invalid REAY ray",
            )
        return {
            "value": d.evaluate(
                operand_type=op.operandType,
                **op.model_dump(exclude={"schemaVersion", "operandType"}),
            )["value"]
        }
    if name == "efl":
        require(w > 0, "EFFL requires one wavelength")
        return {"value": d.evaluate(operand_type="EFFL", int2=w)["value"]}
    if name == "working_fno":
        require(w > 0 and c["waves"][w - 1]["primary"], "real working F/# is primary only")
        return {"value": d.first_order()["real_working_f_number"]}
    if name in ("total_track", "bfl"):
        last = s.LDE.NumberOfSurfaces - 2
        if name == "total_track":
            return {"value": sum(s.LDE.GetSurfaceAt(j).Thickness for j in range(1, last + 1))}
        require(
            w > 0
            and c["fields"][0]["x"] == c["fields"][0]["y"] == 0
            and c["fieldType"] == "Angle"
            and s.LDE.GetSurfaceAt(0).Thickness >= 1e18
            and not s.LDE.GetSurfaceAt(last).Material,
            "BFL requires axial infinity, air image space",
        )
        r = a.batch_ray_trace(
            rays=[[0, 0, 0, 0.01]], ray_type="Paraxial", wavelength=w, to_surface=last
        )["results"][0]
        require(
            r["success"] and not r["error_code"] and not r["vignette_code"] and r["m"] != 0,
            "invalid paraxial ray",
        )
        return {"value": r["z"] - r["y"] * r["n"] / r["m"]}
    h = normalized(c, i)
    waves = [w] if w else [j for j, v in enumerate(c["waves"], 1) if v["weight"] > 0]
    require(bool(waves), "no weighted waves")
    traced = [r for j in waves for r in rays(a, h, j)]
    if name == "vignetting":
        require(w > 0, "sample vignetting per wave")
        return {"value": 100 * sum(bool(r["vignette_code"]) for r in traced) / len(traced)}
    require(not any(r["vignette_code"] for r in traced[::5]), "vignetted chief ray")
    if name in ("mtf", "relative_illumination", "distortion"):
        data = curve(s, a, m, i, w, c)
        if name == "mtf":
            return {"T": data["Tangential"], "S": data["Sagittal"]}
        return {"value": data["Distortion" if name == "distortion" else "Rel. Ill"]}
    spot = name == "rms_spot"
    operand = getattr(api().Editors.MFE.MeritOperandType, "RSCE" if spot else "RWCE")
    value = finite(s.MFE.GetOperandValue(operand, m.sampling, w, *h, 0.0, 0.0, 0.0, 0.0))
    require(value >= 0, "invalid RMS")
    if name == "strehl":
        require(w > 0 and value <= 0.1, "Marechal estimate requires monochromatic RMS <= 0.1 waves")
        value = math.exp(-((2 * math.pi * value) ** 2))
    return {"value": value * 1000 if spot else value}


def collect(s: Any, api: Callable[[], Any], c: Data, m: Measurement) -> list[Result]:
    rows = []
    wave = m.wavelength or (
        "polychromatic" if m.metric in ("mtf", "rms_spot", "rms_wfe") else "primary"
    )
    w = (
        next((j for j, v in enumerate(c["waves"], 1) if v["primary"]), -1)
        if wave == "primary"
        else 0
        if wave == "polychromatic"
        else int(wave)
    )
    if m.operand and m.operand.int2:
        w = m.operand.int2
    for i in [0] if m.metric in GLOBAL else m.fields or list(range(1, len(c["fields"]) + 1)):
        sample: Data = {
            "configuration": c["configuration"],
            "frequency": m.frequency,
            "frequencyUnit": m.frequencyUnit,
            "method": m.method or m.metric,
            "sampling": m.sampling,
            "field": i or None,
            "fieldType": c["fieldType"],
            "coordinates": c["fields"][i - 1] if 0 < i <= len(c["fields"]) else None,
            "wavelength": w or "polychromatic",
            "spectrum": c["waves"]
            if not w
            else c["waves"][w - 1]
            if 0 < w <= len(c["waves"])
            else None,
        }
        if m.metric == "total_track" or (m.operand and m.operand.operandType == "CTVA"):
            sample.update(wavelength=None, spectrum=None)
        reason = None
        values: Data = {}
        try:
            require(i <= len(c["fields"]) and 0 <= w <= len(c["waves"]), "missing selector")
            values = measure(s, api, c, m, i, w)
        except BackendError as e:
            reason = e.message
        except Exception:
            reason = "native sample unavailable"
        for key in list[str](m.directions or []) or ["value"]:
            v = values.get(key)
            ok = v is not None and math.isfinite(v)
            rows.append(
                Result(
                    sample={**sample, "direction": None if key == "value" else key},
                    value=v if ok else None,
                    kind="missing"
                    if not ok
                    else "estimated"
                    if m.metric in ("strehl", "vignetting")
                    else "measured",
                    reason=reason if ok or reason else "invalid native sample",
                )
            )
    return rows


def run(s: Any, api: Callable[[], Any], owner: Any, request: Request | Spec) -> Data:
    metrics = (
        list[Measurement](request.requirements) if isinstance(request, Spec) else request.expand()
    )
    configs = request.configurations or [s.MCE.CurrentConfiguration]
    groups: list[list[Result]] = [[] for _ in metrics]
    settings: list[Data] = []
    budget = 0
    with isolated(s, owner) as (copy, original):
        for n in configs:
            require(n <= copy.MCE.NumberOfConfigurations, "unknown configuration")
            copy.MCE.SetCurrentConfiguration(n)
            require(copy.MCE.CurrentConfiguration == n, "configuration readback failed")
            c = coordinates(copy)
            settings.append({"context": c, "fingerprint": identity(copy).fingerprint})
            for metric, group in zip(metrics, groups, strict=True):
                budget += 1 if metric.metric in GLOBAL else len(metric.fields or c["fields"])
                require(
                    budget <= 128 and len(c["waves"]) <= 32,
                    "split request: 128 measurements, 32 waves maximum",
                )
                if (
                    isinstance(request, Spec)
                    and request.camera
                    and request.camera.distortionConvention == "f_theta"
                    and metric.metric == "distortion"
                ):
                    group.extend(
                        Result(
                            sample={"configuration": n, "field": i},
                            value=None,
                            kind="missing",
                            reason="f_theta unsupported; review measures f_tan_theta",
                        )
                        for i in metric.fields or range(1, len(c["fields"]) + 1)
                    )
                else:
                    group.extend(collect(copy, api, c, metric))
    details = [
        {
            "settings": m.model_dump(exclude_none=True),
            "method": {
                "strehl": "estimated extended Marechal from RWCE; RMS <=0.1 waves",
                "rms_wfe": "RWCE",
                "rms_spot": "RSCE",
                "vignetting": "five pupil probes after field factors",
                "distortion": "F tan theta signed",
                "bfl": "paraxial axial intercept from last vertex",
                "total_track": "signed vertex sum S1 to image",
            }.get(m.metric, m.method or m.metric),
            "unit": UNITS.get(m.metric),
            "samples": [r.model_dump() for r in rows],
        }
        for m, rows in zip(metrics, groups, strict=True)
    ]
    proof = Evidence(
        design=original,
        specHash=digest(request.model_dump()),
        settingsHash=digest([settings, [m.model_dump() for m in metrics]]),
    )
    output: Data = {
        "schemaVersion": "1.0",
        "evidence": proof.model_dump(),
        "contexts": settings,
        "metrics": details,
        "complete": all(rows and all(r.value is not None for r in rows) for rows in groups),
    }
    if isinstance(request, Spec):
        if request.camera is not None:
            checklist = camera_checklist(request)
            output["cameraChecklist"] = checklist
            weights = request.camera.spectralWeights
            if weights:
                for entry in settings:
                    ctx = entry["context"]
                    actual = [wave["weight"] for wave in ctx["waves"]]
                    if actual != weights:
                        checklist["advisories"].append(
                            f"Configuration {ctx['configuration']}: model weights differ"
                        )
        verdicts = [
            evaluate(rule, rows) for rule, rows in zip(request.requirements, groups, strict=True)
        ]
        output.update(verdict=overall(verdicts), requirements=[v.model_dump() for v in verdicts])
    return output


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    def summary(*, request: Data | None = None) -> Data:
        try:
            return run(
                system(),
                api,
                ownership(),
                Request.model_validate({} if request is None else request),
            )
        except ValidationError as e:
            raise BackendError("performance_summary", e.errors()[0]["msg"]) from None

    def verify(*, spec: Data) -> Data:
        try:
            return run(system(), api, ownership(), Spec.model_validate(spec))
        except ValidationError as e:
            raise BackendError("verify_spec", e.errors()[0]["msg"]) from None

    return {"performance_summary": summary, "verify_spec": verify}
