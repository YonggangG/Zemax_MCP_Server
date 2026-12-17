"""Compare native NSC paths against independently grouped actual ZRD segments."""

from pathlib import Path
from typing import Any

import pytest

from tests.live_batch10 import two_sources


async def exercise(call: Any, root: Path) -> dict[str, Any]:
    edition = (await call("info"))["edition"]
    assert edition in ("PremiumEdition", "EnterpriseEdition")
    await call("new_system", sequential=False)
    await two_sources(call, root)
    name = "paths.ZRD"
    await call(
        "nsc_ray_trace",
        rays=128,
        saveZrd=True,
        zrdFile=name,
        zrdFormat="CompressedFullData",
        split=False,
        scatter=False,
        ignoreErrors=False,
    )
    await call("save_file")
    read = await call("zrd_read", filePath=str(root / name), maxRays=129)
    assert not read["truncated"] and read["rays_scanned"] == 128
    before = await call("nsc_summary")
    files = {p.name for p in root.iterdir()}
    for bad in ("../paths.ZRD", "missing.ZRD"):
        with pytest.raises(RuntimeError):
            await call("nsc_path_analysis", zrdFile=bad)
    result = await call("nsc_path_analysis", zrdFile=name)
    assert not result["generated_filters"] and result["uncategorized_flux"] == 0
    assert result["total_hits"] == result["total_rays"] == 128
    assert result["total_flux_in"] == pytest.approx(3.0) and result[
        "total_flux_out"
    ] == pytest.approx(3.0)
    assert len(result["paths"]) == 2 and {p["source"] for p in result["paths"]} == {1, 3}
    for p in result["paths"]:
        hits = [
            r["segments"] for r in read["rays"] if r["segments"][0]["hit_object"] == p["source"]
        ]
        assert len(hits) == p["branches"] == 64
        assert all(
            [[z["hit_object"], z["hit_face"]] for z in ray] == p["object_faces"] for ray in hits
        )
        assert p["flux"] == pytest.approx(sum(ray[-1]["intensity"] for ray in hits))
    assert files == {p.name for p in root.iterdir()} and before == await call("nsc_summary")
    return {
        "nsc_path_analysis": {
            "edition": edition,
            "paths": result["paths"],
            "power": result["total_flux_out"],
            "rays": result["total_rays"],
            "zrd_match": True,
            "no_new_files": True,
        }
    }
