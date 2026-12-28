"""Sampled engineering checks, not a mechanical interference certificate."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any, Literal

from pydantic import Field, ValidationError

from zemax_mcp.errors import BackendError

from .analysis import AnalysisSubsystem
from .diagnostics import finite, require
from .review import Data, coordinates, identity, isolated, normalized, rays
from .review_models import Index, Model, digest, schema

Check = Literal[
    "center",
    "edge",
    "airGap",
    "overlap",
    "clearAperture",
    "slope",
    "incidence",
    "vignetting",
    "focus",
    "rayFailure",
    "afocal",
    "diameterToCenter",
    "sagDomain",
    "hemisphere",
    "edgeMargin",
    "excessGap",
]


class Dfm(Model):
    """No default vendor thresholds. Edge margin is radial OD stock beyond clear."""

    maxDiameterToCenter: float | None = Field(default=None, gt=0)
    maxSemiDiameterToRadius: float | None = Field(default=None, gt=0, le=1)
    minEdgeMarginMm: float | None = Field(default=None, ge=0)
    maxAirGapMm: float | None = Field(default=None, gt=0)
    checkSagDomain: bool = True


class Policy(Model):
    dfm: Dfm | None = Field(default=None, exclude_if=lambda v: v is None)
    configuration: Index | None = None
    minCenterMm: float = Field(default=0.5, ge=0)
    minEdgeMm: float = Field(default=0.3, ge=0)
    minAirMm: float = Field(default=0.05, ge=0)
    minApertureMarginMm: float = Field(default=0, ge=0)
    maxSlopeDeg: float = Field(default=65, gt=0, le=90)
    maxIncidenceDeg: float = Field(default=70, gt=0, le=90)
    maxVignettedPercent: float = Field(default=0, ge=0, le=100)
    maxFocusMm: float = Field(default=0.1, ge=0)
    expectAfocal: bool = False
    severity: dict[Check, Literal["info", "warning", "error"]] = Field(default_factory=dict)


SPECS = {
    "design_audit": (
        "Sample sequential clearances, rays and focus on an owned scratch copy.",
        "analysis",
        {"policy": schema(Policy)},
        (),
    )
}


class Audit:
    def __init__(self, p: Policy) -> None:
        self.p = p
        self.checks: list[Data] = []

    def record(
        self,
        key: Check,
        value: float | None,
        limit: float,
        why: str,
        action: str,
        *,
        surface: int | None = None,
        field: int | None = None,
        minimum: bool = False,
        coverage: str = "sampled",
    ) -> None:
        if value is not None and not math.isfinite(value):
            value = None
        failed = value is not None and (value < limit if minimum else value > limit)
        self.checks.append(
            {
                "id": key,
                "surface": surface,
                "field": field,
                "measured": value,
                "threshold": limit,
                "comparison": ">=" if minimum else "<=",
                "severity": self.p.severity.get(
                    key, "error" if key in ("overlap", "rayFailure", "afocal") else "warning"
                ),
                "rationale": why,
                "action": action,
                "coverage": coverage,
                "status": "NOT_EVALUATED" if value is None else "FINDING" if failed else "PASS",
            }
        )

    def geometry(self, s: Any) -> bool:
        p = self.p
        last = s.LDE.NumberOfSurfaces - 2
        rows = [s.LDE.GetSurfaceAt(i) for i in range(last + 2)]
        supported = True
        for r in rows[1:]:
            td = r.TiltDecenterData
            if (
                str(r.TypeName) != "Standard"
                or str(r.Material).upper() in ("MIRROR", "ABSORB")
                or any(
                    getattr(td, side + term) != 0
                    for side in ("BeforeSurface", "AfterSurface")
                    for term in ("TiltX", "TiltY", "TiltZ", "DecenterX", "DecenterY")
                )
                or str(r.ApertureData.CurrentType) != "None"
            ):
                supported = False
        if not supported or not last or any(r.Thickness < 0 for r in rows[1:-1]):
            self.unknown_geometry(
                "Fold, mirror, reverse space, asphere, transform or explicit aperture"
            )
            return False
        for i in range(1, last + 1):
            r = rows[i]
            nxt = rows[i + 1]
            sd = r.SemiDiameter
            dummy = not r.Material and not rows[i - 1].Material
            if self.p.dfm and not dummy and not r.IsStop:
                self.fabrication(s, i, r, nxt, last, self.p.dfm)
            if not dummy:
                try:
                    slope = max(
                        math.degrees(
                            math.atan(
                                abs(sag(s, i, sd * j / 32) - sag(s, i, sd * (j - 1) / 32))
                                / (sd / 32)
                            )
                        )
                        for j in range(1, 33)
                    )
                except Exception:
                    slope = None
                self.record(
                    "slope",
                    slope,
                    p.maxSlopeDeg,
                    "Maximum of 32 radial secants (deg)",
                    "Inspect tooling and edge slope",
                    surface=i,
                )
            if i == last:
                continue
            if dummy or (not r.Material and not nxt.Material):
                self.record(
                    "airGap",
                    None,
                    p.minAirMm,
                    "Stop or dummy split; not a physical element pair",
                    "Inspect adjacent physical surfaces",
                    surface=i,
                )
                continue
            glass = bool(r.Material)
            if glass:
                self.record(
                    "center",
                    r.Thickness,
                    p.minCenterMm,
                    "Glass center (mm)",
                    "Check center stock",
                    surface=i,
                    minimum=True,
                    coverage="axial",
                )
            radius = min(sd, nxt.SemiDiameter)
            gap = None
            edge = None
            try:
                require(radius > 0, "empty aperture")
                gaps = [
                    r.Thickness + sag(s, i + 1, radius * j / 32) - sag(s, i, radius * j / 32)
                    for j in range(33)
                ]
                gap = min(gaps)
                edge = gaps[-1]
            except Exception:
                pass
            self.record(
                "overlap",
                gap,
                0,
                "Minimum separation at 33 common radii (mm)",
                "Check solid interference in CAD",
                surface=i,
                minimum=True,
            )
            if glass:
                self.record(
                    "edge",
                    edge,
                    p.minEdgeMm,
                    "Thickness at common clear radius (mm)",
                    "Inspect edge stock and bevel",
                    surface=i,
                    minimum=True,
                )
            else:
                self.record(
                    "airGap",
                    gap,
                    p.minAirMm,
                    "Minimum sampled air gap (mm)",
                    "Check spacer and assembly tolerances",
                    surface=i,
                    minimum=True,
                )
        return True

    @staticmethod
    def mechanical_radius(row: Any) -> float | None:
        try:
            radius = finite(row.MechanicalSemiDiameter)
            return radius if radius > 0 else None
        except Exception:
            return None  # A clear radius is not evidence of physical OD.

    def fabrication(self, s: Any, i: int, r: Any, nxt: Any, last: int, d: Dfm) -> None:
        clear = finite(r.SemiDiameter)
        mech = self.mechanical_radius(r)
        if d.minEdgeMarginMm is not None:
            self.record(
                "edgeMargin",
                mech - clear if mech and clear > 0 else None,
                d.minEdgeMarginMm,
                "Mechanical minus clear semi-diameter (mm)",
                "Confirm model OD, bevel and mounting allowance",
                surface=i,
                minimum=True,
            )
        # Standard conic sag exists when 1 - (1+k)(h/R)^2 >= 0.
        # Check only the optical zone; the mechanical rim need not be polished.
        ratio = None
        domain = None
        try:
            radius = abs(float(r.Radius))
            conic = finite(r.Conic)
            require(clear > 0 and not math.isnan(radius), "invalid clear zone")
            fraction = finite(clear / radius) if radius and radius < 1e20 else 0.0
            if conic == 0:
                ratio = fraction
            radicand = finite(1 - (1 + conic) * fraction**2)
            if radicand < 0:
                domain = radicand
            else:
                expected = math.copysign(clear * fraction / (1 + math.sqrt(radicand)), r.Radius)
                if math.isclose(sag(s, i, clear), expected, rel_tol=1e-7, abs_tol=1e-8):
                    domain = radicand
        except Exception:
            pass
        if d.checkSagDomain:
            self.record(
                "sagDomain",
                domain,
                0,
                "Clear-edge conic radicand; valid sag checked against GetSag",
                "Check clear zone, radius, conic and native sag",
                surface=i,
                minimum=True,
                coverage="analytic; valid domain requires native agreement",
            )
        if d.maxSemiDiameterToRadius is not None:
            self.record(
                "hemisphere",
                ratio,
                d.maxSemiDiameterToRadius,
                "Clear semi-diameter / |R| (sphere only; plane = 0)",
                "Check approach to hemisphere",
                surface=i,
            )
        if i == last or nxt.IsStop:
            return
        if r.Material and d.maxDiameterToCenter is not None:
            other = self.mechanical_radius(nxt)
            diameter = 2 * max(mech, other) if mech and other else None
            self.record(
                "diameterToCenter",
                diameter / r.Thickness if diameter and r.Thickness > 0 else None,
                d.maxDiameterToCenter,
                "Largest modeled mechanical OD / glass center thickness",
                "Confirm blank diameter and center stock",
                surface=i,
                coverage="axial",
            )
        elif not r.Material and nxt.Material and d.maxAirGapMm is not None:
            self.record(
                "excessGap",
                r.Thickness,
                d.maxAirGapMm,
                "Inter-element axial air gap (mm)",
                "Review packaging and spacer limits",
                surface=i,
                coverage="axial",
            )

    def unknown_geometry(self, why: str) -> None:
        for key, limit in self.geometry_limits().items():
            self.record(key, None, limit, why, "Review geometry manually", coverage="unsupported")

    def geometry_limits(self) -> dict[Check, float]:
        limits: dict[Check, float] = {}
        d = self.p.dfm
        if d:
            if d.checkSagDomain:
                limits["sagDomain"] = 0
            if d.maxDiameterToCenter is not None:
                limits["diameterToCenter"] = d.maxDiameterToCenter
            if d.maxSemiDiameterToRadius is not None:
                limits["hemisphere"] = d.maxSemiDiameterToRadius
            if d.minEdgeMarginMm is not None:
                limits["edgeMargin"] = d.minEdgeMarginMm
            if d.maxAirGapMm is not None:
                limits["excessGap"] = d.maxAirGapMm
        return {
            **limits,
            "edge": self.p.minEdgeMm,
            "airGap": self.p.minAirMm,
            "center": self.p.minCenterMm,
            "slope": self.p.maxSlopeDeg,
            "overlap": 0,
        }

    def field(self, s: Any, a: AnalysisSubsystem, c: Data, i: int, w: int, standard: bool) -> None:
        p = self.p
        action = "Inspect chief and marginal rays"
        why = "Chief and four 0.95 pupil probes at primary wave"
        last = s.LDE.NumberOfSurfaces - 2
        try:
            h = normalized(c, i)
            hits = rays(a, h, w)
            v = 20.0 * sum(bool(r["vignette_code"]) for r in hits)
        except Exception:
            self.record("rayFailure", 1, 0, "Sample failed or trace unavailable", action, field=i)
            self.record(
                "vignetting", None, p.maxVignettedPercent, "Trace incomplete", action, field=i
            )
            standard = False
        else:
            self.record("rayFailure", 0, 0, why, action, field=i)
            self.record(
                "vignetting",
                v,
                p.maxVignettedPercent,
                why + " (% clipped after factors)",
                action,
                field=i,
            )
        if not standard:
            self.record(
                "incidence",
                None,
                p.maxIncidenceDeg,
                "Unsupported geometry or failed trace",
                action,
                field=i,
            )
            self.record(
                "clearAperture",
                None,
                p.minApertureMarginMm,
                "No validated footprint",
                action,
                field=i,
            )
            return
        prev = None
        for j in range(1, last + 1):
            margin = None
            angle = None
            try:
                current = rays(a, h, w, j)
                sd = s.LDE.GetSurfaceAt(j).SemiDiameter
                margin = sd - max(math.hypot(finite(t["x"]), finite(t["y"])) for t in current)
                if prev is not None:
                    angle = max(incidence(x, y) for x, y in zip(prev, current, strict=True))
                prev = current
            except Exception:
                prev = None
            self.record(
                "clearAperture",
                margin,
                p.minApertureMarginMm,
                "Clear semi-diameter minus maximum footprint (mm)",
                action,
                surface=j,
                field=i,
                minimum=True,
            )
            self.record(
                "incidence",
                angle,
                p.maxIncidenceDeg,
                "Previous direction versus local normal (deg); S1 incoming unavailable",
                action,
                surface=j,
                field=i,
            )


def incidence(x: Data, y: Data) -> float:
    dot = finite(sum(x[k] * y[k + "2"] for k in ("l", "m", "n")))
    require(
        abs(dot) <= 1.000001 and sum(y[k + "2"] ** 2 for k in ("l", "m", "n")) > 0.99,
        "invalid normal",
    )
    return math.degrees(math.acos(min(1.0, abs(dot))))


def sag(s: Any, i: int, r: float) -> float:
    ok, z, _ = s.LDE.GetSag(i, r, 0.0)
    require(ok, "sag unavailable")
    return finite(z)


def audit(s: Any, api: Callable[[], Any], owner: Any, p: Policy) -> Data:
    a = Audit(p)
    with isolated(s, owner) as (copy, before):
        config = p.configuration or before.configuration
        require(config <= copy.MCE.NumberOfConfigurations, "unknown configuration")
        copy.MCE.SetCurrentConfiguration(config)
        require(copy.MCE.CurrentConfiguration == config, "configuration readback failed")
        c = coordinates(copy)
        selected = identity(copy).fingerprint
        require(
            c["lensUnits"] == "Millimeters"
            and 1 <= len(c["fields"]) <= 16
            and copy.LDE.NumberOfSurfaces <= 64,
            "requires mm, 1-16 fields, <=64 surfaces",
        )
        a.record(
            "afocal",
            float(c["afocal"] != p.expectAfocal),
            0,
            "Mismatch with expected afocal setting",
            "Verify intended conjugates",
            coverage="system",
        )
        try:
            standard = a.geometry(copy)
        except Exception:
            a.unknown_geometry("Unsupported geometry")
            standard = False
        engine = AnalysisSubsystem(lambda: copy, api)
        w = next(j for j, v in enumerate(c["waves"], 1) if v["primary"])
        for i in range(1, len(c["fields"]) + 1):
            a.field(copy, engine, c, i, w, standard)
        focus = None
        if standard and not c["afocal"] and c["fields"][0]["x"] == c["fields"][0]["y"] == 0:
            try:
                t = engine.batch_ray_trace(
                    rays=[[0, 0, 0, 0.01]], wavelength=w, ray_type="Paraxial"
                )["results"][0]
                if t["success"] and not t["error_code"] and not t["vignette_code"]:
                    focus = abs(t["y"] * t["n"] / t["m"])
            except Exception:
                pass
        a.record(
            "focus",
            focus,
            p.maxFocusMm,
            "Absolute axial paraxial intercept offset at image (mm)",
            "Check image plane; no refocusing performed",
            field=1,
        )
    return {
        "schemaVersion": "1.0",
        "design": before.model_dump(),
        "context": c,
        "selectedFingerprint": selected,
        "policyHash": digest(p.model_dump()),
        "checks": a.checks,
        "complete": all(r["status"] != "NOT_EVALUATED" for r in a.checks),
        "coverage": "sampled only, not a clearance guarantee",
    }


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    def check(*, policy: Data | None = None) -> Data:
        try:
            return audit(
                system(), api, ownership(), Policy.model_validate({} if policy is None else policy)
            )
        except ValidationError as e:
            raise BackendError("design_audit", e.errors()[0]["msg"]) from None

    return {"design_audit": check}
