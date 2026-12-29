"""Derived production capability and live-evidence declarations.

This module is the single source for claims about what the real backend can execute
and what has actually been exercised against OpticStudio. Catalog registration alone
is deliberately not treated as implementation evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from .zos.real_backend import production_operation_names

CapabilityStatus = Literal["production", "scaffolded", "unsupported"]
EvidenceStatus = Literal["live-verified", "offline-only", "none"]

# Operations with explicit production paths. Lifecycle operations are implemented by
# the wrapper/session; the remaining operations are explicit RealZOSBackend handlers.
PRODUCTION_LIFECYCLE_OPERATIONS = frozenset(
    {"connect", "disconnect", "restart", "status", "multistart_status", "multistart_stop"}
)
# Importing the backend and subsystem operation maps is CLR-free. This derives the
# production handler inventory from the actual dispatcher composition rather than a
# second hand-maintained list.
PRODUCTION_BACKEND_OPERATIONS = production_operation_names() - {"status"}
PRODUCTION_HANDLER_OPERATIONS = PRODUCTION_LIFECYCLE_OPERATIONS | PRODUCTION_BACKEND_OPERATIONS

UNSUPPORTED_TOOLS: dict[str, str] = {}

SCAFFOLDED_REASONS: dict[str, str] = {}


@dataclass(frozen=True, slots=True)
class LiveEvidenceRecord:
    """A checked-in record supporting per-tool live-verification claims."""

    identifier: str
    tested_on: str
    tools: frozenset[str]
    environment: dict[str, str]
    report_path: str
    artifact_path: str

    def as_manifest_entry(self) -> dict[str, Any]:
        return {
            "id": self.identifier,
            "testedOn": self.tested_on,
            "tools": sorted(self.tools),
            "environment": dict(sorted(self.environment.items())),
            "reportPath": self.report_path,
            "artifactPath": self.artifact_path,
        }


LIVE_CORE_EVIDENCE = LiveEvidenceRecord(
    identifier="opticstudio-2025-r1.01-stdio-core-2026-09-12",
    tested_on="2026-09-12",
    tools=frozenset(
        {
            "zemax_add_surface",
            "zemax_connect",
            "zemax_disconnect",
            "zemax_get_surface",
            "zemax_get_system",
            "zemax_new_system",
            "zemax_open_file",
            "zemax_ray_trace",
            "zemax_restart",
            "zemax_rms_spot",
            "zemax_save_file",
            "zemax_set_surface",
            "zemax_status",
        }
    ),
    environment={
        "client": "MCP Python high-level Client and Cherry Studio-exposed server",
        "connectionMode": "standalone",
        "mcpSdk": "2.2.0",
        "opticStudio": "Ansys Zemax OpticStudio 2025 R1.01",
        "os": "Windows 11 Pro x64",
        "python": "3.11.3 x64",
        "transport": "stdio",
    },
    report_path="live-test-report.md",
    artifact_path="live-output/mcp_stdio_core_results.json",
)

LIVE_BATCH1_EVIDENCE = LiveEvidenceRecord(
    identifier="opticstudio-2025-r1.01-stdio-batch1-2026-09-12",
    tested_on="2026-09-12",
    tools=frozenset(
        {
            "zemax_add_material_catalog",
            "zemax_close_file",
            "zemax_get_polarization",
            "zemax_get_system_units",
            "zemax_get_title_notes",
            "zemax_remove_material_catalog",
            "zemax_set_polarization",
            "zemax_set_system_units",
            "zemax_set_title_notes",
        }
    ),
    environment={
        "client": "MCP Python high-level Client",
        "connectionMode": "standalone",
        "mcpSdk": "2.2.0",
        "opticStudio": "Ansys Zemax OpticStudio 2025 R1.01",
        "os": "Windows 11 Pro x64",
        "python": "3.11.3 x64",
        "transport": "stdio",
    },
    report_path="live-test-report.md",
    artifact_path="live-output/batch1/mcp_stdio_batch1_results.json",
)

LIVE_BATCH2_EVIDENCE = LiveEvidenceRecord(
    identifier="opticstudio-2025-r1.01-stdio-batch2-2026-09-12",
    tested_on="2026-09-12",
    tools=frozenset({"zemax_scale_lens", "zemax_design_lockdown", "zemax_huygens_mtf"}),
    environment={
        "connectionMode": "standalone",
        "opticStudio": "Ansys Zemax OpticStudio 2025 R1.01",
        "transport": "stdio",
    },
    report_path="live-test-report.md",
    artifact_path="live-output/batch2/mcp_stdio_batch2_results.json",
)

LIVE_BATCH3_EVIDENCE = LiveEvidenceRecord(
    identifier="opticstudio-2025-r1.01-stdio-batch3-2026-09-12",
    tested_on="2026-09-12",
    tools=frozenset(
        {
            "zemax_nsc_get_source_spectrum",
            "zemax_nsc_set_source_spectrum",
            "zemax_nsc_save_detector",
            "zemax_nsc_load_detector",
            "zemax_nsc_polar_detector_data",
            "zemax_nsc_polar_detector_pixel",
            "zemax_nsc_detector_viewer",
        }
    ),
    environment={
        "connectionMode": "standalone",
        "opticStudio": "Ansys Zemax OpticStudio 2025 R1.01",
        "transport": "stdio",
    },
    report_path="live-test-report.md",
    artifact_path="live-output/batch3/mcp_stdio_batch3_results.json",
)

LIVE_BATCH4_EVIDENCE = LiveEvidenceRecord(
    identifier="opticstudio-2025-r1.01-stdio-batch4-2026-09-12",
    tested_on="2026-09-12",
    tools=frozenset({"zemax_zrd_summary", "zemax_zrd_read"}),
    environment={
        "connectionMode": "standalone",
        "opticStudio": "Ansys Zemax OpticStudio 2025 R1.01",
        "transport": "stdio",
    },
    report_path="live-test-report.md",
    artifact_path="live-output/batch4/mcp_stdio_batch4_results.json",
)

LIVE_ZAR_EVIDENCE = LiveEvidenceRecord(
    identifier="opticstudio-2025-r1.01-stdio-zar-2026-12-16",
    tested_on="2026-12-16",
    tools=frozenset({"zemax_create_zar", "zemax_restore_zar"}),
    environment={
        "connectionMode": "standalone",
        "opticStudio": "Ansys Zemax OpticStudio 2025 R1.01",
        "transport": "stdio",
    },
    report_path="live-test-report.md",
    artifact_path="docs/zar-live-results.json",
)

LIVE_OPTIMIZATION_EVIDENCE = LiveEvidenceRecord(
    identifier="opticstudio-2025-r1.01-stdio-optimization-2026-12-16",
    tested_on="2026-12-16",
    tools=frozenset(
        {
            "zemax_info",
            "zemax_search_operands",
            "zemax_operand_help",
            "zemax_optimization_wizard",
            "zemax_merit_wizard",
            "zemax_forbes_merit_function",
            "zemax_set_variable_constraints",
            "zemax_constrained_optimize",
            "zemax_multistart_optimize",
            "zemax_multistart_status",
            "zemax_multistart_stop",
        }
    ),
    environment={
        "connectionMode": "standalone",
        "opticStudio": "Ansys Zemax OpticStudio 2025 R1.01",
        "transport": "stdio",
        "python": "3.11.3 x64",
        "os": "Windows 11 Pro x64",
    },
    report_path="live-test-report.md",
    artifact_path="docs/optimization-live-results.json",
)

# Freeze the individually exercised tool names. Never infer evidence from the
# current dispatcher or category membership, which change as handlers are added.
_INVENTORY_TOOLS = {
    "native_design": (
        "zemax_convert_asphere_types",
        "zemax_find_best_asphere",
        "zemax_quick_adjust",
        "zemax_ray_aiming_wizard",
    ),
    "native_files": (
        "zemax_generate_critical_rayset",
        "zemax_project_conversion_preflight",
    ),
    "native_nsc": (
        "zemax_convert_to_nsc_group",
        "zemax_lightning_trace",
    ),
    "premium": ("zemax_nsc_path_analysis",),
    "simulation": ("zemax_image_simulation",),
    "batch6": (
        "zemax_huygens_mtf_vs_field",
        "zemax_line_edge_spread",
        "zemax_mtf_map",
        "zemax_psf_cross_section",
        "zemax_rms_vs_field",
        "zemax_rms_vs_focus",
        "zemax_zernike_coefficients",
        "zemax_zernike_vs_field",
    ),
    "batch7": (
        "zemax_get_environment",
        "zemax_get_sag",
        "zemax_get_surface_aperture",
        "zemax_get_surface_tilt_decenter",
        "zemax_set_environment",
        "zemax_set_surface_aperture",
        "zemax_set_surface_tilt_decenter",
        "zemax_surface_map",
    ),
    "batch8": (
        "zemax_add_tolerance_operand",
        "zemax_load_tolerance_file",
        "zemax_quick_sensitivity",
        "zemax_read_tolerance_data",
        "zemax_remove_tolerance_operand",
        "zemax_save_tolerance_file",
        "zemax_set_tolerance_operand",
    ),
    "batch9": (
        "zemax_coating_response",
        "zemax_get_surface_coating",
        "zemax_make_thermal",
        "zemax_search_lens_catalogs",
        "zemax_set_surface_coating",
        "zemax_tilt_decenter_elements",
    ),
    "batch10": (
        "zemax_nsc_geometric_mtf",
        "zemax_nsc_get_face_properties",
        "zemax_nsc_list_object_types",
        "zemax_nsc_set_face_properties",
        "zemax_nsc_single_ray_trace",
    ),
    "batch11": (
        "zemax_create_zprj",
        "zemax_export_cad",
        "zemax_export_layout",
        "zemax_restore_zprj",
    ),
    "extensions": (
        "zemax_batch_ray_trace",
        "zemax_get_glasses",
        "zemax_get_system",
        "zemax_rms_spot",
        "zemax_set_fields",
        "zemax_set_wavelengths",
    ),
    "queries": (
        "zemax_get_first_order_data",
        "zemax_get_pupil",
        "zemax_get_global_matrix",
        "zemax_get_refractive_indices",
        "zemax_evaluate_operand",
    ),
    "imaging": (
        "zemax_through_focus_mtf",
        "zemax_wavefront_map",
        "zemax_grid_distortion",
    ),
    "analysis": (
        "zemax_analysis_series",
        "zemax_batch_ray_trace",
        "zemax_cardinal_points",
        "zemax_chromatic_focal_shift",
        "zemax_diffraction_encircled_energy",
        "zemax_export_analysis",
        "zemax_fft_mtf",
        "zemax_fft_mtf_vs_field",
        "zemax_fft_psf",
        "zemax_field_curvature_distortion",
        "zemax_geometric_encircled_energy",
        "zemax_geometric_image_analysis",
        "zemax_geometric_mtf",
        "zemax_geometric_mtf_vs_field",
        "zemax_huygens_psf",
        "zemax_lateral_color",
        "zemax_longitudinal_aberration",
        "zemax_opd_fan",
        "zemax_pop",
        "zemax_pupil_aberration_fan",
        "zemax_ray_fan",
        "zemax_relative_illumination",
        "zemax_run_analysis",
        "zemax_seidel_coefficients",
        "zemax_spot_diagram",
        "zemax_spot_rms",
    ),
    "native": (
        "zemax_get_variables",
        "zemax_global_search",
        "zemax_hammer",
        "zemax_optimize",
        "zemax_quick_focus",
        "zemax_run_tolerancing",
        "zemax_tde_summary",
        "zemax_tolerance_wizard",
    ),
    "nsc": (
        "zemax_nsc_add_object",
        "zemax_nsc_clear_detectors",
        "zemax_nsc_convert_to_nonsequential",
        "zemax_nsc_convert_to_sequential",
        "zemax_nsc_detector_data",
        "zemax_nsc_detector_pixel",
        "zemax_nsc_get_object",
        "zemax_nsc_get_object_parameter",
        "zemax_nsc_insert_object",
        "zemax_nsc_ray_trace",
        "zemax_nsc_remove_object",
        "zemax_nsc_set_object",
        "zemax_nsc_set_object_parameter",
        "zemax_nsc_summary",
    ),
    "settings": (
        "zemax_get_afocal_mode",
        "zemax_get_apodization",
        "zemax_get_aspheric_surface",
        "zemax_get_clear_semi_diameter_margin",
        "zemax_get_extra_data",
        "zemax_get_mtf_units",
        "zemax_get_ray_aiming",
        "zemax_get_surface_solves",
        "zemax_lde_insert_surface",
        "zemax_lde_set_surface",
        "zemax_lde_summary",
        "zemax_list_surface_types",
        "zemax_remove_surface",
        "zemax_set_afocal_mode",
        "zemax_set_aperture",
        "zemax_set_apodization",
        "zemax_set_aspheric_surface",
        "zemax_set_clear_semi_diameter_margin",
        "zemax_set_extra_data",
        "zemax_set_fields",
        "zemax_set_mtf_units",
        "zemax_set_number_of_fields",
        "zemax_set_number_of_wavelengths",
        "zemax_set_ray_aiming",
        "zemax_set_surface_parameter",
        "zemax_set_surface_solve",
        "zemax_set_surface_type",
        "zemax_set_variable",
        "zemax_set_wavelengths",
    ),
    "editors": (
        "zemax_add_configuration_operand",
        "zemax_add_operand",
        "zemax_delete_configuration_operand",
        "zemax_export_glass_catalog",
        "zemax_filter_glasses",
        "zemax_get_configuration",
        "zemax_get_configuration_operands",
        "zemax_get_glass_catalogs",
        "zemax_get_glasses",
        "zemax_get_merit_function",
        "zemax_load_merit_function_file",
        "zemax_mce_add_config",
        "zemax_mce_add_operand",
        "zemax_mce_summary",
        "zemax_merit_value",
        "zemax_remove_operand",
        "zemax_save_merit_function_file",
        "zemax_set_configuration_operand_value",
        "zemax_set_current_configuration",
        "zemax_set_number_of_configurations",
    ),
}

LIVE_INVENTORY_EVIDENCE = tuple(
    LiveEvidenceRecord(
        identifier=f"opticstudio-2025-r1.01-stdio-inventory-{group}-2026-12-16",
        tested_on="2026-12-16",
        tools=frozenset(names),
        environment={
            "connectionMode": "standalone",
            "opticStudio": "Ansys Zemax OpticStudio 2025 R1.01",
            **(
                {"edition": "PremiumEdition"}
                if group in ("premium", "simulation", "native_nsc", "native_design", "native_files")
                else {}
            ),
            "transport": "stdio",
            "python": "3.11.3 x64",
            "os": "Windows 11 Pro x64",
        },
        report_path="live-test-report.md",
        artifact_path=f"docs/live-inventory/{group}.json",
    )
    for group, names in _INVENTORY_TOOLS.items()
)

ENTERPRISE_EVIDENCE = LiveEvidenceRecord(
    identifier="opticstudio-2026-r1.04-stdio-enterprise-2026-12-29",
    tested_on="2026-12-29",
    tools=frozenset(
        {
            "zemax_runtime_health",
            "zemax_design_metrics",
            "zemax_star_status",
            "zemax_star_material",
            "zemax_chief_ray_angles",
            "zemax_surface_footprint",
            "zemax_sensor_mtf",
            "zemax_rms_spectrum",
            "zemax_focus_spectrum",
            "zemax_geometric_mtf_map",
        }
    ),
    environment={
        "connectionMode": "standalone",
        "opticStudio": "Ansys Zemax OpticStudio 2026 R1.04",
        "edition": "EnterpriseEdition",
        "transport": "stdio",
        "python": "3.11.18 x64",
        "os": "Windows x64",
        "build": "260814",
    },
    report_path="docs/os26.md",
    artifact_path="docs/os26-live.json",
)

LIVE_EVIDENCE_RECORDS = (
    ENTERPRISE_EVIDENCE,
    LIVE_CORE_EVIDENCE,
    LIVE_BATCH1_EVIDENCE,
    LIVE_BATCH2_EVIDENCE,
    LIVE_BATCH3_EVIDENCE,
    LIVE_BATCH4_EVIDENCE,
    LIVE_ZAR_EVIDENCE,
    LiveEvidenceRecord(
        identifier="opticstudio-2025-r1.01-stdio-redaction-2026-12-17",
        tested_on="2026-12-17",
        tools=frozenset({"zemax_redact_license"}),
        environment=LIVE_ZAR_EVIDENCE.environment,
        report_path="live-test-report.md",
        artifact_path="docs/redaction-live-results.json",
    ),
    LiveEvidenceRecord(
        identifier="opticstudio-2025-r1.01-review-2026-12-18",
        tested_on="2026-12-18",
        tools=frozenset({"zemax_performance_summary", "zemax_verify_spec", "zemax_design_audit"}),
        environment={**LIVE_ZAR_EVIDENCE.environment, "transport": "direct backend"},
        report_path="live-test-report.md",
        artifact_path="docs/review-live-results.json",
    ),
    LiveEvidenceRecord(
        identifier="opticstudio-2025-r1.01-checkpoints-2026-12-18",
        tested_on="2026-12-18",
        tools=frozenset(
            {"zemax_snapshot", "zemax_diff", "zemax_restore", "zemax_snapshot_cleanup"}
        ),
        environment={**LIVE_ZAR_EVIDENCE.environment, "transport": "direct backend"},
        report_path="live-test-report.md",
        artifact_path="docs/checkpoint-live-results.json",
    ),
    LiveEvidenceRecord(
        identifier="opticstudio-2025-r1.01-trials-2026-12-18",
        tested_on="2026-12-18",
        tools=frozenset({"zemax_optimization_trial", "zemax_compare_designs"}),
        environment={**LIVE_ZAR_EVIDENCE.environment, "transport": "direct backend"},
        report_path="live-test-report.md",
        artifact_path="docs/trial-live-results.json",
    ),
    LiveEvidenceRecord(
        identifier="opticstudio-2025-r1.01-studies-2026-12-18",
        tested_on="2026-12-18",
        tools=frozenset({"zemax_glass_trial", "zemax_thermal_study"}),
        environment={**LIVE_ZAR_EVIDENCE.environment, "transport": "direct backend"},
        report_path="live-test-report.md",
        artifact_path="docs/studies-live-results.json",
    ),
    LiveEvidenceRecord(
        identifier="opticstudio-2025-r1.01-yield-2026-12-18",
        tested_on="2026-12-18",
        tools=frozenset({"zemax_yield_study", "zemax_compare_yield"}),
        environment={**LIVE_ZAR_EVIDENCE.environment, "transport": "direct backend"},
        report_path="live-test-report.md",
        artifact_path="docs/yield-live-results.json",
    ),
    LiveEvidenceRecord(
        identifier="opticstudio-2025-r1.01-engineering-2026-12-21",
        tested_on="2026-12-21",
        tools=frozenset(
            {
                "zemax_apply_prescription",
                "zemax_load_template",
                "zemax_add_operands",
                "zemax_optical_envelope",
                "zemax_optomech_spacing",
                "zemax_export_cad_prescription",
                "zemax_reflection_screen",
                "zemax_add_fold_mirror",
                "zemax_add_scan_mirror",
                "zemax_scan_pupil_check",
                "zemax_design_report",
            }
        ),
        environment={**LIVE_ZAR_EVIDENCE.environment, "transport": "direct backend"},
        report_path="live-test-report.md",
        artifact_path="docs/engineering-v050-live.json",
    ),
    LIVE_OPTIMIZATION_EVIDENCE,
    *LIVE_INVENTORY_EVIDENCE,
)


@dataclass(frozen=True, slots=True)
class ToolCapability:
    """Capability and evidence derived for one public tool."""

    capability_status: CapabilityStatus
    evidence_status: EvidenceStatus
    evidence: tuple[str, ...] = ()
    unsupported_reason: str | None = None


def evidence_ids_for_tool(name: str) -> tuple[str, ...]:
    """Return deterministic live-evidence identifiers for a public tool."""
    return tuple(record.identifier for record in LIVE_EVIDENCE_RECORDS if name in record.tools)


def derive_tool_capability(name: str, operation: str) -> ToolCapability:
    """Derive capability from production handlers and evidence from checked-in records."""
    unsupported_reason = UNSUPPORTED_TOOLS.get(name)
    if unsupported_reason is not None:
        return ToolCapability("unsupported", "none", unsupported_reason=unsupported_reason)
    evidence = evidence_ids_for_tool(name)
    scaffolded_reason = SCAFFOLDED_REASONS.get(name)
    if operation in PRODUCTION_HANDLER_OPERATIONS:
        return ToolCapability(
            "production",
            "live-verified" if evidence else "offline-only",
            evidence=evidence,
        )
    return ToolCapability(
        "scaffolded", "none", evidence=evidence, unsupported_reason=scaffolded_reason
    )


__all__ = [
    "LIVE_BATCH1_EVIDENCE",
    "LIVE_BATCH2_EVIDENCE",
    "LIVE_BATCH3_EVIDENCE",
    "LIVE_BATCH4_EVIDENCE",
    "LIVE_CORE_EVIDENCE",
    "LIVE_EVIDENCE_RECORDS",
    "LIVE_ZAR_EVIDENCE",
    "PRODUCTION_BACKEND_OPERATIONS",
    "PRODUCTION_HANDLER_OPERATIONS",
    "PRODUCTION_LIFECYCLE_OPERATIONS",
    "SCAFFOLDED_REASONS",
    "UNSUPPORTED_TOOLS",
    "CapabilityStatus",
    "EvidenceStatus",
    "ToolCapability",
    "derive_tool_capability",
    "evidence_ids_for_tool",
]
