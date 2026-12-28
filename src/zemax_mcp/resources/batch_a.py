"""Original, static camera review notes; no backend or vendor manual needed."""

import json
from typing import Any

from ..zos.subsystems.audit import Dfm
from ..zos.subsystems.review_models import Camera, schema


def register_batch_a_resources(server: Any) -> None:
    @server.resource(  # type: ignore[untyped-decorator]
        "zemax://review/camera",
        name="camera-review-rules",
        mime_type="application/json",
        description="Camera assumptions and optional manufacturing checks.",
    )
    def camera() -> str:
        return json.dumps(
            {
                "spec.camera": schema(Camera),
                "policy.dfm": schema(Dfm),
                "rules": [
                    "Spectral weights follow configured order; inputs never edit the lens.",
                    "Square-pixel Nyquist = 500 / pixelPitchUm cycles/mm. Above it is advisory.",
                    "Centered radial margin = (image circle diameter - sensor diagonal) / 2.",
                    "Specify MTF frequency and S/T on each requirement. Review uses as-is focus.",
                    "Confirm mechanical OD separately from clear diameter. Supply vendor limits.",
                    "DFM uses axial air gaps, mechanical OD/center, radial rim and clear-zone sag.",
                    "PSF widths are peak cuts, not Strehl. Check convergence on finer grids.",
                ],
                "operands": "zemax://review/operands",
            }
        )

    @server.resource(  # type: ignore[untyped-decorator]
        "zemax://review/operands",
        name="review-operands",
        mime_type="application/json",
        description="Curated operands for read-only camera review.",
    )
    def operands() -> str:
        return json.dumps(
            {
                "lookup": ["zemax_search_operands", "zemax_operand_help"],
                "reviewOperands": {
                    "EFFL": "Effective focal length; specify wavelength",
                    "CTVA": "Axial thickness at a physical surface, not edge thickness",
                    "REAY": "Real-ray Y; surface, wavelength, normalized field and pupil",
                },
                "caution": "RWCE-based Marechal is an estimate, not native Strehl.",
            }
        )
