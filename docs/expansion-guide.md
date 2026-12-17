# Batches 6–11 — Windows v0.3.0

40 new tools join the 153-tool Batch 5 catalog. All 40 have individual measurements on OpticStudio 2025 R1.01 (250115), standalone MCP stdio. Use `zemax_connect` with `{"mode":"standalone"}`. The examples below assume suitable disposable designs, not a blank startup system. They do not imply extension-mode certification. Numeric arguments use the current design's lens units unless specified. The [manifest](../tool-coverage.json) gives the complete argument schemas. The previous [Batch 5 guide](camera-diagnostics.md) still applies.

## 6. Image quality — [measurements](live-inventory/batch6.json)

These analyses use temporary optical copies. Use focal mm systems and a single configured wavelength (one-based, default 1). Use angle fields for field scans, cycles/mm for MTF and English reports for Zernike data. Do not interpret interpolated display samples as independent pupil or field calculations.

| Tool | Example input | Verified scope |
|---|---|---|
| `zemax_mtf_map` | `{"frequency":20,"width":10,"height":6,"wavelength":2}` | FFT average modulation, 7 columns × 5 rows, field 1 center, widths in degrees. Null invalid pixels and validity mask. |
| `zemax_huygens_mtf_vs_field` | `{"frequency1":10,"frequency2":20,"wavelength":2}` | Two increasing frequencies, positive Y, relative field, 128 sampling. |
| `zemax_rms_vs_field` | `{"wavelength":2}` | Centroid RMS spot radius in µm, positive Y, 3-ring Gaussian quadrature. |
| `zemax_rms_vs_focus` | `{"minimumFocus":-0.1,"maximumFocus":0.1}` | RMS spot radius per field in µm; focus bounds in mm, no refocus. |
| `zemax_zernike_coefficients` | `{"field":1,"wavelength":2}` | Standard terms 1–37 and RMS fit error in waves, 64 pupil sampling. |
| `zemax_zernike_vs_field` | `{"term":4,"wavelength":2}` | One selected Standard term from a matched 37-term fit, not Fringe/Annular. |
| `zemax_psf_cross_section` | `{"field":1,"wavelength":2}` | Normalized FFT X section on center row; position in µm. |
| `zemax_line_edge_spread` | `{"field":1,"wavelength":2,"spread":"edge"}` | Incoherent FFT `line` or `edge`, X line versus Y position. |

## 7. Surface geometry and environment — [measurements](live-inventory/batch7.json)

Use physical Standard surfaces. For example, `zemax_get_sag` accepts `{"surfaceNumber":1,"points":[[0,0],[2.5,0]]}`. Native success does not test aperture clipping or valid sphere domain. `zemax_surface_map` accepts `surfaceNumber` and `mapType` = `sag`, `xSlope` or `tangentialCurvature` (33×33, mm system, no reference removal).

- `zemax_get_surface_aperture` / `zemax_set_surface_aperture`: `surfaceNumber`, `apertureType` (`None`, `CircularAperture`, `RectangularAperture`), radii or X/Y half-widths and decenter. Not the system aperture. The setter replaces the aperture.
- `zemax_get_surface_tilt_decenter` / `zemax_set_surface_tilt_decenter`: read both coordinate orders and returns. Set explicit values such as `beforeDecenterX` and `afterTiltY` in lens units and degrees, not a coordinate-break insertion. Protected pickups and returns are not overwritten.
- `zemax_get_environment` / `zemax_set_environment`: supply all three settings, e.g. `{"temperatureC":35,"pressureAtm":0,"adjustIndexToEnvironment":true}`. Zero pressure is valid. On this build disabling index adjustment resets native defaults. Writes require owned, uncontrolled systems. Record the original values before edits.

## 8. Tolerances — [measurements](live-inventory/batch8.json)

Use a saved, disposable sequential lens. `zemax_add_tolerance_operand` accepts `operandType:"TTHI"`, `param1`, `param2`, `minimum`, `maximum` and optional `insertAt`. `zemax_set_tolerance_operand` and `zemax_remove_tolerance_operand` require a one-based `row` and `expectedType:"TTHI"`. Removal of the final row is refused. This is **not** a general TDE editor.

`zemax_save_tolerance_file` saves new `.tol` inputs and checks reload on a scratch system. `zemax_load_tolerance_file` replaces the editor only with a trusted native Unicode `.tol`, new `backupPath` and `confirmReplace:true`. Use absolute paths. `zemax_quick_sensitivity` ranks RMS spot sensitivity with native paraxial focus compensation; this is not a production yield estimate or a change of ray aiming.

