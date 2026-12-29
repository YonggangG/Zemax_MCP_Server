from __future__ import annotations

import json
from pathlib import Path

import pytest

from zemax_mcp.capabilities import (
    ENTERPRISE_EVIDENCE,
    LIVE_BATCH1_EVIDENCE,
    LIVE_BATCH2_EVIDENCE,
    LIVE_BATCH3_EVIDENCE,
    LIVE_BATCH4_EVIDENCE,
    LIVE_CORE_EVIDENCE,
    PRODUCTION_BACKEND_OPERATIONS,
    PRODUCTION_HANDLER_OPERATIONS,
    PRODUCTION_LIFECYCLE_OPERATIONS,
)
from zemax_mcp.registry import TOOL_CATALOG, catalog_manifest, get_tool_spec
from zemax_mcp.reporting import check_capability_report, write_capability_report
from zemax_mcp.zos.real_backend import RealZOSBackend, production_operation_names

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_LIVE_BATCH1_TOOLS = {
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
EXPECTED_LIVE_BATCH2_TOOLS = set(LIVE_BATCH2_EVIDENCE.tools)
EXPECTED_LIVE_BATCH3_TOOLS = set(LIVE_BATCH3_EVIDENCE.tools)
EXPECTED_LIVE_BATCH4_TOOLS = set(LIVE_BATCH4_EVIDENCE.tools)
EXPECTED_LIVE_CORE_TOOLS = {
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


OPTIMIZATION_TOOLS = {
    "zemax_info",
    "zemax_operand_help",
    "zemax_search_operands",
    "zemax_merit_wizard",
    "zemax_optimization_wizard",
    "zemax_forbes_merit_function",
    "zemax_set_variable_constraints",
    "zemax_constrained_optimize",
    "zemax_multistart_optimize",
    "zemax_multistart_status",
    "zemax_multistart_stop",
}


CHECKLIST = json.loads((ROOT / "tests/live_checklist.json").read_text(encoding="utf-8"))
INVENTORY_TOOLS = {"zemax_" + name for names in CHECKLIST.values() for name in names}


BATCH5 = json.loads((ROOT / "tests/batch5_checklist.json").read_text(encoding="utf-8"))
BATCH5_TOOLS = {"zemax_" + name for names in BATCH5.values() for name in names}


EXPANSION = json.loads((ROOT / "tests/expansion_checklist.json").read_text(encoding="utf-8"))
SIMULATION = {"zemax_image_simulation"}
PREMIUM = {"zemax_nsc_path_analysis"}
EXPANDED_TOOLS = {"zemax_" + n for names in EXPANSION.values() for n in names}


NATIVE_CHECKS = {
    "native_design": {
        "quick_adjust",
        "find_best_asphere",
        "convert_asphere_types",
        "ray_aiming_wizard",
    },
    "native_nsc": {"convert_to_nsc_group", "lightning_trace"},
    "native_files": {"generate_critical_rayset", "project_conversion_preflight"},
}
NATIVE_TOOLS = {"zemax_" + n for names in NATIVE_CHECKS.values() for n in names}


def test_native_tool_evidence() -> None:
    records = catalog_manifest()["evidence"]["records"]
    assert len(NATIVE_TOOLS) == 8 and "zemax_project_to_file" not in {t.name for t in TOOL_CATALOG}
    for group, names in NATIVE_CHECKS.items():
        path = f"docs/live-inventory/{group}.json"
        (record,) = [r for r in records if r["artifactPath"] == path]
        data = json.loads((ROOT / path).read_text(encoding="utf-8"))
        assert (
            data["version"] == "250115" and data["temporary_files_removed"] and data["disconnected"]
        )
        tools = data["tools"]
        assert set(tools) == set(record["tools"]) == {"zemax_" + n for n in names}
        if group == "native_files":
            assert not tools["zemax_project_conversion_preflight"]["conversion_performed"]
            assert tools["zemax_generate_critical_rayset"]["chief_targets_verified"] == 9
        elif group == "native_nsc":
            assert tools["zemax_convert_to_nsc_group"]["max_position_error_mm"] < 1e-7
            assert tools["zemax_lightning_trace"]["active_detector_unchanged"]
        else:
            adj = tools["zemax_quick_adjust"]
            assert adj["rms_before_mm"] > adj["rms_after_mm"] > 0
            assert tools["zemax_ray_aiming_wizard"]["original_unchanged"]
            search = tools["zemax_find_best_asphere"]
            assert all(r["merit"] < search["start"] for r in search["winners"].values())
            for r in tools["zemax_convert_asphere_types"]["round_trip"].values():
                assert r["max_sag_error_mm"] <= 1e-6 and r["max_ray_error_mm"] < 1e-5


def test_expansion_is_backed_by_exact_frozen_measurements() -> None:
    assert sum(map(len, EXPANSION.values())) == 40 and len(EXPANDED_TOOLS) == 40
    records = catalog_manifest()["evidence"]["records"]
    for group in [*EXPANSION, "extensions", "premium", "simulation"]:
        path = f"docs/live-inventory/{group}.json"
        (record,) = [r for r in records if r["artifactPath"] == path]
        raw = (ROOT / path).read_text(encoding="utf-8")
        result = json.loads(raw)
        assert result["disconnected"] and result["temporary_files_removed"]
        assert result["version"] == "250115" and ":\\\\" not in raw
        tools = result["tools"]
        assert set(tools) == set(record["tools"]) and all(tools.values())
        if group in EXPANSION:
            assert (
                set(tools) == {"zemax_" + name for name in EXPANSION[group]} - SIMULATION - PREMIUM
            )
        if group == "simulation":
            assert set(tools) == SIMULATION
            image = tools["zemax_image_simulation"]
            assert (
                image["temporary_image_removed"]
                and image["overwrite_rejected"]
                and image["source_unchanged"]
            )
            assert [m["dimensions"] for m in image["runs"]] == [[120, 100], [160, 128]]
            assert all(11 < m["green_blue_mm"] < 13 for m in image["runs"])
        if group == "premium":
            assert set(tools) == PREMIUM
            analysis = tools["zemax_nsc_path_analysis"]
            assert analysis["zrd_match"] and analysis["no_new_files"] and analysis["rays"] == 128
            assert sorted(z["flux"] for z in analysis["paths"]) == [1.0, 2.0]
        if group == "batch6":
            assert tools["zemax_psf_cross_section"]["max_slice_error"] < 1e-4
        if group == "batch7":
            assert tools["zemax_set_environment"]["restored"]
        if group == "batch8":
            assert tools["zemax_read_tolerance_data"]["native_report_match"]
        if group == "batch9":
            assert tools["zemax_coating_response"]["samples"] == 401
        if group == "batch10":
            assert len(tools["zemax_nsc_geometric_mtf"]["paired_zrd_formats"]) == 3
        if group == "batch11":
            assert tools["zemax_restore_zprj"]["original_still_active"]
        if group == "extensions":
            assert len(tools["zemax_batch_ray_trace"]) == 4


def test_batch5_evidence() -> None:
    assert len(BATCH5_TOOLS) == 8 and not BATCH5_TOOLS & INVENTORY_TOOLS
    records = catalog_manifest()["evidence"]["records"]
    for group, names in BATCH5.items():
        path = f"docs/live-inventory/{group}.json"
        (record,) = [r for r in records if r["artifactPath"] == path]
        evidence = json.loads((ROOT / path).read_text(encoding="utf-8"))
        assert evidence["version"] == "250115" and evidence["disconnected"]
        assert evidence["temporary_files_removed"]
        tools = evidence["tools"]
        assert set(tools) == set(record["tools"]) == {"zemax_" + n for n in names}
        if group == "queries":
            op = tools["zemax_evaluate_operand"]
            assert op["unchanged_mfe"] and op["REAY"] == op["traced_y"]
            assert op["EFFL"] == tools["zemax_get_first_order_data"]["efl"]
            assert tools["zemax_get_pupil"]["entrance_pupil_diameter"] == 10
            assert tools["zemax_get_global_matrix"]["determinant"] == 1
            indices = tools["zemax_get_refractive_indices"]
            assert indices["sequential"] == indices["nsc"]
        else:
            for method in ("fft", "geometric", "huygens"):
                mtf = tools["zemax_through_focus_mtf"][method]
                assert mtf["planes"] == 11 and mtf["point_count"] > 11
                assert (
                    max(
                        abs(x - y)
                        for x, y in zip(mtf["zero_shift"], mtf["fixed_focus"], strict=True)
                    )
                    < 0.015
                )
            assert all(m["matches"] > 0 for m in tools["zemax_wavefront_map"]["maps"])
            assert all(g["max_error_mm"] < 0.0002 for g in tools["zemax_grid_distortion"]["grids"])


def test_frozen_inventory_has_independent_measurements() -> None:
    records = catalog_manifest()["evidence"]["records"]
    assert len(INVENTORY_TOOLS) == sum(map(len, CHECKLIST.values())) == 97
    for group, names in CHECKLIST.items():
        path = f"docs/live-inventory/{group}.json"
        (record,) = [r for r in records if r["artifactPath"] == path]
        raw = (ROOT / path).read_text(encoding="utf-8")
        assert ":\\\\" not in raw
        report = json.loads(raw)
        assert report["disconnected"] and report["temporary_files_removed"]
        assert report["version"] == "250115"
        tools = report["tools"]
        assert set(tools) == set(record["tools"]) == {"zemax_" + name for name in names}
        assert all(isinstance(v, dict) and v and "error" not in v for v in tools.values())
        if group == "native":
            search = tools["zemax_global_search"]
            assert search["systems"] > 0 and search["solutions"] == 10
            assert search["reopened_merit"] > 0
            assert search["native_status"] == "Completed" or search["stopped_at_limit"]
            assert len(tools["zemax_run_tolerancing"]["criterion_values"]) == 2
        elif group == "analysis":
            assert tools["zemax_fft_mtf"]["x_end"] == 50
            assert tools["zemax_geometric_image_analysis"]["positive_cells"] > 0
        elif group == "settings":
            assert tools["zemax_set_wavelengths"]["primary"] == 2
            assert tools["zemax_set_surface_parameter"]["alpha2"] == -3e-6
        elif group == "editors":
            assert (
                tools["zemax_filter_glasses"]["matches"]
                == tools["zemax_export_glass_catalog"]["records"]
                > 0
            )
        elif group == "nsc":
            assert abs(tools["zemax_nsc_detector_data"]["power"] - 1.25) < 1e-6
            assert tools["zemax_nsc_clear_detectors"]["power_after"] == 0


def test_optimization_evidence() -> None:
    record = next(
        r for r in catalog_manifest()["evidence"]["records"] if "zemax_info" in r["tools"]
    )
    evidence = json.loads((ROOT / record["artifactPath"]).read_text(encoding="utf-8"))
    assert evidence["disconnected"] and evidence["temporary_files_removed"]
    tools = evidence["tools"]
    assert set(tools) == set(record["tools"]) == OPTIMIZATION_TOOLS
    lm = tools["zemax_constrained_optimize"]
    assert lm["final_merit"] < lm["initial_merit"]
    assert lm["thickness"] == tools["zemax_set_variable_constraints"]["bounds"][1]
    assert tools["zemax_multistart_status"]["in_progress"] > 0
    assert tools["zemax_multistart_stop"]["state"] == "stopped"
    assert tools["zemax_multistart_optimize"]["stale_resume_rejected"]
    assert tools["zemax_forbes_merit_function"]["weight_sum"] == 1.0


def test_enterprise_evidence() -> None:
    data = json.loads((ROOT / ENTERPRISE_EVIDENCE.artifact_path).read_text(encoding="utf8"))
    assert data["version"] == "260814" and data["unchanged"] and data["disconnected"]
    assert data["temporary_files_removed"] and data["catalogSize"] == len(TOOL_CATALOG)
    assert set(data["tools"]) == ENTERPRISE_EVIDENCE.tools and len(data["tools"]) == 10
    assert data["tools"]["zemax_runtime_health"]["starEnabled"]
    assert data["negative"]["get_surface"] == "INDEX" and len(data["negative"]) == 17
    assert data["negative"]["eval"] == "UNKNOWN_TOOL"
    assert len(data["designParameterStatus"]) == 38
    assert set(data["designParameterStatus"].values()) == {"ok"}
    assert data["tools"]["zemax_surface_footprint"]["vignettedAtS2"] > 0


def test_capability_counts_are_derived_and_truthful() -> None:
    manifest = catalog_manifest()
    capabilities = manifest["capabilities"]
    evidence = manifest["evidence"]

    assert len(TOOL_CATALOG) == 235
    assert capabilities["productionHandlerCount"] == 235
    assert capabilities["scaffoldedRemainderCount"] == 0
    assert capabilities["unsupportedCount"] == 0
    assert capabilities["unsupportedTools"] == []
    all_live = (
        ENTERPRISE_EVIDENCE.tools
        | EXPECTED_LIVE_CORE_TOOLS
        | EXPECTED_LIVE_BATCH1_TOOLS
        | EXPECTED_LIVE_BATCH2_TOOLS
        | EXPECTED_LIVE_BATCH3_TOOLS
        | EXPECTED_LIVE_BATCH4_TOOLS
        | {"zemax_create_zar", "zemax_restore_zar"}
        | OPTIMIZATION_TOOLS
        | INVENTORY_TOOLS
        | BATCH5_TOOLS
        | EXPANDED_TOOLS
        | NATIVE_TOOLS
        | {"zemax_redact_license"}
        | {"zemax_yield_study", "zemax_compare_yield"}
        | {"zemax_glass_trial", "zemax_thermal_study"}
        | {"zemax_performance_summary", "zemax_verify_spec", "zemax_design_audit"}
        | {"zemax_optimization_trial", "zemax_compare_designs"}
        | {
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
        | {"zemax_snapshot", "zemax_diff", "zemax_restore", "zemax_snapshot_cleanup"}
    )
    assert evidence["liveCoreRepresentativeCount"] == len(all_live)
    assert set(evidence["liveVerifiedTools"]) == all_live
    assert LIVE_CORE_EVIDENCE.tools == EXPECTED_LIVE_CORE_TOOLS
    assert LIVE_BATCH1_EVIDENCE.tools == EXPECTED_LIVE_BATCH1_TOOLS

    assert capabilities["productionHandlerCount"] == len(
        [spec for spec in TOOL_CATALOG if spec.capability_status == "production"]
    )
    assert capabilities["scaffoldedRemainderCount"] == len(
        [spec for spec in TOOL_CATALOG if spec.capability_status == "scaffolded"]
    )


def test_archive_evidence_records_both_round_trips() -> None:
    record = next(
        item
        for item in catalog_manifest()["evidence"]["records"]
        if "zemax_create_zar" in item["tools"]
    )
    assert set(record["tools"]) == {"zemax_create_zar", "zemax_restore_zar"}
    runs = json.loads((ROOT / record["artifactPath"]).read_text(encoding="utf-8"))["runs"]
    assert {run["source"] for run in runs} == {".zos", ".zmx"}
    for run in runs:
        assert run["disconnected"] and run["temporary_files_removed"]
        assert run["zemax_create_zar"]["size_bytes"] > 0
        assert run["zemax_create_zar"]["source_unchanged"]
        restored = run["zemax_restore_zar"]
        assert restored["original_still_active"] and restored["file_count"] > 0
        assert (restored["radius"], restored["thickness"]) == (42.5, 6.25)


def test_derived_handlers_match_real_backend_dispatch_composition() -> None:
    backend_operations = set(production_operation_names()) - {"status"}
    assert backend_operations == set(PRODUCTION_BACKEND_OPERATIONS)
    assert backend_operations | set(PRODUCTION_LIFECYCLE_OPERATIONS) == set(
        PRODUCTION_HANDLER_OPERATIONS
    )
    backend = RealZOSBackend()
    assert set(production_operation_names()) <= set(backend._operations)


def test_no_tool_claims_live_without_evidence_or_production_without_handler() -> None:
    all_live = (
        ENTERPRISE_EVIDENCE.tools
        | EXPECTED_LIVE_CORE_TOOLS
        | EXPECTED_LIVE_BATCH1_TOOLS
        | EXPECTED_LIVE_BATCH2_TOOLS
        | EXPECTED_LIVE_BATCH3_TOOLS
        | EXPECTED_LIVE_BATCH4_TOOLS
        | {"zemax_create_zar", "zemax_restore_zar"}
        | OPTIMIZATION_TOOLS
        | INVENTORY_TOOLS
        | BATCH5_TOOLS
        | EXPANDED_TOOLS
        | NATIVE_TOOLS
        | {"zemax_redact_license"}
        | {"zemax_yield_study", "zemax_compare_yield"}
        | {"zemax_glass_trial", "zemax_thermal_study"}
        | {"zemax_performance_summary", "zemax_verify_spec", "zemax_design_audit"}
        | {"zemax_optimization_trial", "zemax_compare_designs"}
        | {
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
        | {"zemax_snapshot", "zemax_diff", "zemax_restore", "zemax_snapshot_cleanup"}
    )
    for spec in TOOL_CATALOG:
        if spec.evidence_status == "live-verified":
            assert spec.evidence
            assert spec.name in all_live
            assert spec.capability_status == "production"
        else:
            assert spec.name not in all_live
        if spec.capability_status == "production":
            assert spec.dispatch_operation in PRODUCTION_HANDLER_OPERATIONS
        if spec.capability_status == "scaffolded":
            assert spec.implementation_status == "scaffolded"
            assert spec.evidence_status == "none"


def test_eval_is_absent_and_operand_evaluation_still_supported() -> None:
    with pytest.raises(KeyError, match="unknown Zemax MCP tool"):
        get_tool_spec("zemax_eval")
    assert "eval" not in PRODUCTION_HANDLER_OPERATIONS
    assert get_tool_spec("zemax_evaluate_operand").capability_status == "production"
    assert "advanced" not in catalog_manifest()["categories"]


def test_checked_in_report_is_generated_from_source_and_checkable(tmp_path: Path) -> None:
    checked_in = ROOT / "tool-coverage.json"
    current, detail = check_capability_report(checked_in)
    assert current, detail

    generated = tmp_path / "coverage.json"
    write_capability_report(generated)
    assert json.loads(generated.read_text(encoding="utf-8")) == catalog_manifest()
    current, _ = check_capability_report(generated)
    assert current
    generated.write_text("{}\n", encoding="utf-8")
    current, detail = check_capability_report(generated)
    assert not current
    assert detail["reason"] == "stale"
