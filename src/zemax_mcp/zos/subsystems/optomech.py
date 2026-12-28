"""Centered sequential optical handoff and single-interface reflection estimates."""

from __future__ import annotations

import contextlib
import csv
import itertools
import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, ValidationError

from zemax_mcp.errors import BackendError

from .audit import sag
from .diagnostics import Diagnostics, finite, require
from .exchange import _destination, _stage
from .optics import _response
from .review import Data, isolated
from .review_models import Index, Model, schema

Diameter = Annotated[float, Field(gt=0, le=100000)]
Cte = Annotated[float, Field(ge=-500, le=500)]
Temperature = Annotated[float, Field(ge=-100, le=200)]


class Selection(Model):
    configuration: Index | None = None


class Mount(Model):
    frontSurface: Index
    odMm: Diameter | None = None
    boreMm: Diameter | None = None
    glassPpmPerK: Cte | None = None
    housingPpmPerK: Cte | None = None


class Spacing(Selection):
    mounts: list[Mount] = Field(default_factory=list, max_length=32)
    referenceC: Temperature | None = None
    temperatureC: Temperature | None = None


class Export(Selection):
    filePath: str = Field(min_length=1, max_length=1024, description="New local .json or .csv")
    mounts: list[Mount] = Field(default_factory=list, max_length=32)


class Screen(Selection):
    surfaces: list[Index] | None = Field(default=None, min_length=1, max_length=16)
    wavelength: Index | None = None
    anglesDeg: list[Annotated[float, Field(ge=0, le=60)]] = Field(
        default_factory=lambda: [0.0, 30.0, 60.0], min_length=1, max_length=8
    )


SPECS = {
    "optical_envelope": (
        "Sample centered Standard optical surfaces in global mm, first to last interface.",
        "analysis",
        {"request": schema(Selection)},
        (),
    ),
    "optomech_spacing": (
        "Sample centered element and gap thicknesses; optional user OD and bore in mm.",
        "analysis",
        {"request": schema(Spacing)},
        (),
    ),
    "export_cad_prescription": (
        "Write a new local JSON/CSV optical prescription, not a manufacturing drawing or STEP.",
        "advanced-analysis",
        {"request": schema(Export)},
        ("request",),
    ),
    "reflection_screen": (
        "Rank inward interface power fractions at 0.15 degree grid angles, not ghost power.",
        "analysis",
        {"request": schema(Screen)},
        (),
    ),
}

_SCALE = {"Millimeters": 1.0, "Centimeters": 10.0, "Inches": 25.4, "Meters": 1000.0}


@dataclass(frozen=True)
class Face:
    number: int
    material: str
    coating: str
    radius: float
    conic: float
    semi: float
    origin: list[float]
    rotation: list[list[float]]
    index: float | None
    thickness: float

    def height(self, r: float) -> float:
        if not self.radius:
            return 0.0
        ratio = r / self.radius
        radicand = finite(1 - (1 + self.conic) * ratio * ratio)
        require(radicand >= 0, "outside conic domain")
        return finite(r * ratio / (1 + math.sqrt(radicand)))


def _faces(s: Any, api: Callable[[], Any], wave: int, scale: float) -> list[Face]:
    d = Diagnostics(lambda: s, api)
    faces: list[Face] = []
    previous = ""
    expected: float | None = None
    for i in range(1, s.LDE.NumberOfSurfaces - 1):
        row = s.LDE.GetSurfaceAt(i)
        material, coating = str(row.Material or "").strip(), str(row.Coating or "").strip()
        require(
            str(row.TypeName) == "Standard"
            and str(row.ApertureData.CurrentType) in {"None", "FloatingAperture"}
            and material.upper() not in {"MIRROR", "ABSORB", "IDEAL"}
            and not any(
                getattr(row.TiltDecenterData, side + key)
                for side in ("BeforeSurface", "AfterSurface")
                for key in ("TiltX", "TiltY", "TiltZ", "DecenterX", "DecenterY")
            ),
            "requires centered transmissive Standard surfaces without explicit apertures",
        )
        require(
            all(len(v) <= 128 and v.isprintable() for v in (material, coating)),
            "invalid material or coating label",
        )
        m = d.matrix(surface_number=i)
        rot = m["rotation"]
        xyz = [finite(x * scale) for x in m["origin"]]
        require(
            all(abs(rot[j][k] - int(j == k)) <= 1e-10 for j in range(3) for k in range(3))
            and max(map(abs, xyz[:2])) <= 1e-8
            and (expected is None or math.isclose(expected, xyz[2], abs_tol=1e-8)),
            "inconsistent centered global transform",
        )
        t = finite(row.Thickness * scale)
        require(0 <= t <= 1e6 and (not material or t > 0), "invalid forward thickness")
        expected = xyz[2] + t
        if not (previous or material):
            require(not coating, "coated dummy unsupported")
            continue
        semi = finite(row.SemiDiameter * scale)
        require(0 < semi <= 50000, "invalid optical semi-diameter")
        n: float | None = 1.0
        if material:
            try:
                n = finite(d.indices(surface_number=i)["indices"][wave - 1])
            except BackendError:
                n = None
        radius = float(row.Radius)
        face = Face(
            i,
            material,
            coating,
            0.0 if math.isinf(radius) else finite(radius * scale),
            finite(row.Conic),
            semi,
            xyz,
            rot,
            n,
            t,
        )
        require(
            math.isclose(
                face.height(semi), sag(s, i, row.SemiDiameter) * scale, abs_tol=1e-7, rel_tol=1e-8
            ),
            "native rim sag mismatch",
        )
        faces.append(face)
        previous = material
    require(bool(faces) and not previous, "requires complete elements ending in air")
    return faces


