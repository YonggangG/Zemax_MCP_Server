"""MCP resource registrations."""

from __future__ import annotations

import json
from typing import Any

from ..registry import catalog_manifest


def register_resources(server: Any, session: Any) -> None:
    """Register stable catalog and live-session resources."""

    @server.resource(  # type: ignore[untyped-decorator]
        "zemax://catalog/manifest",
        name="zemax-tool-manifest",
        description="Complete Zemax MCP union tool manifest.",
        mime_type="application/json",
    )
    def tool_manifest() -> str:
        return json.dumps(catalog_manifest(), indent=2, sort_keys=True)

    @server.resource(  # type: ignore[untyped-decorator]
        "zemax://catalog/capabilities",
        name="zemax-capability-evidence",
        description="Derived production capability and live-evidence summary.",
        mime_type="application/json",
    )
    def capability_evidence() -> str:
        manifest = catalog_manifest()
        # Session status does not auto-connect. Never expose paths or license identifiers.
        status = session.status() if callable(getattr(session, "status", None)) else {}
        edition = status.get("backend", {}).get("edition") if isinstance(status, dict) else None
        value = {
            "connectedEdition": edition,
            "verifiedModes": {
                "batchRayTrace": ["normalized", "direct", "polarized", "directPolarized"],
                "zernike": ["Standard (37 terms)"],
                "coating": ["inward S/P reflection and transmission vs angle"],
                "exports": ["PNG cross-section", "STEP solids", "Image Simulation PNG"],
                "scope": "Standalone on build 250115; not an entitlement guarantee",
            },
            "editionRequirements": {
                "zemax_nsc_path_analysis": "Premium or Enterprise; verified on Premium",
                "zemax_generate_critical_rayset": "Premium or Enterprise; verified on Premium",
            },
            "unavailableInCatalog": [],
            "name": manifest["name"],
            "version": manifest["version"],
            "toolCount": manifest["toolCount"],
            "capabilities": manifest["capabilities"],
            "evidence": manifest["evidence"],
        }
        return json.dumps(value, indent=2, sort_keys=True)

    @server.resource(  # type: ignore[untyped-decorator]
        "zemax://session/status",
        name="zemax-session-status",
        description="Current CLR-free session status snapshot.",
        mime_type="application/json",
    )
    def session_status() -> str:
        value = getattr(session, "snapshot", None)
        if callable(value):
            value = value()
        if value is None:
            value = getattr(session, "status", {"connected": False})
        if callable(value):
            value = value()
        return json.dumps(value, indent=2, sort_keys=True, default=str)
