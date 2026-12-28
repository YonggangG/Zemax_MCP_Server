"""Derived Huygens intensity widths; no inference of Strehl or integrated energy."""

from __future__ import annotations

import math
from typing import Any

from ..adapters.analysis_runner import AnalysisRunner
from .diagnostics import finite, require


class WidthRunner(AnalysisRunner):
    """Keep the ordinary response cap, but measure before dropping samples."""

    MAX_GRID_CELLS = 1024**2
    measurement: dict[str, Any]

    def extract_grids(self, results: Any) -> list[dict[str, Any]]:
        require(results.NumberOfDataGrids == 1, "one Huygens PSF grid required")
        native = results.GetDataGrid(0)
        require(3 <= native.Nx == native.Ny <= 1024, "unexpected PSF grid size")
        (grid,) = super().extract_grids(results)
        size = int(native.Nx)
        require(grid["source_shape"] == [size, size], "inconsistent PSF grid shape")
        # Native sample coordinates avoid assuming MinX/Y are pixel centers.
        for axis, coordinate in (("x", native.X), ("y", native.Y)):
            start = finite(coordinate(0))
            end = finite(coordinate(size - 1))
            require(
                math.isclose(end - start, (size - 1) * grid["d" + axis], rel_tol=1e-8),
                "PSF coordinates and sampling disagree",
            )
            grid["first_" + axis] = start
        self.measurement = widths(grid)
        if size**2 > AnalysisRunner.MAX_GRID_CELLS:
            step = math.ceil(size / math.sqrt(AnalysisRunner.MAX_GRID_CELLS))
            sampled = [row[::step] for row in grid["values"][::step]]
            grid.update(
                values=sampled,
                shape=[len(sampled), len(sampled)],
                row_step=step,
                column_step=step,
                decimated=True,
            )
        return [grid]


def _width(line: list[float], peak: int, step: float) -> float | None:
    half = line[peak] / 2
    crossings = []
    for sign in (-1, 1):
        i = peak
        while 0 <= i + sign < len(line):
            j = i + sign
            if line[j] <= half:
                crossings.append(i + sign * (line[i] - half) / (line[i] - line[j]))
                break
            i = j
        else:
            return None
    return finite(step * (crossings[1] - crossings[0]))


def widths(grid: dict[str, Any]) -> dict[str, Any]:
    """Use full resolution rows (+Y) and columns (+X), never display samples."""
    rows = grid["values"]
    ny, nx = grid["source_shape"]
    require(
        not grid["decimated"]
        and 3 <= ny <= 1024
        and 3 <= nx <= 1024
        and len(rows) == ny
        and all(len(row) == nx for row in rows),
        "invalid full PSF grid",
    )
    dx, dy = finite(grid["dx"]), finite(grid["dy"])
    require(dx > 0 and dy > 0, "invalid PSF sampling")
    require(
        all(
            isinstance(v, (int, float)) and math.isfinite(v) and v >= 0 for row in rows for v in row
        ),
        "expected finite nonnegative intensities",
    )
    peak = max(map(max, rows))
    require(peak > 0, "no PSF signal")
    y = next(i for i, row in enumerate(rows) if peak in row)
    x = rows[y].index(peak)
    wx = _width(rows[y], x, dx)
    wy = _width([row[x] for row in rows], y, dy)
    return {
        "kind": "derived",
        "method": "nearest linear half-peak crossings through sampled maximum",
        "coordinates": "native sample X(column), Y(row); not absolute image position",
        "peakXUm": finite(grid["first_x"] + x * dx),
        "peakYUm": finite(grid["first_y"] + y * dy),
        "peakColumn": x,
        "peakRow": y,
        "multipleMaxima": sum(row.count(peak) for row in rows) > 1,
        "dxUm": dx,
        "dyUm": dy,
        "fwhmXUm": wx,
        "fwhmYUm": wy,
        "clippedX": wx is None,
        "clippedY": wy is None,
        "peakOnBoundary": x in (0, nx - 1) or y in (0, ny - 1),
        "uncertainty": "Peak quantized to grid; each crossing bracket spans one step. "
        "Verify convergence with finer sampling; missing widths lack a crossing.",
    }
