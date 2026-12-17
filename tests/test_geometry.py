"""Offline safety contracts for Batch 7; no CLR or OpticStudio session required."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import Mock

import numpy as np
import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems import geometry as geo


def _fixture() -> tuple[Any, Any, dict[str, Any]]:
    aperture = NS(
        CurrentType="None",
        IsPickedUp=False,
        PickupFrom=0,
        CurrentTypeSettings=NS(Type="None", IsReadOnly=False),
    )
    aperture.CreateApertureTypeSettings = Mock(
        side_effect=lambda kind: NS(Type=kind, IsReadOnly=False, **{"_S_" + kind: NS()})
    )

    def change(k: Any) -> bool:
        aperture.CurrentType = k.Type
        aperture.CurrentTypeSettings = k
        return True

    aperture.ChangeApertureTypeSettings = Mock(side_effect=change)
    alignment = NS(
        BeforeAfterSurfaceEnabled=True,
        BeforeSurfaceOrder="Decenter_Tilt",
        AfterSurfaceOrder="Tilt_Decenter",
        AfterSurfaceMode="Explicit",
        AfterSurfaceModeSurface=0,
        AfterSurfaceModeSurfaceIsThis=True,
        CoordinateReturnEnabled=False,
        CoordinateReturn="None",
        CoordinateReturnToSurface=0,
        **dict.fromkeys(geo._OFFSETS.values(), 0.0),
    )
    row = NS(
        Type="Standard",
        ApertureData=aperture,
        TiltDecenterData=alignment,
        SemiDiameterCell=NS(Solve="Automatic"),
        MechanicalSemiDiameterCell=NS(Solve="Fixed"),
    )
    system = NS(
        Mode="Sequential",
        NeedsSave=False,
        SystemID=1,
        SystemData=NS(
            Units=NS(LensUnits="Millimeters"),
            Wavelengths=NS(NumberOfWavelengths=1, GetWavelength=lambda i: NS(IsPrimary=True)),
            Environment=NS(Temperature=20.0, Pressure=1.0, AdjustIndexToEnvironment=False),
        ),
        LDE=NS(NumberOfSurfaces=4, GetSurfaceAt=lambda i: row, GetSag=Mock()),
        MCE=NS(
            CurrentConfiguration=1,
            NumberOfConfigurations=1,
            NumberOfOperands=1,
            GetOperandAt=lambda i: NS(Type="MOFF"),
        ),
    )
    types = NS(**{name: name for name in geo._APERTURES})
    api = NS(
        Editors=NS(LDE=NS(SurfaceApertureTypes=types)),
        Analysis=NS(
            SampleSizes_Pow2Plus1_X=NS(S_33x33="33"),
            SurfaceSagData=NS(SurfaceSag="SurfaceSag"),
            ShowAs=NS(FalseColor="FalseColor"),
            RemoveOptions=NS(**{"None": "None"}),
        ),
    )
    return system, row, geo.build_operation_map(lambda: system, lambda: api, lambda: "owned")


def test_dispatch_is_lazy_and_matches_frozen_checklist() -> None:
    getter = Mock(side_effect=AssertionError("must not connect"))
    ops = geo.build_operation_map(getter, getter, getter)
    checklist = json.loads(
        Path(__file__).with_name("expansion_checklist.json").read_text(encoding="utf-8")
    )
    assert ops.keys() == geo.SPECS.keys() == set(checklist["batch7"])
    getter.assert_not_called()
    for _, category, props, required in geo.SPECS.values():
        assert category in {"settings", "sequential"} and set(required) <= props.keys()
        assert all("_" not in key for key in props)


def test_sag_prevalidation_and_failed_native_point() -> None:
    s, _, ops = _fixture()
    sag = ops["get_sag"]
    for points in ([], [[0, 0]] * 257, [[0, 0], [1]], [[True, 2]], [[1, float("nan")]], [["0", 2]]):
        with pytest.raises(BackendError):
            sag(surface_number=1, points=points)
    for number in (0, 3, 4, True):
        with pytest.raises(BackendError):
            sag(surface_number=number, points=[[0, 0]])
    s.LDE.GetSag.assert_not_called()
    s.LDE.GetSag.side_effect = [(True, 0.2, 99.8), (False, 99.0, float("nan"))]
    result = sag(surface_number=1, points=[[3, 2], [6, 7]])
    assert result["points"] == [
        {"x": 3, "y": 2, "success": True, "sag": 0.2, "alternate_sag": 99.8},
        {"x": 6, "y": 7, "success": False, "sag": None, "alternate_sag": None},
    ]
    json.dumps(result, allow_nan=False)
    s.Mode = "NonSequential"
    with pytest.raises(BackendError, match="sequential"):
        sag(surface_number=1, points=[[0, 0]])


def test_map_grid_mask_and_malformed_results() -> None:
    matrix = np.full((33, 33), np.nan)
    grid = NS(Nx=33, Ny=33, MinX=-8.0, MinY=-4.0, Dx=0.5, Dy=0.25, Values=matrix)
    results = NS(NumberOfDataGrids=1, GetDataGrid=lambda i: grid)
    with pytest.raises(BackendError, match="no valid"):
        geo._grid(results)
    matrix[2, 1] = 0.0
    matrix[1, 2] = 11.0
    data = geo._grid(results)
    assert data["valid_samples"] == 2 and data["values"][2][1] == 0
    assert data["values"][1][2] == 11 and data["values"][0][0] is None
    assert data["valid_mask"][2][1] and not data["valid_mask"][0][0]
    assert data["x"][1] == -7.5 and data["y"][2] == -3.5
    json.dumps(data, allow_nan=False)
    grid.Nx = 100000
    with pytest.raises(BackendError, match="dimensions"):
        geo._grid(results)


def test_map_rejects_selector_mismatch_and_closes_copy() -> None:
    s, _, ops = _fixture()
    selector = NS(SetSurfaceNumber=lambda n: None, GetSurfaceNumber=lambda: 2)
    settings = NS(
        Surface=selector,
        Sampling=None,
        ShowAs=None,
        RemoveOption=None,
        Data=None,
        ConsiderOffAxisAperture=True,
        ReverseDirection=True,
    )
    window = NS(GetSettings=lambda: settings, Close=Mock())
    scratch = NS(
        SystemID=2,
        SystemData=s.SystemData,
        MCE=s.MCE,
        NeedsSave=True,
        Close=Mock(return_value=True),
        Analyses=NS(New_SurfaceSag=lambda: window),
    )
    s.TheApplication = NS(NumberOfOpticalSystems=1)
    s.CopySystem = Mock(return_value=scratch)
    with pytest.raises(BackendError, match="map type"):
        ops["surface_map"](surface_number=1, map_type="sagittal")
    s.CopySystem.assert_not_called()
    with pytest.raises(BackendError, match="readback"):
        ops["surface_map"](surface_number=1, map_type="sag")
    scratch.Close.assert_called_once_with(False)
    window.Close.assert_called_once()
    assert not s.NeedsSave


def test_aperture_round_trip_and_protected_shape() -> None:
    _, row, ops = _fixture()
    p = row.ApertureData
    apply = ops["set_surface_aperture"]
    invalid: list[dict[str, Any]] = [
        {"aperture_type": "None", "decenter_x": 1.0},
        {"aperture_type": "CircularAperture", "maximum_radius": 2.0, "minimum_radius": 2.0},
        {"aperture_type": "CircularAperture", "maximum_radius": 3.0, "x_half_width": 1.0},
        {"aperture_type": "RectangularAperture", "x_half_width": 2.0},
        {"aperture_type": "UserAperture"},
    ]
    for kwargs in invalid:
        with pytest.raises(BackendError):
            apply(surface_number=2, **kwargs)
    p.CreateApertureTypeSettings.assert_not_called()
    a = apply(
        surface_number=2, aperture_type="CircularAperture", maximum_radius=4.0, decenter_y=-0.1
    )
    assert a["dimensions"] == {
        "minimum_radius": 0,
        "maximum_radius": 4.0,
        "decenter_x": 0.0,
        "decenter_y": -0.1,
    }
    p.IsPickedUp = True
    p.PickupFrom = 1
    assert ops["get_surface_aperture"](surface_number=2)["pickup_from"] == 1
    with pytest.raises(BackendError, match="protected"):
        apply(surface_number=2, aperture_type="None")
    p.ChangeApertureTypeSettings.assert_called_once()


def test_aperture_false_status_restores_previous_settings() -> None:
    _, row, ops = _fixture()
    p = row.ApertureData
    apply = ops["set_surface_aperture"]
    old = apply(
        surface_number=2, aperture_type="RectangularAperture", x_half_width=2.0, y_half_width=1.0
    )
    original_change = p.ChangeApertureTypeSettings.side_effect

    def change(settings: Any) -> bool:
        original_change(settings)
        return str(settings.Type) != "CircularAperture"

    p.ChangeApertureTypeSettings.side_effect = change
    with pytest.raises(BackendError, match="restored"):
        apply(surface_number=2, aperture_type="CircularAperture", maximum_radius=2.0)
    assert ops["get_surface_aperture"](surface_number=2) == old


def test_local_patch_preserves_unrelated_offsets_and_rejects_protected_modes() -> None:
    _, row, ops = _fixture()
    d = row.TiltDecenterData
    d.AfterSurfaceDecenterY = -0.6
    patch = ops["set_surface_tilt_decenter"]
    result = patch(surface_number=1, before_tilt_x=7.0, after_decenter_x=0.3)
    assert result["before_tilt_x"] == 7.0 and result["after_decenter_y"] == -0.6
    assert d.AfterSurfaceDecenterX == 0.3 and result["after_order"] == "Tilt_Decenter"
    for update in ({}, {"after_tilt_x": -90.0}, {"after_tilt_x": float("inf")}, {"after_mode": 1}):
        with pytest.raises(BackendError):
            patch(surface_number=1, **update)
    for key, value in (
        ("AfterSurfaceMode", "ReverseSurface"),
        ("AfterSurfaceMode", "PickupSurface"),
        ("CoordinateReturn", "OrientationXYZ"),
        ("CoordinateReturnEnabled", True),
        ("BeforeAfterSurfaceEnabled", False),
    ):
        old = getattr(d, key)
        setattr(d, key, value)
        with pytest.raises(BackendError, match="explicit"):
            patch(surface_number=1, before_tilt_x=4.0)
        setattr(d, key, old)
    row.SemiDiameterCell.Solve = "SurfacePickup"
    with pytest.raises(BackendError, match="solve"):
        patch(surface_number=1, before_tilt_x=4.0)
    assert d.BeforeSurfaceTiltX == 7.0


def test_environment_guards_and_vacuum() -> None:
    s, _, ops = _fixture()
    update = ops["set_environment"]
    for t, p, enabled in [(20.0, -1.0, True), (35.0, 0.0, False), (float("nan"), 0.0, True)]:
        with pytest.raises(BackendError):
            update(temperature_c=t, pressure_atm=p, adjust_index_to_environment=enabled)
    change = dict(temperature_c=35.0, pressure_atm=0.0, adjust_index_to_environment=True)
    borrowed = geo.build_operation_map(lambda: s, lambda: None, lambda: "borrowed")
    with pytest.raises(BackendError, match="owned"):
        borrowed["set_environment"](**change)
    for kind in ("PRES", "TEMP", "AICN"):
        s.MCE.GetOperandAt = Mock(return_value=NS(Type=kind))
        with pytest.raises(BackendError, match="configuration"):
            update(**change)
    assert ops["get_environment"]()["pressure_atm"] == 1.0
    s.MCE.NumberOfOperands = 0
    result = update(**change)
    assert result == ops["get_environment"]() and result["pressure_atm"] == 0
    assert result["adjust_index_to_environment"] is True


def test_readback_clamping_and_rollback_failure_are_not_success() -> None:
    state = {"number": 0}

    def clamp(data: dict[str, Any]) -> None:
        state["number"] = min(2, data["number"])

    with pytest.raises(BackendError, match="values restored"):
        geo._edit(state.copy, clamp, {"number": 5})
    assert state["number"] == 0
    with pytest.raises(BackendError, match="rollback failed"):
        geo._edit(state.copy, Mock(side_effect=ValueError("native")), {"number": 5})
