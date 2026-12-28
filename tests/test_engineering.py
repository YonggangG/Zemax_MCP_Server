from types import SimpleNamespace
from typing import Any

import pytest

from zemax_mcp.zos.subsystems.engineering import GlassTrial, Thermal, thermal_data

SPEC = {"requirements": [{"metric": "efl", "id": "f", "min": 1}]}


@pytest.mark.parametrize(
    "patch",
    [
        {"temperaturesC": [40.0]},
        {"temperaturesC": [20.0, 120.0]},
        {"temperaturesC": [20.0, 20.0]},
        {"travelLimitMm": -1.0},
        {"gaps": [{"surface": 2, "ppmPerK": 2.0}] * 2},
    ],
)
def test_bad_grid(patch: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        Thermal.model_validate(
            {
                "spec": SPEC,
                "temperaturesC": [20.0, 40.0],
                "housingPpmPerK": 23.0,
                "travelLimitMm": 1.0,
                **patch,
            }
        )


@pytest.mark.parametrize("lines", [[], ["TD 0 0 0 0 0 0 20"], ["TD nan 1 2 3 4 5 20"], ["TD bad"]])
def test_missing_thermal(lines: list[str]) -> None:
    record: Any = SimpleNamespace(tce=7.0, lines=lines)
    assert not thermal_data(record)


def test_control_limits() -> None:
    with pytest.raises(ValueError):
        GlassTrial.model_validate(
            dict(spec=SPEC, surface=1, candidates=["N-F2"], ndMin=1.7, ndMax=1.5)
        )