def _profile(a: Face, b: Face) -> Data:
    radius = min(a.semi, b.semi)
    center = b.origin[2] - a.origin[2]
    radii = [radius * j / 32 for j in range(33)]
    # Equal conic slopes may give an interior minimum between the regular samples.
    # z'(r) = sign(R) * r / sqrt(R² - (1+k)r²); opposite signs cannot cancel.
    if a.radius * b.radius > 0 and a.conic != b.conic:
        r2 = (a.radius - b.radius) * (a.radius + b.radius) / (a.conic - b.conic)
        if 0 < r2 < radius * radius:
            radii.insert(-1, math.sqrt(r2))
    gaps = [finite(center + b.height(r) - a.height(r)) for r in radii]
    return {
        "frontSurface": a.number,
        "backSurface": b.number,
        "centerMm": center,
        "commonRadiusMm": radius,
        "edgeMm": gaps[-1],
        "sampledMinMm": min(gaps),
        "sampleCount": len(gaps),
        "nonpositiveThickness": min(gaps) <= 0,
    }


def _mounts(faces: list[Face], mounts: list[Mount]) -> dict[int, Mount]:
    elements = {a.number: (a, b) for a, b in itertools.pairwise(faces) if a.material}
    result = {}
    for m in mounts:
        i = m.frontSurface
        require(i in elements and i not in result, "unknown or duplicate element frontSurface")
        require(
            m.odMm is None or m.odMm >= 2 * max(f.semi for f in elements[i]),
            "OD smaller than optical diameter",
        )
        result[i] = m
    return result


def _spacing(faces: list[Face], req: Spacing) -> Data:
    mounts = _mounts(faces, req.mounts)
    require((req.temperatureC is None) == (req.referenceC is None), "provide both temperatures")
    elements: list[Data] = []
    gaps: list[Data] = []
    for a, b in itertools.pairwise(faces):
        profile = _profile(a, b)
        if not a.material:
            left, right = mounts.get(elements[-1]["frontSurface"]), mounts.get(b.number)
            land = None
            if left and right and left.odMm and right.odMm:
                land = min(left.odMm, right.odMm) / 2 - max(a.semi, b.semi)
            gaps.append({**profile, "availableSpacerLandMm": land})
            continue
        m = mounts.get(a.number, Mount(frontSurface=a.number))
        nominal = thermal = None
        if m.odMm and m.boreMm:
            nominal = m.boreMm - m.odMm
            if req.temperatureC is not None and req.referenceC is not None:
                dt = req.temperatureC - req.referenceC
                if not dt:
                    thermal = nominal
                elif m.glassPpmPerK is not None and m.housingPpmPerK is not None:
                    thermal = nominal + dt * 1e-6 * (
                        m.boreMm * m.housingPpmPerK - m.odMm * m.glassPpmPerK
                    )
        clearance = nominal if req.temperatureC is None else thermal
        elements.append(
            {
                **profile,
                "elementId": f"E{a.number}",
                "mount": m.model_dump(),
                "diametralClearanceMm": nominal,
                "thermalDiametralClearanceMm": thermal,
                "clearanceStatus": "UNKNOWN"
                if clearance is None
                else ("POSITIVE" if clearance > 0 else "CONTACT_OR_INTERFERENCE"),
            }
        )
    return {
        "elements": elements,
        "airGaps": gaps,
        "referenceC": req.referenceC,
        "temperatureC": req.temperatureC,
        "coverage": "33-34 radial samples; edge at common optical radius, not OD. Land is "
        "signed radial overlap outside clear apertures. Free linear expansion; "
        "no stress, tolerance or fit verdict.",
    }