For run results, call `zemax_run_tolerancing` with e.g. `{"monteCarloRuns":2,"saveTolDataFile":true,"saveReport":true,"criterion":"RMSSpotRadius","criterionSampling":3}`. `tolDataFile` optionally specifies a new absolute `.ztd` beside the saved lens. The verified paths are RMS spot at sampling 3 and RMS wavefront at sampling 2. Pass the returned `tol_data_file` as `filePath` to `zemax_read_tolerance_data`. Reader scope: English mm data, a single criterion and one DLS thickness compensator, up to 100 trials. Two-trial checks prove report consistency, not manufacturing yield.

## 9. Catalogs, coatings and transformations — [measurements](live-inventory/batch9.json)

`zemax_search_lens_catalogs` filters stock lenses by `vendor`, `minEfl`, `maxEfl`, `minEpd`, `maxEpd` in mm. It does not insert or load a lens. `zemax_get_surface_coating` reads available layers on a surface, and `zemax_set_surface_coating` uses a local `coating` name or an empty string for bare. `zemax_coating_response` takes `surfaceNumber` and a one-based `wavelength`, and returns inward S/P reflection and transmission over 0–60°. Other response families are not advertised.

`zemax_make_thermal` takes `minTemperature`, `maxTemperature`, and `configurations`. `zemax_tilt_decenter_elements` takes `firstSurface`, `lastSurface`, `tiltY` and optional `decenterX`, `pivotZ`. These tools change configuration or surface numbering. Both require `confirmDisposable:true`, an owned standalone system, and a saved clean non-project `.zos` in a fresh subdirectory of the system temporary folder. Start with one configuration and an empty MCE. Save accepted results separately; do not reuse stale surface indices.

## 10. Non-sequential — [measurements](live-inventory/batch10.json)

`zemax_nsc_list_object_types` lists installed names, not placement guarantees. `zemax_nsc_single_ray_trace` uses global XYZ and unit LMN, without splitting or scattering. `zemax_nsc_get_face_properties` uses one-based `objectNumber` and zero-based `faceNumber`; `zemax_nsc_set_face_properties` sets `coating` on a writable custom face. Scatter count is not exposed.

`zemax_nsc_geometric_mtf` requires `objectNumber`, `maximumFrequency` in cycles/mm and a paired `zrdFile` basename beside the saved mm lens. Use a Detector Rectangle. `zemax_nsc_ray_trace` was checked with `UncompressedFullData`, `CompressedBasicData` and `CompressedFullData`. Filtered `zemax_nsc_detector_viewer` requires an explicit paired file. `O1` selects rays originating at object 1, `H2` rays hitting object 2. Matching the file to the optical configuration remains the caller's responsibility. Verification included coherent quantities, RGB extraction and `zemax_nsc_set_source_spectrum` with nested `BlackBodySpectrum` settings.

### Premium follow-up — [independent path measurements](live-inventory/premium.json)

`zemax_nsc_path_analysis` takes `{"zrdFile":"paths.ZRD"}` after an NSC trace with `saveZrd:true`. Use a saved non-project system and a matching ZRD basename beside the lens. Premium or Enterprise is required; only Premium was verified. This standalone tool uses a copy, disables filter generation, and returns native branch counts, `[object, face]` sequences and flux. Do not assume the first path corresponds to object 1. The verified case uses CompressedFullData without splitting. Limits: 256 MiB, 10,000 rays, 256 paths, 64 object/face pairs per path. Only fully categorized results with matching branch and flux totals are accepted. The empty-bucket exception is recognized in English on build 250115. Replay with `uv run pytest -m live_zemax tests/test_live_inventory.py -k premium` after enabling the live environment variable.

## 11. Exchange — [measurements](live-inventory/batch11.json)

Use an owned standalone system and new absolute local destinations in caller-owned folders. `zemax_export_layout` exports an 800 × 480 sequential cross-section `.png` with the `images` extra installed. `zemax_export_cad` exports STEP solids without rays using `filePath`, `firstSurface`, `lastSurface`. Verify downloaded files before sharing; geometry can be proprietary.

`zemax_create_zprj` requires an existing saved, unmodified sequential project, not a conventional lens. `zemax_restore_zprj` requires an existing trusted `filePath`, `trusted:true`, and a new isolated `outputFolder`. Only one `.zos`, optional matching `.zda` and flat, project-local AGF/coating/ABg dependencies are accepted. No additional files. The original lens stays active. Use `zemax_open_file` explicitly if you want to switch to the restored lens. This is not a sandbox for untrusted archives.

## Existing tools — [measurements](live-inventory/extensions.json)

