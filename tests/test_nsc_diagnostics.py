"""Offline checks for NSC diagnostics, pairing guards and rollback."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest
from jsonschema import ValidationError, validate  # type: ignore[import-untyped]

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems.nsc import NSCSubsystem, analysis_copy, check_pair, select_detector
from zemax_mcp.zos.subsystems.nsc_diagnostics import SPECS, _mtf, _segments, build_operation_map


def operations(*rows: Any, owner: str = "owned") -> dict[str, Any]:
    system = NS(
        Mode="NonSequential", NCE=NS(NumberOfObjects=len(rows), GetObjectAt=lambda i: rows[i - 1])
    )
    return build_operation_map(lambda: system, lambda: None, lambda: owner)


def test_ownership_and_manifest() -> None:
    ops = operations(owner="borrowed")
    assert set(ops) == set(SPECS)
    with pytest.raises(BackendError, match="owned"):
        ops["nsc_list_object_types"]()
    with pytest.raises(BackendError, match="owned"):
        ops["nsc_path_analysis"](zrd_file="example.ZRD")


def test_copy_not_original_closed_on_native_error() -> None:
    events: list[bool] = []
    copy = NS(SystemFile="pair.zos", SystemID=2, Close=events.append)
    original = NS(SystemFile="pair.zos", SystemID=1, CopySystem=lambda: copy)
    with pytest.raises(ValueError, match="failed"), analysis_copy(original) as scratch:
        assert scratch is copy
        raise ValueError("failed")
    assert events == [False]
    copy.SystemID = 1
    with pytest.raises(BackendError, match="separate"), analysis_copy(original):
        pytest.fail("original system must never be used as a scratch copy")
    assert events == [False]


def test_zrd_pair_requires_safe_existing_basename(tmp_path: Path) -> None:
    lens = tmp_path / "pair.zos"
    lens.touch()
    system = NS(
        SystemFile=str(lens),
        IsProjectDirectory=False,
        Mode="NonSequential",
        NCE=NS(
            NumberOfObjects=2,
            GetObjectAt=lambda i: NS(Type="SourcePoint" if i == 1 else "DetectorRectangle"),
        ),
    )
    (tmp_path / "empty.ZRD").touch()
    (tmp_path / "rays.ZRD").write_bytes(b"rays")
    for name in (
        "empty.ZRD",
        "missing.ZRD",
        "../rays.ZRD",
        r"..\rays.ZRD",
        "NUL.ZRD",
        "rays:stream.ZRD",
        str(tmp_path / "rays.ZRD"),
    ):
        with pytest.raises(BackendError):
            check_pair(system, name, None)
    for expr in ("H0", "O2", "O3", "O1\n", "H1 | H2", "path1"):
        with pytest.raises(BackendError):
            check_pair(system, "rays.ZRD", expr)
    with pytest.raises(BackendError):
        check_pair(system, None, "O1")
    for valid in ("O1", "H2", None):
        check_pair(system, "rays.ZRD", valid)
    with pytest.raises(BackendError, match="already exists"):
        NSCSubsystem(lambda: system, lambda: None).ray_trace(save_zrd=True, zrd_file="rays.ZRD")
    assert (tmp_path / "rays.ZRD").read_bytes() == b"rays"


def test_rejected_detector_is_not_silently_accepted() -> None:
    settings = NS(Detector=NS(SetDetectorNumber=lambda i: None, GetDetectorNumber=lambda: 3))
    with pytest.raises(BackendError, match="rejected"):
        select_detector(settings, 2, "pair.ZRD", "H2")


def test_single_ray_rejects_partial_and_invalid_records() -> None:
    def read(i: int) -> tuple[Any, ...]:
        return (
            True,
            i - 1,
            0,
            3 if i == 1 else 2,
            0,
            0,
            "Parent" if i == 1 else "Terminated",
            1.0,
            2.0,
            i * 5.0,
            0.0,
            0.0,
            1.0,
            *([0.0] * 17),
        )

    data = NS(
        IsValid=True, WaveIndex=1, WavelengthUM=0.55, NumberOfSegments=2, ReadSegmentFull=read
    )
    results = NS(NSCSingleRayTraceData=data, NumberOfMessages=0)
    start, end = _segments(results, 1, 0.55)["segments"]
    assert (
        start["hit_object"] is None
        and end["hit_object"] == 2
        and end["position"] == [1.0, 2.0, 10.0]
    )
    for attr, value in [
        ("IsValid", False),
        ("WaveIndex", 2),
        ("WavelengthUM", 0.8),
        ("NumberOfSegments", 1025),
        ("ReadSegmentFull", lambda i: (False,)),
        ("ReadSegmentFull", lambda i: read(1)),
    ]:
        original = getattr(data, attr)
        setattr(data, attr, value)
        with pytest.raises(BackendError):
            _segments(results, 1, 0.55)
        setattr(data, attr, original)


class Matrix:
    def __init__(self) -> None:
        self.rows = [[1.0, 1.0], [0.25, 0.5]]

    def GetLength(self, axis: int) -> int:
        return 2

    def __getitem__(self, index: tuple[int, int]) -> float:
        i, j = index
        return self.rows[i][j]


def test_mtf_validates_endpoint_and_normalization() -> None:
    matrix = Matrix()
    series = NS(
        XData=NS(Data=[0.0, 0.5]), YData=NS(Data=matrix), SeriesLabels=["Tangential", "Sagittal"]
    )
    results = NS(NumberOfMessages=0, NumberOfDataSeries=1, GetDataSeries=lambda i: series)
    assert _mtf(results, 0.5)["sagittal"] == [1.0, 0.5]
    with pytest.raises(BackendError, match="range"):
        _mtf(results, 0.8)
    matrix.rows[0][0] = 0.0
    with pytest.raises(BackendError, match="unnormalized"):
        _mtf(results, 0.5)


class Face:
    IsValid = True
    FaceNumber = 0
    FaceName = "Front"
    IsReadOnly = False
    IsCustom = True
    IsProfile = False
    CurrentScatterModel = "None"
    NumberOfRays = 1

    def __init__(self) -> None:
        self.coat = "None"

    def GetAvailableCoatings(self) -> list[str]:
        return ["AR", "None", "Rejected"]

    @property
    def Coating(self) -> str:
        return self.coat

    @Coating.setter
    def Coating(self, value: str) -> None:
        self.coat = "Wrong" if value == "Rejected" else value


def test_face_checks_native_index_profile_and_rollback() -> None:
    face = Face()
    ops = operations(
        NS(
            CoatScatterData=NS(
                IsCoatScatterAvailable=True, NumberOfFaces=1, GetFaceData=lambda i: face
            )
        )
    )
    write = ops["nsc_set_face_properties"]
    for index in (-1, 1):
        with pytest.raises(BackendError):
            write(1, index, "AR")
    assert write(1, 0, "AR")["coating"] == "AR"
    with pytest.raises(BackendError, match="readback"):
        write(1, 0, "Rejected")
    assert face.coat == "AR"
    face.IsProfile = True
    with pytest.raises(BackendError, match="writable"):
        write(1, 0, "None")
    assert face.coat == "AR"


def test_nested_spectrum_settings_schema_and_validation() -> None:
    from zemax_mcp.registry import get_tool_spec

    schema = get_tool_spec("zemax_nsc_set_source_spectrum").input_schema
    args = {
        "objectNumber": 1,
        "mode": "BlackBodySpectrum",
        "settings": {"temperatureK": 5000.0, "spectrumCount": 20},
    }
    validate(args, schema)
    with pytest.raises(ValidationError):
        validate({**args, "settings": {"temperatureKelvin": 5000}}, schema)
    source = NS(IsSourcesAvailable=True, SourceColor="SystemWavelengths")
    api = NS(Editors=NS(NCE=NS(SourceColorMode={"BlackBodySpectrum": "BlackBodySpectrum"})))
    system = NS(
        Mode="NonSequential",
        NCE=NS(NumberOfObjects=1, GetObjectAt=lambda i: NS(SourcesData=source)),
    )
    nsc = NSCSubsystem(lambda: system, lambda: api)
    for changes in (
        {"red": 0.3},
        {"temperatureK": float("inf")},
        {"spectrumCount": 0},
        {"wavelengthFrom": 0.8, "wavelengthTo": 0.4},
    ):
        with pytest.raises(BackendError):
            nsc.set_source_spectrum(1, "BlackBodySpectrum", changes)
        assert source.SourceColor == "SystemWavelengths"
