"""Offline guardrails and native result-channel regressions for Batch 5."""

from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import Mock

import numpy as np
import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.analysis_runner import AnalysisRunner
from zemax_mcp.zos.subsystems.camera_analysis import (
    CameraAnalysis,
    _focus,
    _grid_report,
    _wavefront,
)
from zemax_mcp.zos.subsystems.diagnostics import Diagnostics


def fixture() -> Any:
    return NS(
        Mode="Sequential",
        SystemID=1,
        NeedsSave=False,
        TheApplication=NS(NumberOfOpticalSystems=1),
        MCE=NS(CurrentConfiguration=1),
        SystemData=NS(
            Aperture=NS(AFocalImageSpace=False),
            Units=NS(LensUnits="Millimeters", MTFUnits="CyclesPerMillimeter"),
            Fields=NS(NumberOfFields=1),
            Wavelengths=NS(NumberOfWavelengths=1, GetWavelength=lambda i: NS(IsPrimary=True)),
        ),
        LDE=NS(
            NumberOfSurfaces=4,
            GetFirstOrderData=lambda: (100.0, 2.0, 2.1, 10.0, 0.0),
            GetPupil=lambda: ("EPD", 50.0, 50.0, 0.0, 49.0, -12.0, "None", 0.0),
        ),
        MFE=NS(NumberOfOperands=1, GetOperandValue=Mock(return_value=100.0)),
    )


def test_safe_queries() -> None:
    s = fixture()
    api = NS(Editors=NS(MFE=NS(MeritOperandType=NS(EFFL=1, CTVA=2, REAY=3))))
    ops = Diagnostics(lambda: s, lambda: api)
    assert ops.first_order()["efl"] == 100
    assert ops.pupil()["exit_pupil_position"] == -12
    assert ops.evaluate(operand_type="EFFL")["int2"] == 1
    for kind, i, w in [
        ("ZPLM", 1, 1),
        ("CTVA", 3, 0),
        ("EFFL", 1, 0),
        ("REAY", -1, 1),
        ("REAY", 2, 2),
    ]:
        with pytest.raises(BackendError):
            ops.evaluate(operand_type=kind, int1=i, int2=w)
    s.MFE.GetOperandValue.assert_called_once()
    for surface, obj in [(None, None), (1, 1), (0, None), (None, 1)]:
        with pytest.raises(BackendError):
            ops.matrix(surface_number=surface, object_number=obj)
    s.LDE.GetGlobalMatrix = lambda i: (False,)
    with pytest.raises(BackendError):
        ops.matrix(surface_number=1)
    s.LDE.GetSurfaceAt = lambda i: NS(Material="MIRROR")
    with pytest.raises(BackendError):
        ops.indices(surface_number=1)
    s.SystemData.Aperture.AFocalImageSpace = True
    with pytest.raises(BackendError):
        ops.first_order()


def test_grid_parser_rejects_unknown_or_incomplete_formats() -> None:
    header = (
        "Listing of Grid Distortion Data\nUnits are Millimeters.\nField units are degrees\n"
        "i j X-Field Y-Field R-Field Predicted X Predicted Y Real X Real Y Distortion\n"
    )
    rows = "".join(
        f"{i} {j} 0 0 0 0 0 0 0 -1.234E-03%\n" for i in range(-2, 3) for j in range(-2, 3)
    )
    text = header + rows + "Maximum distortion: -0.001234%"
    assert _grid_report(text, 1)["points"][0]["distortion_percent"] == -0.001234
    for bad in [
        header,
        text.replace("degrees", "radians"),
        text.replace("-2 -2", "0 0"),
        text.replace("1.234", "1,234"),
        text.replace("-1.234E-03", "nan"),
    ]:
        with pytest.raises(BackendError):
            _grid_report(bad, 1)


def test_wavefront_orientation_and_nulls(monkeypatch: pytest.MonkeyPatch) -> None:
    grid = NS(
        Nx=2, Ny=2, MinX=-1, MinY=-1, Dx=2, Dy=2, Values=np.array([[np.nan, 0.0], [1.0, -1.0]])
    )
    result = NS(NumberOfDataGrids=1, GetDataGrid=lambda i: grid)
    monkeypatch.setattr(
        AnalysisRunner, "extract_text", lambda *a, **k: "Surface: Image in waves\n1 -1\n0 0"
    )
    wave = _wavefront(result, 2)
    assert wave["values"][0] == [None, 0.0] and wave["valid_mask"][0] == [False, True]
    grid.Values[1, 0] = 3
    with pytest.raises(BackendError):
        _wavefront(result, 2)


def test_focus_labels_and_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    matrix = Mock()
    matrix.GetLength.side_effect = lambda i: (3, 2)[i]

    class Values:
        GetLength = matrix.GetLength

        def __getitem__(self, pos: tuple[int, int]) -> float:
            return ((0.1, 0.2), (0.6, 0.3), (0.5, 0.4))[pos[0]][pos[1]]

    series = NS(
        SeriesLabels=["Sagittal", "Tangential"],
        XData=NS(Data=[-1.0, 0.0, 1.0]),
        YData=NS(Data=Values()),
        Description="field",
    )
    result = NS(NumberOfDataSeries=1, GetDataSeries=lambda i: series)
    monkeypatch.setattr(
        AnalysisRunner,
        "extract_text",
        lambda *a, **k: "Spatial frequency: 50 cycles per mm. Modulation is relative to 1.0.",
    )
    curves = _focus(result, 1, 50)["curves"]
    assert curves["Tangential"]["boundary_peak"] and not curves["Sagittal"]["boundary_peak"]
    with pytest.raises(BackendError):
        _focus(result, 1, 25)
    with pytest.raises(BackendError):
        _focus(result, 0.5, 50)


def test_cleanup_on_analysis_error(monkeypatch: pytest.MonkeyPatch) -> None:
    s = fixture()
    scratch = fixture()
    scratch.SystemID = 2
    scratch.Close = Mock(return_value=True)
    s.CopySystem = Mock(return_value=scratch)
    ops = CameraAnalysis(lambda: s, lambda: None)
    with pytest.raises(BackendError):
        ops.focus(frequency=50, method="huygens", sampling=2)
    s.CopySystem.assert_not_called()
    monkeypatch.setattr(AnalysisRunner, "run", Mock(side_effect=RuntimeError("failed")))
    with pytest.raises(RuntimeError, match="failed"):
        ops.run("WavefrontMap", 1, 1, {}, dict)
    scratch.Close.assert_called_once_with(False)
    s.CopySystem.return_value = s
    with pytest.raises(BackendError):
        ops.run("WavefrontMap", 1, 1, {}, dict)
