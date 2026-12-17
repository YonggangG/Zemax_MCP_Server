"""Offline coverage for fail-closed CRS publication and read-only project metadata."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems import native_files


def _system(root: Path) -> Mock:
    app = Mock(LicenseStatus="PremiumEdition")
    for key in ("ProgramDir", "ZemaxDataDir", "GlassDir", "CoatingDir", "ScatterDir"):
        setattr(app, key, str(root / key))
    active = Mock(Mode="Sequential", SystemID=1, TheApplication=app)
    clone = active.CopySystem.return_value
    clone.SystemID = 2
    clone.MCE.NumberOfConfigurations = 1
    data = clone.SystemData
    data.Units.LensUnits = "Millimeters"
    data.RayAiming.RayAiming = "Real"
    data.Aperture.ApertureType = "FloatByStopSize"
    data.Fields.NumberOfFields = data.Wavelengths.NumberOfWavelengths = 1
    data.Wavelengths.GetWavelength.return_value.Wavelength = 0.55
    return active


def _operations(active: Mock, ownership: str = "owned") -> dict[str, Any]:
    api = Mock()
    api.Tools.RayPatternOption.ChiefAndMarginals = "ChiefAndMarginals"
    return native_files.build_operation_map(lambda: active, lambda: api, lambda: ownership)


def _sample() -> str:
    rows = ["5 4 20260301 8 0 0 0", "!x (start) y (start)"]
    for i in range(5):
        rows.append(f"{i} 0 0 0 0 1 1 0.55 1 {int(i > 0)} 0 0 40 0 0 1")
    return "\n".join(rows)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("5 4", "4 4"),
        ("5 4", "5 3"),
        ("20260301", "20260332"),
        ("8 0 0 0", "8 nan 0 0"),
        ("!x", "!y"),
        ("0.55", "0.56"),
        ("0.55 1", "0.55 1.5"),
        ("0.55 1 0", "0.55 1 1"),
        ("40 0 0 1", "40 0 0 0.5"),
        ("40", "inf"),
        ("\n4 0", "\n3 0"),
        ("\n4 0", "\n4"),
    ],
)
def test_invalid_header_or_ray_rejected(tmp_path: Path, before: str, after: str) -> None:
    path = tmp_path / "test.crs"
    path.write_text(_sample().replace(before, after, 1), encoding="utf-16")
    with pytest.raises(BackendError, match="incomplete"):
        native_files._validate_crs(path, 1, [0.55])


@pytest.mark.parametrize("outcome", ["valid", "missing", "corrupt", "race"])
def test_publish_only_valid_complete_output(tmp_path: Path, outcome: str) -> None:
    active = _system(tmp_path)
    clone = active.CopySystem.return_value
    tool = clone.Tools.OpenCriticalRaysetGenerator.return_value
    tool.IsRunning = tool.IsAsynchronous = False
    tool.IsValid = tool.Succeeded = True
    target = tmp_path / "critical.crs"

    def generate() -> bool:
        staged = Path(tool.SaveCriticalRaysFilename)
        assert not target.exists() and staged.parent.parent == tmp_path
        assert (
            tool.RayPattern == "ChiefAndMarginals" and tool.UseAllFields and tool.UseAllWavelengths
        )
        if outcome != "missing":
            staged.write_text("bad" if outcome == "corrupt" else _sample(), encoding="utf-16")
        if outcome == "race":
            target.write_bytes(b"existing")
        return True

    tool.Run.side_effect = generate
    generate_rays = _operations(active)["generate_critical_rayset"]
    if outcome == "valid":
        result = generate_rays(file_path=str(target))
        assert result["ray_count"] == 5 and target.read_text(encoding="utf-16") == _sample()
    elif outcome == "race":
        with pytest.raises(FileExistsError):
            generate_rays(file_path=str(target))
        assert target.read_bytes() == b"existing"
    else:
        with pytest.raises(BackendError):
            generate_rays(file_path=str(target))
        assert not target.exists()
    assert not Path(tool.SaveCriticalRaysFilename).parent.exists()
    tool.Close.assert_called_once()
    clone.Close.assert_called_once_with(False)
    active.Tools.OpenCriticalRaysetGenerator.assert_not_called()


def test_reject_unsafe_paths_and_unsupported_licenses_before_copy(tmp_path: Path) -> None:
    active = _system(tmp_path)
    generate = _operations(active)["generate_critical_rayset"]
    shared = Path(active.TheApplication.ZemaxDataDir)
    shared.mkdir()
    existing = tmp_path / "existing.crs"
    existing.touch()
    for path in (shared / "new.crs", tmp_path / "bad.txt", existing, Path("relative.crs")):
        with pytest.raises(BackendError):
            generate(file_path=str(path))
    active.TheApplication.LicenseStatus = "ProfessionalEdition"
    with pytest.raises(BackendError, match="Premium"):
        generate(file_path=str(tmp_path / "out.crs"))
    active.CopySystem.assert_not_called()


def test_preconditions_before_native_tool(tmp_path: Path) -> None:
    active = _system(tmp_path)
    clone = active.CopySystem.return_value
    generate = _operations(active)["generate_critical_rayset"]
    for count, aiming in ((1, "Off"), (1025, "Real")):
        clone.SystemData.RayAiming.RayAiming = aiming
        clone.SystemData.Fields.NumberOfFields = count
        with pytest.raises(BackendError):
            generate(file_path=str(tmp_path / "out.crs"))
    assert not list(tmp_path.iterdir())
    clone.Tools.OpenCriticalRaysetGenerator.assert_not_called()
    assert clone.Close.call_count == 2


def test_borrowed_and_nonproject_rejected(tmp_path: Path) -> None:
    active = _system(tmp_path)
    ops = _operations(active, "borrowed")
    assert (
        set(ops)
        == set(native_files.SPECS)
        == {"generate_critical_rayset", "project_conversion_preflight"}
    )
    with pytest.raises(BackendError, match="owned"):
        ops["generate_critical_rayset"](file_path=str(tmp_path / "out.crs"))
    with pytest.raises(BackendError, match="owned"):
        ops["project_conversion_preflight"]()
    active.IsProjectDirectory = False
    with pytest.raises(BackendError, match="project"):
        _operations(active)["project_conversion_preflight"]()
    active.CopySystem.assert_not_called()


def test_preflight_never_runs_or_discloses_names(tmp_path: Path) -> None:
    active = _system(tmp_path)
    clone = active.CopySystem.return_value
    lens = tmp_path / "private.zos"
    lens.write_bytes(b"fixture")
    for s in (active, clone):
        s.IsProjectDirectory = True
        s.SystemFile = str(lens)
        s.NeedsSave = False
    catalog = Path(active.TheApplication.GlassDir)
    catalog.mkdir()
    (catalog / "private.agf").write_bytes(b"unchanged")
    tool = clone.Tools.OpenProjectToFileConverter.return_value
    tool.IsRunning = False
    items = [
        SimpleNamespace(KnownFolder="Project", Name=lens.name),
        SimpleNamespace(KnownFolder="GlassCat", Name="private.agf", RelativePath=""),
        SimpleNamespace(KnownFolder="GlassCat", Name="../private.agf", RelativePath=""),
        SimpleNamespace(KnownFolder="private", Name="private.dat", RelativePath="nested"),
    ]
    tool.NumberOfFilesInUse = len(items)
    tool.GetFileInUse.side_effect = items
    result = _operations(active)["project_conversion_preflight"]()
    assert result["files_by_folder"] == {"Project": 1, "GlassCat": 2, "Other": 1}
    assert result["dependency_count"] == 3 and result["unchecked_dependencies"] == 2
    assert result["potential_shared_name_conflicts"] == 1 and not result["conversion_performed"]
    assert "private" not in str(result) and "shared" in result["blocked_reason"]
    assert [c[0] for c in tool.method_calls] == ["GetFileInUse"] * len(items) + ["Close"]
    clone.Close.assert_called_once_with(False)
    active.Tools.OpenProjectToFileConverter.assert_not_called()
    assert (catalog / "private.agf").read_bytes() == b"unchanged"
