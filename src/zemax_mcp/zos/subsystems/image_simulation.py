"""Sequential native Image Simulation with a reserved, identity-checked output file."""

from __future__ import annotations

import math
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from importlib import import_module
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.adapters.analysis_runner import AnalysisRunner
from zemax_mcp.zos.protocol import ApplicationOwnership

from .diagnostics import context
from .exchange import _destination, _redirect, _scratch, _set, _stage
from .zar import _safe_name

_OP = "image_simulation"
_LIMIT = 16 * 1024 * 1024
SPECS = {
    _OP: (
        "Simulate an installed BMP as a new PNG. Temporary Zemax Images write; owned standalone, "
        "images extra, focal mm angle system, field 1 and waves 1-3.",
        "advanced-analysis",
        {
            "filePath": {
                "type": "string",
                "description": "New absolute PNG outside the Images folder",
            },
            "confirmTemporaryImage": {
                "type": "boolean",
                "description": "Allow one temporary PNG in Zemax Images, removed after use",
            },
            "inputFile": {
                "type": "string",
                "description": "Trusted RGB BMP basename already in Zemax Images",
                "default": "RGB_CIRCLES.BMP",
            },
            "fieldHeight": {
                "type": "number",
                "description": "Full source height in degrees",
                "exclusiveMinimum": 0,
                "maximum": 90,
                "default": 20.0,
            },
            "pixelSize": {
                "type": "number",
                "description": "Square pixel pitch in mm",
                "minimum": 0.0001,
                "maximum": 10,
                "default": 0.4,
            },
            "xPixels": {"type": "integer", "minimum": 16, "maximum": 1024, "default": 120},
            "yPixels": {"type": "integer", "minimum": 16, "maximum": 1024, "default": 100},
        },
        ("filePath", "confirmTemporaryImage"),
    )
}


def _check(condition: bool, reason: str) -> None:
    if not condition:
        raise BackendError(_OP, reason)


def _same_file(path: Path, original: os.stat_result) -> None:
    current = path.stat(follow_symlinks=False)
    _check(
        current.st_nlink == 1 and not _redirect(path) and os.path.samestat(original, current),
        "temporary PNG identity changed; refusing to read or remove replacement",
    )


@contextmanager
def _reserved(images: Path) -> Iterator[tuple[Path, os.stat_result]]:
    # Build 250115 writes into the existing empty file. Exclusive creation avoids
    # handing a name belonging to any other user or run to the native writer.
    path = _destination(_OP, str(images / f"mcp{uuid4().hex}.png"), ".png")
    with path.open("xb") as stream:
        original = os.fstat(stream.fileno())
    try:
        yield path, original
    finally:
        if os.path.lexists(path):
            _same_file(path, original)
            try:
                path.unlink()
            except OSError as exc:
                raise BackendError(
                    _OP, f"could not remove temporary Images file {path.name}"
                ) from exc


def _decode(image: Any, raw: bytes, size: tuple[int, int]) -> list[tuple[int, int]]:
    with image.open(BytesIO(raw), formats=["PNG"]) as check:
        _check(
            check.size == size and check.mode in ("RGB", "RGBA"),
            "unexpected native PNG size or channels",
        )
        check.verify()
    with image.open(BytesIO(raw), formats=["PNG"]) as output:
        extrema = output.getextrema()
        _check(len(extrema) == 3 or extrema[3] == (255, 255), "unexpected transparency")
        _check(
            any(low != high for low, high in extrema[:3]),
            "uniform simulation image; check field and pixel size",
        )
        return [(int(low), int(high)) for low, high in extrema[:3]]


def _simulate(
    s: Any,
    api: Any,
    source: str,
    output: Path,
    field_height: float,
    pitch: float,
    width: int,
    height: int,
) -> None:
    analysis = api.Analysis
    ex = analysis.Settings.ExtendedScene

    def configure(k: Any) -> None:
        _check(k is not None, "native Image Simulation unavailable")
        names = [str(v) for v in k.GetInputFileNames() if str(v).casefold() == source.casefold()]
        _check(len(names) == 1, "expected an installed BMP; refresh the OpticStudio file list")
        k.Field.SetFieldNumber(1)
        k.SetWavelength123()
        _set(
            k,
            _OP,
            InputFile=names[0],
            FieldHeight=field_height,
            FlipSource=getattr(ex.ISFlipTypes, "None"),
            RotationSource=analysis.Settings.Rotations.Rotate_0,
            Oversampling=getattr(ex.ISSamplings, "None"),
            GuardBand=getattr(ex.ISSamplings, "None"),
            PupilSampling=analysis.SampleSizes.S_32x32,
            ImageSampling=analysis.SampleSizes.S_32x32,
            Aberrations=ex.ISAberrationTypes.Diffraction,
            PSFXPoints=5,
            PSFYPoints=5,
            UsePolarization=False,
            ApplyFixedApertures=False,
            UseRelativeIllumination=False,
            ShowAs=ex.ISShowAsTypes.SimulatedImage,
            Reference=analysis.Settings.ReferenceGia.ChiefRay,
            FlipImage=getattr(ex.ISFlipTypes, "None"),
            PixelSize=pitch,
            XPixels=width,
            YPixels=height,
            SuppressFrame=True,
            OutputFile=output.name,
        )
        _check(
            k.Field.GetFieldNumber() == 1 and k.GetWavelength123(),
            "native field/wavelength selection rejected",
        )

    result = AnalysisRunner(s, api).run(
        "ImageSimulation",
        settings_first=True,
        configure=configure,
        extract=lambda r: {"messages": int(r.NumberOfMessages)},
    )
    _check(result["messages"] == 0, "native simulation reported messages; no image published")


