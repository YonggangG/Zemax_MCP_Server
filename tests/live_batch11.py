"""Batch 11: decode actual graphics and round-trip a trusted disposable project."""

from __future__ import annotations

import re
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.live_analysis import load_double_gauss


def _digest(path: Path) -> bytes:
    return sha256(path.read_bytes()).digest()


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    await load_double_gauss(call, root)
    clean = root / "render.zos"
    await call("save_file", filePath=str(clean))
    await call("open_file", filePath=str(clean))
    model = _digest(clean)
    first = await call("get_first_order_data")
    assert not first["needs_save"] and (await call("get_ray_aiming"))["ray_aiming"] == "Real"
    png = root / "section.png"
    with pytest.raises(RuntimeError):
        await call("export_layout", filePath=str(root / "invalid.bmp"))
    layout = await call("export_layout", filePath=str(png))
    with import_module("PIL.Image").open(png) as image:
        assert image.format == layout["format"] == "PNG" and image.mode == "RGB"
        assert image.size == (layout["width"], layout["height"]) == (800, 480)
        pixels = np.asarray(image)
        nonwhite = int(np.count_nonzero((pixels != 255).any(axis=2)))
        assert 1000 < nonwhite < 800 * 480 and (pixels.max(axis=2) > pixels.min(axis=2)).any()
    before = _digest(png)
    with pytest.raises(RuntimeError):
        await call("export_layout", filePath=str(png))
    assert _digest(png) == before and layout["size_bytes"] == png.stat().st_size
    step = root / "element.step"
    with pytest.raises(RuntimeError):
        await call("export_cad", filePath=str(step), firstSurface=1, lastSurface=12)
    cad = await call("export_cad", filePath=str(step), firstSurface=1, lastSurface=2)
    raw = step.read_bytes()
    assert raw.startswith(b"ISO-10303-21;") and raw.rstrip().endswith(b"END-ISO-10303-21;")
    entities = cad["geometry_entities"]
    assert cad["rays"] == 0 and cad["size_bytes"] == len(raw) and cad["format"] == "STEP"
    assert entities["MANIFOLD_SOLID_BREP"] == entities["CLOSED_SHELL"] == 1
    assert len(re.findall(rb"#\d+\s*=\s*ADVANCED_FACE\s*\(", raw)) == entities["ADVANCED_FACE"] >= 2
    assert _digest(clean) == model and await call("get_first_order_data") == first
    assert Path((await call("get_system"))["file"]) == clean

    # A generated, dependency-local ZAR restore provides a real project without
    # converting a user lens, adding shared files, or borrowing an existing project.
    await call("new_system", sequential=True)
    await call("set_ray_aiming", rayAiming="Real")
    await call("set_surface", surfaceNumber=1, radius=42.5, thickness=6.25)
    await call("add_surface", radius=-50.0, thickness=32.0)
    await call("set_title_notes", title="Disposable project")
    seed = root / "fixture.zos"
    await call("save_file", filePath=str(seed))
    seed_digest = _digest(seed)
    archive = root / "trusted.zprj"
    with pytest.raises(RuntimeError):
        await call("create_zprj", filePath=str(archive))
    zar = root / "seed.zar"
    await call("create_zar", filePath=str(zar))
    source = root / "source"
    local = await call("restore_zar", filePath=str(zar), outputFolder=str(source))
    lens = Path(local["lens_paths"][0])
    assert lens.resolve().parent == source and _digest(seed) == seed_digest
    await call("open_file", filePath=str(lens))
    assert (await call("get_ray_aiming"))["ray_aiming"] == "Real"
    original = _digest(lens)
    created = await call("create_zprj", filePath=str(archive))
    assert archive.stat().st_size == created["size_bytes"] > 0 and created["use_data_compression"]
    archive_digest = _digest(archive)
    with pytest.raises(RuntimeError):
        await call("create_zprj", filePath=str(archive))
    out = root / "restored"
    with pytest.raises(RuntimeError):
        await call("restore_zprj", filePath=str(archive), outputFolder=str(out), trusted=False)
    assert not out.exists()
    restored = await call(
        "restore_zprj", filePath=str(archive), outputFolder=str(out), trusted=True
    )
    with pytest.raises(RuntimeError):
        await call("restore_zprj", filePath=str(archive), outputFolder=str(out), trusted=True)
    assert Path((await call("get_system"))["file"]) == lens and _digest(lens) == original
    assert _digest(archive) == archive_digest and restored["project_directory"]
    new = Path(restored["lens_path"])
    files = [p for p in out.rglob("*") if p.is_file()]
    assert new.resolve().parent == out and all(p.resolve().is_relative_to(out) for p in files)
    assert len(files) == restored["restored_file_count"] >= created["archive_file_count"] > 1
    assert restored["archive_file_count"] == created["archive_file_count"]
    linked = [p for p in files if p.suffix.lower() in {".dat", ".agf"}]
    assert linked and all(_digest(p) == _digest(source / p.relative_to(out)) for p in linked)
    await call("open_file", filePath=str(new))
    assert (await call("get_title_notes"))["title"] == "Disposable project"
    assert (await call("get_ray_aiming"))["ray_aiming"] == "Real"
    row = await call("get_surface", surfaceNumber=1)
    assert row["radius"] == pytest.approx(42.5) and row["thickness"] == 6.25
    await call("set_surface", surfaceNumber=1, thickness=7.0)
    with pytest.raises(RuntimeError):
        await call("create_zprj", filePath=str(root / "dirty.zprj"))
    return {
        "export_layout": {
            "width": layout["width"],
            "height": layout["height"],
            "format": "PNG",
            "nonwhite_pixels": nonwhite,
            "source_unchanged": True,
        },
        "export_cad": {
            "format": "STEP",
            "surfaces": [cad["first_surface"], cad["last_surface"]],
            "rays": cad["rays"],
            "geometry_entities": entities,
            "source_unchanged": True,
        },
        "create_zprj": {
            "archive_file_count": created["archive_file_count"],
            "size_bytes": created["size_bytes"],
            "compression": True,
            "source_unchanged": True,
        },
        "restore_zprj": {
            "restored_file_count": len(files),
            "matching_local_dependencies": len(linked),
            "original_still_active": True,
            "restored_radius": row["radius"],
            "restored_thickness": row["thickness"],
        },
    }
