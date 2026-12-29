"""Safe diagnostics: only reviewed text or schema metadata can cross the wire.

Do not forward backend strings wholesale: some originate in CLR exceptions, paths,
user-supplied names, prescription data or native log messages.
"""

from __future__ import annotations

import re

from .errors import (
    BackendError,
    ConfigurationError,
    ConnectionError,
    DiscoveryError,
    LoaderError,
    SessionError,
    UnsupportedOperationError,
    WorkerError,
)


class GuidanceError(BackendError):
    """Only use with fixed, non-sensitive text from the server itself."""

    def __init__(self, operation: str, code: str, message: str, hint: str) -> None:
        super().__init__(operation, message)
        self.code = code
        self.hint = hint


# Strings from existing handlers. Exact matches, never arbitrary repr(), exception
# messages, file names or suggested commands from the native application.
_SAFE = frozenset(
    {
        "aperture value must be positive",
        "zrdFile must be a .ZRD basename",
        "invalid filter object",
        "expected a nonempty paired ZRD up to 256 MiB",
        "detector, paired ZRD or filter rejected",
        "save a non-project lens in a local directory first",
        "fixed local drive required",
        "set ZEMAX_MCP_WORKSPACE to an existing private local directory",
        "requires standard surfaces with fixed thicknesses and an upstream stop",
        "unexpected native PNG size or channels",
        "require 0 <= inner < outer radius",
        "irrelevant aperture parameters",
        "protected surface aperture",
        "unresolved or mismatched catalog glass",
        "requires distinct waves and final Y field",
        "invalid aperture type",
        "widths require a focal sequential mm model and valid selectors",
        "surface range is invalid",
        "invalid or uniform cross-section image",
        "expected 1..256 local entries and no additional files",
        "requires one configuration and up to 1000 TDE rows",
        "missing thermal pickups or temperature mismatch",
        "MTF requires method, frequency, frequencyUnit and directions",
        "missing bounds",
        "reversed bounds",
        "include reference and use -100 to 100 C",
        "duplicate temperature",
        "duplicate gap",
        "incompatible unit",
        "unsupported metric",
        "duplicate selector",
        "image only (-1); sampling 1..3",
        "frequency must be positive",
        "primary wavelength is out of range",
        "sampling must be 1..6",
        "at least one field is required",
        "at least one wavelength is required",
        "invalid wavelength",
        "invalid field",
        "invalid object number",
        "invalid wave number",
        "field must be one-based",
        "wavelength must be zero or one-based",
        "configuration must be one-based",
        "cycles must be one of 0, 1, 5, 10, or 50",
        "provide at least one positive frequency",
        "expected two increasing frequencies",
        "specify exactly one of surfaceNumber and objectNumber",
        "physical surface required",
        "invalid physical surface or image number",
        "Standard surface required",
        "only non-object, non-image surfaces may be removed",
        "invalid normalization or conflicting vignetting options",
        "provide fields or points, not both",
        "requires one configuration, mm, Real aiming, FloatByStop",
        "requires Real aiming, one axial field, stop S1 and a single lens S2-3",
        "expected a centered, uncoated biconvex N-BK7 singlet in air at infinity",
        "expected 32-64 pixels/axis, unsmoothed flux, 1-100000 source rays and a 5-30 degree cone",
        "cone must cover at least ten pixels across and fit entirely on detector",
        "expected exactly two objects",
        "requires an untilted SourcePoint (W, system spectrum) then ABSORB DetectorRectangle",
        "one unconfigured mm system with one visible wavelength required",
        "requires focal system in millimeters",
        "requires a non-project focal mm system",
        "requires focal mm lens with angle fields",
        "angle fields required",
        "focal system required",
        "requires cycles/mm",
        "requires image cycles/mm",
        "cycles/mm required",
        "disabled adjustment requires 20 C and 1 atm",
        "expected -100..100 C and 0..10 atm",
        "configuration-controlled lenses not supported",
        "requires an uncontrolled sequential system",
        "need at least two eligible variable-radius air/glass surfaces",
        "forward Standard surfaces only",
        "centered systems only",
        "reference must match lens temperature",
        "requires air image space and 2-32 surfaces",
        "ambiguous or inactive catalog",
        "fixed glass required",
        "source glass absent from catalog",
        "select transmissive element",
        "non-finite native value or input",
        "no valid center",
        "no cemented elements or glass gap overrides",
        "fixed thicknesses and radii required",
        "invalid curve axis",
        "invalid normalized coordinates or ring count",
        "missing, failed or vignetted real ray",
        "stale confirmation; preview again",
        "invalid gap override",
        "positive half widths required",
        "use 3..51 odd planes and sampling 1..3",
        "Huygens requires sampling 3 (128 x 128)",
        "unexpected wavelength",
        "vignetted chief ray",
        "failed pupil ray",
        "new ZTD must be beside the saved lens",
        "tolDataFile requires saveTolDataFile",
        "expected a trusted BMP basename",
        "expected an installed BMP; refresh the OpticStudio file list",
        "uniform simulation image; check field and pixel size",
        "expected one surface grid",
        "save a disposable .zos in a new subdirectory of the temporary folder first",
        "save the current lens before creating an archive",
        "lens projects require .zprj rather than .zar",
        "expected a nonempty local input file without links",
        "outputFolder must be new or empty",
        "use an existing parent without links or junctions",
        "expected an existing nonempty .zar archive",
        "one .zos and only its matching .zda are supported",
        "invalid criterion or sampling",
        "select at least two surfaces between object and image",
        "provide file_path or path",
        "system has no current file; provide file_path",
        "Premium or Enterprise required",
        "native tool unavailable or another tool is open",
        "non-project sequential lens required",
        "unexpected native curve count",
        "invalid map range",
        "unexpected RMS settings",
        "pupil zone readback failed",
        "ignored field",
        "non-project Sequential system required",
        "non-project NonSequential system required",
        "analysis returned no results",
        "choose a private folder outside OpticStudio and Zemax data",
        "requires axial and off-axis angular fields and two wavelengths",
    }
)

