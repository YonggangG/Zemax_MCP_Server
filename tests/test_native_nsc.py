"""Offline limits, result validation, isolation and publication checks."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import Mock, patch

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.protocol import ApplicationOwnership
from zemax_mcp.zos.subsystems import native_nsc as ns
from zemax_mcp.zos.subsystems.analysis import AnalysisSubsystem
from zemax_mcp.zos.subsystems.nsc import NSCSubsystem


def _system(mode: str) -> Any:
    return NS(
        Mode=mode,
        IsProjectDirectory=False,
        SystemID=1,
        CopySystem=Mock(),
        MCE=NS(
            NumberOfConfigurations=1, NumberOfOperands=1, GetOperandAt=lambda _: NS(Type="MOFF")
        ),
        SystemData=NS(
            Units=NS(LensUnits="Millimeters", SourceUnits="Watts", SourceUnitPrefix="None"),
            Wavelengths=NS(NumberOfWavelengths=1, GetWavelength=lambda _: NS(Wavelength=0.55)),
            RayAiming=NS(RayAiming="Real"),
        ),
    )


def _ops(active: Any) -> Any:
    return ns.build_operation_map(lambda: active, Mock(), lambda: ApplicationOwnership.OWNED)


def test_owned_only_before_system_access() -> None:
    system = Mock()
    ops = ns.build_operation_map(system, Mock(), lambda: None)
    assert ops.keys() == ns.SPECS.keys() == {"lightning_trace", "convert_to_nsc_group"}
    with pytest.raises(BackendError, match="owned standalone"):
        ops["lightning_trace"]()
    with pytest.raises(BackendError, match="owned standalone"):
        ops["convert_to_nsc_group"](file_path="not-used.zos")
    system.assert_not_called()


def _scene() -> Any:
    s = _system("NonSequential")
    common = dict(
        IsActive=True,
        RefObject=0,
        InsideOf=0,
        TiltAboutX=0,
        TiltAboutY=0,
        TiltAboutZ=0,
        XPosition=0.0,
        YPosition=0.0,
    )
    src = NS(
        Type="SourcePoint",
        ZPosition=0.0,
        SourcesData=NS(SourceColor="SystemWavelengths"),
        ObjectData=NS(__implementation__=NS(ConeAngle=10, Power=2, NumberOfAnalysisRays=10000)),
        **common,
    )
    det = NS(
        Type="DetectorRectangle",
        ZPosition=10,
        Material="ABSORB",
        ObjectData=NS(
            __implementation__=NS(
                XHalfWidth=4,
                YHalfWidth=4,
                NumberXPixels=64,
                NumberYPixels=48,
                DataType=0,
                Mirroring=0,
                Smoothing=0,
            )
        ),
        **common,
    )
    s.NCE = NS(NumberOfObjects=2, GetObjectAt=lambda i: (src, det)[i - 1])
    return s


@pytest.mark.parametrize("sampling", [True, 16.0, 0, 256])
def test_sampling_limits(sampling: Any) -> None:
    with pytest.raises(BackendError, match="sampling"):
        _ops(None)["lightning_trace"](sampling=sampling)


def test_size_and_capture_checks_precede_copy() -> None:
    s = _scene()
    trace = _ops(s)["lightning_trace"]
    det = s.NCE.GetObjectAt(2)
    det.ObjectData.__implementation__.NumberXPixels = 1000000
    with pytest.raises(BackendError, match="pixels"):
        trace()
    det.ObjectData.__implementation__.NumberXPixels = 64
    det.XPosition = 3
    with pytest.raises(BackendError, match="cone"):
        trace()
    s.CopySystem.assert_not_called()


def test_cannot_clear_the_active_detector_or_reuse_old_energy() -> None:
    s = _scene()
    s.CopySystem.return_value = s
    trace = _ops(s)["lightning_trace"]
    with pytest.raises(BackendError, match="separate"):
        trace()
    scratch = _scene()
    scratch.SystemID = 2
    scratch.Close = Mock(return_value=True)
    scratch.Tools = Mock()
    clear = scratch.Tools.OpenNSCRayTrace.return_value
    clear.ClearDetectors.return_value = "Success"
    clear.IsRunning = False
    scratch.NCE.GetDetectorData = Mock(return_value=(True, 2.0))
    s.CopySystem.return_value = scratch
    with pytest.raises(BackendError, match="stale detector"):
        trace()
    clear.Close.assert_called_once()
    scratch.Tools.OpenLightningTrace.assert_not_called()
    scratch.Close.assert_called_once_with(False)


def test_flux_requires_independent_aggregate_shape_and_position() -> None:
    s = _scene()
    meta = ns._detector(s)
    s.NCE.GetDetectorData = Mock(return_value=(True, 2.0))
    grid: dict[str, Any] = {"shape": [48, 64], "values": [2 / 3072] * 3072}
    with patch.object(NSCSubsystem, "detector_data", return_value=grid):
        assert ns._flux(s, Mock(), meta)["centroid_mm"] == pytest.approx([0, 0])
        grid["shape"] = [64, 48]
        with pytest.raises(BackendError, match="grid"):
            ns._flux(s, Mock(), meta)
        grid["shape"] = [48, 64]
        grid["values"] = [2.0] + [0.0] * 3071
        with pytest.raises(BackendError, match="centroid"):
            ns._flux(s, Mock(), meta)
        for v in [float("nan"), -1, 0, 1]:
            grid["values"][0] = v
            with pytest.raises(BackendError, match="grid"):
                ns._flux(s, Mock(), meta)


def test_verify_rejects_topology_and_ray_failures() -> None:
    s = _system("Sequential")
    s.LDE = NS(
        NumberOfSurfaces=6,
        StopSurface=1,
        GetSurfaceAt=lambda i: NS(Type="NonSequential" if i == 2 else "Standard"),
    )
    lens = NS(Radius1=50, Radius2=-50, Thickness=5)
    embedded = NS(Type="StandardLens", Material="N-BK7", ObjectData=NS(__implementation__=lens))
    s.NCE = NS(ActiveSurface=2, NumberOfObjects=2, GetObjectAt=lambda _: embedded)
    inputs = (50.0, -50.0, 5.0)
    with pytest.raises(BackendError, match="topology"):
        ns._verify(s, Mock(), inputs, [])
    s.NCE.NumberOfObjects = 1
    rows = [
        dict(
            success=True,
            ray_number=i,
            error_code=0,
            vignette_code=0,
            intensity=1,
            x=x,
            y=y,
            z=0,
            l=-x / 10,
            m=-y / 10,
            n=1,
        )
        for i, (x, y) in enumerate(ns._PUPIL, 1)
    ]
    with patch.object(AnalysisSubsystem, "batch_ray_trace", return_value={"results": rows}):
        rays = ns._rays(s, Mock())
        assert ns._verify(s, Mock(), inputs, rays)["max_position_error_mm"] == 0
        rows[1]["l"] += 1e-6
        with pytest.raises(BackendError, match="direction mismatch"):
            ns._verify(s, Mock(), inputs, rays)
        rows[2]["vignette_code"] = 3
        with pytest.raises(BackendError, match="vignetted"):
            ns._verify(s, Mock(), inputs, rays)
        lens.Radius2 = -55
        with pytest.raises(BackendError, match="prescription"):
            ns._verify(s, Mock(), inputs, rays)


def test_bad_reload_discards_private_lens_and_sidecar(tmp_path: Path) -> None:
    active = _system("Sequential")
    scratch = Mock(SystemID=2, NeedsSave=False)
    active.CopySystem.return_value = scratch
    tool = scratch.Tools.OpenConvertToNSCGroup.return_value
    tool.IsAsynchronous = tool.IsRunning = False
    tool.IsValid = tool.Succeeded = True
    fresh = Mock(SystemID=3)
    active.TheApplication = Mock()
    active.TheApplication.CreateNewSystem.return_value = fresh
    fresh.LoadFile.return_value = False
    dst = tmp_path / "out.zos"

    def save(path: str) -> None:
        scratch.SystemFile = path
        Path(path).write_bytes(b"lens")
        Path(path).with_suffix(".ZDA").write_bytes(b"session")

    scratch.SaveAs.side_effect = save
    with (
        patch.object(ns, "_singlet", return_value=(50, -50, 5)),
        patch.object(ns, "_rays", return_value=[]),
        patch.object(ns, "_verify", return_value={}),
        pytest.raises(BackendError, match="reopen"),
    ):
        _ops(active)["convert_to_nsc_group"](file_path=str(dst))
    assert not list(tmp_path.iterdir())
    assert tool.ConvertFileToNSC is False and (tool.FirstSurface, tool.LastSurface) == (2, 3)
    tool.Close.assert_called_once()
    scratch.Close.assert_called_once_with(False)
    fresh.Close.assert_called_once_with(False)
