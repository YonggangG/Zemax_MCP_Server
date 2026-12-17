"""Guardrails for isolated sequential previews and verified exports."""

from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import Mock

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems import native_design as nd


def _lens() -> Any:
    rows = [
        NS(
            Material=glass,
            Conic=0.0,
            Type="Standard",
            RadiusCell=NS(Solve="Variable"),
            ConicCell=NS(Solve="Fixed"),
        )
        for glass in ("", "N-BK7", "", "")
    ]
    return NS(
        SystemID=1,
        Mode="Sequential",
        IsProjectDirectory=False,
        SystemData=NS(
            Units=NS(LensUnits="Millimeters"),
            Aperture=NS(AFocalImageSpace=False),
            Fields=NS(NumberOfFields=1, GetFieldType=lambda: "Angle"),
            Wavelengths=NS(NumberOfWavelengths=1),
        ),
        MCE=NS(NumberOfConfigurations=1, NumberOfOperands=0),
        LDE=NS(NumberOfSurfaces=4, GetSurfaceAt=rows.__getitem__),
        CopySystem=Mock(),
    )


def test_eligibility_and_unsafe_merit() -> None:
    lens = _lens()
    assert nd._eligible(lens, 1, 2) == [1, 2]
    for i in (0, 3):
        with pytest.raises(BackendError):
            nd._physical(lens, i)
    for change in ("conic", "solve", "cemented"):
        lens = _lens()
        front = lens.LDE.GetSurfaceAt(1)
        if change == "conic":
            front.Conic = -1.0
        elif change == "solve":
            front.RadiusCell.Solve = "Fixed"
        else:
            lens.LDE.GetSurfaceAt(2).Material = "F2"
        with pytest.raises(BackendError):
            nd._eligible(lens, 1, 2)
    lens.MFE = NS(
        NumberOfOperands=2,
        GetOperandAt=lambda i: NS(Type="TRCX" if i == 1 else "ZPLM"),
        CalculateMeritFunction=Mock(),
    )
    with pytest.raises(BackendError):
        nd._merit(lens)
    lens.MFE.CalculateMeritFunction.assert_not_called()


def test_equivalence_rejects_figure_or_performance_drift() -> None:
    assert nd._equivalence([0.0, 1.0], [0.0, 1.0 + 1e-8], 0.01, 0.01) == pytest.approx(1e-8)
    with pytest.raises(BackendError, match="sag"):
        nd._equivalence([0.0], [2e-6], 0.01, 0.01)
    with pytest.raises(BackendError, match="RMS"):
        nd._equivalence([0.0], [0.0], 0.01, 0.02)
    with pytest.raises(BackendError):
        nd._equivalence([0.0], [0.0], 0.01, float("nan"))


def test_failed_reload_never_publishes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lens = _lens()
    scratch = NS(SystemID=2, NeedsSave=False, Close=Mock(return_value=True))

    def save(name: str) -> None:
        Path(name).write_bytes(b"not a real lens")
        scratch.SystemFile = name

    scratch.SaveAs = save
    scratch.LoadFile = lambda name, save: setattr(scratch, "SystemFile", name)
    lens.CopySystem.return_value = scratch
    monkeypatch.setattr(nd, "_state", lambda s: {"aiming": {}})
    monkeypatch.setattr(nd, "_aim", lambda s: {})
    design = nd._Design(lambda: lens, Mock(), lambda: "owned")
    dest = tmp_path / "result.zos"
    verify = Mock(side_effect=[None, BackendError("test", "reload mismatch")])
    with pytest.raises(BackendError, match="reload mismatch"):
        design._preview("test", str(dest), lambda s: ({}, verify))
    assert verify.call_count == 2 and not list(tmp_path.iterdir())
    scratch.Close.assert_called_once_with(False)
    dest.write_bytes(b"keep")
    with pytest.raises(BackendError, match="exists"):
        design.wizard(file_path=str(dest))
    assert dest.read_bytes() == b"keep"
    assert lens.CopySystem.call_count == 1


def test_wizard_rejects_borrowed_or_controlled_source() -> None:
    lens = _lens()
    lens.MCE.NumberOfConfigurations = 2
    for owner in ("owned", "borrowed"):
        ops = nd.build_operation_map(lambda: lens, Mock(), Mock(return_value=owner))
        assert set(ops) == set(nd.SPECS)
        with pytest.raises(BackendError):
            ops["ray_aiming_wizard"]()
    lens.CopySystem.assert_not_called()


def test_timeout_never_returns_success() -> None:
    tool = Mock(IsRunning=True, IsAsynchronous=True, CanCancel=True)
    tool.RunAndWaitWithTimeout.return_value = "TimedOut"
    with pytest.raises(BackendError, match="did not stop"):
        nd._execute("test", tool)
    tool.Cancel.assert_called_once()
    tool.WaitWithTimeout.assert_called_once_with(5.0)