def build_operation_map(
    system: Callable[[], Any], api: Callable[[], Any], ownership: Callable[[], Any]
) -> dict[str, Callable[..., Any]]:
    def simulate(
        *,
        file_path: str,
        confirm_temporary_image: bool,
        input_file: str = "RGB_CIRCLES.BMP",
        field_height: float = 20.0,
        pixel_size: float = 0.4,
        x_pixels: int = 120,
        y_pixels: int = 100,
    ) -> dict[str, Any]:
        _check(
            ownership() == ApplicationOwnership.OWNED and confirm_temporary_image is True,
            "owned standalone and confirmTemporaryImage=true required",
        )
        _check(
            _safe_name(input_file) and input_file.lower().endswith(".bmp"),
            "expected a trusted BMP basename",
        )
        _check(
            all(type(v) is int and 16 <= v <= 1024 for v in (x_pixels, y_pixels))
            and 0 < field_height <= 90
            and 0.0001 <= pixel_size <= 10,
            "invalid output dimensions, field height or pixel size",
        )
        active = system()
        _check(
            str(active.Mode) == "Sequential" and not active.IsProjectDirectory,
            "non-project sequential lens required",
        )
        data = active.SystemData
        _check(
            str(data.Units.LensUnits) == "Millimeters"
            and not data.Aperture.AFocalImageSpace
            and str(data.Fields.GetFieldType()) == "Angle"
            and data.Wavelengths.NumberOfWavelengths >= 3,
            "requires a focal mm angle system with at least three wavelengths",
        )
        before = context(active)
        waves = [float(data.Wavelengths.GetWavelength(i).Wavelength) for i in (1, 2, 3)]
        _check(all(math.isfinite(v) and v > 0 for v in waves), "invalid wavelengths")
        images = Path(str(active.TheApplication.ImagesDir))
        destination = _destination(_OP, file_path, ".png")
        source = _destination(_OP, str(images / input_file), ".bmp", existing=True)
        _check(not destination.is_relative_to(images), "choose a destination outside Zemax Images")
        _check(source.stat().st_size <= _LIMIT, "source exceeds 16 MiB")
        try:
            image = import_module("PIL.Image")
        except ImportError as exc:
            raise BackendError(_OP, "install the images extra") from exc
        with image.open(source, formats=["BMP"]) as bmp:
            _check(
                bmp.mode == "RGB" and max(bmp.size) <= 2048, "expected RGB BMP up to 2048 per side"
            )
            bmp.load()
        with _stage(_OP, destination) as staged:
            with _reserved(images) as (path, identity):
                with _scratch(_OP, active, active.CopySystem()) as scratch:
                    _check(
                        scratch.MCE.CurrentConfiguration == before["configuration"],
                        "copy configuration differs",
                    )
                    _simulate(
                        scratch,
                        api(),
                        source.name,
                        path,
                        field_height,
                        pixel_size,
                        x_pixels,
                        y_pixels,
                    )
                _check(context(active) == before, "source lens state changed")
                _same_file(path, identity)
                with path.open("rb") as stream:
                    _check(
                        os.path.samestat(os.fstat(stream.fileno()), identity),
                        "temporary PNG changed",
                    )
                    raw = stream.read(_LIMIT + 1)
                _check(0 < len(raw) <= _LIMIT, "missing or oversized output")
                extrema = _decode(image, raw, (x_pixels, y_pixels))
                with staged.open("xb") as stream:
                    stream.write(raw)
            _check(not os.path.lexists(path), "temporary PNG not removed")
        return {
            **before,
            "file_path": str(destination),
            "input_file": source.name,
            "size_bytes": len(raw),
            "format": "PNG",
            "width": x_pixels,
            "height": y_pixels,
            "pixel_size_mm": pixel_size,
            "field_height_degrees": field_height,
            "field": 1,
            "wavelengths_um": waves,
            "aberrations_requested": "Diffraction",
            "psf_grid": [5, 5],
            "sampling": 32,
            "rgb_extrema": extrema,
            "temporary_image_removed": True,
        }

    return {_OP: simulate}
