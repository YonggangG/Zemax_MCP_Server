"""Strict, CLR-free centered prescription and merit block inputs."""

from __future__ import annotations

import math
from typing import Literal

from pydantic import Field, model_validator

from ..interop import PLANO_RADIUS_COMPAT as PLANE
from .review_models import Model

Aiming = Literal["Off", "Paraxial", "Real"]


class FieldPoint(Model):
    x: float = Field(gt=-90, lt=90)
    y: float = Field(gt=-90, lt=90)
    weight: float = Field(ge=0)


class Wave(Model):
    wavelength: float = Field(gt=0, le=100, description="Micrometers")
    weight: float = Field(ge=0)


class Surface(Model):
    radius: float = Field(description="Signed mm; use 1e20 for plano")
    thickness: float = Field(gt=0, le=1e6, description="Axial distance to next vertex, mm")
    material: str = Field(
        pattern=r"^[A-Za-z0-9_+.-]{0,40}$", description="Exact catalog name or empty for air"
    )
    semiDiameter: float | None = Field(default=None, gt=0, le=1e6)

    @model_validator(mode="after")
    def valid(self) -> Surface:
        if self.radius != PLANE and not 1e-6 <= abs(self.radius) <= 1e9:
            raise ValueError("invalid spherical radius; use 1e20 for plano")
        if self.semiDiameter is not None and self.semiDiameter >= abs(self.radius):
            raise ValueError("semi-diameter outside spherical domain")
        if self.material.upper() in {"MIRROR", "ABSORB", "IDEAL", "AIR", ".", ".."}:
            raise ValueError("use transmissive glass or empty air")
        return self


class Prescription(Model):
    lensUnits: Literal["Millimeters"]
    objectDistance: Literal["Infinity"]
    imageRadius: float = Field(ge=PLANE, le=PLANE)
    catalog: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    apertureType: Literal["EPD"]
    apertureValue: float = Field(gt=0, le=1e6)
    rayAiming: Aiming
    surfaces: list[Surface] = Field(min_length=2, max_length=64)
    stopSurface: int = Field(ge=1, le=64)
    fieldType: Literal["Angle"]
    fields: list[FieldPoint] = Field(min_length=1, max_length=32)
    wavelengths: list[Wave] = Field(min_length=1, max_length=16)
    primaryWavelength: int = Field(ge=1, le=16)

    @model_validator(mode="after")
    def valid(self) -> Prescription:
        if self.stopSurface > len(self.surfaces) or self.primaryWavelength > len(self.wavelengths):
            raise ValueError("stop or primary wavelength out of range")
        if self.surfaces[-1].material or not any(s.material for s in self.surfaces):
            raise ValueError("requires glass and air image space")
        if self.fields[0].x or self.fields[0].y:
            raise ValueError("first field must be axial")
        if not any(f.weight for f in self.fields) or not any(w.weight for w in self.wavelengths):
            raise ValueError("need positive field and spectral weight")
        return self


class MeritRow(Model):
    target: float
    weight: float = Field(ge=0)


class EFFL(MeritRow):
    operandType: Literal["EFFL"]
    int2: int = Field(ge=1, description="Wavelength number")


class CTVA(MeritRow):
    operandType: Literal["CTVA"]
    int1: int = Field(ge=1, description="Physical surface")


class REAY(MeritRow):
    operandType: Literal["REAY"]
    int1: int = Field(ge=1, description="Surface through image")
    int2: int = Field(ge=1, description="Wavelength number")
    data1: float = Field(ge=-1, le=1, description="Hx")
    data2: float = Field(ge=-1, le=1, description="Hy")
    data3: float = Field(ge=-1, le=1, description="Px")
    data4: float = Field(ge=-1, le=1, description="Py")

    @model_validator(mode="after")
    def valid(self) -> REAY:
        if math.hypot(self.data3, self.data4) > 1:
            raise ValueError("outside unit pupil")
        return self


class Block(Model):
    operands: list[EFFL | CTVA | REAY] = Field(min_length=1, max_length=64)


class Template(Model):
    name: Literal["singlet", "achromat", "triplet"]
    rayAiming: Aiming
    scale: float = Field(default=1.0, ge=0.1, le=10)
    fieldDegrees: float = Field(default=3.0, gt=0, le=10)

    def prescription(self) -> Prescription:
        # Original teaching seeds, not optimized or catalog lens prescriptions.
        crown, flint = "N-BK7", "N-F2"
        shapes = {
            "singlet": [(52, 5, crown), (-52, 49, "")],
            "achromat": [(33, 5, crown), (-24, 2, flint), (-130, 59, "")],
            "triplet": [
                (38, 4, crown),
                (-68, 3, ""),
                (-43, 2, flint),
                (43, 4, ""),
                (65, 4, crown),
                (-36, 48, ""),
            ],
        }
        return Prescription(
            lensUnits="Millimeters",
            objectDistance="Infinity",
            imageRadius=PLANE,
            catalog="SCHOTT",
            apertureType="EPD",
            apertureValue=6 * self.scale,
            rayAiming=self.rayAiming,
            stopSurface=3 if self.name == "triplet" else 1,
            surfaces=[
                Surface(radius=r * self.scale, thickness=t * self.scale, material=m)
                for r, t, m in shapes[self.name]
            ],
            fieldType="Angle",
            fields=[FieldPoint(x=0, y=y, weight=1) for y in (0.0, self.fieldDegrees)],
            wavelengths=[
                Wave(wavelength=w, weight=k) for w, k in ((0.48613, 1), (0.58756, 2), (0.65627, 1))
            ],
            primaryWavelength=2,
        )