def _prescription(faces: list[Face], mounts: list[Mount]) -> Data:
    by_front = _mounts(faces, mounts)
    rows = []
    for a, b in itertools.pairwise(faces):
        profile = _profile(a, b)
        require(profile["sampledMinMm"] > 0, "nonpositive sampled thickness or gap")
        if not a.material:
            continue
        mount = by_front.get(a.number)
        od = mount.odMm if mount else None
        for side, face in (("front", a), ("back", b)):
            rows.append(
                {
                    "elementId": f"E{a.number}",
                    "material": a.material,
                    "side": side,
                    "surface": face.number,
                    "coating": face.coating,
                    "centerThicknessMm": a.thickness,
                    "radiusMm": face.radius,
                    "conic": face.conic,
                    "originMm": face.origin,
                    "rotation": face.rotation,
                    "opticalDiameterMm": 2 * face.semi,
                    "mechanicalDiameterMm": od,
                    "unresolved": ["bevel", "tolerances", "edgeProfile"]
                    + (["mechanicalDiameterMm"] if od is None else []),
                }
            )
    return {
        "rows": rows,
        "assumptions": "Standard conic; radius 0 is plane. Shared cemented "
        "faces repeated. OD user supplied only. 33-34 radial thickness samples; "
        "not a manufacturing drawing. Global = rotation @ local + origin.",
    }


def _export(report: Data, raw: str) -> Data:
    op = "export_cad_prescription"
    ext = Path(raw).suffix.lower()
    require(ext in (".json", ".csv"), "expected .json or .csv")
    path = _destination(op, raw, ext)
    metadata = {k: v for k, v in report.items() if k != "rows"}
    with _stage(op, path) as staged, staged.open("x", encoding="utf-8", newline="") as stream:
        if ext == ".json":
            json.dump(report, stream, allow_nan=False, indent=2)
        else:
            writer = csv.DictWriter(stream, fieldnames=[*metadata, *report["rows"][0]])
            writer.writeheader()
            for row in report["rows"]:
                values = {**metadata, **row}
                for key, value in values.items():
                    if isinstance(value, (list, dict)):
                        values[key] = json.dumps(value, allow_nan=False)
                    elif isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                        raise BackendError(op, "unsafe spreadsheet label")
                writer.writerow(values)
    return {**metadata, "filePath": str(path), "rowCount": len(report["rows"])}


def _envelope(faces: list[Face]) -> Data:
    rows: list[Data] = []
    optical = 0.0
    for f in faces:
        rim = f.height(f.semi)
        rows.append(
            {
                "surface": f.number,
                "originMm": f.origin,
                "rotation": f.rotation,
                "rimSagMm": rim,
                "sagRangeMm": sorted([0.0, rim]),
                "opticalDiameterMm": 2 * f.semi,
            }
        )
        if f.material and f.index is not None:
            optical += f.thickness * (f.index - 1)
    radius = max(f.semi for f in faces)
    z = [r["originMm"][2] + h for r in rows for h in r["sagRangeMm"]]
    length = faces[-1].origin[2] - faces[0].origin[2]
    return {
        "surfaces": rows,
        "boundsMm": {"min": [-radius, -radius, min(z)], "max": [radius, radius, max(z)]},
        "axialExtentMm": max(z) - min(z),
        "geometricPathMm": length,
        "opticalPathMm": finite(length + optical) if all(f.index for f in faces) else None,
        "coverage": "Vertex and four cardinal rim samples; rotation columns are local axes. "
        "On-axis first to last interface, air n=1. Mechanical OD unknown.",
    }


def _fresnel(n1: float, n2: float, angle: float) -> tuple[float, float]:
    theta = math.radians(angle)
    sin_t = n1 / n2 * math.sin(theta)
    if sin_t >= 1:
        return 1.0, 1.0
    c, t = math.cos(theta), math.sqrt(1 - sin_t**2)
    return (
        ((n1 * c - n2 * t) / (n1 * c + n2 * t)) ** 2,
        ((n2 * c - n1 * t) / (n2 * c + n1 * t)) ** 2,
    )


