"""Path analysis must not publish incomplete or misattributed flux."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems.nsc_diagnostics import _paths, build_operation_map


def test_missing_entitlement_before_opening_zrd() -> None:
    system = NS(Mode="NonSequential", TheApplication=NS(LicenseStatus="ProfessionalEdition"))
    ops = build_operation_map(lambda: system, lambda: None, lambda: "owned")
    with pytest.raises(BackendError, match="Premium"):
        ops["nsc_path_analysis"](zrd_file="pair.ZRD")


def test_path_summary_guards() -> None:
    class Matrix:
        def GetLength(self, axis: int) -> int:
            return 2

        def __getitem__(self, key: tuple[int, int]) -> int:
            return ((1, 0), (2, 3))[key[0]][key[1]]

    entry = NS(
        PathNumber=1,
        PathSource=1,
        NumberOfObjectsInPath=2,
        PathObjectAndFaceList=Matrix(),
        TotalPathFlux=1.0,
        RaysInPath=2,
    )
    native = NS(
        TotalFluxIn=1.0,
        TotalFluxOut=1.0,
        TotalRays=2,
        TotalHits=2,
        NumPaths=1,
        Paths=[entry],
        GetPathUncategorized=Mock(return_value=None),
    )
    result = NS(NumberOfMessages=0, PathAnalysisData=native)
    assert _paths(result, 2)["paths"][0]["object_faces"] == [[1, 0], [2, 3]]
    for key, value in [
        ("TotalRays", 10001),
        ("TotalFluxOut", float("nan")),
        ("NumPaths", 2),
        ("TotalHits", 1),
        ("TotalFluxOut", 2.0),
    ]:
        previous = getattr(native, key)
        setattr(native, key, value)
        with pytest.raises(BackendError):
            _paths(result, 2)
        setattr(native, key, previous)
    with pytest.raises(BackendError, match="object"):
        _paths(result, 1)
    native.GetPathUncategorized.return_value = entry
    with pytest.raises(BackendError, match="uncategorized"):
        _paths(result, 2)
    native.GetPathUncategorized.side_effect = RuntimeError("unexpected native exception")
    with pytest.raises(BackendError, match="determine"):
        _paths(result, 2)