_GUIDES = {
    "lightning_trace": "Check zemax_nsc_summary and source/detector parameters;"
    " the source cone must fit entirely on the detector.",
    "generate_critical_rayset": "Check zemax_get_ray_aiming and"
    " zemax_get_pupil. Use Real aiming and FloatByStop on a copy.",
    "find_best_asphere": "Check zemax_get_variables and the spot merit"
    " function; include two variable radii in the selected range.",
    "get_extra_data": "Check zemax_lde_summary; XDAT is available on Data surfaces only.",
    "set_extra_data": "Check zemax_lde_summary; XDAT is available on Data surfaces only.",
    "thermal_study": "Check referenceC, glass thermal data, air gaps and the"
    " current environment using zemax_get_environment.",
    "set_environment": "Use adjustIndexToEnvironment=true for nonstandard temperature or pressure.",
    "set_surface_type": "Use a native name from zemax_list_surface_types, for"
    " example EvenAspheric.",
    "nsc_path_analysis": "Use the paired ZRD basename beside the saved lens and"
    " at most 10000 rays.",
    "nsc_geometric_mtf": "Use a Detector Rectangle and the paired .ZRD"
    " basename, not an absolute path.",
    "set_configuration_operand_value": "Read zemax_mce_summary; use the"
    " returned operand row and one-based configuration.",
    "restore_zprj": "Use a trusted local ZPRJ and a new outputFolder. Only a"
    " single ZOS and supported dependencies are accepted.",
    "make_thermal": "Use a saved, unchanged disposable .zos in a new subfolder"
    " under TEMP, not the working design.",
    "tilt_decenter_elements": "Use an unchanged disposable .zos in a TEMP"
    " subfolder and select a group after the stop.",
    "open_file": "Verify an accessible local .zos or .zmx and its dependencies."
    " Check the active file before retrying.",
    "save_file": "Check the destination, write permissions and current file."
    " Avoid overwriting existing work.",
    "nsc_polar_detector_data": "Use a Detector Polar object and a supported quantity, e.g. Power.",
    "nsc_polar_detector_pixel": "Check the Detector Polar index and use a"
    " supported quantity, e.g. Power.",
    "run_analysis": "Check the exact AnalysisIDM name and supported native result format.",
}


