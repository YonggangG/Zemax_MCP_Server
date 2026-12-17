"""Critical rays on a copy and metadata-only project conversion preflight."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.enums import enum_name

from .exchange import (
    _FOLDERS,
    Accessor,
    Exchange,
    Result,
    _destination,
    _file,
    _run,
    _scratch,
    _set,
    _stage,
    _tool,
)
from .zar import _safe_name

_RAYS = "generate_critical_rayset"
_PREFLIGHT = "project_conversion_preflight"
SPECS: dict[str, tuple[str, str, Result, tuple[str, ...]]] = {
    _RAYS: (
        "Export chief and marginal .crs from an owned standalone copy. Premium/Enterprise, "
        "sequential mm, one configuration, Real aiming, FloatByStop, all fields and wavelengths "
        "(up to 1024 pairs); missing or vignetted rays rejected.",
        "advanced-analysis",
        {"filePath": _file("crs")},
        ("filePath",),
    ),
    _PREFLIGHT: (
        "Inspect the saved sequential project's conversion inventory on an owned standalone copy. "
        "Read-only folder counts and potential shared-file conflicts; no conversion.",
        "lifecycle",
        {},
        (),
    ),
}


def _validate_crs(path: Path, fields: int, waves: list[float]) -> int:
    # 2025 R1.01 writes UTF-16, with intensity BEFORE wavelength. A successful
    # native run can silently omit vignetted rays, so check every bundle.
    _destination(_RAYS, str(path), ".crs", existing=True)
    count = 5 * fields * len(waves)
    if path.stat().st_size > 4096 + count * 1024:
        raise BackendError(_RAYS, "oversized rayset")
    expected = Counter(
        (field, format(wave, ".9E"), kind)
        for field in range(1, fields + 1)
        for wave in waves
        for kind in (0, 1, 1, 1, 1)
    )
    try:
        lines = path.read_text(encoding="utf-16").splitlines()
        if len(lines) != count + 2 or not lines[1].startswith("!x (start)"):
            raise ValueError
        n, units, date, pattern, *tilts = lines[0].split()
        datetime.strptime(date, "%Y%m%d")
        if (int(n), units, pattern) != (count, "4", "8") or len(tilts) != 3:
            raise ValueError
        if not all(math.isfinite(float(v)) for v in tilts):
            raise ValueError
        seen = set()
        for line in lines[2:]:
            row = tuple(map(float, line.split()))
            if (
                len(row) != 16
                or not all(map(math.isfinite, row))
                or row[6] != 1
                or not row[8].is_integer()
                or row[9] not in (0, 1)
                or not math.isclose(math.hypot(*row[3:6]), 1, abs_tol=1e-8)
                or not math.isclose(math.hypot(*row[13:]), 1, abs_tol=1e-8)
                or row[:9] in seen
            ):
                raise ValueError
            seen.add(row[:9])
            expected[int(row[8]), format(row[7], ".9E"), int(row[9])] -= 1
        if any(expected.values()):
            raise ValueError
    except ValueError as exc:
        raise BackendError(_RAYS, "invalid or incomplete native CRS; check vignetting") from exc
    return count


def _inventory(tool: Any, app: Any) -> Result:
    count = int(tool.NumberOfFilesInUse)
    if not 1 <= count <= 256:
        raise BackendError(_PREFLIGHT, "expected 1..256 project files")
    roots = {
        "GlassCat": Path(app.GlassDir),
        "Coatings": Path(app.CoatingDir),
        "ABgData": Path(app.ZemaxDataDir) / "ABG_DATA",
    }
    folders: Counter[str] = Counter()
    conflicts = unchecked = 0
    for i in range(count):
        item = tool.GetFileInUse(i)
        if item is None:
            raise BackendError(_PREFLIGHT, "incomplete project inventory")
        group = enum_name(item.KnownFolder)
        folders[group if group in _FOLDERS else "Other"] += 1
        if group == "Project":
            continue
        root = roots.get(group)
        name = str(item.Name)
        if (
            root is None
            or not root.is_absolute()
            or root.anchor.startswith(("\\\\", "//"))
            or item.RelativePath
            or not _safe_name(name)
            or Path(name).suffix.lower() not in _FOLDERS[group][1]
            or not root.is_dir()
        ):
            unchecked += 1
        elif (root / name).exists():
            conflicts += 1
    dependencies = count - folders["Project"]
    return {
        "file_count": count,
        "files_by_folder": dict(folders),
        "dependency_count": dependencies,
        "potential_shared_name_conflicts": conflicts,
        "unchecked_dependencies": unchecked,
        "conversion_performed": False,
        "blocked_reason": (
            "Dependencies may be written to shared folders even with no-overwrite."
            if dependencies
            else "Metadata only; native conversion is not supported."
        ),
    }


class _NativeFiles(Exchange):
    def project_conversion_preflight(self) -> Result:
        s = self._active(_PREFLIGHT)
        if not s.IsProjectDirectory or s.NeedsSave:
            raise BackendError(_PREFLIGHT, "requires a saved, unmodified project")
        lens = _destination(_PREFLIGHT, str(s.SystemFile), ".zos", existing=True)
        with _scratch(_PREFLIGHT, s, s.CopySystem()) as copy:
            if not copy.IsProjectDirectory or Path(copy.SystemFile) != lens or copy.NeedsSave:
                raise BackendError(_PREFLIGHT, "could not confirm the project copy")
            # The output directory only controls the lens. Never call Run or set overwrite flags.
            with _tool(_PREFLIGHT, copy.Tools.OpenProjectToFileConverter()) as tool:
                return _inventory(tool, s.TheApplication)

    def generate_critical_rayset(self, *, file_path: str) -> Result:
        s = self._active(_RAYS)
        app = s.TheApplication
        if enum_name(app.LicenseStatus) not in ("PremiumEdition", "EnterpriseEdition"):
            raise BackendError(_RAYS, "Premium or Enterprise required")
        destination = _destination(_RAYS, file_path, ".crs")
        if any(
            destination.is_relative_to(Path(p).resolve())
            for p in (
                app.ProgramDir,
                app.ZemaxDataDir,
                app.GlassDir,
                app.CoatingDir,
                app.ScatterDir,
            )
        ):
            raise BackendError(_RAYS, "choose a private folder outside OpticStudio and Zemax data")
        with _stage(_RAYS, destination) as path, _scratch(_RAYS, s, s.CopySystem()) as copy:
            data = copy.SystemData
            if (
                copy.MCE.NumberOfConfigurations != 1
                or enum_name(data.Units.LensUnits) != "Millimeters"
                or enum_name(data.RayAiming.RayAiming) != "Real"
                or enum_name(data.Aperture.ApertureType) != "FloatByStopSize"
            ):
                raise BackendError(
                    _RAYS, "requires one configuration, mm, Real aiming, FloatByStop"
                )
            fields = int(data.Fields.NumberOfFields)
            nw = int(data.Wavelengths.NumberOfWavelengths)
            if min(fields, nw) < 1 or fields * nw > 1024:
                raise BackendError(_RAYS, "expected 1..1024 field/wavelength pairs")
            waves = [float(data.Wavelengths.GetWavelength(i).Wavelength) for i in range(1, nw + 1)]
            if any(not math.isfinite(w) or w <= 0 for w in waves) or len(set(waves)) != nw:
                raise BackendError(_RAYS, "distinct positive wavelengths required")
            with _tool(_RAYS, copy.Tools.OpenCriticalRaysetGenerator()) as tool:
                _set(
                    tool,
                    _RAYS,
                    RayPattern=self.api().Tools.RayPatternOption.ChiefAndMarginals,
                    RayScale=1.0,
                    UseAllFields=True,
                    UseAllWavelengths=True,
                )
                tool.SaveCriticalRaysFilename = str(path)  # Set-only; verify the staged file below.
                if not tool.IsValid:
                    raise BackendError(_RAYS, "native rayset settings rejected")
                _run(_RAYS, tool)
            count = _validate_crs(path, fields, waves)
        return {
            "file_path": str(destination),
            "size_bytes": destination.stat().st_size,
            "format": "CRS",
            "lens_units": "Millimeters",
            "ray_pattern": "ChiefAndMarginals",
            "field_count": fields,
            "wavelength_count": nw,
            "ray_count": count,
        }


def build_operation_map(
    system: Accessor, api: Accessor, ownership: Accessor
) -> dict[str, Callable[..., Result]]:
    ops = _NativeFiles(system, api, ownership)
    return {name: getattr(ops, name) for name in SPECS}
