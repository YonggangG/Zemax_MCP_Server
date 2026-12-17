"""Offline regressions for numerical result channels and extended contracts."""

from collections.abc import Callable
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import Mock

import numpy as np
import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems.extensions import native_glass, trace
from zemax_mcp.zos.subsystems.quality import Quality, _fit, _map, _scan, _series


def test_standard_basis_and_scan() -> None:
    text = "Using Zernike Standard polynomials.\nRMS fit error: 0.001 waves\n" + "".join(
        f"Z {i} {i / 10} : term\n" for i in range(1, 38)
    )
    assert _fit(text)["terms"][3] == {"term": 4, "coefficient": 0.4}
    for bad in [
        text.replace("Standard", "Fringe"),
        text.replace("Z 4 ", "Z 3 "),
        text.replace("0.001", "NaN"),
    ]:
        with pytest.raises((ValueError, BackendError)):
            _fit(bad)
    scan = "Zernike Standard Polynomial\nField in degrees\nin waves\n" + "".join(
        f"{j:.4E} " + " ".join(str(i / 10) for i in range(1, 38)) + "\n" for j in range(11)
    )
    assert _scan(scan, 4)["coefficients"] == [0.4] * 11
    with pytest.raises(BackendError):
        _scan(scan.replace("Standard", "Fringe"), 4)
    with pytest.raises(BackendError):
        _scan(scan.splitlines()[0], 4)


def test_asymmetric_map_and_curves() -> None:
    values = np.arange(35, dtype=float).reshape(5, 7) / 35
    values[0, 1] = np.nan
    grid = NS(Nx=7, Ny=5, MinX=-6, MinY=-2, Dx=2, Dy=1, Values=values)
    data = NS(NumberOfDataGrids=1, GetDataGrid=lambda i: grid)
    result = _map(data)
    assert result["x_degrees"] == list(range(-6, 7, 2)) and result["y_degrees"] == list(
        range(-2, 3)
    )
    assert result["values"][0][1] is None and result["values"][1][0] == 0.2
    values[2, 3] = np.nan
    with pytest.raises(BackendError):
        _map(data)

    class Data:
        def GetLength(self, i: int) -> int:
            return [3, 2][i]

        def __getitem__(self, item: tuple[int, int]) -> float:
            return item[0] + item[1] / 2

    channel = NS(
        SeriesLabels=["T", "S"],
        XData=NS(Data=[0, 0.5, 1]),
        YData=NS(Data=Data()),
        Description="MTF",
    )
    native = NS(NumberOfDataSeries=1, GetDataSeries=lambda i: channel)
    assert _series(native, "field", "MTF")["series"][0]["y_columns"][1] == [0.5, 1.5, 2.5]
    channel.SeriesLabels = ["T"]
    with pytest.raises(BackendError):
        _series(native, "field", "MTF")


def test_invalid_quality_requests_do_not_open_analysis() -> None:
    system = NS(
        Mode="Sequential",
        SystemData=NS(
            Fields=NS(NumberOfFields=1, GetFieldType=lambda: "Angle"),
            Units=NS(MTFUnits="CyclesPerMillimeter"),
        ),
    )
    q = Quality(lambda: system, lambda: None)
    invalid: tuple[Callable[[], dict[str, Any]], ...] = (
        lambda: q.scan(term=38),
        lambda: q.mtf_map(frequency=0),
        lambda: q.huygens(frequency1=10, frequency2=5),
        lambda: q.rms_focus(minimum_focus=0.5),
        lambda: q.spread(spread="coherent"),
    )
    for run in invalid:
        with pytest.raises(BackendError):
            run()


def test_native_material_data_and_cleanup() -> None:
    table = Mock(NumberOfPoints=2)
    table.GetDataPoint.side_effect = lambda i: NS(
        Wavelength=0.4 + 0.1 * i, Transmission=0.98, Thickness=10.0
    )
    catalog = Mock(Nd=1.51, Vd=64.0)
    catalog.GetAllCatalogs.return_value = ["SCHOTT.AGF"]
    catalog.GetAllMaterials.return_value = ["N-BK7"]
    catalog.GetInternalTransmissionData.return_value = table
    system = NS(Tools=NS(OpenMaterialsCatalog=lambda: catalog))
    data = native_glass(system, "schott", "N-BK7")
    assert data["internal_transmission"][0]["wavelength_um"] == 0.5
    with pytest.raises(BackendError):
        native_glass(system, "SCHOTT", "unknown")
    assert catalog.Close.call_count == 2
    catalog.SaveCatalog.assert_not_called()


@pytest.mark.parametrize("mode", ["direct", "polarized", "directPolarized"])
def test_explicit_ray_variants(mode: str) -> None:
    tool = Mock()
    data = Mock(HasResultData=True)
    for create in [tool.CreateDirectUnpol, tool.CreateNormPol, tool.CreateDirectPol]:
        create.return_value = data
    system = NS(
        Mode="Sequential",
        Tools=NS(OpenBatchRayTrace=lambda: tool),
        LDE=NS(NumberOfSurfaces=5),
        SystemData=NS(Wavelengths=NS(NumberOfWavelengths=1)),
    )
    api = NS(Tools=NS(RayTrace=NS(RaysType=NS(Real=1))))
    direct = mode != "polarized"
    raw = [True, 1, 0] + ([0] if direct else []) + [0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    data.ReadNextResult.return_value = [*raw, 0.0, 0.0, -1.0, 1.0]
    data.ReadNextResultFull.return_value = [*raw, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]

    def run(ray: list[float]) -> dict[str, Any]:
        return trace(system, api, [ray], mode, 1 if direct else None, -1, 1, "Real", None)

    assert (
        run([0.0, 0.0, 0.0, 0.0, 0.0, 1.0] if direct else [0.0] * 4)["results"][0]["intensity"] == 1
    )
    tool.Close.assert_called_once()
    for ray in ([0.0], [0.0, 0.0, 0.0, 0.0, 0.0, 2.0] if direct else [0.0, 0.0, 1.0, 1.0]):
        with pytest.raises(BackendError):
            run(ray)
    data.HasResultData = False
    with pytest.raises(BackendError):
        run([0.0, 0.0, 0.0, 0.0, 0.0, 1.0] if direct else [0.0] * 4)
    assert tool.Close.call_count == 2
