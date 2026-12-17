"""Batch 9 contracts without loading the CLR or opening a native system."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import Mock

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems import optics


def _fixture(path: Path) -> NS:
    path.write_bytes(b"disposable")
    return NS(
        Mode="Sequential",
        IsProjectDirectory=False,
        SystemFile=str(path),
        NeedsSave=False,
        MCE=NS(
            NumberOfConfigurations=1, NumberOfOperands=1, GetOperandAt=lambda i: NS(Type="MOFF")
        ),
        LDE=NS(NumberOfSurfaces=5),
        LoadFile=Mock(return_value=True),
    )


@pytest.mark.parametrize(
    "reason", ["borrowed", "unconfirmed", "dirty", "project", "multi", "outside", "nsc"]
)
def test_topology_preconditions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    system = _fixture(tmp_path / "checkpoint.zos")
    monkeypatch.setattr(
        optics, "gettempdir", lambda: str(tmp_path if reason == "outside" else tmp_path.parent)
    )
    system.NeedsSave = reason == "dirty"
    system.IsProjectDirectory = reason == "project"
    if reason == "nsc":
        system.Mode = "NonSequential"
    if reason == "multi":
        system.MCE.NumberOfConfigurations = 2
    with (
        pytest.raises(BackendError),
        optics._disposable(
            system, lambda: "borrowed" if reason == "borrowed" else "owned", reason != "unconfirmed"
        ),
    ):
        pytest.fail("precondition did not prevent mutation")
    system.LoadFile.assert_not_called()


@pytest.mark.parametrize("reload_ok", [False, True])
def test_topology_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reload_ok: bool
) -> None:
    system = _fixture(tmp_path / "checkpoint.zos")
    monkeypatch.setattr(optics, "gettempdir", lambda: str(tmp_path.parent))
    system.LoadFile.return_value = reload_ok
    expected = "restored" if reload_ok else "discard"
    with (
        pytest.raises(BackendError, match=expected) as exc,
        optics._disposable(system, lambda: "owned", True),
    ):
        raise ValueError("private path")
    assert "private" not in str(exc.value)
    system.LoadFile.assert_called_once_with(system.SystemFile, False)


def _coating_fixture() -> tuple[NS, NS]:
    data = NS(
        NumberOfLayers=0,
        Coating="None",
        UseLayerMultiplierAndOffsets=False,
        GetAvailableCoatings=lambda: ["AR", "None"],
    )
    row = NS(
        CoatingCell=NS(IsActive=True, IsReadOnly=False, Solve="None"),
        SurfaceNumber=1,
        Coating="",
        CoatingData=data,
    )
    return NS(
        Mode="Sequential",
        LDE=NS(NumberOfSurfaces=3, GetSurfaceAt=lambda i: row),
        MCE=NS(
            NumberOfConfigurations=1, NumberOfOperands=1, GetOperandAt=lambda i: NS(Type="MOFF")
        ),
    ), row


@pytest.mark.parametrize("bad", [0, 2, -1, True, 1.5])
def test_surface_boundary(bad: Any) -> None:
    s, _ = _coating_fixture()
    with pytest.raises(BackendError, match="physical surface"):
        optics._surface(s, bad)


def test_coating_guard_and_rollback() -> None:
    s, row = _coating_fixture()
    with pytest.raises(BackendError, match="available"):
        optics._set_coating(s, 1, "UNKNOWN")
    row.CoatingCell.Solve = "SurfacePickup"
    with pytest.raises(BackendError, match="fixed"):
        optics._set_coating(s, 1, "AR")
    row.CoatingCell.Solve = "None"
    row.CoatingData.UseLayerMultiplierAndOffsets = True
    with pytest.raises(BackendError, match="customized"):
        optics._set_coating(s, 1, "AR")
    row.CoatingData.UseLayerMultiplierAndOffsets = False
    # The data proxy accepts the assignment, but the editor's independent cell did not.
    with pytest.raises(BackendError, match="restored"):
        optics._set_coating(s, 1, "AR")
    assert row.CoatingData.Coating == "None"


def test_layer_status_and_bounded_count() -> None:
    _, row = _coating_fixture()
    data = row.CoatingData
    data.NumberOfLayers = 1
    data.UseLayerMultiplierAndOffsets = True
    data.GetLayerSettings = lambda i: NS(
        Layer=i,
        ThicknessMultiplier=1.0,
        IndexOffset=0.0,
        ExtinctionOffset=0.0,
        ThicknessStatus="Pickup",
        ThicknessPickupFrom=2,
        IndexStatus="Fixed",
        ExtinctionStatus="Variable",
    )
    layer = optics._coating(row)["layers"][0]
    assert layer["thickness_pickup_from"] == 2 and layer["extinction_status"] == "Variable"
    data.NumberOfLayers = 257
    with pytest.raises(BackendError, match="layer count"):
        optics._coating(row)


@pytest.mark.parametrize("outcome", ["success", "timeout", "wrong_vendor", "wrong_epd", "empty"])
def test_catalog_bounding_and_cleanup(outcome: str) -> None:
    lens = NS(
        Vendor="X" if outcome == "wrong_vendor" else "V",
        LensName="part",
        EFL=50.0,
        EPD=100.0 if outcome == "wrong_epd" else 12.0,
        Shape="Bi",
        Type="Spherical",
        NumberOfElements=1,
    )
    tool = NS(
        GetAllVendors=lambda: ["V"],
        SetNumberOfElementsAny=Mock(),
        IsValid=True,
        IsAsynchronous=True,
        IsRunning=outcome == "timeout",
        CanCancel=True,
        RunAndWaitWithTimeout=Mock(
            return_value="TimedOut" if outcome == "timeout" else "Completed"
        ),
        Succeeded=True,
        MatchingLenses=0 if outcome == "empty" else 1000,
        Cancel=Mock(),
        Close=Mock(),
        GetResult=Mock(return_value=lens),
    )
    s = NS(Tools=NS(OpenLensCatalogs=lambda: tool))

    def search() -> dict[str, Any]:
        return optics._catalog(
            s, vendor="v", min_efl=40.0, max_efl=60.0, min_epd=10.0, max_epd=20.0, limit=1
        )

    if outcome == "success":
        assert search()["results"][0]["efl_mm"] == 50
        tool.GetResult.assert_called_once_with(0)
    else:
        with pytest.raises(BackendError):
            search()
    tool.Close.assert_called_once_with()
    assert tool.Cancel.called == (outcome == "timeout")


@pytest.mark.parametrize("failure", ["none", "labels", "reference", "selection"])
def test_response_snapshot_and_wavelength(failure: str) -> None:
    system, row = _coating_fixture()
    system.SystemID = 1
    system.MCE.CurrentConfiguration = 1
    system.SystemData = NS(
        Wavelengths=NS(NumberOfWavelengths=2, GetWavelength=lambda i: NS(Wavelength=0.59))
    )
    snapshot = NS(**vars(system))
    snapshot.SystemID = 2
    snapshot.Close = Mock(return_value=True)
    system.CopySystem = Mock(return_value=snapshot)
    settings = NS(
        Surface=NS(SetSurfaceNumber=Mock(return_value=None), GetSurfaceNumber=lambda: 1),
        Wavelength=NS(
            SetWavelengthNumber=Mock(return_value=None),
            GetWavelengthNumber=lambda: 0 if failure == "selection" else 1,
        ),
    )

    class Values:
        def GetLength(self, dim: int) -> int:
            return (401, 14)[dim]

        def __getitem__(self, pair: tuple[int, int]) -> float:
            return (0.2, 0.1, 0.8, 0.9)[pair[1]]

    labels = ["S-Reflect", "P-Reflect", "S-Transmit", "P-Transmit"]
    table = NS(
        XLabel="Angle",
        SeriesLabels=labels[::-1] if failure == "labels" else labels,
        XData=NS(Data=[i * 0.15 for i in range(401)]),
        YData=NS(Data=Values()),
    )
    results = NS(NumberOfDataSeries=2, GetDataSeries=lambda i: table)
    window = NS(
        GetSettings=lambda: settings,
        GetResults=lambda: results,
        ApplyAndWaitForCompletion=Mock(),
        Close=Mock(),
    )
    snapshot.Analyses = NS(New_ReflectionVsAngle=lambda: window)
    point = NS(
        SurfaceNumber=1,
        GetCoatingPerformance=Mock(),
        Reflection=NS(S=0.3 if failure == "reference" else 0.2, P=0.1),
        Transmission=NS(S=0.8, P=0.9),
    )
    row.GetCoatingPerformanceData = lambda: point
    api = NS(Editors=NS(DirectionOfRayTravel=NS(inward="inward")))
    handler = optics.build_operation_map(lambda: system, lambda: api, lambda: "owned")[
        "coating_response"
    ]
    if failure == "none":
        data = handler(surface_number=1, wavelength=2)
        assert data["power_fraction"]["S-Reflect"][200] == 0.2
        point.GetCoatingPerformance.assert_called_once_with(30.0, 0.59, "inward")
    else:
        with pytest.raises(BackendError):
            handler(surface_number=1, wavelength=2)
    settings.Wavelength.SetWavelengthNumber.assert_called_once_with(1)
    snapshot.Close.assert_called_once_with(False)
    window.Close.assert_called_once_with()


@pytest.mark.parametrize("source", [1, 2])
def test_thermal_pickup_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: int
) -> None:
    s = _fixture(tmp_path / "checkpoint.zos")
    monkeypatch.setattr(optics, "gettempdir", lambda: str(tmp_path.parent))
    s.SystemData = NS(Environment=NS(Temperature=20.0))
    s.MCE.CurrentConfiguration = 1

    def make(base: int, count: int, low: float, high: float, sort: bool) -> None:
        assert (base, count, low, high, sort) == (1, 2, 0.0, 40.0, True)
        s.MCE.NumberOfConfigurations = 3
        s.MCE.NumberOfOperands = 2
        temperatures = NS(
            Type="TEMP",
            GetOperandCell=lambda i: NS(DoubleValue=[20.0, 0.0, 40.0][i - 1], Solve="Fixed"),
        )
        pickup = NS(
            Solve="ThermalPickup",
            GetSolveData=lambda: NS(_S_ThermalPickup=NS(Configuration=source)),
        )
        thickness = NS(
            Type="THIC", GetOperandCell=lambda i: NS(Solve="Fixed") if i == 1 else pickup
        )
        s.MCE.GetOperandAt = lambda i: [temperatures, thickness][i - 1]

    s.MCE.RunTool_MakeThermal = make

    def run() -> dict[str, Any]:
        return optics._thermal(
            s,
            lambda: "owned",
            confirm_disposable=True,
            min_temperature=0,
            max_temperature=40,
            configurations=2,
        )

    if source == 1:
        assert run()["after"]["pickup_count"] == 2
        s.LoadFile.assert_not_called()
    else:
        with pytest.raises(BackendError, match="pickup source"):
            run()
        s.LoadFile.assert_called_once_with(s.SystemFile, False)


def test_invalid_inputs_do_not_open_tools() -> None:
    handlers = optics.build_operation_map(lambda: None, lambda: None, lambda: "owned")
    assert set(handlers) == set(optics.SPECS)
    with pytest.raises(BackendError, match="finite"):
        handlers["search_lens_catalogs"](
            vendor="V", min_efl=float("nan"), max_efl=3, min_epd=1, max_epd=2
        )
    with pytest.raises(BackendError, match="temperatures"):
        handlers["make_thermal"](confirm_disposable=True, min_temperature=40, max_temperature=-20)
    with pytest.raises(BackendError, match="tilt"):
        handlers["tilt_decenter_elements"](
            confirm_disposable=True, first_surface=2, last_surface=3, tilt_y=0.0
        )
