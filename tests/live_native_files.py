"""Independently read a native CRS and inspect a disposable project without conversion."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.live_analysis import load_double_gauss


def _snapshot(root: Path) -> dict[Path, bytes | None]:
    return {p: sha256(p.read_bytes()).digest() if p.is_file() else None for p in root.rglob("*")}


async def _rays(call: Any, root: Path) -> dict[str, Any]:
    await load_double_gauss(call, root)
    target = root / "critical.crs"
    with pytest.raises(RuntimeError):
        await call("generate_critical_rayset", filePath=str(target))
    assert not target.exists()
    await call("set_aperture", apertureType="FloatByStop", value=1.0)
    await call("set_surface", surfaceNumber=6, semiDiameter=5.0)
    lens = root / "floating.zos"
    await call("save_file", filePath=str(lens))
    await call("open_file", filePath=str(lens))
    assert (await call("get_ray_aiming"))["ray_aiming"] == "Real"
    before = await call("get_system")
    first = await call("get_first_order_data")
    assert not first["needs_save"]
    snapshot = _snapshot(root)
    result = await call("generate_critical_rayset", filePath=str(target))
    assert result["size_bytes"] == target.stat().st_size and result["format"] == "CRS"
    assert Path(result["file_path"]) == target
    saved = _snapshot(root)
    assert set(saved) - set(snapshot) == {target} and snapshot.items() <= saved.items()
    with pytest.raises(RuntimeError):
        await call("generate_critical_rayset", filePath=str(target))
    assert _snapshot(root) == saved and await call("get_system") == before
    assert await call("get_first_order_data") == first
    header = target.read_text(encoding="utf-16").splitlines()[0].split()
    assert header[:2] == ["45", "4"] and header[3] == "8"
    rows = np.loadtxt(target, encoding="utf-16", skiprows=2)
    assert rows.shape == (45, 16) and np.isfinite(rows).all() and result["ray_count"] == 45
    for columns in (rows[:, 3:6], rows[:, 13:16]):
        np.testing.assert_allclose(np.linalg.norm(columns, axis=1), 1.0, rtol=1e-8)
    # Double Gauss has an untilted global image plane. Compare the saved global
    # targets for all chiefs to direct measurements on the original system.
    transform = await call("get_global_matrix", surfaceNumber=12)
    np.testing.assert_allclose(transform["rotation"], np.eye(3))
    fields = [f["y"] for f in before["fields"]]
    traced = 0
    for i, wave in enumerate(before["wavelengths"], 1):
        trace = await call(
            "batch_ray_trace", wavelength=i, rays=[[0, y / max(fields), 0, 0] for y in fields]
        )
        for j, ray in enumerate(trace["results"], 1):
            assert ray["success"] and not ray["error_code"] and not ray["vignette_code"]
            bundle = rows[(rows[:, 8] == j) & np.isclose(rows[:, 7], wave["wavelength"])]
            assert sorted(bundle[:, 9]) == [0, 1, 1, 1, 1]
            chief = bundle[bundle[:, 9] == 0][0]
            endpoint = np.asarray(transform["origin"]) + [ray[k] for k in "xyz"]
            np.testing.assert_allclose(chief[10:13], endpoint, atol=1e-7, rtol=1e-9)
            np.testing.assert_allclose(chief[13:], [ray[k] for k in "lmn"], atol=1e-9)
            traced += 1
    assert traced == 9
    return {"format": "CRS", "rays": 45, "chief_targets_verified": traced, "source_unchanged": True}


async def _preflight(call: Any, root: Path) -> dict[str, Any]:
    await call("new_system", sequential=True)
    await call("set_ray_aiming", rayAiming="Real")
    await call("set_surface", surfaceNumber=1, radius=42.5, thickness=6.25)
    await call("add_surface", radius=-50.0, thickness=32.0)
    await call("save_file", filePath=str(root / "seed.zos"))
    with pytest.raises(RuntimeError):
        await call("project_conversion_preflight")
    archive = root / "seed.zar"
    await call("create_zar", filePath=str(archive))
    folder = root / "isolated"
    project = await call("restore_zar", filePath=str(archive), outputFolder=str(folder))
    lens = Path(project["lens_paths"][0])
    assert lens.resolve().parent == folder
    await call("open_file", filePath=str(lens))
    assert (await call("get_ray_aiming"))["ray_aiming"] == "Real"
    before = await call("get_system")
    snapshot = _snapshot(root)
    result = await call("project_conversion_preflight")
    assert _snapshot(root) == snapshot and await call("get_system") == before
    assert not result["conversion_performed"] and "shared" in result["blocked_reason"]
    counts = result["files_by_folder"]
    assert counts == {"Project": 2, "GlassCat": 1, "Coatings": 1, "ABgData": 1}
    assert result["file_count"] == sum(counts.values())
    assert result["dependency_count"] == result["potential_shared_name_conflicts"] == 3
    assert result["unchecked_dependencies"] == 0
    assert len([p for p in folder.rglob("*") if p.suffix.lower() in (".agf", ".dat")]) == 3
    await call("set_surface", surfaceNumber=1, thickness=7.0)
    with pytest.raises(RuntimeError):
        await call("project_conversion_preflight")
    return {
        "files_by_folder": counts,
        "potential_shared_name_conflicts": result["potential_shared_name_conflicts"],
        "conversion_performed": False,
        "source_unchanged": True,
    }


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    return {
        "generate_critical_rayset": await _rays(call, root),
        "project_conversion_preflight": await _preflight(call, root),
    }
