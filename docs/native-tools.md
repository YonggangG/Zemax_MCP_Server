# Eight native API wrappers — v0.3.0

Seven operations execute on isolated optical copies. The eighth is a **read-only project conversion preflight**, not a converter. Verified with OpticStudio 2025 R1.01 Premium (250115), Python 3.11.3, Windows x64 and MCP stdio. The previous 193 definitions remain intact. These tools require an owned standalone connection (`zemax_connect` with `{"mode":"standalone"}`); no live GUI edits.

## Sequential design tools

The following four tools preview a change **without applying it to the active design**. Add an optional `filePath` to save the result as a new absolute local `.zos` in an existing private directory. The server checks the result on a scratch copy, saves it in staging, reopens a copy without its `.ZDA`, repeats the checks, then publishes only the `.zos`. Rejected trials are discarded. An existing destination or matching `.ZDA` is refused. To inspect a result later, explicitly open it after protecting any unsaved work. These files are not archives: use trusted, self-contained designs with available dependencies.

Use non-project, sequential, focal mm lenses with angle fields, one configuration and no active MCE control. At most 128 LDE rows, 32 fields and 24 wavelengths. Native synchronous calls block; asynchronous searches have a 60-second wait, not a guarantee of cancellation. A failed connection is not a completed run.

| Native entry → MCP name | Example arguments | Behavior and limits |
|---|---|---|
| `OpenQuickAdjust` → `zemax_quick_adjust` | `{"surfaceNumber":2,"parameter":"Thickness"}` | Fixed Standard cell. `Thickness` or `Radius`, radial spot at the image. Reports the original and adjusted values plus a separate primary-wavelength on-axis, 4-ring centroid RMS in mm. This diagnostic need not represent the full optimization objective. |
| `OpenFindBestAsphere` → `zemax_find_best_asphere` | `{"firstSurface":1,"lastSurface":2,"asphereType":"Conic"}` | Select 2–16 surfaces with at least two eligible spherical Standard air/glass boundaries, variable radii and fixed zero conics. Use an appropriate spot merit, e.g. the native RMS spot wizard. Only a bounded set of spot, boundary and first-order operands is accepted. `Conic` and `Polynomial_4thOrder` tested. All current optimization variables may be reoptimized on the copy. Invalid winners, no improvement, or inconsistent recalculated merit fail the call. |
| `OpenConvertAsphereTypes` → `zemax_convert_asphere_types` | `{"surfaceNumber":1,"asphereType":"ExtendedAsphere","filePath":"C:\\Optics\\Trial\\extended.zos"}` | Even Asphere ↔ Extended Asphere only. Reverse target `EvenAsphere`. Fixed finite radius and conic, eight requested terms, no second-order fit. Checks 65 radial sag samples from axis to the original semi-diameter and primary on-axis RMS within 1 nm. This does not guarantee equivalence everywhere, matching solve definitions or identical off-axis performance. |
| `OpenRayAimingWizard` → `zemax_ray_aiming_wizard` | `{}` | Returns original settings, applied recommendation on the copy and changed keys. If `filePath` is provided, the new file contains the recommendation. Never changes aiming on the active system. |

**Interpreting the search:** The test singlet has one field and wavelength and is deliberately unconstrained. A very low merit or a nearly planar reoptimized surface is not proof of a manufacturable design. Before accepting results, check EFL, field performance, clearance, thickness, tolerances and fabrication constraints. [Sequential evidence](live-inventory/native_design.json)

## Ray sets and non-sequential operations

- `OpenCriticalRaysetGenerator` → `zemax_generate_critical_rayset` — `{"filePath":"C:\\Optics\\Trial\\chief-marginal.crs"}`. Premium/Enterprise, one configuration, sequential mm, Real aiming, **FloatByStop** and distinct wavelengths. Up to 1024 field/wavelength pairs. Chief plus four marginals for every pair. Requires a private output directory outside the installation and Zemax data trees. Missing or vignetted rays may cause rejection. Native UTF-16 output is checked for complete bundles, directions and wavelength coverage. [Evidence](live-inventory/native_files.json)
- `OpenLightningTrace` → `zemax_lightning_trace` — `{"sampling":16}` or `{"sampling":64}`. Both ray and edge sampling use the requested multiplier. Approximate **incoherent** flux, not a general substitute for NSC tracing. One untilted `SourcePoint` followed by an absorbing `DetectorRectangle`, watts, 32–64 pixels per axis, 5–30° fully captured cone at least ten pixels across. The copied detector is cleared first. Returns the grid, power and centroid; the original detector is not cleared.
- `OpenConvertToNSCGroup` → `zemax_convert_to_nsc_group` — `{"filePath":"C:\\Optics\\Trial\\mixed.zos"}`. New mixed sequential lens, not whole-system NSC conversion. Only a centered, uncoated biconvex N-BK7 singlet at S2–3 behind a plane stop at S1, object at infinity, one axial field and Real aiming. Checks the embedded Standard Lens, prescription and five real-ray intercepts and directions, including after reopening. Arbitrary group ranges and compound optics are **not supported**.

Both NSC operations require non-project mm systems with a single visible wavelength (0.4–0.7 µm) and one uncontrolled configuration. [NSC evidence](live-inventory/native_nsc.json)

## Project dependency preflight

`OpenProjectToFileConverter` → `zemax_project_conversion_preflight` — `{}`. On a saved, unmodified sequential project, the tool opens the converter on a copy and reads the file inventory. It returns counts by folder, dependency count, potential shared-name conflicts, unchecked dependencies and `conversion_performed:false`. It does not call `Run`, relocate a file or write shared data. Even the generated all-air test project listed glass, coating and ABg dependencies; no per-dependency private destination was available. A no-overwrite flag would still permit new shared files. Zero conflicts would not establish isolation. [Evidence](live-inventory/native_files.json)

## Reproduce the live checks

With a compatible license, in the project root:

```powershell
uv sync --frozen --all-extras --dev
$env:ZEMAX_MCP_LIVE = '1'
try { uv run pytest -m live_zemax tests/test_live_inventory.py -k 'native_design or native_files or native_nsc' }
finally { Remove-Item Env:ZEMAX_MCP_LIVE }
```

Select a new empty `ZEMAX_INVENTORY_EVIDENCE` directory to retain sanitized measurements. The `native_files` group includes the Premium rayset check. Runs use disposable lenses, keep the original active and disconnect each session. Do not include generated CRS, project dependencies or optical designs in distribution archives.
