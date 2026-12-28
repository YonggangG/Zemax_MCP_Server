"""Versioned, engine-independent review contracts and all-samples evaluation."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Index = Annotated[int, Field(gt=0)]
Indices = Annotated[list[Index], Field(min_length=1, max_length=32)]
Wave = Index | Literal["polychromatic", "primary"]
UNITS = {
    "efl": "mm",
    "working_fno": "1",
    "total_track": "mm",
    "bfl": "mm",
    "rms_spot": "um",
    "rms_wfe": "waves",
    "strehl": "1",
    "distortion": "percent",
    "relative_illumination": "1",
    "vignetting": "percent",
    "mtf": "1",
    "operand": "mm",
}
GLOBAL = {"efl", "working_fno", "total_track", "bfl", "operand"}


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    schemaVersion: Literal["1.0"] = "1.0"

    def model_post_init(self, context: Any) -> None:
        for key in self.__class__.model_fields:
            v = getattr(self, key)
            if isinstance(v, list) and v and isinstance(v[0], (str, int)) and len(set(v)) != len(v):
                raise ValueError("duplicate selector")


class Operand(Model):
    operandType: Literal["EFFL", "CTVA", "REAY"]
    int1: int = Field(default=0, ge=0)
    int2: int = Field(default=0, ge=0)
    data1: float = 0
    data2: float = 0
    data3: float = 0
    data4: float = 0

    @model_validator(mode="after")
    def valid(self) -> Operand:
        if (self.operandType == "EFFL") != (self.int1 == 0):
            raise ValueError("invalid operand surface")
        if self.operandType == "CTVA" and self.int2:
            raise ValueError("CTVA takes no wavelength")
        if self.operandType != "REAY" and any((self.data1, self.data2, self.data3, self.data4)):
            raise ValueError("unexpected ray coordinates")
        if max(abs(self.data1), abs(self.data2)) > 1 or math.hypot(self.data3, self.data4) > 1:
            raise ValueError("invalid normalized ray")
        return self


class Measurement(Model):
    metric: Annotated[str, Field(min_length=1, max_length=60)]
    fields: Indices | None = None
    wavelength: Wave | None = None
    directions: Annotated[list[Literal["S", "T"]], Field(min_length=1)] | None = None
    frequency: Annotated[float, Field(gt=0, le=1000)] | None = None
    frequencyUnit: Literal["cycles/mm"] | None = None
    method: Literal["fft", "huygens"] | None = None
    sampling: Annotated[int, Field(ge=1, le=3)] = 3
    operand: Operand | None = None

    @model_validator(mode="after")
    def check(self) -> Measurement:
        args = (self.frequency, self.frequencyUnit, self.directions, self.method)
        if self.metric == "mtf":
            if None in args:
                raise ValueError("MTF requires method, frequency, frequencyUnit and directions")
        elif any(x is not None for x in args):
            raise ValueError("unexpected MTF settings")
        if (self.metric == "operand") != (self.operand is not None):
            raise ValueError("operand mismatch")
        if self.metric in GLOBAL and self.fields is not None:
            raise ValueError("not field dependent")
        if self.metric in {"total_track", "operand"} and self.wavelength is not None:
            raise ValueError("unexpected wavelength")
        return self


class Requirement(Measurement):
    id: Annotated[str, Field(min_length=1, max_length=80, pattern=r"\S")]
    min: float | None = None
    max: float | None = None
    unit: str | None = None
    aggregation: Literal["all"] = "all"
    transform: Literal["absolute"] | None = None

    @model_validator(mode="after")
    def bounds(self) -> Requirement:
        if self.min is None and self.max is None:
            raise ValueError("missing bounds")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("reversed bounds")
        if self.unit is not None and self.unit != UNITS.get(self.metric, self.unit):
            raise ValueError("incompatible unit")
        if self.transform and self.metric != "distortion":
            raise ValueError("absolute is for distortion")
        return self


Positive = Annotated[float, Field(gt=0)]


class Camera(Model):
    """Optional design inputs, not additional acceptance requirements."""

    sensorWidthMm: Positive | None = None
    sensorHeightMm: Positive | None = None
    pixelPitchUm: Positive | None = None
    imageCircleMm: Positive | None = None
    conjugates: Annotated[str, Field(pattern=r"\S", max_length=160)] | None = None
    spectralWeights: (
        Annotated[list[Annotated[float, Field(ge=0)]], Field(min_length=1, max_length=32)] | None
    ) = None
    distortionConvention: Literal["f_tan_theta", "f_theta"] | None = None
    focusPolicy: Annotated[str, Field(pattern=r"\S", max_length=160)] | None = None

    @model_validator(mode="after")
    def physical(self) -> Camera:
        if self.spectralWeights is not None and not any(self.spectralWeights):
            raise ValueError("at least one spectral weight must be positive")
        if self.pixelPitchUm and not math.isfinite(500 / self.pixelPitchUm):
            raise ValueError("Nyquist out of range")
        if not math.isfinite(math.hypot(self.sensorWidthMm or 0, self.sensorHeightMm or 0)):
            raise ValueError("sensor diagonal out of range")
        return self


class Spec(Model):
    camera: Camera | None = Field(default=None, exclude_if=lambda v: v is None)
    configurations: Indices | None = None
    requirements: Annotated[list[Requirement], Field(min_length=1, max_length=32)]

    @model_validator(mode="after")
    def unique(self) -> Spec:
        if len({r.id for r in self.requirements}) != len(self.requirements):
            raise ValueError("duplicate ID")
        return self


def camera_checklist(spec: Spec) -> dict[str, Any]:
    """Pure preflight. Missing inputs and advisories never create a verdict."""
    camera = spec.camera or Camera()
    inputs = camera.model_dump(exclude_none=True, exclude={"schemaVersion"})
    missing = [key for key in Camera.model_fields if key != "schemaVersion" and key not in inputs]
    derived: dict[str, float] = {}
    warnings = []
    if camera.sensorWidthMm and camera.sensorHeightMm:
        diagonal = math.hypot(camera.sensorWidthMm, camera.sensorHeightMm)
        derived["sensorDiagonalMm"] = diagonal
        if camera.imageCircleMm is not None:
            derived["radialCoverageMarginMm"] = (camera.imageCircleMm - diagonal) / 2
            if camera.imageCircleMm < diagonal:
                warnings.append("Image circle smaller than centered sensor diagonal")
    if camera.pixelPitchUm:
        derived["nyquistCyclesPerMm"] = 500 / camera.pixelPitchUm
    mtf = [r for r in spec.requirements if r.metric == "mtf"]
    if not mtf:
        missing.append("frequency")
    for direction in ("S", "T"):
        if not mtf:
            missing.append(f"directions.{direction}")
        for r in mtf:
            if direction not in (r.directions or []):
                missing.append(f"{r.id}.directions.{direction}")
    for r in mtf:
        if r.frequency and r.frequency > derived.get("nyquistCyclesPerMm", math.inf):
            warnings.append(f"{r.id}: above sensor Nyquist (advisory only)")
    if camera.distortionConvention == "f_theta":
        warnings.append("Review measures signed f tan theta only; f theta is unsupported")
    return {
        "inputs": inputs,
        "derived": derived,
        "missing": missing,
        "advisories": warnings,
        "scope": "Design inputs only; measurements use model weights, conjugates and as-is focus",
    }


class Request(Model):
    configurations: Indices | None = None
    profile: Literal["quick", "detailed"] = "quick"
    fields: Indices | None = None
    wavelengths: Annotated[list[Wave], Field(min_length=1, max_length=8)] | None = None
    metrics: Annotated[list[str], Field(min_length=1, max_length=16)] | None = None
    frequency: Annotated[float, Field(gt=0, le=1000)] = 60
    frequencyUnit: Literal["cycles/mm"] = "cycles/mm"
    directions: Annotated[list[Literal["S", "T"]], Field(min_length=1)] = ["S", "T"]
    method: Literal["fft", "huygens"] = "fft"
    sampling: Annotated[int, Field(ge=1, le=3)] = 3

    def expand(self) -> list[Measurement]:
        metrics = self.metrics or (
            ["efl", "working_fno", "total_track", "rms_spot"]
            if self.profile == "quick"
            else [key for key in UNITS if key != "operand"]
        )
        mtf = self.model_dump(include={"method", "frequency", "frequencyUnit", "directions"})
        return [
            Measurement(
                metric=m,
                fields=None if m in GLOBAL else self.fields,
                wavelength=w,
                sampling=self.sampling,
                **(mtf if m == "mtf" else {}),
            )
            for m in metrics
            for w in (
                [None]
                if m == "total_track"
                else list[Wave | None](self.wavelengths or []) or [None]
            )
        ]


class Identity(Model):
    fingerprint: str
    configuration: int
    systemId: int
    dirty: bool


class Evidence(Model):
    design: Identity
    specHash: str
    settingsHash: str
    focus: Literal["as-is"] = "as-is"


class Result(Model):
    sample: dict[str, Any]
    value: float | None
    reason: str | None = None
    kind: Literal["measured", "estimated", "missing"] = "measured"


class Verdict(Model):
    id: str
    metric: str
    unit: str | None
    method: str
    bounds: dict[str, float | None]
    actual: float | None
    margin: float | None
    worstSample: dict[str, Any] | None
    missingSamples: list[dict[str, Any]]
    complete: bool
    verdict: Literal["PASS", "UNKNOWN", "FAIL"]
    reason: str


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def schema(model: type[Model]) -> dict[str, Any]:
    root = model.model_json_schema()
    defs = root.pop("$defs", {})

    def inline(x: Any) -> Any:
        if isinstance(x, list):
            return [inline(v) for v in x]
        if not isinstance(x, dict):
            return x
        if "$ref" in x:
            return inline(defs[x["$ref"].split("/")[-1]])
        return {k: inline(v) for k, v in x.items()}

    return dict(inline(root))


def evaluate(rule: Requirement, rows: list[Result]) -> Verdict:
    missing = []
    worst = None
    actual = None
    margin = None
    for row in rows:
        if row.value is None or not math.isfinite(row.value) or row.kind == "missing":
            missing.append({**row.sample, "reason": row.reason or "missing"})
            continue
        v = abs(row.value) if rule.transform else row.value
        delta = min(
            v - rule.min if rule.min is not None else math.inf,
            rule.max - v if rule.max is not None else math.inf,
        )
        if margin is None or delta < margin:
            margin, actual, worst = delta, v, row.sample
    complete = bool(rows) and not missing
    fail = margin is not None and margin < 0
    return Verdict(
        id=rule.id,
        metric=rule.metric,
        unit=rule.unit or UNITS.get(rule.metric),
        method=rule.method or rule.metric,
        bounds={"min": rule.min, "max": rule.max},
        actual=actual,
        margin=margin,
        worstSample=worst,
        missingSamples=missing,
        complete=complete,
        verdict="FAIL" if fail else "PASS" if complete else "UNKNOWN",
        reason="outside inclusive bounds"
        if fail
        else "all samples in bounds"
        if complete
        else "incomplete coverage",
    )


def overall(results: list[Verdict]) -> str:
    if any(v.verdict == "FAIL" for v in results):
        return "FAIL"
    return "PASS" if results and all(v.verdict == "PASS" for v in results) else "UNKNOWN"
