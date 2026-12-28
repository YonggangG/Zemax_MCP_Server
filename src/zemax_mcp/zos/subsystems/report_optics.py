"""Display-only MTF thresholds and a meridional vector projection of native samples."""

from __future__ import annotations

import math
from itertools import pairwise
from typing import Any

import numpy as np

from zemax_mcp.report_html import COLORS

from .analysis import AnalysisSubsystem
from .diagnostics import require
from .review import normalized

Line = list[tuple[float, float]]


def crossing(line: Line, level: float) -> float | None:
    for (x, y), (u, v) in pairwise(line):
        if y == level:
            return x
        if y > level >= v:
            return x + (u - x) * (y - level) / (y - v)
    return None


def average_half(lines: list[Line]) -> float | None:
    if not lines or not all(lines):
        return None
    start = max(line[0][0] for line in lines)
    stop = min(line[-1][0] for line in lines)
    axis = sorted({x for line in lines for x, _ in line if start <= x <= stop})
    if len(axis) < 2:
        return None
    mean = np.mean(
        [np.interp(axis, [x for x, _ in line], [y for _, y in line]) for line in lines], axis=0
    )
    return crossing(list(zip(axis, mean.tolist(), strict=True)), 0.5)


def display_curves(lines: dict[str, Line]) -> tuple[dict[str, Line], str]:
    ends = {name: crossing(line, 0.2) for name, line in lines.items()}
    label = " · ".join(
        f"{name[0]}20: {x:.4g}" if x is not None else f"{name[0]}20: not reached"
        for name, x in ends.items()
    )
    if None in ends.values():
        return lines, label
    limit = max(x for x in ends.values() if x is not None)
    shown = {}
    for name, line in lines.items():
        segment = [p for p in line if p[0] < limit]
        segment.append((limit, float(np.interp(limit, [x for x, _ in line], [y for _, y in line]))))
        shown[name] = segment
    return shown, label


def layout(s: Any, a: AnalysisSubsystem, c: dict[str, Any], wave: int) -> str:
    """Equal-scale global Z/Y view. Draw sampled optical edges, not barrel dimensions."""
    pupil = [
        [*normalized(c, i), 0.0, p]
        for i in range(1, len(c["fields"]) + 1)
        for p in (-0.9, 0.0, 0.9)
    ]
    paths: list[Line] = [[] for _ in pupil]
    surfaces: list[Line] = []
    materials = []
    last = s.LDE.NumberOfSurfaces - 1
    for i in range(1, last + 1):
        r = s.LDE.GetSurfaceAt(i)
        require(
            str(r.TypeName)
            in {
                "Standard",
                "Even Asphere",
                "Extended Asphere",
                "EvenAsphere",
                "ExtendedAsphere",
                "Coordinate Break",
                "CoordinateBreak",
            },
            "unsupported layout surface",
        )
        g = s.LDE.GetGlobalMatrix(i)
        require(
            g[0] and abs(g[10]) < 1e-7 and abs(g[2]) + abs(g[3]) < 1e-7,
            "requires a meridional train",
        )

        def project(y: float, z: float, m: Any = g) -> tuple[float, float]:
            return m[12] + m[8] * y + m[9] * z, m[11] + m[5] * y + m[6] * z

        edge = []
        if "Coordinate" not in str(r.TypeName):
            semi = float(r.SemiDiameter)
            require(math.isfinite(semi) and semi > 0, "missing clear radius")
            for j in range(-64, 65):
                y = semi * j / 64
                ok, z, _ = s.LDE.GetSag(i, 0.0, y)
                require(ok and math.isfinite(z), "invalid sag")
                edge.append(project(y, z))
        surfaces.append(edge)
        materials.append(str(r.Material or ""))
        rays = a.batch_ray_trace(rays=pupil, wavelength=wave, to_surface=i)["results"]
        for path, ray in zip(paths, rays, strict=True):
            if (
                len(path) == i - 1
                and ray["success"]
                and not ray["error_code"]
                and not ray["vignette_code"]
            ):
                path.append(project(ray["y"], ray["z"]))
    points = [p for line in surfaces + paths for p in line]
    require(all(math.isfinite(v) for p in points for v in p), "invalid coordinates")
    xs, ys = zip(*points, strict=True)
    span = max(xs) - min(xs)
    require(span > 0, "zero layout extent")
    scale = min(880 / span, 440 / max(1e-9, max(ys) - min(ys)))
    mid_x = (max(xs) + min(xs)) / 2
    mid_y = (max(ys) + min(ys)) / 2

    def xy(line: Line) -> str:
        return " ".join(
            f"{480 + (x - mid_x) * scale:.5f},{245 - (y - mid_y) * scale:.5f}" for x, y in line
        )

    length = 160 / scale
    unit = 10 ** math.floor(math.log10(length))
    bar = max(v * unit for v in (1, 2, 5) if v * unit <= length)
    out = [
        "<figure><figcaption>Global Z/Y · native sag and real rays · primary wave</figcaption>",
        '<svg role="img" aria-label="Optical section in mm" viewBox="0 0 960 540">',
    ]
    for i, line in enumerate(surfaces):
        if not line:
            continue
        if i + 1 < len(surfaces) and materials[i] not in ("", "MIRROR", "-") and surfaces[i + 1]:
            outline = xy(line + surfaces[i + 1][::-1])
            out.append(f'<polygon points="{outline}" fill="#d7eef5" stroke="#568495"/>')
        color = "#bd451b" if i == last - 1 else "#103046"
        out.append(
            f'<polyline points="{xy(line)}" fill="none" stroke="{color}" stroke-width="1.6"/>'
        )
    for j, path in enumerate(paths):
        if len(path) > 1:
            out.append(f'<polyline points="{xy(path)}" fill="none" stroke="{COLORS[j // 3]}"/>')
    out.append(
        f'<path d="M40 497v12m0 -6h{bar * scale:g}m0 -6v12" stroke="#103046" stroke-width="2"/>'
    )
    out.append(f'<text x="40" y="528" style="font-size:16px">{bar:g} mm</text></svg>')
    out.extend(
        f'<span style="color:{COLORS[i]}">F{i + 1} · {f["y"]:g}°</span> '
        for i, f in enumerate(c["fields"])
    )
    out.append(
        f" · Z extent {span:.5g} mm · {sum(len(p) == last for p in paths)}/{len(paths)} "
        "rays to image. Sampled optical edges only.</figure>"
    )
    return "".join(out)