def explain(exc: BaseException, operation: str = "") -> tuple[str, str, str]:
    if isinstance(exc, GuidanceError):
        return exc.code, exc.message, exc.hint
    if isinstance(exc, DiscoveryError | LoaderError | ConfigurationError):
        return (
            "INSTALLATION",
            "ZOS-API setup failed.",
            "Check ZEMAX_MCP_INSTALL_DIR, both API assemblies and the Python/.NET runtime.",
        )
    if isinstance(exc, UnsupportedOperationError) and exc.operation == "run_analysis":
        return (
            "ANALYSIS",
            "Analysis is not on the generic allowlist.",
            ("Use an exact supported analysisType such as FftMtf or a dedicated wrapper."),
        )
    if isinstance(exc, UnsupportedOperationError):
        return (
            "API_FEATURE",
            "The requested API feature or mode is not supported.",
            "Check zemax_runtime_health and the documented tool limits.",
        )
    if isinstance(exc, NotImplementedError):
        return (
            "UNSUPPORTED",
            "This operation is not supported.",
            "Use an explicit operation from tools/list; arbitrary evaluation is disabled.",
        )
    msg = (
        exc.message
        if isinstance(exc, BackendError)
        else str(exc)
        if isinstance(exc, SessionError)
        else ""
    )
    if "recovery failed" in msg or "rollback failed" in msg or "original state changed" in msg:
        return (
            "RECOVERY",
            "Recovery or state verification failed.",
            "Stop edits; do not save over the source. Inspect the checkpoint and session.",
        )
    if isinstance(exc, ConnectionError):
        if msg == "no OpticStudio system is connected":
            return (
                "NO_SYSTEM",
                "No optical system is open.",
                "Open a disposable design using zemax_open_file or create a new system.",
            )
        if "license" in msg.lower():
            return (
                "LICENSE",
                "OpticStudio did not grant API access.",
                "Check edition, available seats and license status before connecting.",
            )
        return (
            "CONNECTION",
            "OpticStudio connection unavailable.",
            "Check zemax_status, mode, extension instance and licensing before reconnecting.",
        )
    if "multistart is running" in msg:
        return (
            "BUSY",
            "The multistart solver is active.",
            "Poll zemax_multistart_status and wait for completion.",
        )
    if "confirmTemporaryImage=true" in msg:
        return (
            "CONFIRMATION",
            "An owned standalone session and temporary Images write are required.",
            "Check ownership and obtain permission before setting confirmTemporaryImage=true.",
        )
    if "owned standalone" in msg:
        return (
            "OWNERSHIP",
            "This operation requires an owned standalone session.",
            "Use a separate standalone session with a disposable copy; do not"
            " edit the borrowed GUI.",
        )
    if isinstance(exc, SessionError | WorkerError):
        return (
            "SESSION",
            "Session or worker not ready.",
            "Check zemax_status and the requested mode and instanceId.",
        )
    if (
        isinstance(exc, TimeoutError)
        or "timed out" in msg
        or "still running" in msg
        or "did not stop" in msg
    ):
        return (
            "TIMEOUT",
            "Completion was not confirmed.",
            "Check session and outputs before retrying. Native work may still be running.",
        )
    if msg.startswith("install the images extra"):
        return (
            "DEPENDENCY",
            "Pillow is unavailable.",
            "Verify PIL.Image in the server Python environment and sync the locked dependencies.",
        )
    if msg.startswith("set ZEMAX_MCP_ALLOW_DESTRUCTIVE"):
        return (
            "POLICY",
            "Destructive Design Lockdown is disabled.",
            "Keep the original intact; use non-destructive inspection instead.",
        )
    if (
        "confirm" in msg and ("required" in msg or "requires" in msg or "stale" in msg)
    ) or msg == "trusted=true required for project restore":
        return (
            "CONFIRMATION",
            "The required confirmation is missing or expired.",
            "Review the operation and any preview before seeking explicit authorization.",
        )
    if msg in {
        "sequential system required",
        "non-sequential system required",
        "current system is not in pure non-sequential mode",
    }:
        return (
            "SYSTEM_MODE",
            msg,
            "Check zemax_info and open a suitable model rather than converting the current one.",
        )
    if msg in {
        "requires an existing saved, unmodified project",
        "requires a saved, unmodified project",
    }:
        return (
            "PROJECT_REQUIRED",
            "A saved, unchanged OpticStudio project is required.",
            "Open the .zos inside a project directory. A standalone lens is not a project.",
        )
    if isinstance(exc, FileExistsError) or "already exists" in msg:
        return (
            "OUTPUT_EXISTS",
            "Destination already exists.",
            "Choose a new output name; do not replace the existing file.",
        )
    if (
        isinstance(exc, OSError)
        or isinstance(exc.__cause__, OSError)
        or msg.startswith("provide an absolute")
    ):
        return (
            "FILE_IO",
            "File operation rejected.",
            "Check the absolute local path, extension, existing parent directory and permissions.",
        )
    if re.fullmatch(
        r"(?:surface|object|row|configuration|pickup configuration) -?[0-9]{1,9} is"
        r" out of range [01][.][.][0-9]{1,9}",
        msg,
    ):
        return (
            "INDEX",
            msg,
            "Read the current editor summary and use an index within the displayed range.",
        )
    hint = _GUIDES.get(
        operation, "Check the tool schema, zemax_info and zemax_get_system before retrying."
    )
    if msg.startswith("Value error, ") and msg[13:] in _SAFE:
        return "INVALID_ARGUMENT", msg[13:], hint
    if re.fullmatch(
        r"ray [0-9]{1,5} (?:must contain exactly .Hx, Hy, Px, Py.|has normalized"
        r" coordinates outside .-1, 1.)",
        msg,
    ):
        return (
            "INVALID_ARGUMENT",
            "Invalid normalized ray.",
            "Supply arrays [Hx, Hy, Px, Py] in [-1, 1].",
        )
    if msg in _SAFE or re.fullmatch(
        r"surface [0-9]{1,6} is not (?:a Data|an EvenAspheric) surface", msg
    ):
        return "PRECONDITION", msg, hint
    if msg.startswith("unknown operand type"):
        return (
            "OPERAND",
            "Unknown operand type.",
            "Use zemax_search_operands to check the installed operand names.",
        )
    if msg.startswith("unknown enum value"):
        return "ENUM", "Invalid OpticStudio enumeration.", hint
    if isinstance(exc, BackendError):
        return "BACKEND", "The optical backend rejected the operation.", hint
    return (
        "INTERNAL",
        "Unhandled server error.",
        "Check the server version and state. Reproduce on a disposable model before retrying.",
    )


def summary(exc: Exception) -> str:
    code, reason, hint = explain(exc)
    return f"[{code}] {reason} Next: {hint}"
