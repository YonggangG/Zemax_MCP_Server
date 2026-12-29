"""Controlled sequential studies on disposable systems. No edits to the source."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any, Literal

from pydantic import Field, ValidationError, model_validator

from zemax_mcp.errors import BackendError

from .diagnostics import finite, require
from .geometry import Geometry
from .glass import GlassOperations, GlassRecord
from .optimization import OptimizationTolerancingOperations
from .review import Data, coordinates, isolated, run
from .review_models import Index, Model, Request, Spec, schema
from .snapshots import scratch


class Study(Model):
    spec: Spec
    catalog: str = Field(default="SCHOTT", pattern=r"^[A-Za-z0-9_-]{1,40}$")


class GlassTrial(Study):
    surface: Index
    candidates: list[str] = Field(min_length=1, max_length=6)
    cycles: Literal[0, 1, 5] = 0
    ndMin: float | None = None
    ndMax: float | None = None
    vdMin: float | None = None
    vdMax: float | None = None
    maxCost: float | None = Field(default=None, ge=0)
    preferredOnly: bool = False
    minCenterMm: float = Field(default=0, ge=0)

    @model_validator(mode="after")
    def bounds(self) -> GlassTrial:
        for a, b in [(self.ndMin, self.ndMax), (self.vdMin, self.vdMax)]:
            if a is not None and b is not None and a > b:
                raise ValueError("reversed glass bounds")
        return self


class Gap(Model):
    surface: Index
    ppmPerK: float = Field(ge=-500, le=500)


class Thermal(Study):
    temperaturesC: list[float] = Field(min_length=1, max_length=9)
    referenceC: float = 20
    housingPpmPerK: float = Field(ge=-500, le=500)
    gaps: list[Gap] = Field(default_factory=list)
    detector: Literal["fixed", "housing"] = "fixed"
    travelLimitMm: float = Field(ge=0, le=100)

    @model_validator(mode="after")
    def bounds(self) -> Thermal:
        if len(set(self.temperaturesC)) != len(self.temperaturesC):
            raise ValueError("duplicate temperature")
        if self.referenceC not in self.temperaturesC or any(
            abs(v) > 100 for v in self.temperaturesC
        ):
            raise ValueError("include reference and use -100 to 100 C")
        if len({g.surface for g in self.gaps}) != len(self.gaps):
            raise ValueError("duplicate gap")
        return self


SPECS = {
    "glass_trial": (
        "Compare controlled catalog substitutions with an unchanged control, on copies.",
        "glass",
        {"request": schema(GlassTrial)},
        ("request",),
    ),
    "thermal_study": (
        "Screen uniform temperature, fixed detector and refocus on separate copies.",
        "analysis",
        {"request": schema(Thermal)},
        ("request",),
    ),
}


def thermal_data(g: GlassRecord) -> bool:
    if g.tce is None or not math.isfinite(g.tce):
        return False
    for line in g.lines:
        if line.startswith("TD "):
            try:
                values = list(map(float, line.split()[1:]))
            except ValueError:
                return False
            return len(values) == 7 and all(map(math.isfinite, values)) and any(values[:5])
    return False


def supported(s: Any, api: Callable[[], Any], owner: Any) -> None:
    Geometry(lambda: s, api, lambda: owner)._editable(s)
    c = coordinates(s)
    require(
        not c["afocal"] and c["lensUnits"] == "Millimeters" and not s.IsProjectDirectory,
        "requires a non-project focal mm system",
    )
    last = s.LDE.NumberOfSurfaces - 2
    require(
        2 <= last <= 32 and not s.LDE.GetSurfaceAt(last).Material,
        "requires air image space and 2-32 surfaces",
    )
    for j in range(1, last + 1):
        r = s.LDE.GetSurfaceAt(j)
        require(
            str(r.TypeName) == "Standard"
            and r.Thickness >= 0
            and str(r.Material).upper() not in ("MIRROR", "ABSORB"),
            "forward Standard surfaces only",
        )
        require(
            not any(
                getattr(r.TiltDecenterData, side + t)
                for side in ("BeforeSurface", "AfterSurface")
                for t in ("TiltX", "TiltY", "TiltZ", "DecenterX", "DecenterY")
            ),
            "centered systems only",
        )


def material(s: Any, j: int, catalog: str, record: GlassRecord) -> None:
    ok, name, nd, vd, _ = s.LDE.GetGlass(j)
    require(
        ok
        and name == record.name
        and record.nd is not None
        and record.vd is not None
        and abs(nd - record.nd) < 0.0001
        and abs(vd - record.vd) < 0.1,
        "unresolved or mismatched catalog glass",
    )
    cats = s.SystemData.MaterialCatalogs
    matches = [
        str(n).upper()
        for n in cats.GetCatalogsInUse()
        if n and name in list(cats.GetMaterialsInCatalog(n))
    ]
    require(matches == [catalog.upper()], "ambiguous or inactive catalog")


def compact(report: Data) -> Data:
    rows = []
    for v in report["requirements"]:
        worst = v["worstSample"] or {}
        rows.append(
            {
                **{k: v[k] for k in ("id", "unit", "actual", "margin", "verdict", "reason")},
                "missing": len(v["missingSamples"]),
                "field": worst.get("field"),
                "direction": worst.get("direction"),
            }
        )
    return {
        "requirements": rows,
        "verdict": report["verdict"],
        "complete": report["complete"],
        "specHash": report["evidence"]["specHash"],
    }


def trial_data(s: Any, api: Callable[[], Any], owner: Any, q: GlassTrial) -> Data:
    c = coordinates(s)
    waves = c["waves"]
    require(
        len(waves) >= 2
        and c["fieldType"] == "Angle"
        and c["fields"][0]["x"] == c["fields"][0]["y"] == 0
        and len(c["fields"]) >= 2,
        "requires axial and off-axis angular fields and two wavelengths",
    )
    lo = min(range(len(waves)), key=lambda i: waves[i]["um"]) + 1
    hi = max(range(len(waves)), key=lambda i: waves[i]["um"]) + 1
    require(
        lo != hi and c["fields"][-1]["y"] != 0 and c["fields"][-1]["x"] == 0,
        "requires distinct waves and final Y field",
    )
    last = s.LDE.NumberOfSurfaces - 1
    color = []
    for w in (lo, hi):
        perf = run(s, api, owner, Request(metrics=["bfl"], wavelengths=[w]))
        ax = perf["metrics"][0]["samples"][0]["value"]
        from .analysis import AnalysisSubsystem
        from .review import normalized

        h = normalized(c, len(c["fields"]))
        t = AnalysisSubsystem(lambda: s, api).batch_ray_trace(rays=[[*h, 0.0, 0.0]], wavelength=w)[
            "results"
        ][0]
        require(
            t["success"] and not t["error_code"] and not t["vignette_code"] and ax is not None,
            "color unavailable",
        )
        color.append((ax, finite(t["y"])))
    quick = run(s, api, owner, Request(metrics=["mtf", "rms_wfe"], fields=[1, len(c["fields"])]))
    return {
        "shortLongUm": [waves[lo - 1]["um"], waves[hi - 1]["um"]],
        "axialColorMm": color[0][0] - color[1][0],
        "lateralColorMm": color[0][1] - color[1][1],
        "thicknessMm": [s.LDE.GetSurfaceAt(j).Thickness for j in range(1, last)],
        "quality": [
            {
                "metric": m["settings"]["metric"],
                "field": r["sample"]["field"],
                "direction": r["sample"]["direction"],
                "value": r["value"],
                "reason": r["reason"],
            }
            for m in quick["metrics"]
            for r in m["samples"]
        ],
        "spec": compact(run(s, api, owner, q.spec)),
    }


def glass(s: Any, api: Callable[[], Any], owner: Any, q: GlassTrial) -> Data:
    last = s.LDE.NumberOfSurfaces - 2
    require(q.surface < last, "select transmissive element")
    r = s.LDE.GetSurfaceAt(q.surface)
    original = str(r.Material)
    require(bool(original) and str(r.MaterialCell.Solve) == "Fixed", "fixed glass required")
    ops = GlassOperations()
    records = {g.name: g for g in ops._records(q.catalog)}
    require(original in records, "source glass absent from catalog")
    material(s, q.surface, q.catalog, records[original])
    waves = [v["um"] for v in coordinates(s)["waves"]]
    allowed = {
        g["name"]
        for g in ops.filter_glasses(
            q.catalog,
            preferred_only=q.preferredOnly,
            nd_min=q.ndMin,
            nd_max=q.ndMax,
            vd_min=q.vdMin,
            vd_max=q.vdMax,
            max_cost=q.maxCost,
            min_wavelength_coverage=min(waves),
            max_wavelength_coverage=max(waves),
        )["glasses"]
    }
    sensitivity = []
    for j in range(1, last):
        row = s.LDE.GetSurfaceAt(j)
        nxt = s.LDE.GetSurfaceAt(j + 1)
        if row.Material and not nxt.Material and (j == 1 or not s.LDE.GetSurfaceAt(j - 1).Material):
            ok, _, nd, vd, _ = s.LDE.GetGlass(j)
            if ok and vd > 0:
                sensitivity.append(
                    {
                        "surface": j,
                        "thinLensColorProxy": abs(
                            (nd - 1)
                            * (
                                (1 / row.Radius if row.Radius else 0)
                                - (1 / nxt.Radius if nxt.Radius else 0)
                            )
                            / vd
                        ),
                    }
                )
    before = trial_data(s, api, owner, q)
    rows: list[Data] = []
    for idx, name in enumerate([original, *q.candidates]):
        g = records.get(name)
        entry: Data = {"material": name, "control": idx == 0}
        rows.append(entry)
        if not g or (
            idx and (name not in allowed or g.status not in (0, 1) or g.exclude_substitution != 0)
        ):
            entry.update(status="REJECTED", reason="catalog limits, availability or missing data")
            continue
        with scratch(s) as t:
            target = t.LDE.GetSurfaceAt(q.surface)
            if idx and name != original:
                target.Material = name
            material(t, q.surface, q.catalog, g)
            if q.cycles:
                result = OptimizationTolerancingOperations(lambda: t, api).optimize(
                    cycles=q.cycles, cores=1
                )
                require(result["succeeded"], "optimization failed")
            material(t, q.surface, q.catalog, g)
            data = trial_data(t, api, owner, q)
            entry.update(
                nd=g.nd,
                vd=g.vd,
                status=data["spec"]["verdict"] if target.Thickness >= q.minCenterMm else "REJECTED",
                result=data,
            )
    return {
        "catalog": q.catalog,
        "cycles": q.cycles,
        "focus": "no separate refocus",
        "sensitivity": sorted(sensitivity, key=lambda x: x["thinLensColorProxy"], reverse=True),
        "before": before,
        "trials": rows,
    }


def thermal(s: Any, api: Callable[[], Any], owner: Any, q: Thermal) -> Data:
    env = s.SystemData.Environment
    require(env.Temperature == q.referenceC, "reference must match lens temperature")
    last = s.LDE.NumberOfSurfaces - 2
    overrides = {g.surface: g.ppmPerK for g in q.gaps}
    records = {g.name: g for g in GlassOperations()._records(q.catalog)}
    rates = {}
    glass_rates: dict[int, float] = {}
    warnings = []
    for j in range(1, last + 1):
        row = s.LDE.GetSurfaceAt(j)
        require(
            str(row.ThicknessCell.Solve) == "Fixed" and str(row.RadiusCell.Solve) == "Fixed",
            "fixed thicknesses and radii required",
        )
        if row.Material:
            require(
                # Both radii of the preceding element are in glass_rates.
                # Only a shared vertex (not an intervening air space) is cemented.
                j not in overrides and (j == 1 or not s.LDE.GetSurfaceAt(j - 1).Material),
                "no cemented elements or glass gap overrides",
            )
            g = records.get(str(row.Material))
            if not g or not thermal_data(g) or g.tce is None:
                warnings.append(f"missing thermal data at S{j}")
                continue
            material(s, j, q.catalog, g)
            rates[j] = g.tce
            glass_rates[j] = g.tce
            glass_rates[j + 1] = g.tce
        else:
            rates[j] = (
                overrides.get(j, q.housingPpmPerK)
                if j != last
                else q.housingPpmPerK
                if q.detector == "housing"
                else 0.0
            )
    require(all(j < last for j in overrides), "invalid gap override")
    if warnings:
        return {"complete": False, "warnings": warnings, "verdict": "UNKNOWN", "rows": []}
    rows: list[Data] = []
    for temp in q.temperaturesC:
        with scratch(s) as t:
            delta = temp - q.referenceC
            if delta:
                Geometry(lambda: t, api, lambda: owner).set_environment(
                    temperature_c=temp, pressure_atm=env.Pressure, adjust_index_to_environment=True
                )
                for j, rate in rates.items():
                    r = t.LDE.GetSurfaceAt(j)
                    r.Thickness *= 1 + delta * rate * 1e-6
                    if j in glass_rates and 0 < abs(r.Radius) < 1e18:
                        r.Radius *= 1 + delta * glass_rates[j] * 1e-6
            fixed = compact(run(t, api, owner, q.spec))
            det = t.LDE.GetSurfaceAt(last)
            distance = det.Thickness
            focus = OptimizationTolerancingOperations(lambda: t, api).quick_focus()
            require(focus["succeeded"], "quick focus failed")
            travel = finite(det.Thickness - distance)
            rows.append(
                {
                    "temperatureC": temp,
                    "fixed": fixed,
                    "travelMm": travel,
                    "withinTravel": abs(travel) <= q.travelLimitMm,
                    "compensated": compact(run(t, api, owner, q.spec)),
                }
            )
    return {
        "rows": rows,
        "complete": all(v["fixed"]["complete"] and v["compensated"]["complete"] for v in rows),
        "warnings": [
            "Temperature validity unknown; extrapolation possible.",
            "Linear free expansion; coefficient validity range and mount mechanics unverified."
            " No hardware certification.",
        ],
        "model": q.model_dump(exclude={"spec"}),
    }


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    def execute(kind: str, request: Data) -> Data:
        owner = ownership()
        try:
            with isolated(system(), owner) as (copy, design):
                supported(copy, api, owner)
                result = (
                    glass(copy, api, owner, GlassTrial.model_validate(request))
                    if kind == "glass_trial"
                    else thermal(copy, api, owner, Thermal.model_validate(request))
                )
                return {"schemaVersion": "1.0", "source": design.model_dump(), **result}
        except ValidationError as e:
            raise BackendError(kind, e.errors()[0]["msg"]) from None

    return {
        "glass_trial": lambda request: execute("glass_trial", request),
        "thermal_study": lambda request: execute("thermal_study", request),
    }
