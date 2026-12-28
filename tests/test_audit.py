from types import SimpleNamespace as NS
from typing import Any

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems.audit import Audit, Policy, incidence
from zemax_mcp.zos.subsystems.review import isolated


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("clean", "PASS"),
        ("short", "FINDING"),
        ("mirror", "NOT_EVALUATED"),
        ("asphere", "NOT_EVALUATED"),
        ("break", "NOT_EVALUATED"),
        ("reverse", "NOT_EVALUATED"),
    ],
)
def test_geometry(kind: str, expected: str) -> None:
    tilt = NS(
        **{
            a + b: 0
            for a in ("BeforeSurface", "AfterSurface")
            for b in ("TiltX", "TiltY", "TiltZ", "DecenterX", "DecenterY")
        }
    )
    rows = [
        NS(
            Material="",
            Thickness=1.0,
            SemiDiameter=2.0,
            TypeName="Standard",
            TiltDecenterData=tilt,
            ApertureData=NS(CurrentType="None"),
        )
        for _ in range(4)
    ]
    rows[1].Material = "MIRROR" if kind == "mirror" else "N-BK7"
    if kind in ("mirror", "reverse"):
        rows[1].Thickness = -1.0
    if kind == "asphere":
        rows[1].TypeName = "Even Asphere"
    if kind == "break":
        rows[2].TypeName = "Coordinate Break"
    s = NS(
        LDE=NS(
            NumberOfSurfaces=4,
            GetSurfaceAt=rows.__getitem__,
            GetSag=lambda i, r, y: (True, 0.2 * r * r if i == 1 and kind == "short" else 0, 0),
        )
    )
    a = Audit(Policy(severity={"edge": "error"}))
    a.geometry(s)
    assert next(r for r in a.checks if r["id"] == "edge")["status"] == expected
    assert not any(r["id"] == "overlap" and r["status"] == "FINDING" for r in a.checks)
    if kind == "clean":
        assert all(r["status"] == "PASS" for r in a.checks)


def test_failed_ray() -> None:
    class Failed:
        def batch_ray_trace(self, **kwargs: Any) -> Any:
            return {"results": [{"success": False}] * 5}

    a = Audit(Policy())
    engine: Any = Failed()
    a.field(
        NS(LDE=NS(NumberOfSurfaces=4)),
        engine,
        {"normalization": "Radial", "fields": [{"ignore": False, "x": 0, "y": 0}]},
        1,
        1,
        True,
    )
    assert a.checks[0]["status"] == "FINDING" and a.checks[1]["status"] == "NOT_EVALUATED"
    assert incidence({"l": 0, "m": 0, "n": 1}, {"l2": 0, "m2": 0, "n2": -1}) == 0
    with pytest.raises(BackendError), isolated(None, None):
        pytest.fail("borrowed system")
