"""Single right-angle folds in a plane, air-only sequential test train."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any, Literal

from pydantic import Field, field_validator

from zemax_mcp.zos.protocol import ApplicationOwnership

from .analysis import AnalysisSubsystem
from .diagnostics import require
from .native_design import _Design
from .review_models import Index, Model, schema
from .snapshots import scratch

Data = dict[str, Any]


class Fold(Model):
    surfaceNumber: Index
    axis: Literal["X", "Y"]
    filePath: str | None = None


class Scan(Fold):
    scanAnglesDeg: list[float] = Field(min_length=2, max_length=11)

    @field_validator("scanAnglesDeg")
    @classmethod
    def unique_offsets(cls, angles: list[float]) -> list[float]:
        if len(set(angles)) != len(angles) or any(abs(d) > 10 for d in angles):
            raise ValueError("distinct offsets within +/-10 degrees required")
        return angles


class Pupil(Model):
    scanSurface: Index
    pupilSurface: Index
    wavelength: Index = 1


SPECS = {
    "add_fold_mirror": (
        "Preview a 90 degree air-path fold or export a new ZOS copy. Plane test trains only.",
        "analysis",
        {"request": schema(Fold)},
        ("request",),
    ),
    "add_scan_mirror": (
        "Preview or export a right-angle fold with PRAM steering in degrees. Air only.",
        "analysis",
        {"request": schema(Scan)},
        ("request",),
    ),
    "scan_pupil_check": (
        "Trace axial chief and differential pupil rays across configurations on an owned copy.",
        "analysis",
        {"request": schema(Pupil)},
        ("request",),
    ),
}


def _axes(s: Any, k: int) -> list[float]:
    g = s.LDE.GetGlobalMatrix(k)
    require(g[0] and all(math.isfinite(x) for x in g[1:]), "invalid global matrix")
    return [g[3], g[6], g[9]]


def _trace(s: Any, api: Callable[[], Any], k: int, w: int) -> list[Data]:
    rows: list[Data] = AnalysisSubsystem(lambda: s, api).batch_ray_trace(
        rays=[[0, 0, p, 0] for p in (0, -0.5, 0.5)], wavelength=w, to_surface=k
    )["results"]
    require(
        len(rows) == 3
        and all(
            r["success"]
            and not r["error_code"]
            and not r["vignette_code"]
            and all(math.isfinite(r[t]) for t in "xyzlmn")
            for r in rows
        ),
        "missing or clipped ray",
    )
    return rows


def _verify(s: Any, api: Callable[[], Any], k: int, axis: str, angles: list[float]) -> list[Data]:
    lde = s.LDE
    m = s.MCE
    require(
        m.NumberOfConfigurations == len(angles)
        and str(lde.GetSurfaceAt(k).Type) == str(lde.GetSurfaceAt(k + 2).Type) == "CoordinateBreak"
        and lde.GetSurfaceAt(k + 1).Material == "MIRROR",
        "incorrect fold topology",
    )
    rows = []
    for i, d in enumerate(angles, 1):
        m.SetCurrentConfiguration(i)
        normal = _axes(s, k + 1)
        outgoing = [-x for x in _axes(s, k + 2)]
        a = math.radians(90 + 2 * d)
        expected = (
            [0.0, math.sin(a), -math.cos(a)] if axis == "X" else [-math.sin(a), 0.0, -math.cos(a)]
        )
        reflected = [-2 * normal[2] * x for x in normal]
        reflected[2] += 1
        require(
            m.CurrentConfiguration == i
            and math.dist(expected, outgoing) < 1e-8
            and math.dist(reflected, outgoing) < 1e-8,
            "invalid reflected axis",
        )
        chief = _trace(s, api, lde.NumberOfSurfaces - 1, 1)[0]
        require(
            math.hypot(chief["x"], chief["y"]) < 1e-6 and math.hypot(chief["l"], chief["m"]) < 1e-6,
            "chief ray missed folded axis",
        )
        rows.append({"configuration": i, "mechanicalOffsetDeg": d, "beamAxis": outgoing})
    m.SetCurrentConfiguration(1)
    return rows


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    def build(q: Fold) -> Data:
        k = q.surfaceNumber
        angles = q.scanAnglesDeg if isinstance(q, Scan) else [0.0]
        require(all(abs(d) <= 10 for d in angles), "scan range +/-10 degrees")

        def action(s: Any) -> tuple[Data, Callable[[Any], None]]:
            lde = s.LDE
            n = lde.NumberOfSurfaces
            require(
                2 <= k < n - 1
                and lde.GetSurfaceAt(1).IsStop
                and s.SystemData.Fields.NumberOfFields == 1,
                "S1 stop and physical dummy required",
            )
            field = s.SystemData.Fields.GetField(1)
            require(field.X == field.Y == 0, "axial field required")
            for j in range(1, n):
                r = lde.GetSurfaceAt(j)
                require(
                    str(r.Type) == "Standard"
                    and not r.Material
                    and (math.isinf(r.Radius) or abs(r.Radius) >= 1e19)
                    and r.Conic == 0
                    and math.dist(_axes(s, j), [0.0, 0.0, 1.0]) < 1e-9
                    and (j == n - 1 or 0 < r.Thickness < 1e6),
                    "requires forward plane air test train",
                )
            tilt = getattr(api().Editors.LDE.TiltType, q.axis + "Tilt")
            require(
                lde.RunTool_AddFoldMirror(k, tilt, 90.0) is None and lde.NumberOfSurfaces == n + 2,
                "native fold failed",
            )
            if len(angles) > 1:
                m = s.MCE
                for _ in angles[1:]:
                    m.AddConfiguration(False)
                row = m.AddOperand()
                row.ChangeType(api().Editors.MCE.MultiConfigOperandType.PRAM)
                row.Param1 = k
                row.Param2 = 3 if q.axis == "X" else 4
                for i, d in enumerate(angles, 1):
                    row.GetOperandCell(i).DoubleValue = 45.0 + d
                m.SetCurrentConfiguration(len(angles))
            rows = _verify(s, api, k, q.axis, angles)

            def verify(copy: Any) -> None:
                require(copy.LDE.NumberOfSurfaces == n + 2, "fold count changed")
                _verify(copy, api, k, q.axis, angles)

            return {"mirrorSurface": k + 1, "samples": rows}, verify

        return _Design(system, api, ownership)._preview(
            "add_scan_mirror" if isinstance(q, Scan) else "add_fold_mirror", q.filePath, action
        )

    def pupil(*, request: Data) -> Data:
        q = Pupil.model_validate(request)
        require(ownership() == ApplicationOwnership.OWNED, "owned standalone required")
        source = system()
        require(
            str(source.Mode) == "Sequential" and not source.IsProjectDirectory,
            "non-project sequential required",
        )
        with scratch(source) as s:
            m = s.MCE
            n = s.LDE.NumberOfSurfaces
            data = s.SystemData
            require(
                str(data.Units.LensUnits) == "Millimeters"
                and str(data.Fields.GetFieldType()) == "Angle"
                and data.Fields.GetField(1).X == data.Fields.GetField(1).Y == 0
                and 1 <= m.NumberOfConfigurations <= 16
                and 1 <= q.scanSurface < q.pupilSurface < n - 1
                and q.wavelength <= data.Wavelengths.NumberOfWavelengths,
                "invalid pupil context",
            )
            rows = []
            for i in range(1, m.NumberOfConfigurations + 1):
                m.SetCurrentConfiguration(i)
                require(m.CurrentConfiguration == i, "configuration unavailable")
                h = []
                for j in (q.scanSurface, q.pupilSurface, n - 1):
                    c, left, right = _trace(s, api, j, q.wavelength)
                    h.append(
                        (
                            c["x"],
                            c["y"],
                            right["x"] - left["x"],
                            math.degrees(math.atan2(math.hypot(c["l"], c["m"]), abs(c["n"]))),
                        )
                    )
                x, y, dx, angle = h[1]
                if i == 1:
                    origin = (x, y)
                rows.append(
                    {
                        "configuration": i,
                        "localWalkMm": math.dist(origin, (x, y)),
                        "localChiefXYmm": [x, y],
                        "signedLocalXRatio": dx / h[0][2] if abs(h[0][2]) > 1e-10 else None,
                        "pupilChiefDeg": angle,
                        "imageChiefDeg": h[2][3],
                    }
                )
            return {
                "samples": rows,
                "scope": "axial local frames; not fixed-space walk; undefined ratio = null",
            }

    return {
        "add_fold_mirror": lambda *, request: build(Fold.model_validate(request)),
        "add_scan_mirror": lambda *, request: build(Scan.model_validate(request)),
        "scan_pupil_check": pupil,
    }