def _screen(s: Any, api: Callable[[], Any], faces: list[Face], wave: int, req: Screen) -> Data:
    selected = req.surfaces or [f.number for f in faces]
    require(
        len(selected) <= 16 and set(selected) <= {f.number for f in faces},
        "select up to 16 physical interfaces",
    )
    require(
        len(set(req.anglesDeg)) == len(req.anglesDeg)
        and all(abs(a - round(a / 0.15) * 0.15) <= 1e-9 for a in req.anglesDeg),
        "use distinct angles on the 0.15 degree grid",
    )
    rows: list[Data] = []
    incoming: float | None = 1.0
    for f in faces:
        n1, n2 = incoming, f.index
        incoming = n2
        if f.number not in selected:
            continue
        table = None
        if f.coating and n1 and n2:
            with contextlib.suppress(BackendError):
                table = _response(s, api(), surface_number=f.number, wavelength=wave)[
                    "power_fraction"
                ]
        for angle in req.anglesDeg:
            rs = rp = None
            method = "UNKNOWN"
            if table:
                j = round(angle / 0.15)
                rs, rp = table["S-Reflect"][j], table["P-Reflect"][j]
                method = "nativeCoating"
            elif not f.coating and n1 and n2:
                rs, rp = _fresnel(n1, n2, angle)
                method = "bareFresnelEstimate"
            rows.append(
                {
                    "surface": f.number,
                    "coating": f.coating,
                    "angleDeg": angle,
                    "method": method,
                    "S": rs,
                    "P": rp,
                    "unpolarized": None if rs is None or rp is None else (rs + rp) / 2,
                }
            )
    return {
        "samples": rows,
        "rankings": [
            {
                "angleDeg": a,
                "polarization": pol,
                "surfacesDescending": [
                    r["surface"]
                    for r in sorted(
                        (r for r in rows if r["angleDeg"] == a and r[pol] is not None),
                        key=lambda r: r[pol],
                        reverse=True,
                    )
                ],
            }
            for a in req.anglesDeg
            for pol in ("S", "P", "unpolarized")
        ],
        "complete": all(r["method"] != "UNKNOWN" for r in rows),
        "coverage": "Inward interface power fractions only; UNKNOWN excluded from rankings. "
        "Lossless bare estimate, air n=1. Not detector return or ghost power.",
    }


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    def bind(name: str, model: type[Selection]) -> Callable[..., Data]:
        def run(*, request: Data | None = None) -> Data:
            try:
                req = model.model_validate({} if request is None else request)
            except ValidationError as exc:
                raise BackendError(name, exc.errors()[0]["msg"]) from None
            source = system()
            require(
                4 <= source.LDE.NumberOfSurfaces <= 34
                and 1 <= source.SystemData.Wavelengths.NumberOfWavelengths <= 32
                and 1 <= source.SystemData.Fields.NumberOfFields <= 64,
                "requires 2-32 surfaces excluding object/image, 1-32 waves, 1-64 fields",
            )
            with isolated(source, ownership()) as (s, before):
                config = req.configuration or before.configuration
                require(config <= s.MCE.NumberOfConfigurations, "unknown configuration")
                s.MCE.SetCurrentConfiguration(config)
                require(s.MCE.CurrentConfiguration == config, "configuration readback failed")
                units = str(s.SystemData.Units.LensUnits)
                require(units in _SCALE, "unsupported lens units")
                waves = s.SystemData.Wavelengths
                wave = req.wavelength if isinstance(req, Screen) else None
                wave = wave or next(
                    (
                        i
                        for i in range(1, waves.NumberOfWavelengths + 1)
                        if waves.GetWavelength(i).IsPrimary
                    ),
                    0,
                )
                require(1 <= wave <= waves.NumberOfWavelengths, "unknown wavelength")
                faces = _faces(s, api, wave, _SCALE[units])
                if not isinstance(req, (Spacing, Export)):
                    require(
                        all(
                            _profile(a, b)["sampledMinMm"] > 0 for a, b in itertools.pairwise(faces)
                        ),
                        "nonpositive sampled thickness or gap",
                    )
                report = {
                    "schemaVersion": "1.0",
                    "design": before.model_dump(),
                    "units": "mm",
                    "sourceUnits": units,
                    "configuration": config,
                    "wavelength": wave,
                    "wavelengthUm": finite(waves.GetWavelength(wave).Wavelength),
                }
                if isinstance(req, Screen):
                    report.update(_screen(s, api, faces, wave, req))
                elif isinstance(req, Spacing):
                    report.update(_spacing(faces, req))
                elif isinstance(req, Export):
                    report.update(_prescription(faces, req.mounts))
                else:
                    report.update(_envelope(faces))
            return _export(report, req.filePath) if isinstance(req, Export) else report

        return run

    return {
        "optical_envelope": bind("optical_envelope", Selection),
        "optomech_spacing": bind("optomech_spacing", Spacing),
        "export_cad_prescription": bind("export_cad_prescription", Export),
        "reflection_screen": bind("reflection_screen", Screen),
    }