- `zemax_batch_ray_trace`: default `normalized` uses Hx,Hy,Px,Py. `polarized` uses the same coordinates; `direct` and `directPolarized` require `startSurface` and XYZLMN with a unit direction. New modes use Real rays. `jones` = normalized X/Y amplitudes and two phases in degrees; polarized results include real and imaginary field components. Normalized polarized data has no native vignette column.
- `zemax_rms_spot` now evaluates normalized field coordinates directly via RSCE or RSCH without replacing field 1. `field` is null because no configured field index is required. Rectangular sampling remains unsupported.
- `zemax_set_fields`: `normalization` (`Radial` or `Rectangular`), per-row `vdx`, `vdy`, `vcx`, `vcy`, `van`, or explicit `vignetting` action (`compute`/`clear`). `equalAreaCount` with `maximumField` generates angle rows instead of explicit inputs. Read the actual order and vignetting via `zemax_get_system`.
- `zemax_set_wavelengths`: use explicit rows, `{"preset":"FdC_Visible"}` or `{"gaussianQuadrature":{"minimum":0.48,"maximum":0.66,"steps":4}}`. Even orders 2–12; limits in µm. Generated sets select their own primary.
- `zemax_get_glasses` with `{"catalogs":"SCHOTT","nativeMaterial":"N-BK7"}` selects read-only native Nd/Vd and internal transmission instead of the AGF list. Never edits a catalog.
- `zemax_info` and `zemax://catalog/capabilities` report the connected edition without a license identifier. Verified modes describe recorded scenarios, not guarantees for other installations.

## Native Image Simulation

Use `zemax_image_simulation` with a saved or unsaved non-project, sequential focal system in millimeters using angle fields. Connect in standalone mode and install the `images` extra. The source must be a trusted RGB BMP already installed in Zemax Images (basename only, up to 2048 pixels per side and 16 MiB). The default is `RGB_CIRCLES.BMP`. Example for the 28-degree Double Gauss sample with an existing, caller-owned output folder:

```json
{
  "inputFile": "RGB_CIRCLES.BMP",
  "filePath": "C:\Optics\Output\simulation.png",
  "confirmTemporaryImage": true,
  "fieldHeight": 20.0,
  "pixelSize": 0.4,
  "xPixels": 120,
  "yPixels": 100
}
```

`fieldHeight` is the full source height in degrees (0, 90]. `pixelSize` is square sensor pitch in mm (0.0001–10). Each dimension is 16–1024 pixels. The example is a coarse test fixture, not a recommended sampling for real sensors. Set the pitch and pixel counts to cover your image. The tool uses field 1, configured wavelengths 1–3, chief-ray reference, 5×5 diffraction-requested PSFs and 32×32 pupil/image sampling. No additional rotation, flipping, polarization, fixed aperture adjustment or relative illumination. It does not change ray aiming. Native fallback to geometric PSFs is possible; settings readback does not guarantee optical convergence.

`confirmTemporaryImage:true` authorizes a temporary PNG in the shared Images folder for that call. The server reserves a unique filename, runs on an optical copy, checks file identity, verifies the decoded image and removes its temporary file before publishing. Do not use this mode for sensitive targets if that folder is shared or synced. On process interruption a temporary file may remain. Existing destinations, links, filenames with paths for the source, uniform or unreadable images, and final destinations under Images are rejected. The returned data includes the destination, dimensions, byte count, RGB ranges, pitch, wavelengths and cleanup status. No source bitmap or simulated output is included in the package.

[Premium measurements](live-inventory/simulation.json) compare pixel orientation and physical scale at two resolutions. To run this additional test, explicitly enable both permissions:

```powershell
$env:ZEMAX_MCP_LIVE = '1'
$env:ZEMAX_MCP_TEMP_IMAGE = '1'
try { uv run pytest -m live_zemax tests/test_live_inventory.py -k simulation }
finally { Remove-Item Env:ZEMAX_MCP_TEMP_IMAGE, Env:ZEMAX_MCP_LIVE }
```

## Replay

The original plan and crosswalk remain the planning baseline; the generated manifest is the current product inventory.

```powershell
uv sync --frozen --all-extras --dev
$env:ZEMAX_MCP_LIVE = '1'
uv run pytest -m live_zemax tests/test_live_inventory.py -k 'batch6 or batch7 or batch8 or batch9 or batch10 or batch11 or extensions'
Remove-Item Env:ZEMAX_MCP_LIVE
```

Use a new `ZEMAX_INVENTORY_EVIDENCE` directory under `live-output` to retain a replay. Tests launch licensed sessions serially and use disposable fixtures. They never publish to GitHub.
