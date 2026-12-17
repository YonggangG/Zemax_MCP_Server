"""File ownership, cleanup and image checks without an OpticStudio license."""

from importlib import import_module
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import Mock

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems import image_simulation as ism


def test_cleanup_and_exclusive_creation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ism, "uuid4", lambda: NS(hex="fixed"))
    target = tmp_path / "mcpfixed.png"
    target.write_bytes(b"prior")
    with pytest.raises(BackendError, match="already exists"), ism._reserved(tmp_path):
        pytest.fail("must not enter")
    assert target.read_bytes() == b"prior"
    target.rename(tmp_path / "original")
    with pytest.raises(RuntimeError, match="interrupted"), ism._reserved(tmp_path) as (path, _):
        path.write_bytes(b"partial")
        raise RuntimeError("interrupted")
    assert not target.exists()
    with pytest.raises(BackendError, match="identity"), ism._reserved(tmp_path) as (path, _):
        path.rename(tmp_path / "moved")
        path.write_bytes(b"replacement")
    assert target.read_bytes() == b"replacement"


def test_native_output_checks() -> None:
    image = import_module("PIL.Image")
    buffer = BytesIO()
    with image.new("RGB", (32, 16)) as im:
        im.save(buffer, format="PNG")
        with pytest.raises(BackendError, match="uniform"):
            ism._decode(image, buffer.getvalue(), (32, 16))
        im.putpixel((0, 0), (255, 5, 0))
        buffer = BytesIO()
        im.save(buffer, format="PNG")
    with pytest.raises(BackendError, match="size"):
        ism._decode(image, buffer.getvalue(), (16, 32))
    assert ism._decode(image, buffer.getvalue(), (32, 16)) == [(0, 255), (0, 5), (0, 0)]
    with pytest.raises(OSError):
        ism._decode(image, b"Results for: text only", (32, 16))


def test_reject_before_native_access() -> None:
    system = Mock()
    for owner, confirmed, source in [
        ("borrowed", True, "test.bmp"),
        ("owned", False, "test.bmp"),
        ("owned", True, "../test.bmp"),
    ]:
        run = ism.build_operation_map(system, Mock(), Mock(return_value=owner))["image_simulation"]
        with pytest.raises(BackendError):
            run(file_path="out.png", confirm_temporary_image=confirmed, input_file=source)
    system.assert_not_called()


def test_failure_releases_scratch_and_never_publishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    images = tmp_path / "Images"
    images.mkdir()
    target = tmp_path / "result.png"
    with import_module("PIL.Image").new("RGB", (32, 32)) as im:
        im.save(images / "target.bmp")
    data = NS(
        Units=NS(LensUnits="Millimeters"),
        Aperture=NS(AFocalImageSpace=False),
        Fields=NS(GetFieldType=lambda: "Angle"),
        Wavelengths=NS(NumberOfWavelengths=3, GetWavelength=lambda i: NS(Wavelength=0.55)),
    )
    scratch = NS(SystemID=2, MCE=NS(CurrentConfiguration=1), Close=Mock(return_value=True))
    active = NS(
        Mode="Sequential",
        SystemID=1,
        IsProjectDirectory=False,
        SystemData=data,
        TheApplication=NS(ImagesDir=images),
        CopySystem=lambda: scratch,
    )
    monkeypatch.setattr(ism, "context", lambda s: {"configuration": 1})

    def fail(s: Any, api: Any, source: str, output: Path, *args: Any) -> None:
        assert output.is_file() and output.parent == images and s is scratch
        output.write_bytes(b"partial")
        raise RuntimeError("native error")

    monkeypatch.setattr(ism, "_simulate", fail)
    run = ism.build_operation_map(lambda: active, Mock(), lambda: "owned")["image_simulation"]
    with pytest.raises(RuntimeError, match="native error"):
        run(file_path=str(target), input_file="target.bmp", confirm_temporary_image=True)
    assert not target.exists() and list(images.iterdir()) == [images / "target.bmp"]
    scratch.Close.assert_called_once_with(False)
