# Zemax MCP v0.6.1+os26 — tool reference for optical engineers

**235 names · 235 executable tools · 12 categories · Windows x64**

[Local Enterprise release notes](os26.md) · [Local manifest](../tool-coverage.json). The following upstream links describe the baseline only.
[Installation and upgrade](https://github.com/YonggangG/Zemax_MCP_Server/blob/v0.5.0/docs/releases/v0.5.0.md) · [Machine-readable contracts](https://github.com/YonggangG/Zemax_MCP_Server/blob/v0.5.0/tool-coverage.json) · [Live measurements](https://github.com/YonggangG/Zemax_MCP_Server/blob/v0.5.0/live-test-report.md)

Use the tool name as the MCP `name` and the JSON block below its entry as **arguments**, not as a command to paste into PowerShell. In a chat client, you can instead describe the optical question and name the tool. The examples are independent; they are not a script to run from top to bottom.

## Find a tool

| Section | Entries |
| --- | ---: |
| [Sessions and files](#sessions-and-files) | 19 |
| [System settings](#system-settings) | 26 |
| [Sequential optics and surfaces](#sequential-optics-and-surfaces) | 29 |
| [Extra data](#extra-data) | 2 |
| [Configurations](#configurations) | 11 |
| [Glasses and stock lenses](#glasses-and-stock-lenses) | 9 |
| [Rays and optical performance](#rays-and-optical-performance) | 29 |
| [Imaging and exchange](#imaging-and-exchange) | 20 |
| [Merit functions and operands](#merit-functions-and-operands) | 12 |
| [Optimization](#optimization) | 14 |
| [Tolerancing](#tolerancing) | 12 |
| [Non-sequential optics](#non-sequential-optics) | 31 |
| [2026 Enterprise additions](#2026-enterprise-additions) | 10 |

[Practical workflows](#practical-workflows) · [Native API coverage and future work](#native-api-coverage-and-future-work)

## Reading a tool entry

- **Session:** use a trusted local stdio client. Connect first; `standalone` owns an application and consumes a license seat. `extension` borrows a GUI instance. An edit there may change someone’s open design. A connection does not guarantee that a system is loaded. Do not attach, discard, close or save GUI work without authorization.
- **Effects:** assume an edit, wizard, optimizer, conversion or file load changes the active system unless the entry explicitly says it works on a copy. Some native analyses can mark the system as needing a save. Never rely on disconnect as undo. A timeout does not prove the native operation stopped. Check status and output files before retrying.
- **Arguments:** names are case-sensitive. Required means required by the advertised schema; the application can impose additional requirements such as exactly one selector or a pre-existing file. Defaults shown are declared schema defaults. An omitted option is not the same as an explicit zero. Example objects are checked against the schemas, not a promise that they will run on any lens.
- **Coordinates:** the Lens Data Editor (LDE) uses 0 for the object and starts physical surfaces at 1. Only use negative or zero image selectors where documented. NSC objects, configured fields, wavelengths and editor rows normally start at 1. Normalized field `hx,hy` is not a field row or angle. `px,py` is normalized pupil position; `(0,0)` denotes the pupil center. Do not confuse normalized coordinates with direct-ray direction cosines.
- **Units:** read system units first. Wavelength values are in µm, not nm. A wavelength number selects a row; zero can select the primary wavelength or a polychromatic calculation depending on the tool. In a millimeter system multiply a radius in lens units by 1,000 for µm. A planar LDE radius can be reported as `1e20` rather than JSON infinity. Confirm the MTF frequency units and field normalization before comparing plots.
- **Files:** replace `C:\Optics\Trial` with a private, existing local directory. Use trusted input copies, new output names and matching sidecars or dependencies where needed. Ordinary saves can overwrite files. Use an empty destination for restoration and a new subfolder of the system temporary directory where required. A standalone `.zos` need not contain every dependency. Never share lens data, license details or raw workstation logs in an issue.
- **Evidence:** the ten new scenarios use 2026 R1.04, build 260814; earlier records use 2025 R1.01, build 250115. They do not certify all parameter combinations, languages, editions or GUI modes. Several numerical reports require English headings. Select a dedicated wrapper rather than assuming any native analysis identifier works. The technical limits below apply even when a client shows more permissive parameter descriptions.

## Practical workflows

### Inspect the session before doing optical work

In a fresh server session ask: “Connect in standalone mode, report the edition and active system, and stop before loading or saving a file.” The corresponding MCP `tools/call` parameters for the first call look like this:

```json
{"name":"zemax_connect","arguments":{"mode":"standalone"}}
```

Check `zemax_info` and `zemax_status`. If a client reports an error, inspect the error text before reading any numeric results. The Python MCP client can call `await client.call_tool("zemax_info", {})` on an initialized client. This server returns JSON text in `reply.content[0].text`; check `reply.is_error` before parsing. Discovery uses `tools/list`; `zemax://catalog/capabilities`, `zemax://catalog/manifest` and `zemax://session/status` are resources, not tool calls. The prompts `zemax_analyze_system`, `zemax_optimize_system` and `zemax_build_nsc_system` are workflow templates, not extra tools.

### Compare focus without moving the original image plane

Use a disposable copy of a focal millimeter camera with angle fields and at least two fields and two wavelengths. Confirm Real aiming for this comparison; if the model uses another setting, decide whether to change **the copy** before comparing results.

| Order | Tool and arguments | What to check |
| --- | --- | --- |
| 1 | `zemax_open_file` `{"filePath":"C:\\Optics\\Trial\\camera-copy.zos"}` | Open the prepared copy only after protecting unsaved work. |
| 2 | `zemax_get_system` `{}` and `zemax_get_ray_aiming` `{}` | Verify row 2 in both tables, field definition, units and aiming. |
| 3 | `zemax_get_first_order_data` `{}` and `zemax_get_pupil` `{}` | Confirm the expected focal length and working f-number. |
| 4 | `zemax_through_focus_mtf` `{"method":"fft","frequency":50,"deltaFocus":0.05,"numberOfSteps":11,"sampling":3,"field":2,"wavelength":2}` | Compare tangential and sagittal peaks over ±50 µm. Peaks at the boundary call for a wider sweep. |
| 5 | `zemax_fft_mtf` `{"frequency":50,"wavelength":2,"sampling":3}` | Compare field 2 at 50 cycles/mm with the zero-shift result. Interpolation and sampling can cause small differences. |

For a sensor with 5 µm pitch, Nyquist is `1/(2 × 0.005 mm) = 100 cycles/mm`; this example therefore checks half Nyquist. Optical MTF alone does not include the pixel aperture, sampling, demosaicing or processing. Do not choose a focus solely from the best on-axis value.

### Decide whether an asphere is worth adding

On a disposable singlet use `zemax_get_surface_solves` to confirm candidate radii are variable and conics fixed at zero. Inspect `zemax_get_merit_function` for supported spot and boundary terms. Compare `zemax_merit_value` with `zemax_find_best_asphere` using `{"firstSurface":1,"lastSurface":2,"asphereType":"Conic"}`. Omitting `filePath` makes this a preview. The tool can reoptimize all existing variables, so a lower merit does not isolate the benefit of a conic. Compare against a reoptimized spherical baseline with the same constraints. Check EFL, edge thickness, sag, slopes, field performance and manufacturability before keeping a candidate.

### Account for NSC power

On a saved non-project NSC copy, inspect `zemax_nsc_summary`, then the source ray count and power with `zemax_nsc_get_object`. Save detector data first if needed. Run `zemax_nsc_ray_trace` with `{"split":false,"scatter":false,"clearDetectors":true,"saveZrd":true,"zrdFile":"trial.ZRD"}`. Read `zemax_nsc_detector_data` for the actual detector number and `quantity:"incoherentFlux"`. Compare captured power with emitted power in the configured source units; do not sum irradiance samples as watts without multiplying by pixel area. Use `zemax_zrd_summary` to check scan limits and `zemax_nsc_path_analysis` on the same database where supported. A bounded subset of segments is not a total-power measurement.

### Separate tolerance inputs from tolerance results

Inspect `zemax_tde_summary` before making changes. Keep a `.tol` backup of the inputs with `zemax_save_tolerance_file`. Use `zemax_quick_sensitivity` to rank drivers, then `zemax_run_tolerancing` with `{"monteCarloRuns":20,"criterion":"RMSSpotRadius","criterionSampling":3,"saveReport":true,"saveTolDataFile":true,"timeoutSeconds":120}` on a saved compatible lens. Supply the retained `.ztd` to `zemax_read_tolerance_data`, not the `.tol`. Record the compensator, units and criterion with any yield estimate. Twenty trials are a workflow check, not a precise production yield estimate.

When finished, save anything you intend to keep to a new location. Use `zemax_disconnect` with `{"save":false}` only when it is safe to discard the owned session's unsaved changes.

## Sessions and files

[close_file](#zemax_close_file) · [connect](#zemax_connect) · [create_zar](#zemax_create_zar) · [create_zprj](#zemax_create_zprj) · [disconnect](#zemax_disconnect) · [info](#zemax_info) · [new_system](#zemax_new_system) · [open_file](#zemax_open_file) · [project_conversion_preflight](#zemax_project_conversion_preflight) · [redact_license](#zemax_redact_license) · [restart](#zemax_restart) · [restore_zar](#zemax_restore_zar) · [restore_zprj](#zemax_restore_zprj) · [save_file](#zemax_save_file) · [status](#zemax_status)

[snapshot](#zemax_snapshot) · [diff](#zemax_diff) · [restore](#zemax_restore) · [snapshot_cleanup](#zemax_snapshot_cleanup)

### zemax_snapshot

**Standalone, limited live scenarios.** Save a private lens-only checkpoint from a scratch system, reload it and compare optical state. Requires owned standalone, existing private absolute ZEMAX_MCP_WORKSPACE and supported non-project lens. Returns snapshotId, SHA-256, engine, dependencies and UTC timestamp. No shared files bundled.

| Argument | Meaning |
| --- | --- |
| `label` | Optional text, at most 80 characters |
| `parentId` | Optional existing checkpoint ID |

```json
{"label": "baseline"}
```

### zemax_diff

**Standalone, limited live scenarios.** Compare recorded editor state without loading either file. Positions are zero-based; ambiguous rows and truncation flagged. Non-numeric values hashed. No performance comparison. Use the 64-character ID returned by snapshot, not a filename.

| Argument | Meaning |
| --- | --- |
| `leftId` | Required snapshot ID |
| `rightId` | Optional second ID; otherwise current |
| `absTolerance` | Absolute, default 1e-9 |
| `relTolerance` | Relative, default 1e-10 |

```json
{"leftId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
```

### zemax_restore

**Standalone, limited live scenarios.** Preview by default. Only after explicit approval, repeat with apply true and the single-use confirmation within five minutes. Saves a recovery checkpoint first. Loads a new working file, not the immutable checkpoint. Standalone Standard sequential only. Preserve recovery ID if rollback fails; disconnect without saving.

| Argument | Meaning |
| --- | --- |
| `snapshotId` | Required ID |
| `apply` | Boolean, false by default |
| `confirmation` | Preview token, apply only |

```json
{"snapshotId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
```

### zemax_snapshot_cleanup

**Standalone, limited live scenarios.** List IDs with empty arguments. Select one for preview. Only after approval repeat with apply true and its confirmation to permanently remove that checkpoint. Working files are not removed. Limit 32 checkpoints, 64 MiB each.

| Argument | Meaning |
| --- | --- |
| `snapshotId` | Optional ID for preview |
| `apply` | Boolean, false by default |
| `confirmation` | Single-use preview token |

```json
{}
```

### zemax_close_file

**Session.** Close the current optical system while retaining the application connection.

Choose save explicitly: false discards unsaved lens edits, while true asks OpticStudio to save on close. Save an untitled design to a new path first if you need to keep it. The application stays connected but the system handle is cleared; open a file or create a system before the next optical operation.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `save` | boolean | **Required** | Save the current system if needed before closing |

**Example arguments**

```json
{"save": false}
```

### zemax_connect

**Session.** Connect to OpticStudio in standalone or interactive-extension mode.

Use standalone for an application owned by the session, or extension with the instance ID of an active Interactive Extension to work in the user's GUI. Connection requires a valid ZOS-API license and a primary optical system. Check ownership in the result; repeating the same connection returns status, but changing mode or instance requires disconnecting first.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `instanceId` | integer | Optional · `0` | Interactive Extension instance ID |
| `mode` | string | Optional · `"standalone"` | Connection mode; `standalone`, `extension` |

**Example arguments**

```json
{"mode": "standalone"}
```

### zemax_create_zar

**Export.** Archive the saved, unmodified non-project lens as a new OpticStudio .zar file.

Save all changes to a non-project lens first; use `zemax_create_zprj` for a project directory. Choose an unused .zar name in an existing folder without links or junctions. The result gives the archive path, byte count and compression setting after a nonempty file is verified. The timeout applies only to asynchronous native tools; synchronous creation blocks.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | New absolute .zar path in an existing folder; no overwrite |
| `timeoutSeconds` | number | Optional · `60` | Async tools only: wait (0, 300] seconds; sync calls block |
| `useDataCompression` | boolean | Optional · `true` | Use OpticStudio archive compression |

**Example arguments**

```json
{
  "filePath": "C:\\Optics\\Trial\\BenchArchive.zar",
  "useDataCompression": true,
  "timeoutSeconds": 90
}
```

### zemax_create_zprj

**Export.** Archive a saved unmodified sequential project in owned standalone mode. One .zos, optional .zda, flat local AGF/coatings/ABg only; no additional files.

Use an owned standalone session with a saved, unchanged sequential .zos project. The compressed archive may contain 1–256 project-local entries: one lens, its optional matching .zda and flat glass, coating or ABg files only. A separate system reads back the inventory before the tool publishes the new file and reports its size and member count.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | New absolute .zprj path in a caller-owned local folder; no overwrite |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\BenchProject.zprj"}
```

### zemax_disconnect

**Session.** Disconnect cleanly and close an owned OpticStudio application.

This requests a stop for any running multistart job, closes an owned standalone application or releases a borrowed extension connection without closing the user's GUI. Set save only if the current lens already has a filename and you intend to update it; otherwise use Save As first. Check saved and released separately, since a connection can be released with no lens open.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `save` | boolean | Optional · `false` | Save before disconnecting |

**Example arguments**

```json
{"save": false}
```

### zemax_info

**Read.** Report the current session and optical-system information.

Check the OpticStudio version, license edition and ownership before choosing a native analysis. Distinguish the connection mode from the optical system mode: a standalone application can host either sequential or non-sequential optics. After closing a lens, the application details remain available but the system mode and file are null.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_new_system

**Session.** Create a blank sequential or non-sequential optical system.

Save any design you need before switching the active system; the fallback on builds without native creation can clear the current system without saving. Check the returned mode, fields and wavelengths before populating the editors. For a new pure NSC system, inspect the initial null row before appending objects.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `sequential` | boolean | Optional · `true` | Create a sequential system |

**Example arguments**

```json
{"sequential": false}
```

### zemax_open_file

**Session.** Open a Zemax .zmx or .zos lens file.

Save pending edits before loading another lens because replacing the current system does not request a save. Supply the absolute path of an existing .zos or .zmx file, preferably through filePath. If the previous system was closed, the application loads a new one; check the resolved path and system connection flag before editing.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | Optional | Absolute Windows lens-file path |
| `path` | string | Optional | Legacy absolute lens-file path |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\BenchBaseline.zos"}
```

### zemax_project_conversion_preflight

**Read.** Inspect the saved sequential project's conversion inventory on an owned standalone copy. Read-only folder counts and potential shared-file conflicts; no conversion.

Use an owned standalone session with an unchanged, saved sequential .zos project to inspect up to 256 files on a copy. The report separates potential shared-name conflicts from dependencies whose destinations could not be checked; zero conflicts is not proof of safe conversion. The converter is never run, and no shared files are written.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_redact_license

**Export.** In owned standalone mode, zero the license digits in the first VERS line of a ZMX or the primary text lens in a trusted single-lens ZAR. Use a private local folder. For a plain lens, use `.zmx` for both paths and omit `trusted`. Never overwrites files. Limits: 32 MiB lens, 128 MiB archive; supported ZAR layouts 1004 and 1005. The primary member is written uncompressed; companion records are preserved. Both archive versions (input and output) are restored separately and compared before publication.

`changed` compares file bytes (including compression); `native_restore_verified` applies only to archives. No license value is returned. This does not scrub notes, filenames, or companion data. Saving or restoring can reintroduce a local license. Share the output directly rather than resaving it.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `source` | string | Required | Existing absolute local ZMX or ZAR |
| `destination` | string | Required | New absolute path with matching extension |
| `trusted` | boolean | Optional · `false` | Must be true for a trusted ZAR |

**Example arguments**
```json
{"source": "C:/Optics/Trial/design.zar", "destination": "C:/Optics/Trial/share.zar", "trusted": true}
```

### zemax_restart

**Session.** Restart the OpticStudio connection when the current session is unhealthy.

Save recoverable work first: restart disconnects without requesting a save, then reconnects using the previous mode and instance ID or configured defaults. For standalone this creates a new application rather than reopening the last lens. Check the returned connection metadata and confirm the active system before resuming work.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_restore_zar

**Import.** Restore a trusted .zar into an isolated lens project without opening it in the active system. Standalone only. Returns restored lens paths.

Use an owned standalone connection and a trusted nonempty archive with 1–10,000 safe entries. Choose a new or empty folder under an existing parent; dependencies are directed into the project rather than shared Zemax folders. A temporary system performs extraction, leaving the active lens unchanged. Open a returned .zos or .zmx path explicitly, and inspect any partial output before retrying a failure.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | Absolute path to an existing trusted .zar archive |
| `outputFolder` | string | **Required** | Absolute path to a new or empty folder; no overwrite |
| `timeoutSeconds` | number | Optional · `60` | Async tools only: wait (0, 300] seconds; sync calls block |

**Example arguments**

```json
{
  "filePath": "C:\\Optics\\Trial\\BenchArchive.zar",
  "outputFolder": "C:\\Optics\\Trial\\BenchFromArchive",
  "timeoutSeconds": 90
}
```

### zemax_restore_zprj

**Import.** Restore a trusted project in a separate owned standalone system. One .zos, optional .zda, flat local AGF/coatings/ABg only; no additional files.

Set trusted=true only after verifying the archive source, and start with an active sequential system in an owned standalone session. The output folder must not exist, even if empty; only one .zos, its optional matching .zda and supported flat project-local dependencies are accepted. A separate system extracts and checks the inventory without replacing the active lens. Use the returned lens path to open the restored project explicitly.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | Existing trusted local .zprj path |
| `outputFolder` | string | **Required** | New absolute isolated local folder; must not exist |
| `trusted` | boolean | **Required** | Explicitly confirm the archive is from a trusted source |

**Example arguments**

```json
{
  "filePath": "C:\\Optics\\Trial\\BenchProject.zprj",
  "outputFolder": "C:\\Optics\\Trial\\BenchFromProject",
  "trusted": true
}
```

### zemax_save_file

**Session.** Save the current lens, optionally using Save As.

Provide a new absolute filePath to save an untitled system or branch an existing design before editing. Supplying a path invokes native Save As without a no-overwrite guard; omitting it updates the current file and fails if the lens is unnamed. Check the returned saved flag and resolved path before closing the system.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | Optional | Optional destination path |
| `path` | string | Optional | Legacy optional destination path |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\BenchBaseline.zos"}
```

### zemax_status

**Read.** Return connection, ownership, license, and current-system status.

Check the session without starting a connection. Distinguish application_connected from system_connected: closing a lens can leave OpticStudio available with no active system. During multistart, the response includes job progress instead of querying the busy backend; otherwise inspect any backend_error before relying on the connection flags.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

[Back to the index](#find-a-tool)

## System settings

[design_lockdown](#zemax_design_lockdown) · [get_afocal_mode](#zemax_get_afocal_mode) · [get_apodization](#zemax_get_apodization) · [get_clear_semi_diameter_margin](#zemax_get_clear_semi_diameter_margin) · [get_environment](#zemax_get_environment) · [get_mtf_units](#zemax_get_mtf_units) · [get_polarization](#zemax_get_polarization) · [get_ray_aiming](#zemax_get_ray_aiming) · [get_system_units](#zemax_get_system_units) · [get_title_notes](#zemax_get_title_notes) · [ray_aiming_wizard](#zemax_ray_aiming_wizard) · [scale_lens](#zemax_scale_lens) · [set_afocal_mode](#zemax_set_afocal_mode) · [set_aperture](#zemax_set_aperture) · [set_apodization](#zemax_set_apodization) · [set_clear_semi_diameter_margin](#zemax_set_clear_semi_diameter_margin) · [set_environment](#zemax_set_environment) · [set_fields](#zemax_set_fields) · [set_mtf_units](#zemax_set_mtf_units) · [set_number_of_fields](#zemax_set_number_of_fields) · [set_number_of_wavelengths](#zemax_set_number_of_wavelengths) · [set_polarization](#zemax_set_polarization) · [set_ray_aiming](#zemax_set_ray_aiming) · [set_system_units](#zemax_set_system_units) · [set_title_notes](#zemax_set_title_notes) · [set_wavelengths](#zemax_set_wavelengths)

### zemax_design_lockdown

**Destructive.** Apply destructive Design Lockdown to an owned disposable sequential system.

Work only on a disposable sequential copy in an owned standalone session; both explicit confirmation and ZEMAX_MCP_ALLOW_DESTRUCTIVE=1 are required. Lockdown changes the active prescription in place, and rounding can shift performance even when eligible pickups are preserved. Review the returned settings and recheck solves and image quality before saving separately.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `confirmDestructive` | boolean | **Required** | Explicitly confirm destructive changes |
| `convertSDToMaxApertures` | boolean | Optional · `false` | Convert semi-diameters to maximum apertures |
| `decimalPrecision` | integer | Optional · `3` | Decimal precision 0-15 |
| `excludePickups` | boolean | Optional · `false` | Preserve eligible pickups |
| `fixModelGlasses` | boolean | Optional · `false` | Replace model glasses |
| `timeoutSeconds` | number | Optional · `0` | Bounded timeout in seconds |
| `usePrecisionRounding` | boolean | Optional · `false` | Round prescription values |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{
  "confirmDestructive": true,
  "usePrecisionRounding": true,
  "decimalPrecision": 6,
  "excludePickups": true,
  "timeoutSeconds": 30
}
```

### zemax_get_afocal_mode

**Read.** Get the sequential afocal-mode setting.

Check the image-space flag before choosing a linear spot or angular analysis. A true result indicates the afocal setting, not a measurement proving that the output rays are collimated.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_apodization

**Read.** Get aperture apodization settings.

Record the pupil weighting when comparing diffraction results from two prescriptions. Check factor_is_used before interpreting the numeric factor, since a stored value need not affect the selected profile.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_clear_semi_diameter_margin

**Read.** Get the clear semi-diameter margin.

Check the allowance used for automatic clear semi-diameters before attributing excess lens size to the ray footprint. The result separates the absolute margin from the percentage setting; neither is the clear radius of a particular surface.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_environment

**Read.** Read sequential temperature (C), pressure (atm) and index adjustment.

Capture the current sequential configuration's temperature, pressure and index-adjustment flag before comparing dispersion or focus. Read the flag alongside the numerical conditions to determine whether environmental index correction is enabled.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_mtf_units

**Read.** Get MTF spatial-frequency units.

Read the native frequency-unit name before comparing MTF curves or selecting a test frequency. Cycles per millimeter refer to linear image detail, while cycles per milliradian refer to angular detail; equal numerical frequencies are not interchangeable.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_polarization

**Read.** Get the current optical system's default input polarization settings.

Check the reference-axis method and unpolarized flag before interpreting the stored Jones amplitudes and phases. The result also reports thin-film phase conversion; it describes system defaults, not the polarization emerging from a traced surface.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_ray_aiming

**Read.** Get the ray-aiming setting.

Check aiming before reproducing a normalized ray trace through a displaced or strongly aberrated pupil. The result separates the aiming selection from the method and reports cache, robust and enhanced flags; it does not test convergence for a particular ray.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_system_units

**Read.** Get the current optical system's lens units.

Check the lens length unit before supplying radii, thicknesses or local coordinates. The returned unit does not override independently specified units such as micrometers for wavelength or degrees for tilt.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_title_notes

**Read.** Get the current optical system's title, notes, and author.

Check the active design's title, notes and author before labeling an export or preparing a variant. These are editable lens metadata, not a file path or a reliable indication that pending changes have been saved.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_ray_aiming_wizard

**Preview.** Compare current and wizard-recommended ray aiming. Apply to a copy only.

Use an owned, non-project, focal sequential lens in millimeters with angle fields and one configuration free of active MCE controls. The wizard applies its recommendation only to a copy and returns original and recommended settings plus the names of changed fields. Omit filePath for comparison alone, or specify a new lens file to save and verify the recommendation by reopening it.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | Optional | New absolute .zos path, or omit to preview without saving |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\AimingCandidate.zos"}
```

### zemax_scale_lens

**Edit.** Scale a disposable lens by factor or convert it to another lens unit.

Use a disposable lens because the native tool changes the current system in place. Choose either a factor from 1e-6 to 1e6 to resize geometry or a target unit for dimensional conversion, never both. Optional bounds must be supplied together and refer to one-based native components rather than LDE row numbers. Check the returned component count and before/after units against the updated prescription.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `mode` | string | **Required** | Scaling mode; `factor`, `units` |
| `firstComponent` | integer | Optional | First component to scale |
| `lastComponent` | integer | Optional | Last component to scale |
| `scaleFactor` | number | Optional | Finite positive scale factor |
| `scaleToUnit` | string | Optional | Target lens unit; `Millimeters`, `Centimeters`, `Inches`, `Meters` |
| `timeoutSeconds` | number | Optional · `0` | Bounded timeout in seconds |

**Example arguments**

```json
{"mode": "units", "scaleToUnit": "Centimeters", "timeoutSeconds": 30}
```

### zemax_set_afocal_mode

**Edit.** Enable or disable sequential afocal mode.

Enable afocal image space for angular evaluation of a collimated output, or disable it before focal-only analyses. The returned flag confirms the setting; the operation does not adjust surface powers or refocus the system. Check the MTF unit separately after switching modes.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `afocalMode` | boolean | **Required** | Whether afocal mode is enabled |

**Example arguments**

```json
{"afocalMode": true}
```

### zemax_set_aperture

**Edit.** Set the system aperture type and value.

Choose the system-level aperture definition before setting up normalized pupil sampling. EPD is a full diameter in lens units, not a stop radius; a positive value is required even when using FloatByStop. Check the native type and value returned, then use `zemax_get_pupil` for the resulting pupil geometry.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `value` | number | **Required** | Aperture value |
| `apertureType` | string | Optional · `"EPD"` | EPD, FNumber, ObjectNA, FloatByStop, or Zemax enum name |

**Example arguments**

```json
{"apertureType": "EPD", "value": 12}
```

### zemax_set_apodization

**Edit.** Set aperture apodization type and factor.

Set a Gaussian profile to study the effect of pupil weighting on the PSF without adding a mechanical aperture. Inspect factor_is_used in the returned settings before attributing an analysis change to the factor.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `apodizationType` | string | **Required** | Apodization type |
| `factor` | number | **Required** | Apodization factor |

**Example arguments**

```json
{"apodizationType": "Gaussian", "factor": 0.5}
```

### zemax_set_clear_semi_diameter_margin

**Edit.** Set the clear semi-diameter margin.

Add a nonnegative absolute allowance in lens units to automatic clear semi-diameter sizing. This setter does not set the percentage allowance or a particular surface's aperture. Inspect both returned margins and recheck the affected rows for mechanical clearance.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `margin` | number | **Required** | Margin value |

**Example arguments**

```json
{"margin": 0.25}
```

### zemax_set_environment

**Edit.** Set all environment values on an owned, unconfigured sequential lens.

Use an owned standalone sequential system with one configuration and no active MCE controls. Set all three values together; disabling index adjustment requires the reference conditions of 20 degrees Celsius and 1 atm. The handler verifies the readback and attempts restoration on mismatch. Compare spectral indices afterward; this edit does not create thermal configurations.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `adjustIndexToEnvironment` | boolean | **Required** | False requires 20 C and 1 atm |
| `pressureAtm` | number | **Required** | Pressure in atmospheres; zero is vacuum; ≥ 0; ≤ 10 |
| `temperatureC` | number | **Required** | Temperature in degrees Celsius; ≥ -100; ≤ 100 |

**Example arguments**

```json
{"temperatureC": 35, "pressureAtm": 0.85, "adjustIndexToEnvironment": true}
```

### zemax_set_fields

**Edit.** Set all field points and the field coordinate type.

Use weighted fields or legacy coordinate pairs to replace the table; normalization and vignetting actions can also run without replacing rows. Advanced options require an uncontrolled single-configuration sequential system without field pickups. Clear existing vignetting before generating 2 to 64 equal-area angle fields, and do not combine explicit factors with a compute or clear action. Check the returned field coordinates and vignetting before tracing normalized rays.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `equalAreaCount` | integer | Optional | Generate equal-area angle fields instead of rows |
| `fieldType` | string | Optional · `"Angle"` | Angle, ObjectHeight, ParaxialImageHeight, or RealImageHeight |
| `fields` | array of object | Optional | Field definitions |
| `fields[].x` | number | **Required** | Field X coordinate |
| `fields[].y` | number | **Required** | Field Y coordinate |
| `fields[].van` | number | Optional | Explicit vignetting van |
| `fields[].vcx` | number | Optional | Explicit vignetting vcx |
| `fields[].vcy` | number | Optional | Explicit vignetting vcy |
| `fields[].vdx` | number | Optional | Explicit vignetting vdx |
| `fields[].vdy` | number | Optional | Explicit vignetting vdy |
| `fields[].weight` | number | Optional · `1.0` | Relative weight |
| `maximumField` | number | Optional | Equal-area maximum field in degrees |
| `normalization` | string | Optional | Optional field normalization; `Radial`, `Rectangular` |
| `points` | array of array of number | Optional | Legacy [x,y] coordinate pairs |
| `vignetting` | string | Optional | Explicit action, omitted preserves values; `compute`, `clear` |

**Example arguments**

```json
{
  "fieldType": "Angle",
  "equalAreaCount": 3,
  "maximumField": 10,
  "normalization": "Radial"
}
```

### zemax_set_mtf_units

**Edit.** Set MTF spatial-frequency units.

Select cycles/mm for a linear image-plane comparison or cycles/mrad for an angular comparison where supported. Check the returned native unit name and rerun the analysis; changing the setting does not convert previously collected data or change lens dimensions.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `mtfUnits` | string | **Required** | MTF units |

**Example arguments**

```json
{"mtfUnits": "cycles/mm"}
```

### zemax_set_number_of_fields

**Edit.** Set the number of field rows.

Resize the table to at least one row without redefining the retained field points. Growth appends unit-weight points at the origin, while shrinking discards rows from the end. Inspect the returned table and assign distinct field coordinates before evaluating coverage.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `numberOfFields` | integer | **Required** | Desired field count |

**Example arguments**

```json
{"numberOfFields": 3}
```

### zemax_set_number_of_wavelengths

**Edit.** Set the number of wavelength rows.

Resize to at least one wavelength, removing trailing rows or appending unit-weight entries at 0.55 micrometers. The result identifies the current primary row as well as the spectrum. Check that index after shrinking and replace duplicate placeholders before polychromatic analysis.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `numberOfWavelengths` | integer | **Required** | Desired wavelength count |

**Example arguments**

```json
{"numberOfWavelengths": 3}
```

### zemax_set_polarization

**Edit.** Update the current optical system's default input polarization settings.

Supply at least one setting; omitted values retain their previous state. For a defined input state, disable unpolarized operation and specify Jones amplitudes and relative phases in degrees using the selected reference axis. The returned defaults do not by themselves enable polarization tracing in every analysis.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `convertThinFilmPhaseToRayEquivalent` | boolean | Optional | Convert thin-film phase to its ray-equivalent value |
| `jx` | number | Optional | X-component Jones amplitude |
| `jy` | number | Optional | Y-component Jones amplitude |
| `method` | string | Optional | Polarization-axis reference method; `XAxisMethod`, `YAxisMethod`, `ZAxisMethod` |
| `unpolarized` | boolean | Optional | Treat rays as unpolarized |
| `xPhase` | number | Optional | X-component phase |
| `yPhase` | number | Optional | Y-component phase |

**Example arguments**

```json
{
  "method": "YAxisMethod",
  "unpolarized": false,
  "jx": 0.6,
  "jy": 0.8,
  "xPhase": 0,
  "yPhase": 90
}
```

### zemax_set_ray_aiming

**Edit.** Set ray aiming to Off, Paraxial, or Real.

Try Real aiming when a displaced or aberrated pupil causes normalized rays to miss their intended stop coordinates. The edit selects the aiming mode, not individual cache or convergence options. Check the returned settings and retrace representative chief and marginal rays.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `rayAiming` | string | **Required** | Ray-aiming mode; `Off`, `Paraxial`, `Real` |

**Example arguments**

```json
{"rayAiming": "Real"}
```

### zemax_set_system_units

**Edit.** Set the current optical system's lens units.

Set the lens length convention before entering a new prescription and verify the returned unit name. This directly assigns the system unit setting rather than running Scale Lens. To convert an existing prescription with dimensional rescaling, use `zemax_scale_lens` in units mode on a copy.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `lensUnits` | string | **Required** | Lens coordinate and prescription units; `Millimeters`, `Centimeters`, `Inches`, `Meters` |

**Example arguments**

```json
{"lensUnits": "Millimeters"}
```

### zemax_set_title_notes

**Edit.** Update the current optical system's title, notes, and author.

Record the variant and design assumptions on the active system without renaming its file. Supply at least one field; omission preserves the existing text and an empty string clears it. The response includes all three fields, and a separate save is needed for persistence.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `author` | string | Optional | Optical-system author; an empty string clears it |
| `notes` | string | Optional | Optical-system notes; an empty string clears them |
| `title` | string | Optional | Optical-system title; an empty string clears it |

**Example arguments**

```json
{
  "title": "Visible singlet - trial A",
  "notes": "F, d and C lines; d line primary. Entrance pupil diameter 10 mm."
}
```

### zemax_set_wavelengths

**Edit.** Replace wavelength definitions and select the primary wavelength.

Replace the spectrum with weighted rows in micrometers and choose a one-based primary index, which defaults to the first explicit row. Alternatively, use the visible preset or Gaussian quadrature alone and let OpticStudio choose the primary. Generated spectra require an uncontrolled single-configuration sequential lens without field pickups. Confirm the returned weights and primary row before evaluating chromatic performance.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `gaussianQuadrature` | object | Optional | See usage above |
| `gaussianQuadrature.maximum` | number | **Required** | Maximum um |
| `gaussianQuadrature.minimum` | number | **Required** | Minimum um |
| `gaussianQuadrature.steps` | integer | Optional · `4` | Native steps; `2`, `4`, `6`, `8`, `10`, `12` |
| `preset` | string | Optional | Native visible preset instead of explicit rows; `FdC_Visible` |
| `primary` | integer | Optional | Legacy one-based primary wavelength |
| `primaryWavelength` | integer | Optional | One-based primary wavelength for explicit rows |
| `wavelengths` | array of object | Optional | Wavelength definitions |
| `wavelengths[].wavelength` | number | **Required** | Wavelength in micrometers |
| `wavelengths[].weight` | number | Optional · `1.0` | Relative weight |
| `wavelengthsUm` | array of number | Optional | Legacy list of wavelengths in micrometers |

**Example arguments**

```json
{
  "wavelengths": [
    {
      "wavelength": 0.4861327,
      "weight": 1
    },
    {
      "wavelength": 0.5875618,
      "weight": 2
    },
    {
      "wavelength": 0.6562725,
      "weight": 1
    }
  ],
  "primaryWavelength": 2
}
```

[Back to the index](#find-a-tool)

## Sequential optics and surfaces

[add_surface](#zemax_add_surface) · [convert_asphere_types](#zemax_convert_asphere_types) · [get_aspheric_surface](#zemax_get_aspheric_surface) · [get_first_order_data](#zemax_get_first_order_data) · [get_global_matrix](#zemax_get_global_matrix) · [get_pupil](#zemax_get_pupil) · [get_sag](#zemax_get_sag) · [get_surface](#zemax_get_surface) · [get_surface_aperture](#zemax_get_surface_aperture) · [get_surface_coating](#zemax_get_surface_coating) · [get_surface_solves](#zemax_get_surface_solves) · [get_surface_tilt_decenter](#zemax_get_surface_tilt_decenter) · [get_system](#zemax_get_system) · [lde_insert_surface](#zemax_lde_insert_surface) · [lde_set_surface](#zemax_lde_set_surface) · [lde_summary](#zemax_lde_summary) · [list_surface_types](#zemax_list_surface_types) · [remove_surface](#zemax_remove_surface) · [set_aspheric_surface](#zemax_set_aspheric_surface) · [set_surface](#zemax_set_surface) · [set_surface_aperture](#zemax_set_surface_aperture) · [set_surface_coating](#zemax_set_surface_coating) · [set_surface_parameter](#zemax_set_surface_parameter) · [set_surface_solve](#zemax_set_surface_solve) · [set_surface_tilt_decenter](#zemax_set_surface_tilt_decenter) · [set_surface_type](#zemax_set_surface_type) · [set_variable](#zemax_set_variable) · [surface_map](#zemax_surface_map) · [tilt_decenter_elements](#zemax_tilt_decenter_elements)

### zemax_add_surface

**Edit.** Insert a new sequential surface.

Insert a prescription row before the indicated LDE row, or use zero to place it immediately before the image. Material and thickness describe the medium and distance following the new interface. Use the returned row number and refresh downstream references after insertion.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `comment` | string | Optional · `""` | Surface comment |
| `insertAt` | integer | Optional · `0` | Position; 0 appends before image |
| `material` | string | Optional · `""` | Glass name; empty means air |
| `radius` | number | Optional · `0` | Radius; 0 is planar |
| `thickness` | number | Optional · `0` | Thickness to the next surface |

**Example arguments**

```json
{
  "insertAt": 0,
  "radius": 50,
  "thickness": 5,
  "material": "N-BK7",
  "comment": "Singlet front"
}
```

### zemax_convert_asphere_types

**Preview.** Convert Even/Extended Asphere on a copy; check sag and RMS with fixed base conic.

Use an owned, non-project, focal sequential lens in millimeters with angle fields, one uncontrolled configuration and fixed surface radius and conic. Choose the opposite representation; the eight-term fit excludes second order and holds the base surface fixed. The check rejects a peak sag difference above 1 nm across 65 radial samples or a primary on-axis RMS spot change above 1 nm. Supplying a new destination saves and reopens the converted copy for verification without replacing the active lens.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `asphereType` | string | **Required** | Target representation; `EvenAsphere`, `ExtendedAsphere` |
| `surfaceNumber` | integer | **Required** | One-based physical surface; ≥ 1 |
| `filePath` | string | Optional | New absolute .zos path, or omit to preview without saving |

**Example arguments**

```json
{
  "surfaceNumber": 2,
  "asphereType": "ExtendedAsphere",
  "filePath": "C:\\Optics\\Trial\\ExtendedFront.zos"
}
```

### zemax_get_aspheric_surface

**Read.** Get Even Asphere conic and alpha1-alpha8 coefficients.

Select an EvenAspheric row, not a Standard or Extended Asphere surface. The result pairs the base conic and each coefficient with its solve state; alpha1 through alpha8 multiply radial powers 2 through 16. Check lens units before transferring coefficients between prescriptions.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Surface number |

**Example arguments**

```json
{"surfaceNumber": 2}
```

### zemax_get_first_order_data

**Read.** Read primary-wavelength EFL, working f-numbers, paraxial image height and magnification.

Use a focal sequential system to check optical power at the primary wavelength in the current configuration. Compare real and paraxial working f-numbers rather than substituting the nominal aperture setting. EFL and paraxial image height use the reported lens units; magnification is dimensionless.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_global_matrix

**Read.** Read local-to-global rotation and origin for exactly one surface or object.

Choose one positive sequential surface number through the image or one NSC object number in the corresponding system mode. For a local point expressed as a column vector, multiply by the returned 3 by 3 rotation and then add the origin in lens units. For a direction, apply only the rotation.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | Optional | Non-sequential object, one-based |
| `surfaceNumber` | integer | Optional | Sequential surface, 1 through image |

**Example arguments**

```json
{"surfaceNumber": 3}
```

### zemax_get_pupil

**Read.** Read aperture, entrance/exit pupil geometry and apodization.

Compare the configured aperture with the calculated entrance and exit pupil diameters for the active sequential configuration. Positions follow the signed OpticStudio System Data convention, not global vertex coordinates. The returned apodization identifies the weighting applied across the pupil.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_sag

**Read.** Get native sag and alternate sag on a Standard surface; success is not an aperture test.

Sample a physical Standard surface at local XY coordinates, for example along a meridian from vertex to rim. Check success for each returned point; alternate_sag can represent the other intersection of a sphere rather than the working branch. A valid mathematical sag does not establish that a ray passes the aperture.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `points` | array of array of number | **Required** | 1-256 local [x,y] pairs in lens units; minimum items: 1; maximum items: 256 |
| `surfaceNumber` | integer | **Required** | Physical surface (not object or image); ≥ 1 |

**Example arguments**

```json
{"surfaceNumber": 2, "points": [[0, 0], [2.5, 0], [4.5, 0]]}
```

### zemax_get_surface

**Read.** Get detailed data for a sequential surface.

Inspect one row before an edit, using 0 for the object or -1 for the image. Thickness and material describe the space after the interface; an infinite native radius is represented by a signed magnitude of 1e20 for JSON. Use `zemax_get_surface_solves` separately to check which cells are controlled.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Surface number; 0 is object and -1 is image |

**Example arguments**

```json
{"surfaceNumber": 2}
```

### zemax_get_surface_aperture

**Read.** Read None, circular or rectangular aperture and pickup on a Standard surface.

Inspect the clipping shape on a physical Standard surface independently of its clear semi-diameter. Dimensions are local radii or half-widths plus decenter offsets; None returns an empty dimensions object. Check the pickup source and read-only state before attempting replacement.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Physical surface (not object or image); ≥ 1 |

**Example arguments**

```json
{"surfaceNumber": 2}
```

### zemax_get_surface_coating

**Read.** Read coating name, layer count and enabled layer settings.

Inspect a physical sequential interface before changing a coating or calculating its response. An empty layers array does not imply bare glass: layer settings are read only when multipliers and offsets are enabled. Check the coating name and layer count, then inspect any reported pickup sources.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Physical LDE surface, excluding image; ≥ 1 |

**Example arguments**

```json
{"surfaceNumber": 2}
```

### zemax_get_surface_solves

**Read.** Get solve, pickup, and variable states for all surface properties.

Check radius, thickness, material, semi-diameter and conic before replacing a solve. Each snapshot reports the current value, solve type, activity and read-only state, not the full pickup formula. Use `zemax_get_aspheric_surface` for individual Even Asphere coefficient solves.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Surface number |

**Example arguments**

```json
{"surfaceNumber": 2}
```

### zemax_get_surface_tilt_decenter

**Read.** Read local before/after order, offsets, pickup mode and coordinate return.

Read the local transformations on either side of a physical surface, including execution order, after-mode references and coordinate return. Decenters use lens units and tilts use degrees. To check the cumulative placement after upstream transformations, compare with `zemax_get_global_matrix`.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Physical surface (not object or image); ≥ 1 |

**Example arguments**

```json
{"surfaceNumber": 2}
```

### zemax_get_system

**Read.** Get optical-system data, optionally including surfaces, fields, and wavelengths.

Confirm the active file, mode and surface count before using editor indices. Omit the surface list for a smaller check of field normalization, vignetting factors and weighted wavelength rows. The wavelength list does not mark the primary row; for a focal sequential lens, `zemax_get_first_order_data` reports its index.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `includeFields` | boolean | Optional · `true` | Include field definitions |
| `includeSurfaces` | boolean | Optional · `true` | Include surface details |
| `includeWavelengths` | boolean | Optional · `true` | Include wavelength definitions |

**Example arguments**

```json
{"includeSurfaces": false, "includeFields": true, "includeWavelengths": true}
```

### zemax_lde_insert_surface

**Edit.** Insert a surface at a zero-based LDE position.

Use the current image index to add a blank row just ahead of the image, or select an earlier physical row to shift it downstream. Unlike `zemax_add_surface`, this wrapper rejects position zero. Inspect the returned defaults before assigning the surface type or prescription.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `position` | integer | **Required** | Zero-based insertion position |

**Example arguments**

```json
{"position": 2}
```

### zemax_lde_set_surface

**Edit.** Legacy wrapper for editing common surface properties.

Patch selected fields of an existing LDE row using surface rather than surfaceNumber. The result includes the complete common row snapshot, so check the resulting glass and spacing after the edit. Use `zemax_set_surface` for stop or conic changes.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surface` | integer | **Required** | Zero-based surface |
| `comment` | string | Optional | Comment |
| `material` | string | Optional | Material |
| `radius` | number | Optional | Radius |
| `semiDiameter` | number | Optional | Semi-diameter |
| `thickness` | number | Optional | Thickness |

**Example arguments**

```json
{
  "surface": 2,
  "radius": 50,
  "thickness": 5,
  "material": "N-BK7",
  "comment": "Crown front"
}
```

### zemax_lde_summary

**Read.** Return a compact sequential Lens Data Editor prescription.

Use the row list to locate the stop and image before inserting or deleting interfaces. The count includes object and image, and each row carries its type, geometry, material and stop flag. It is a prescription snapshot, not a listing of solves or type-specific coefficients.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_list_surface_types

**Read.** List surface types supported by the installed OpticStudio build.

Look up the installed spelling of types such as EvenAspheric or Data before a conversion. The query uses the first surface's available types and falls back to the API enumeration if needed. The target row must still accept the selected type.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_remove_surface

**Edit.** Remove a sequential surface.

Select a physical LDE row, never the object or image, and check its material and following gap before deletion. The result reports the requested index and native removal flag. Refresh the prescription afterward because downstream row numbers and the optical path can change.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Surface number to remove |

**Example arguments**

```json
{"surfaceNumber": 3}
```

### zemax_set_aspheric_surface

**Edit.** Convert to Even Asphere and set conic and alpha coefficients.

This changes the row to EvenAspheric if necessary, rather than fitting an equivalent surface to the old shape. Supply coefficients by even-power index, so alpha2 controls the fourth-order term. True variable flags release selected terms for optimization; false flags do not fix previously variable terms. Review the returned coefficients and solves before optimizing.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Surface number |
| `alpha1` | number | Optional | Even-asphere alpha1 coefficient |
| `alpha1Variable` | boolean | Optional | Make alpha1 variable |
| `alpha2` | number | Optional | Even-asphere alpha2 coefficient |
| `alpha2Variable` | boolean | Optional | Make alpha2 variable |
| `alpha3` | number | Optional | Even-asphere alpha3 coefficient |
| `alpha3Variable` | boolean | Optional | Make alpha3 variable |
| `alpha4` | number | Optional | Even-asphere alpha4 coefficient |
| `alpha4Variable` | boolean | Optional | Make alpha4 variable |
| `alpha5` | number | Optional | Even-asphere alpha5 coefficient |
| `alpha5Variable` | boolean | Optional | Make alpha5 variable |
| `alpha6` | number | Optional | Even-asphere alpha6 coefficient |
| `alpha6Variable` | boolean | Optional | Make alpha6 variable |
| `alpha7` | number | Optional | Even-asphere alpha7 coefficient |
| `alpha7Variable` | boolean | Optional | Make alpha7 variable |
| `alpha8` | number | Optional | Even-asphere alpha8 coefficient |
| `alpha8Variable` | boolean | Optional | Make alpha8 variable |
| `conic` | number | Optional | Conic constant |
| `conicVariable` | boolean | Optional | Make conic variable |

**Example arguments**

```json
{"surfaceNumber": 2, "conic": -0.5, "alpha2": 2e-06, "alpha2Variable": true}
```

### zemax_set_surface

**Edit.** Modify common properties and variable states of a sequential surface.

Patch only the common prescription values you intend to change and inspect the returned row, especially after moving the stop. The current backend rejects the manifest's variable flags and thickness bounds on this operation. Use `zemax_set_surface_solve` for variables and `zemax_set_variable_constraints` for bounds in the Python optimizers.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Surface to modify |
| `comment` | string | Optional | Comment |
| `conic` | number | Optional | Conic constant |
| `conicVariable` | boolean | Optional | Make conic variable |
| `isStop` | boolean | Optional | Set as stop |
| `material` | string | Optional | Glass name |
| `radius` | number | Optional | Radius of curvature |
| `radiusVariable` | boolean | Optional | Make radius variable |
| `semiDiameter` | number | Optional | Semi-diameter |
| `thickness` | number | Optional | Thickness to next surface |
| `thicknessMax` | number | Optional | Hard upper thickness bound |
| `thicknessMin` | number | Optional | Hard lower thickness bound |
| `thicknessVariable` | boolean | Optional | Make thickness variable |

**Example arguments**

```json
{
  "surfaceNumber": 1,
  "radius": 50,
  "thickness": 5,
  "material": "N-BK7",
  "isStop": true
}
```

### zemax_set_surface_aperture

**Edit.** Replace a Standard surface aperture on an owned, unconfigured lens. No pickups.

Use a writable Standard aperture without pickups on an owned, uncontrolled single-configuration lens with fixed or automatic diameter solves. This replaces the shape: omitted decenters reset to zero, a circular inner radius must be smaller than the outer radius, and rectangular dimensions are positive half-widths. To clear it, select None without dimensions. The handler checks the complete readback and attempts rollback on failure.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `apertureType` | string | **Required** | None clears the aperture; `None`, `CircularAperture`, `RectangularAperture` |
| `surfaceNumber` | integer | **Required** | Physical surface (not object or image); ≥ 1 |
| `decenterX` | number | Optional | X offset in lens units (default 0) |
| `decenterY` | number | Optional | Y offset in lens units (default 0) |
| `maximumRadius` | number | Optional | Required circular outer radius |
| `minimumRadius` | number | Optional | Circular inner radius (default 0) |
| `xHalfWidth` | number | Optional | Required rectangular X half-width |
| `yHalfWidth` | number | Optional | Required rectangular Y half-width |

**Example arguments**

```json
{
  "surfaceNumber": 2,
  "apertureType": "RectangularAperture",
  "xHalfWidth": 4,
  "yHalfWidth": 3,
  "decenterX": 0.15,
  "decenterY": -0.25
}
```

### zemax_set_surface_coating

**Edit.** Assign a local coating on a fresh single configuration; no file edits.

Use a writable, unsolved coating cell on a physical sequential surface with a single configuration and only the default MOFF row. Choose an exact local coating name or an empty string for bare glass, not the literal None. Customized layer multipliers and offsets block replacement. The result verifies the assignment without editing coating definitions on disk.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `coating` | string | **Required** | Exact available name or empty string for bare |
| `surfaceNumber` | integer | **Required** | Physical LDE surface, excluding image; ≥ 1 |

**Example arguments**

```json
{"surfaceNumber": 2, "coating": "AR"}
```

### zemax_set_surface_parameter

**Edit.** Set a type-specific surface parameter.

Confirm the current surface type before writing a Par column because its physical meaning depends on the type. On an EvenAspheric row, parameter 2 is the fourth-order coefficient, not an XDAT entry. Check the returned cell header, value and solve state against the intended term.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `parameter` | integer | **Required** | One-based parameter number |
| `surfaceNumber` | integer | **Required** | Surface number |
| `value` | number | **Required** | Parameter value |

**Example arguments**

```json
{"surfaceNumber": 2, "parameter": 2, "value": -3e-06}
```

### zemax_set_surface_solve

**Edit.** Set the solve type for a surface property.

Replace the solve on one compatible cell; a pickup needs a source surface and can apply a scale and offset. Inspect the returned solve and value, then recheck downstream dependencies before optimization. Use `zemax_set_surface` to assign a glass name because the current solve handler does not accept materialName.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `property` | string | **Required** | radius, thickness, conic, semiDiameter, material, or param1-param8 |
| `solveType` | string | **Required** | Fixed, Variable, Pickup, ray-height/angle, edge-thickness, position, FNumber, or material solve |
| `surfaceNumber` | integer | **Required** | Surface number |
| `catalog` | string | Optional | Glass substitution catalog |
| `fNumber` | number | Optional | F-number solve value |
| `height` | number | Optional | Ray height or angle |
| `indexOffset` | number | Optional | Material index offset |
| `materialName` | string | Optional | Advertised but not accepted by this handler; omit |
| `offset` | number | Optional · `0` | Pickup offset |
| `pickupColumn` | integer | Optional | Pickup source column |
| `pickupSurface` | integer | Optional | Pickup source surface |
| `position` | number | Optional | Position solve distance |
| `pupilZone` | number | Optional | Pupil zone |
| `radialHeight` | number | Optional | Edge radial height |
| `referenceSurface` | integer | Optional | Reference surface |
| `scaleFactor` | number | Optional · `1` | Pickup scale |
| `thickness` | number | Optional | Edge thickness |

**Example arguments**

```json
{
  "surfaceNumber": 3,
  "property": "thickness",
  "solveType": "Pickup",
  "pickupSurface": 1,
  "scaleFactor": 1,
  "offset": 0.5
}
```

### zemax_set_surface_tilt_decenter

**Edit.** Patch explicit Standard surface offsets on an owned, unconfigured lens; preserve order.

Use an owned, uncontrolled single-configuration Standard surface with fixed or automatic diameter solves, explicit after mode and no coordinate return. Supply at least one local offset; omitted offsets and operation order are preserved. The handler checks the readback, but a local change can still move downstream frames, so verify their global matrices.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Physical surface (not object or image); ≥ 1 |
| `afterDecenterX` | number | Optional | Decenter in lens units |
| `afterDecenterY` | number | Optional | Decenter in lens units |
| `afterTiltX` | number | Optional | Degrees, magnitude < 90 |
| `afterTiltY` | number | Optional | Degrees, magnitude < 90 |
| `afterTiltZ` | number | Optional | Degrees, magnitude < 90 |
| `beforeDecenterX` | number | Optional | Decenter in lens units |
| `beforeDecenterY` | number | Optional | Decenter in lens units |
| `beforeTiltX` | number | Optional | Degrees, magnitude < 90 |
| `beforeTiltY` | number | Optional | Degrees, magnitude < 90 |
| `beforeTiltZ` | number | Optional | Degrees, magnitude < 90 |

**Example arguments**

```json
{
  "surfaceNumber": 2,
  "beforeDecenterX": 0.4,
  "beforeDecenterY": -0.2,
  "beforeTiltZ": 10
}
```

### zemax_set_surface_type

**Edit.** Change a surface to a named Zemax surface type.

Choose a type from `zemax_list_surface_types` and use a spare row when creating a Data surface for XDAT. OpticStudio validates the change for that row and returns the updated common prescription. Recheck type-specific parameters and solves; a type change is not a shape-preserving fit.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Surface number |
| `surfaceType` | string | **Required** | Zemax surface type |

**Example arguments**

```json
{"surfaceNumber": 2, "surfaceType": "Data"}
```

### zemax_set_variable

**Edit.** Legacy wrapper to make a surface cell variable.

Use this shortcut to release one radius, thickness or conic cell, replacing its previous solve. Verify the returned solve is Variable and refresh the variable list before setting optimizer bounds. The call does not run optimization; use a Fixed surface solve to lock the cell again.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surface` | integer | **Required** | Surface number |
| `cell` | string | Optional · `"thickness"` | Cell; `radius`, `thickness`, `conic` |

**Example arguments**

```json
{"surface": 2, "cell": "radius"}
```

### zemax_surface_map

**Read.** Native 33x33 Standard surface map in an owned mm system; no removal or axis reversal.

The analysis runs on an isolated copy of an owned millimeter system and requires a physical Standard surface. Rows increase in Y and columns in X; use the validity mask to exclude null samples rather than treating them as zeros. Sag is in millimeters, X slope is dimensionless and tangential curvature is in inverse millimeters.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `mapType` | string | **Required** | Sag, X slope or tangential curvature; `sag`, `xSlope`, `tangentialCurvature` |
| `surfaceNumber` | integer | **Required** | Physical surface (not object or image); ≥ 1 |

**Example arguments**

```json
{"surfaceNumber": 2, "mapType": "xSlope"}
```

### zemax_tilt_decenter_elements

**Edit.** Decenter then tilt a standard group after the stop using coordinate breaks.

Start from a clean, non-project, disposable sequential .zos saved in a new subdirectory of the system temporary folder in owned standalone mode. Use one fresh configuration, all Standard physical rows with fixed thicknesses and a group of at least two surfaces downstream of the stop. The tool applies local X decenter before Y tilt, inserting three rows or four for a nonzero axial pivot. Use the returned break indices and frame comparison to verify the downstream coordinate return; the saved checkpoint is not overwritten.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `confirmDisposable` | boolean | **Required** | Confirm disposable .zos in a temp subfolder; owned standalone only |
| `firstSurface` | integer | **Required** | First group surface; ≥ 2 |
| `lastSurface` | integer | **Required** | Last group surface, after first and before image |
| `tiltY` | number | **Required** | Nonzero Y tilt in degrees, magnitude at most 30 |
| `decenterX` | number | Optional · `0` | Local X shift in lens units |
| `pivotZ` | number | Optional · `0` | Pivot Z from first vertex, lens units |

**Example arguments**

```json
{
  "confirmDisposable": true,
  "firstSurface": 2,
  "lastSurface": 3,
  "decenterX": 1,
  "tiltY": 5,
  "pivotZ": 2
}
```

[Back to the index](#find-a-tool)

## Extra data

[get_extra_data](#zemax_get_extra_data) · [set_extra_data](#zemax_set_extra_data)

### zemax_get_extra_data

**Read.** Read surface Extra Data (XDAT) values.

Use a Data surface rather than a type-specific LDE parameter column. Explicit ranges include both endpoints and skip inactive cells; an end of zero stops at the first inactive cell or parameter 250. The returned values use parameter numbers as string keys.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Surface number |
| `endParameter` | integer | Optional · `0` | Last XDAT parameter; 0 means all |
| `startParameter` | integer | Optional · `1` | First XDAT parameter |

**Example arguments**

```json
{"surfaceNumber": 2, "startParameter": 1, "endParameter": 4}
```

### zemax_set_extra_data

**Edit.** Set one or more surface Extra Data (XDAT) values.

Write a sparse list of active, writable XDAT cells on an existing Data surface. The result contains readback values for the supplied parameter numbers only. Writes occur in sequence, so recheck earlier cells if a later entry fails.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Surface number |
| `values` | array of object | **Required** | XDAT entries |
| `values[].parameter` | integer | **Required** | Parameter number |
| `values[].value` | number | **Required** | Value |

**Example arguments**

```json
{
  "surfaceNumber": 2,
  "values": [
    {
      "parameter": 1,
      "value": 2.5
    },
    {
      "parameter": 2,
      "value": -1.25
    }
  ]
}
```

[Back to the index](#find-a-tool)

## Configurations

[add_configuration_operand](#zemax_add_configuration_operand) · [delete_configuration_operand](#zemax_delete_configuration_operand) · [get_configuration](#zemax_get_configuration) · [get_configuration_operands](#zemax_get_configuration_operands) · [make_thermal](#zemax_make_thermal) · [mce_add_config](#zemax_mce_add_config) · [mce_add_operand](#zemax_mce_add_operand) · [mce_summary](#zemax_mce_summary) · [set_configuration_operand_value](#zemax_set_configuration_operand_value) · [set_current_configuration](#zemax_set_current_configuration) · [set_number_of_configurations](#zemax_set_number_of_configurations)

### zemax_add_configuration_operand

**Edit.** Add an MCE operand.

Use THIC with the surface number in param1 to control the thickness following that surface across configurations. The result identifies the new row and shows its initial cells; assign values or pickups separately with `zemax_set_configuration_operand_value`. Inserting before an existing row shifts later row numbers.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `operandType` | string | **Required** | THIC, CRVT, CONN, PRAM, MOFF, and so on |
| `insertAt` | integer | Optional · `0` | Row; 0 appends |
| `param1` | integer | Optional | Parameter 1 |
| `param2` | integer | Optional | Parameter 2 |
| `param3` | integer | Optional | Parameter 3 |

**Example arguments**

```json
{"operandType": "THIC", "param1": 2, "insertAt": 0}
```

### zemax_delete_configuration_operand

**Edit.** Delete an MCE operand row.

Identify the row by mnemonic and surface before deletion: removing a row drops its control across every configuration, not just the active one. The result gives the deleted index and remaining count. Refresh row numbers before making another edit.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `row` | integer | **Required** | One-based row |

**Example arguments**

```json
{"row": 2}
```

### zemax_get_configuration

**Read.** Get number of configurations and current configuration.

Record the active configuration before comparing zoom positions or temperature cases. The result gives the column count and the one-based selection, not the number of Multi-Configuration Editor (MCE) rows. Use the saved selection to restore the original case after the comparison.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_configuration_operands

**Read.** Get MCE operands and values across configurations.

Inspect which prescription parameters vary across cases without switching the active configuration. Each row includes its mnemonic, three parameter slots and the cell values with any exposed pickup details. The inclusive range must fit the table; the reported operand count covers the entire editor, not just the slice.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `endRow` | integer | Optional · `0` | Last row; 0 means all |
| `startRow` | integer | Optional · `1` | First row |

**Example arguments**

```json
{"startRow": 1, "endRow": 1}
```

### zemax_make_thermal

**Edit.** Add thermal pickups and configurations on a saved single-configuration lens.

Use an owned standalone sequential lens saved without pending edits as a disposable non-project .zos in a subfolder of the system temporary directory. Start with one configuration and only the default MOFF row. The tool adds evenly spaced temperatures including both endpoints, retaining configuration 1 as the active reference and pickup source. Compare the before and after temperatures and pickup counts before saving the modified lens separately.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `confirmDisposable` | boolean | **Required** | Confirm disposable .zos in a temp subfolder; owned standalone only |
| `maxTemperature` | number | **Required** | Maximum temperature (°C), at most 200 |
| `minTemperature` | number | **Required** | Minimum temperature (°C), at least -100 |
| `configurations` | integer | Optional · `3` | New configurations, excluding original; ≥ 2; ≤ 10 |

**Example arguments**

```json
{
  "confirmDisposable": true,
  "minTemperature": -20,
  "maxTemperature": 70,
  "configurations": 4
}
```

### zemax_mce_add_config

**Edit.** Legacy wrapper to append a configuration.

Append one case when extending a zoom or focus series rather than resizing to a known total. The pickup request depends on native support; inspect the new cells before relying on links. The returned active index need not be the newly added column.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `withPickups` | boolean | Optional · `false` | Link new cells with pickups |

**Example arguments**

```json
{"withPickups": true}
```

### zemax_mce_add_operand

**Edit.** Legacy wrapper to append an MCE operand.

For a simple thickness schedule, create the configurations first and list values in column order starting at one. Only the supplied cells are written, and the result shows the whole appended row. Check the list length up front: the wrapper appends before rejecting excess values, so inspect the table before retrying a failed call.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `operandType` | string | **Required** | MCE operand type |
| `param1` | integer | Optional · `0` | Primary parameter |
| `values` | array of number | Optional | Per-configuration values |

**Example arguments**

```json
{"operandType": "THIC", "param1": 2, "values": [1.5, 2.0, 2.5]}
```

### zemax_mce_summary

**Read.** Legacy compact MCE summary.

Use this legacy alias for a full snapshot of the MCE, including the current selection, operand parameters and cells across all configurations. For a large zoom table, request a row range through `zemax_get_configuration_operands` instead.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_set_configuration_operand_value

**Edit.** Set a value or pickup solve for one configuration operand cell.

Address an existing MCE row and configuration, supplying either a direct value or a pickup source, never both. A pickup links the same row to another column with a scale and offset; self-reference is rejected. Check the returned value and pickup details because native interfaces differ in the pickup options they expose.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `configurationNumber` | integer | **Required** | One-based configuration |
| `operandRow` | integer | **Required** | One-based operand row |
| `offset` | number | Optional · `0` | Pickup offset |
| `pickupConfig` | integer | Optional | Pickup configuration |
| `scaleFactor` | number | Optional · `1` | Pickup scale |
| `value` | number | Optional | Direct value |

**Example arguments**

```json
{
  "operandRow": 2,
  "configurationNumber": 2,
  "pickupConfig": 1,
  "scaleFactor": 1,
  "offset": 0.25
}
```

### zemax_set_current_configuration

**Edit.** Set the active configuration.

Select an existing one-based MCE column to apply its prescription for subsequent current-configuration analyses. Check the returned selection before tracing rays and switch back explicitly when finished. This does not create a column or restrict a merit function that contains CONF rows.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `configurationNumber` | integer | **Required** | One-based configuration |

**Example arguments**

```json
{"configurationNumber": 2}
```

### zemax_set_number_of_configurations

**Edit.** Set the number of configurations.

Set the total number of MCE columns, including the original configuration, before assigning per-position values. The minimum is one; shrinking the table can discard trailing cases and their pickup relationships. Check the returned count and active selection before addressing cells.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `numberOfConfigurations` | integer | **Required** | Desired count |

**Example arguments**

```json
{"numberOfConfigurations": 3}
```

[Back to the index](#find-a-tool)

## Glasses and stock lenses

[add_material_catalog](#zemax_add_material_catalog) · [export_glass_catalog](#zemax_export_glass_catalog) · [filter_glasses](#zemax_filter_glasses) · [get_glass_catalogs](#zemax_get_glass_catalogs) · [get_glasses](#zemax_get_glasses) · [get_refractive_indices](#zemax_get_refractive_indices) · [remove_material_catalog](#zemax_remove_material_catalog) · [search_lens_catalogs](#zemax_search_lens_catalogs)

### zemax_glass_trial

Owned standalone non-project, single configuration, centered Standard air-spaced optics in mm, infinite axial and final +Y fields, at least two wavelengths. Select a fixed glass surface and up to six candidate names in one active catalog. Supply optional ndMin/Max, vdMin/Max, preferredOnly, maxCost and minCenterMm. Catalog wavelength limits are not measured throughput or supplier stock. Control and each trial use the same 0, 1 or 5 DLS cycles, no separate refocus. Reports signed short-minus-long paraxial BFL and chief Y differences (mm), isolated thin-lens chromatic power proxy, thicknesses, polychromatic 60 cycles/mm FFT and RMS WFE at first/last fields, and spec verdict. Trial records retained in response only.

| Argument | Meaning |
| --- | --- |
| `request` | Required study settings and inline spec |

```json
{"request": {"surface": 1, "catalog": "SCHOTT", "candidates": ["N-BK7", "N-F2"], "spec": {"requirements": [{"metric": "efl", "id": "f", "min": 38, "max": 42}]}}}
```

### zemax_add_material_catalog

**Edit.** Add a material catalog to the current optical system.

Enable a locally available catalog before assigning one of its glasses to a surface. The name is matched without regard to case; the result distinguishes a new addition from an already active catalog and lists the catalogs now in use. This does not install an AGF file.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `catalogName` | string | **Required** | Material catalog name without the .agf extension |

**Example arguments**

```json
{"catalogName": "SCHOTT"}
```

### zemax_export_glass_catalog

**Export.** Export filtered glasses to a new AGF catalog.

Preview the same selection with `zemax_filter_glasses` before exporting to a fresh name outside installed Glasscat trees. The writer retains complete selected AGF records in source order and reports the path, record count and byte size. It neither modifies the source catalogs nor activates the subset in the lens.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `catalogName` | string | **Required** | New catalog name without .agf |
| `outputDirectory` | string | **Required** | Explicit caller-owned output directory outside installed Glasscat directories |
| `sourceCatalogs` | string | **Required** | Comma-separated source catalogs |
| `distanceRadius` | number | Optional | Maximum distance |
| `dpgfMax` | number | Optional | Maximum dPgF |
| `dpgfMin` | number | Optional | Minimum dPgF |
| `dpgfTarget` | number | Optional | Target dPgF |
| `maxCost` | number | Optional | Maximum cost |
| `maxMeltFrequency` | integer | Optional | Maximum melt frequency |
| `maxWavelengthCoverage` | number | Optional | Maximum wavelength coverage |
| `minWavelengthCoverage` | number | Optional | Minimum wavelength coverage |
| `ndMax` | number | Optional | Maximum Nd |
| `ndMin` | number | Optional | Minimum Nd |
| `ndTarget` | number | Optional | Target Nd |
| `overwrite` | boolean | Optional · `false` | Overwrite existing |
| `preferredOnly` | boolean | Optional | Only preferred glasses |
| `tceMax` | number | Optional | Maximum TCE |
| `tceMin` | number | Optional | Minimum TCE |
| `vdMax` | number | Optional | Maximum Vd |
| `vdMin` | number | Optional | Minimum Vd |
| `vdTarget` | number | Optional | Target Vd |
| `wa` | number | Optional | Vd weight |
| `wn` | number | Optional | Nd weight |
| `wp` | number | Optional | dPgF weight |

**Example arguments**

```json
{
  "catalogName": "TrialCrowns",
  "sourceCatalogs": "SCHOTT",
  "outputDirectory": "C:\\Optics\\Trial",
  "ndMin": 1.516,
  "ndMax": 1.518,
  "overwrite": false
}
```

### zemax_filter_glasses

**Read.** Filter glasses by preferred state, optical coordinates, cost, TCE, coverage, and melt frequency.

Screen AGF records for a substitution shortlist; the catalog wavelength interval must span the requested band in micrometers. Results are ordered by the square root of the weighted sum of squared deviations in Nd, Vd and dPgF, not by price. Missing optical coordinates prevent a match to a finite distance radius, and no lens materials are changed.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `catalogs` | string | **Required** | Comma-separated catalog names |
| `distanceRadius` | number | Optional | Max weighted optical distance |
| `dpgfMax` | number | Optional | Maximum dPgF |
| `dpgfMin` | number | Optional | Minimum dPgF |
| `dpgfTarget` | number | Optional · `0` | Target dPgF |
| `maxCost` | number | Optional | Max BK7-relative cost |
| `maxMeltFrequency` | integer | Optional | Maximum melt frequency 1-5 |
| `maxWavelengthCoverage` | number | Optional | Maximum wavelength coverage in um |
| `minWavelengthCoverage` | number | Optional | Minimum wavelength coverage in um |
| `ndMax` | number | Optional | Maximum Nd |
| `ndMin` | number | Optional | Minimum Nd |
| `ndTarget` | number | Optional · `1.5168` | Target Nd |
| `preferredOnly` | boolean | Optional | Only preferred glasses |
| `tceMax` | number | Optional | Maximum TCE |
| `tceMin` | number | Optional | Minimum TCE |
| `vdMax` | number | Optional | Maximum Vd |
| `vdMin` | number | Optional | Minimum Vd |
| `vdTarget` | number | Optional · `64.17` | Target Vd |
| `wa` | number | Optional · `0.0001` | Vd weight |
| `wn` | number | Optional · `1` | Nd weight |
| `wp` | number | Optional · `100` | dPgF weight |

**Example arguments**

```json
{
  "catalogs": "SCHOTT,OHARA",
  "ndTarget": 1.5168,
  "vdTarget": 64.17,
  "dpgfTarget": 0,
  "distanceRadius": 0.04,
  "minWavelengthCoverage": 0.486,
  "maxWavelengthCoverage": 0.656
}
```

### zemax_get_glass_catalogs

**Read.** List glass catalog names installed in Glasscat.

Inspect the search directories and resolved AGF paths when a vendor catalog is missing or duplicated. For duplicate names the first search root wins, ignoring case. This inventory describes files on disk, not the catalogs enabled in the active lens.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_get_glasses

**Read.** List glasses and optical/manufacturing properties from catalogs.

Without nativeMaterial, the result lists parsed AGF records across the requested catalogs, including optical and manufacturing data where available. For a transmission check, give one catalog and an exact material name to query OpticStudio instead. The native result contains Nd, Vd and internal transmission fractions at specified wavelengths and sample thicknesses, not coated-element throughput.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `catalogs` | string | **Required** | Comma-separated catalog names |
| `nativeMaterial` | string | Optional | Exact material in one catalog for native Nd, Vd and transmission |

**Example arguments**

```json
{"catalogs": "SCHOTT", "nativeMaterial": "N-BK7"}
```

### zemax_get_refractive_indices

**Read.** Get configured spectral indices for exactly one transmissive surface or object.

Choose one transmissive sequential surface or NSC object and pair each index with the wavelength at the same position in the returned array. The separate catalog Nd is a reference value, not necessarily the index at the primary wavelength. Unresolved glass, MIRROR, ABSORB, IDEAL and missing or signed native index data are rejected.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | Optional | Non-sequential object, one-based |
| `surfaceNumber` | integer | Optional | Sequential surface, 1 through image |

**Example arguments**

```json
{"surfaceNumber": 2}
```

### zemax_remove_material_catalog

**Edit.** Remove a material catalog from the current optical system.

Check that no required material depends on the catalog before removing it from the active lens. The result reports whether it was in use and lists the remaining catalogs; an inactive name is a no-op. The installed AGF file is not deleted.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `catalogName` | string | **Required** | Material catalog name without the .agf extension |

**Example arguments**

```json
{"catalogName": "OHARA"}
```

### zemax_search_lens_catalogs

**Read.** Search installed stock lenses by vendor, EFL and EPD in mm; no insertion or load.

Use one installed vendor and strictly increasing EFL and positive EPD intervals in millimeters, regardless of current lens units. The search allows any element count and returns the total match count separately from the limited list of names, shapes, types and dimensions. No matches raises an error; no stock element is loaded or inserted.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `maxEfl` | number | **Required** | Maximum EFL (mm) |
| `maxEpd` | number | **Required** | Maximum EPD (mm) |
| `minEfl` | number | **Required** | Minimum EFL (mm) |
| `minEpd` | number | **Required** | Positive minimum EPD (mm) |
| `vendor` | string | **Required** | Installed vendor name, e.g. THORLABS |
| `limit` | integer | Optional · `10` | Maximum specifications returned; ≥ 1; ≤ 25 |

**Example arguments**

```json
{
  "vendor": "THORLABS",
  "minEfl": 40,
  "maxEfl": 60,
  "minEpd": 10,
  "maxEpd": 26,
  "limit": 3
}
```

[Back to the index](#find-a-tool)

## Rays and optical performance

[design_audit](#zemax_design_audit) · [performance_summary](#zemax_performance_summary) · [verify_spec](#zemax_verify_spec) · [batch_ray_trace](#zemax_batch_ray_trace) · [cardinal_points](#zemax_cardinal_points) · [chromatic_focal_shift](#zemax_chromatic_focal_shift) · [coating_response](#zemax_coating_response) · [diffraction_encircled_energy](#zemax_diffraction_encircled_energy) · [fft_mtf](#zemax_fft_mtf) · [fft_mtf_vs_field](#zemax_fft_mtf_vs_field) · [field_curvature_distortion](#zemax_field_curvature_distortion) · [geometric_encircled_energy](#zemax_geometric_encircled_energy) · [geometric_mtf](#zemax_geometric_mtf) · [geometric_mtf_vs_field](#zemax_geometric_mtf_vs_field) · [grid_distortion](#zemax_grid_distortion) · [lateral_color](#zemax_lateral_color) · [longitudinal_aberration](#zemax_longitudinal_aberration) · [opd_fan](#zemax_opd_fan) · [pupil_aberration_fan](#zemax_pupil_aberration_fan) · [ray_fan](#zemax_ray_fan) · [ray_trace](#zemax_ray_trace) · [relative_illumination](#zemax_relative_illumination) · [rms_spot](#zemax_rms_spot) · [seidel_coefficients](#zemax_seidel_coefficients) · [spot_diagram](#zemax_spot_diagram) · [spot_rms](#zemax_spot_rms) · [through_focus_mtf](#zemax_through_focus_mtf) · [wavefront_map](#zemax_wavefront_map)

### zemax_thermal_study

Standalone screening, single unconfigured centered Standard lens in mm. Fixed radii and gaps, no cemented pairs. Include current referenceC (default 20) in up to nine temperaturesC. Apply catalog TCE to glass radii and centers, native environment index adjustment at constant pressure, housingPpmPerK to air spaces except detector. Optional gaps list of surface and ppmPerK overrides. Detector fixed means constant final air space; housing scales it. Report mounted and radial centroid quick-focus spec results separately. Travel in mm is relative to mounted position at that temperature; compensated values outside travel are hypothetical. Missing thermal coefficients mean UNKNOWN; validity intervals and physical mounts unverified. No thermal optimization.

| Argument | Meaning |
| --- | --- |
| `request` | Required study settings and inline spec |

```json
{"request": {"catalog": "SCHOTT", "temperaturesC": [20, 40], "housingPpmPerK": 23, "detector": "housing", "travelLimitMm": 0.5, "spec": {"requirements": [{"metric": "efl", "id": "f", "min": 38, "max": 42}]}}}
```

### zemax_design_audit

**Read.** Owned standalone sequential copy, mm, up to 64 surfaces and 16 fields. Checks center and common-radius edge thickness, air clearance and overlap at 33 radii, slope, footprint, incidence, vignetting, tracing, axial paraxial focus offset and afocal intent. Primary wave, chief and four 95% pupil samples. Severity overrides keyed by check ID (info/warning/error). `NOT_EVALUATED` includes unknown first-surface incidence, dummy/stop splits and unsupported geometry (folds, mirrors, negative spaces, transforms, explicit apertures, aspheres). Findings are sampled warnings, not proof of interference or manufacturing clearance. No refocus.

| Parameter | Type | Required | Meaning |
| --- | --- | --- | --- |
| `policy` | object | No | configuration, minCenterMm, minEdgeMm, minAirMm, minApertureMarginMm, maxSlopeDeg, maxIncidenceDeg, maxVignettedPercent, maxFocusMm, expectAfocal, severity |

```json
{"policy":{"configuration":1,"minEdgeMm":0.4,"severity":{"edge":"error"}}}
```

### zemax_performance_summary

**Read.** Owned standalone sequential copy, existing focus and ray aiming. No optimization, saves or cache. Use focal mm designs. Defaults to current configuration, all configured fields and quick (efl, working_fno, total_track, rms_spot). Detailed adds bfl (axial infinity paraxial intercept from last vertex in air), rms_wfe, strehl (explicit extended Maréchal estimate only up to 0.1 waves monochromatic), distortion (signed F tan theta percent), relative_illumination (ratio), vignetting (percentage of five normalized pupil rays clipped after field factors; not area loss), mtf. Track is signed S1 to image; lengths mm except spot µm. Working F/# is real primary. Default polychromatic for MTF and RMS, primary otherwise. Distortion and illumination require monochromatic +Y angle fields. Sampling levels 1–3 mean 32/64/128 square grids for MTF or rings for RSCE/RWCE. MTF is unpolarized image modulation, linear interpolation inside native frequency range only. Huygens uses matching pupil and image grids. Split requests beyond 128 field measurements or 32 configured wavelengths. Missing data is not zero.

| Parameter | Type | Required | Meaning |
| --- | --- | --- | --- |
| `request` | object | No | profile, metrics, configurations, fields, wavelengths (one-based or primary/polychromatic), method, frequency, frequencyUnit, directions, sampling |

```json
{"request":{"metrics":["mtf"],"fields":[1,2,3],"wavelengths":[1,2,"polychromatic"],"frequency":60,"method":"fft"}}
```

### zemax_verify_spec

**Read.** Same constraints. Inline only. Unique IDs; min and/or max inclusive. Optional absolute transform for distortion. Each rule takes one wavelength, all specified fields/directions and configurations. Worst signed margin is distance to nearest bound, negative outside. FAIL dominates UNKNOWN then PASS. Inspect complete, missingSamples, raw metrics and evidence. Unsupported samples are UNKNOWN; invalid configuration rejects request. For metric operand supply operand object with operandType EFFL, CTVA or REAY and validated int1/int2/data1–4 as in evaluate_operand. Fingerprints cover core prescription and sampled contexts, not complete archives or dependencies.

| Parameter | Type | Required | Meaning |
| --- | --- | --- | --- |
| `spec` | object | Yes | Version 1.0, configurations and nonempty requirements; six contrast samples below |

```json
{"spec": {"schemaVersion": "1.0", "configurations": [1], "requirements": [{"id": "focal", "metric": "efl", "unit": "mm", "min": 15.8, "max": 16.2}, {"id": "speed", "metric": "working_fno", "unit": "1", "max": 2.9}, {"id": "contrast", "metric": "mtf", "method": "fft", "frequency": 60, "frequencyUnit": "cycles/mm", "fields": [1, 2, 3], "wavelength": "polychromatic", "directions": ["S", "T"], "aggregation": "all", "min": 0.3}, {"id": "dist", "metric": "distortion", "transform": "absolute", "unit": "percent", "fields": [2, 3], "max": 2.0}]}}
```

### zemax_batch_ray_trace

**Analysis.** Trace normalized or direct sequential rays, optionally polarized.

Trace up to 10,000 rays at one wavelength and destination; compare ray_count with requested_ray_count and check each error_code and any vignette_code. Normalized input uses field and pupil coordinates; direct input needs a positive startSurface before the target, XYZ in lens units and a unit LMN direction. Only normalized unpolarized tracing supports Paraxial. Polarized modes take unit-norm Jones amplitudes followed by phases in degrees and return complex electric-field components and intensity.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `rays` | array of array of number | **Required** | [Hx,Hy,Px,Py] or direct [X,Y,Z,L,M,N] |
| `jones` | array of number | Optional | Polarized modes only: unit Jx Jy and phases in degrees |
| `mode` | string | Optional · `"normalized"` | Ray input and polarization; `normalized`, `direct`, `polarized`, `directPolarized` |
| `rayType` | string | Optional · `"Real"` | Real or Paraxial |
| `startSurface` | integer | Optional | Direct mode only, positive start surface |
| `toSurface` | integer | Optional · `-1` | -1 means image |
| `wavelength` | integer | Optional · `1` | Wavelength number |

**Example arguments**

```json
{
  "mode": "normalized",
  "rays": [
    [
      0,
      0.7,
      0,
      0
    ],
    [
      0,
      0.7,
      0,
      0.9
    ],
    [
      0,
      0.7,
      0,
      -0.9
    ]
  ],
  "wavelength": 1,
  "rayType": "Real",
  "toSurface": -1
}
```

### zemax_cardinal_points

**Analysis.** Calculate focal lengths, principal planes, and other cardinal points.

Select a configured wavelength row, not a wavelength in micrometers. The handler temporarily makes that row primary and restores the previous selection afterward. Read the object- and image-space columns in the native text report separately; principal-plane offsets and focal lengths in lens units are not interchangeable with the mechanical clearance behind the last element.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `wavelength` | integer | Optional · `1` | Wavelength number |

**Example arguments**

```json
{"wavelength": 2}
```

### zemax_chromatic_focal_shift

**Analysis.** Calculate longitudinal chromatic focal shift versus wavelength.

Configure a wavelength band before comparing axial color. The native FocalShiftDiagram series pairs wavelength in micrometers with longitudinal focus shift in lens units, including samples between configured wavelengths. Compare the maximum minus minimum shift with the available focus tolerance; the curve does not measure transverse color.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_coating_response

**Analysis.** Inward S/P reflection and transmission, 0-60 degrees; owned standalone only.

Use a physical sequential surface and a configured wavelength row in an owned standalone session; the analysis runs on a copy of the current configuration. The 401 inward-incidence samples are spaced by 0.15 degrees and give separate S and P reflected and transmitted power fractions, not amplitudes or percentages. The handler checks the 30-degree values against an independent native surface calculation, including for a bare interface.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | Physical LDE surface, excluding image; ≥ 1 |
| `wavelength` | integer | Optional · `1` | One-based configured wavelength; ≥ 1 |

**Example arguments**

```json
{"surfaceNumber": 2, "wavelength": 1}
```

### zemax_diffraction_encircled_energy

**Analysis.** Calculate FFT diffraction encircled energy versus radius.

Compare all fields with all configured wavelengths selected. For an 80% energy requirement, locate the first radius where the field curve reaches 0.8 and double it for a detector diameter in the native radial units. Distinguish the diffraction reference from the field curves and increase sampling to check convergence near the crossing.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `sampling` | integer | Optional · `3` | Sampling level 1-6 |
| `useDashes` | boolean | Optional · `false` | Use dashes reference |

**Example arguments**

```json
{"sampling": 3, "useDashes": false}
```

### zemax_fft_mtf

**Analysis.** Calculate diffraction FFT MTF curves for all fields.

Set frequency to the upper end of the sweep, not a single evaluation point, and check that the system uses the intended MTF units. Read contrast at the target frequency from each field's x and y_columns, interpolating between samples if necessary. Compare tangential and sagittal modulation at the same frequency and repeat at a higher sampling level before accepting a marginal result.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `frequency` | number | **Required** | Maximum cycles/mm |
| `sampling` | integer | Optional · `3` | Sampling level 1-6 |
| `wavelength` | integer | Optional · `0` | 0 for polychromatic |

**Example arguments**

```json
{"frequency": 100, "wavelength": 0, "sampling": 3}
```

### zemax_fft_mtf_vs_field

**Analysis.** Calculate polychromatic FFT MTF versus Y field for up to six frequencies.

Supply at least one positive frequency, for example half and full detector Nyquist in cycles/mm for a system using those units. The sweep selects all wavelengths and reports modulation against relative field, so an x value of 1 denotes full field rather than one degree. Use the curves to locate the first field that falls below the contrast requirement.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `frequency1` | number | Optional · `0` | Spatial frequency 1; 0 skips |
| `frequency2` | number | Optional · `0` | Spatial frequency 2; 0 skips |
| `frequency3` | number | Optional · `0` | Spatial frequency 3; 0 skips |
| `frequency4` | number | Optional · `0` | Spatial frequency 4; 0 skips |
| `frequency5` | number | Optional · `0` | Spatial frequency 5; 0 skips |
| `frequency6` | number | Optional · `0` | Spatial frequency 6; 0 skips |
| `sampling` | integer | Optional · `3` | Sampling level 1-6 |

**Example arguments**

```json
{"frequency1": 25, "frequency2": 50, "sampling": 3}
```

### zemax_field_curvature_distortion

**Analysis.** Calculate tangential/sagittal field curvature and distortion.

Use f_tan_theta for rectilinear imaging or f_theta for a scan lens with image height proportional to angle. Compare the tangential and sagittal focus shifts in lens units at the same field to assess astigmatic separation. Read distortion separately as a percentage relative to the chosen projection; changing the reference changes the reported error, not the lens.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `distortionType` | string | Optional · `"f_tan_theta"` | f_tan_theta or f_theta |

**Example arguments**

```json
{"distortionType": "f_tan_theta"}
```

### zemax_geometric_encircled_energy

**Analysis.** Calculate ray-based geometric encircled energy versus radius.

Use the cumulative ray-energy fraction at a detector radius to compare geometric blur across fields with all wavelengths selected. A diffraction-limit overlay is a reference, not diffraction propagation; enable scatterRays only when scattered rays belong in the comparison. The handler echoes scaleByDiffractionLimit but does not apply it to the native settings, so do not assume the returned radius axis has been rescaled.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `sampling` | integer | Optional · `3` | Sampling level 1-6 |
| `scaleByDiffractionLimit` | boolean | Optional · `false` | Scale by diffraction limit |
| `scatterRays` | boolean | Optional · `false` | Use scatter rays |
| `showDiffractionLimit` | boolean | Optional · `true` | Include diffraction limit |
| `useDashes` | boolean | Optional · `false` | Use dashes reference |

**Example arguments**

```json
{"sampling": 3, "showDiffractionLimit": true, "scatterRays": false}
```

### zemax_geometric_mtf

**Analysis.** Calculate geometric MTF curves for all fields.

Use the all-field frequency sweep to screen contrast loss from geometric ray spread at fixed 128 by 128 sampling. The default excludes diffraction; multiplying by the diffraction limit is an approximation, not an FFT or Huygens calculation. Compare modulation at the same spatial frequency and wavelength selection when checking the approximation against diffraction MTF.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `maxFrequency` | number | Optional · `100` | Maximum cycles/mm |
| `multiplyByDiffractionLimit` | boolean | Optional · `false` | Multiply by diffraction limit |
| `wavelength` | integer | Optional · `0` | 0 for polychromatic |

**Example arguments**

```json
{"maxFrequency": 50, "wavelength": 0, "multiplyByDiffractionLimit": false}
```

### zemax_geometric_mtf_vs_field

**Analysis.** Calculate geometric MTF versus field for up to six frequencies.

Choose one to six positive spatial frequencies to compare polychromatic ray-based contrast across the Y field; leaving all slots at zero is invalid. The wrapper fixes sampling at 128 by 128 and returns modulation versus relative field, not versus frequency. Match the frequency slots in the FFT field sweep to see where diffraction changes the assessment.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `frequency1` | number | Optional · `0` | Spatial frequency 1; 0 skips |
| `frequency2` | number | Optional · `0` | Spatial frequency 2; 0 skips |
| `frequency3` | number | Optional · `0` | Spatial frequency 3; 0 skips |
| `frequency4` | number | Optional · `0` | Spatial frequency 4; 0 skips |
| `frequency5` | number | Optional · `0` | Spatial frequency 5; 0 skips |
| `frequency6` | number | Optional · `0` | Spatial frequency 6; 0 skips |

**Example arguments**

```json
{"frequency1": 10, "frequency2": 25, "frequency3": 50}
```

### zemax_grid_distortion

**Analysis.** Read predicted and real image positions in mm from the English native distortion report.

Use a focal sequential system in millimeters with angular fields and an English native report using decimal points. Field width is the full horizontal span in degrees; the number of points per side is twice gridNumber plus three. Subtract predicted from real XY positions to obtain displacement in millimeters, distinct from distortion_percent. The positions come from rounded report text, so use direct ray tracing for finer comparisons.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `fieldWidth` | number | **Required** | Full angular field width in degrees |
| `aspect` | number | Optional · `1.0` | Vertical/horizontal aspect |
| `gridNumber` | integer | Optional · `3` | Native index 1..7 (5..17 points across) |
| `method` | integer | Optional · `0` | Native method 0 or 1 |
| `wavelength` | integer | Optional · `1` | One-based wave |

**Example arguments**

```json
{"fieldWidth": 14, "aspect": 0.75, "gridNumber": 5, "method": 0, "wavelength": 1}
```

### zemax_lateral_color

**Analysis.** Calculate lateral color versus field.

Configure multiple wavelengths and a nonzero field before inspecting transverse image registration. Compare the signed wavelength-dependent shifts at the same relative field, especially near the edge, using the native image-height units. The separation between color curves measures lateral displacement, not the axial refocus needed to bring each color into focus.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_longitudinal_aberration

**Analysis.** Calculate longitudinal aberration versus pupil position.

Read longitudinal focus error in lens units against normalized pupil position for the configured spectrum. A change from paraxial to marginal zones within one wavelength indicates spherical aberration; separation between wavelengths at a common zone indicates axial color. Compare the full curve rather than relying on the marginal ray alone.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_opd_fan

**Analysis.** Calculate optical-path-difference fans for all fields and wavelengths.

Compare optical path difference in waves along normalized pupil cuts for all configured fields and wavelengths. Use the fan descriptions to pair orthogonal cuts at each field and look for curvature or asymmetry that grows off axis. These one-dimensional cuts do not establish full-pupil RMS wavefront error; use a masked wavefront map for that measurement.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_pupil_aberration_fan

**Analysis.** Calculate entrance-pupil aberration fans.

Inspect the entrance-pupil mapping across normalized pupil cuts for every field and wavelength, especially in wide-angle designs. Compare the edge departures with the center under the current ray-aiming setting; repeat with the same field normalization when assessing an aiming change. The fan measures pupil error, not transverse blur at the detector.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_ray_fan

**Analysis.** Calculate transverse ray aberration fans for all fields and wavelengths.

Read transverse intercept error against normalized pupil coordinate for the two fan directions at each field. Compare the wavelength columns at equal pupil positions to separate color offsets from changes in fan shape. Use the native transverse units, typically micrometers for a focal millimeter lens; the curve height is not an RMS spot radius.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_ray_trace

**Analysis.** Trace one normalized sequential ray.

Set both pupil coordinates to zero for a chief ray and vary normalized field coordinates rather than entering degrees. This real, unpolarized trace uses surface zero as an image shortcut and returns the intercept in lens units, direction cosines and intensity. Check success, error_code and vignette_code before using the intercept; OPD computation is disabled even though an opd field is present.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `hx` | number | Optional · `0` | Normalized field X |
| `hy` | number | Optional · `0` | Normalized field Y |
| `px` | number | Optional · `0` | Normalized pupil X |
| `py` | number | Optional · `0` | Normalized pupil Y |
| `surface` | integer | Optional · `0` | 0 traces to image |
| `wavelength` | integer | Optional · `1` | Wavelength number |

**Example arguments**

```json
{"hx": 0, "hy": 0.7, "px": 0, "py": 0, "wavelength": 1, "surface": 0}
```

### zemax_relative_illumination

**Analysis.** Calculate relative illumination and effective F-number versus field.

Use a nonzero field range to assess brightness falloff with all wavelengths selected. Compare the relative illumination column with its central value and read the effective f-number separately; the latter is not a power fraction. This is a field-dependent comparison, not an absolute detector irradiance prediction.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_rms_spot

**Analysis.** Calculate an RMS spot radius for a normalized field point.

Evaluate a normalized field directly with RSCE for a centroid reference or RSCH for a chief-ray reference, without changing field rows or inserting a merit operand. The radius is in lens units, so multiply millimeters by 1000 before comparing with a micrometer spot scan. Use 1–20 Gaussian rings; rectangular grid sampling is unsupported.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `hx` | number | Optional · `0` | Normalized field X |
| `hy` | number | Optional · `0` | Normalized field Y |
| `reference` | string | Optional · `"centroid"` | centroid or chief |
| `sampling` | integer | Optional · `3` | Rings or grid size |
| `useGrid` | boolean | Optional · `false` | Leave false; rectangular sampling is not implemented |
| `wavelength` | integer | Optional · `0` | 0 for polychromatic |

**Example arguments**

```json
{
  "hx": 0,
  "hy": 0.7,
  "wavelength": 0,
  "reference": "centroid",
  "sampling": 5,
  "useGrid": false
}
```

### zemax_seidel_coefficients

**Analysis.** Calculate third-order Seidel and chromatic aberration coefficients.

Select a configured wavelength explicitly for a repeatable third-order aberration budget. In the native text report, compare signed surface contributions in columns such as SPHA and COMA with their totals to identify cancellation between elements. Confirm suspected problems with real-ray fans, since small third-order totals do not rule out higher-order residuals.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `wavelength` | integer | Optional · `0` | 0 for primary |

**Example arguments**

```json
{"wavelength": 2}
```

### zemax_spot_diagram

**Analysis.** Calculate spot-size analysis for one field.

Select one configured field and 1–20 rings to obtain a single Standard Spot row with RMS and geometric radii, not individual ray coordinates. The geometric radius is sensitive to outlying rays, so repeat with denser sampling if it greatly exceeds the RMS radius. Wavelength zero selects all wavelengths but reads result slot 1; use an explicit wavelength for an unambiguous monochromatic comparison.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `field` | integer | Optional · `1` | One-based field |
| `rings` | integer | Optional · `3` | Gaussian rings |
| `wavelength` | integer | Optional · `0` | 0 for polychromatic |

**Example arguments**

```json
{"field": 2, "wavelength": 1, "rings": 5}
```

### zemax_spot_rms

**Analysis.** Legacy RMS spot radius analysis for every field.

Use the Standard Spot table to rank field and wavelength combinations by RMS radius, then inspect the geometric radius for outlying rays. The handler reads up to 256 fields and 256 wavelengths in field-major order; verify the returned counts before assuming complete coverage. These are individual native spot results, not one weighted polychromatic radius per field.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_through_focus_mtf

**Analysis.** Native through-focus modulation, focal mm and cycles/mm only. Does not refocus.

Use a focal millimeter system with MTF units of cycles/mm and choose a symmetric focus half-range in millimeters. The odd plane count controls native calculations, not the number of displayed samples, which may be interpolated; Huygens requires sampling level 3. Compare tangential and sagittal peak_focus values and widen the range if boundary_peak is true. The scan runs on a copy without moving the original image plane.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `frequency` | number | **Required** | Spatial frequency in cycles/mm |
| `deltaFocus` | number | Optional · `0.05` | Half-range in mm |
| `field` | integer | Optional · `1` | One-based field |
| `method` | string | Optional · `"fft"` | Analysis family; `fft`, `huygens`, `geometric` |
| `numberOfSteps` | integer | Optional · `11` | Odd native focus planes 3..51, not display point count |
| `sampling` | integer | Optional · `3` | Level 1..3 = 32, 64 or 128; Huygens requires 3 (128 pupil and image) |
| `wavelength` | integer | Optional · `0` | Zero polychromatic or one-based wave |

**Example arguments**

```json
{
  "frequency": 50,
  "deltaFocus": 0.05,
  "numberOfSteps": 11,
  "method": "fft",
  "sampling": 2,
  "field": 2,
  "wavelength": 2
}
```

### zemax_wavefront_map

**Analysis.** Exit pupil wavefront in waves with a validity mask; focal mm systems, image only.

Use a focal millimeter system and select a single field and wavelength at the image surface. The full exit-pupil grid reports waves with Y increasing down the row index and X increasing across columns. Exclude null cells using valid_mask before computing RMS or peak-to-valley error, and keep tilt removal and primary-wavelength referencing consistent across comparisons.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `field` | integer | Optional · `1` | One-based field |
| `referenceToPrimary` | boolean | Optional · `false` | Reference to primary wavelength |
| `removeTilt` | boolean | Optional · `false` | Remove tilt |
| `sampling` | integer | Optional · `1` | Level 1..3 = 32, 64 or 128 |
| `surfaceNumber` | integer | Optional · `-1` | Image only (-1) |
| `wavelength` | integer | Optional · `1` | One-based wave |

**Example arguments**

```json
{
  "surfaceNumber": -1,
  "field": 2,
  "wavelength": 1,
  "sampling": 2,
  "removeTilt": true,
  "referenceToPrimary": true
}
```

[Back to the index](#find-a-tool)

## Imaging and exchange

[analysis_series](#zemax_analysis_series) · [export_analysis](#zemax_export_analysis) · [export_cad](#zemax_export_cad) · [export_layout](#zemax_export_layout) · [fft_psf](#zemax_fft_psf) · [generate_critical_rayset](#zemax_generate_critical_rayset) · [geometric_image_analysis](#zemax_geometric_image_analysis) · [huygens_mtf](#zemax_huygens_mtf) · [huygens_mtf_vs_field](#zemax_huygens_mtf_vs_field) · [huygens_psf](#zemax_huygens_psf) · [image_simulation](#zemax_image_simulation) · [line_edge_spread](#zemax_line_edge_spread) · [mtf_map](#zemax_mtf_map) · [pop](#zemax_pop) · [psf_cross_section](#zemax_psf_cross_section) · [rms_vs_field](#zemax_rms_vs_field) · [rms_vs_focus](#zemax_rms_vs_focus) · [run_analysis](#zemax_run_analysis) · [zernike_coefficients](#zemax_zernike_coefficients) · [zernike_vs_field](#zemax_zernike_vs_field)

### zemax_analysis_series

**Analysis.** Run an allowlisted series analysis and return decimated curves. See the [generic analysis list](#analysis-interfaces-covered-partial-and-missing).

Use an allowlisted name such as FftMtf or RayFan to preview native curves without retrieving grids. Each series pairs x with one or more y_columns and reports source_point_count and decimated. A limit of 2–2000 retains both endpoints but can miss narrow peaks; 1 returns only the first sample.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `analysisType` | string | **Required** | ZOSAPI AnalysisIDM member |
| `maxPoints` | integer | Optional · `40` | Approximate max points per curve |

**Example arguments**

```json
{"analysisType": "FftMtf", "maxPoints": 80}
```

### zemax_export_analysis

**Export.** Export an analysis result as text or structured data. See the [generic analysis list](#analysis-interfaces-covered-partial-and-missing).

This runs an allowlisted analysis afresh with native settings rather than saving a previous wrapper response. Use text for the native report, JSON for bounded series and grids, or CSV for line data indexed by series, column and point; BMP is unsupported. Supply a fresh filename because structured writes can replace an existing file, then check the returned path and size_bytes.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `analysisType` | string | **Required** | Analysis identifier |
| `filePath` | string | **Required** | Destination path |
| `format` | string | Optional · `"text"` | text, json or csv; bmp is rejected |

**Example arguments**

```json
{
  "analysisType": "FftMtf",
  "format": "json",
  "filePath": "C:\\Optics\\Trial\\mtf-review-01.json"
}
```

### zemax_export_cad

**Export.** Export a sequential surface range as STEP solids in the current configuration without rays. Owned standalone.

In an owned standalone session, select at least two physical sequential surfaces spanning complete elements, excluding object and image. The export uses a copy of the active configuration and omits dummy surfaces, footprints and rays. Choose a new STEP file in an existing local folder; the handler checks the file signature and reports face, closed-shell and solid counts for output up to 64 MiB.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | New absolute .step path in a caller-owned local folder; no overwrite |
| `firstSurface` | integer | **Required** | First physical surface, one-based |
| `lastSurface` | integer | **Required** | Last physical surface, inclusive, before image |

**Example arguments**

```json
{
  "firstSurface": 1,
  "lastSurface": 2,
  "filePath": "C:\\Optics\\Trial\\front-element-01.step"
}
```

### zemax_export_layout

**Export.** Export an 800 x 480 sequential cross-section PNG with all fields and wavelengths. Owned standalone; requires images extra.

Use an owned standalone sequential system with the images extra installed and choose a new PNG in an existing local folder. The native cross-section runs on a copy of the current configuration from surface 1 through the image, with the ray count fixed at five. The handler verifies the RGB pixels after encoding and returns the surface range, dimensions and byte count rather than an editable drawing.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | New absolute .png path in a caller-owned local folder; no overwrite |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\lens-section-01.png"}
```

### zemax_fft_psf

**Analysis.** Calculate a diffraction FFT point-spread function.

Select a field row and use wavelength zero for the polychromatic point image. The pupil and output sampling levels independently select square sizes from 32 to 1024, doubling per level. Inspect source_shape and decimated before measuring the core: grids over 20,000 cells are subsampled, so multiply native dx and dy by column_step and row_step respectively.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `field` | integer | Optional · `1` | One-based field |
| `imageSampling` | integer | Optional · `3` | Image sampling level |
| `sampling` | integer | Optional · `3` | Sampling level |
| `wavelength` | integer | Optional · `0` | 0 for polychromatic |

**Example arguments**

```json
{"field": 1, "wavelength": 0, "sampling": 2, "imageSampling": 3}
```

### zemax_generate_critical_rayset

**Export.** Export chief and marginal .crs from an owned standalone copy. Premium/Enterprise, sequential mm, one configuration, Real aiming, FloatByStop, all fields and wavelengths (up to 1024 pairs); missing or vignetted rays rejected.

Use an owned Premium or Enterprise standalone session with one sequential configuration in millimeters, Real aiming and a floating stop aperture. Each of up to 1024 field/wavelength pairs must produce one chief and four marginal rays; duplicate wavelengths or incomplete bundles prevent export. Choose a new CRS file in a private local folder outside OpticStudio and Zemax data directories and verify ray_count against five times the pair count.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | New absolute .crs path in a caller-owned local folder; no overwrite |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\critical-bundles-01.crs"}
```

### zemax_geometric_image_analysis

**Analysis / Export.** Run geometric image analysis and return/export the image grid.

Use FalseColor to inspect the ray-based image grid for a selected field; a value of 100 for raysX1000 requests 100,000 rays. Increase the count up to one million to distinguish sampling noise from persistent image structure. Supplying a fresh filePath also writes the bounded result as JSON, not a rendered color image; check the grid's decimated flag before measuring features.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `field` | integer | Optional · `1` | One-based field |
| `filePath` | string | Optional | Optional export path |
| `raysX1000` | integer | Optional · `100` | Ray count in thousands |
| `showAs` | string | Optional | Display mode |
| `wavelength` | integer | Optional · `0` | 0 for polychromatic |

**Example arguments**

```json
{
  "field": 1,
  "wavelength": 0,
  "raysX1000": 100,
  "showAs": "FalseColor",
  "filePath": "C:\\Optics\\Trial\\geometric-grid-01.json"
}
```

### zemax_huygens_mtf

**Analysis.** Calculate Huygens MTF by direct pupil integration.

Use this modulation sweep to check an FFT result at the same field, wavelength and configuration; explicitly select the configuration because the default is 1. Set field to zero to compare all fields and start with automatic image spacing. If contrast changes with sampling, refine the pupil and image grids independently and check the image pitch in micrometers before interpreting the high-frequency response.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `maximumFrequency` | number | **Required** | Maximum spatial frequency |
| `configuration` | integer | Optional · `1` | One-based configuration |
| `field` | integer | Optional · `1` | Zero for all or one-based field |
| `imageDelta` | number | Optional · `0` | Image spacing in micrometers; zero uses default |
| `imageSampling` | integer | Optional · `3` | Image sampling level 1-6 |
| `pupilSampling` | integer | Optional · `3` | Pupil sampling level 1-6 |
| `useDashes` | boolean | Optional · `false` | Use dashed reference |
| `usePolarization` | boolean | Optional · `false` | Use polarization |
| `wavelength` | integer | Optional · `0` | Zero for polychromatic or one-based wavelength |

**Example arguments**

```json
{
  "maximumFrequency": 50,
  "field": 2,
  "wavelength": 2,
  "configuration": 1,
  "pupilSampling": 3,
  "imageSampling": 3,
  "imageDelta": 0,
  "usePolarization": false
}
```

### zemax_huygens_mtf_vs_field

**Analysis.** Native Huygens modulation along +Y for two increasing frequencies in cycles/mm.

Use a focal millimeter system with angular fields, no more than 64 field rows and MTF units of cycles/mm. Select one wavelength and two strictly increasing frequencies; the native scan uses 128 by 128 sampling with polarization off and vignetting factors removed. Each frequency produces a labeled series against relative positive Y field, not degrees.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `frequency1` | number | **Required** | ≥ 0.01; ≤ 1000 |
| `frequency2` | number | **Required** | ≥ 0.01; ≤ 1000 |
| `wavelength` | integer | Optional · `1` | ≥ 1 |

**Example arguments**

```json
{"frequency1": 10, "frequency2": 20, "wavelength": 2}
```

### zemax_huygens_psf

**Analysis.** Calculate a Huygens point-spread function.

For a demanding off-axis field, compare the directly integrated point image with the FFT result using the same wavelength selection. Increase pupilSampling to test the integration and imageSampling to test the output grid. Compare profiles in physical coordinates rather than by array index, accounting for native grid spacing and any row or column subsampling.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `includeWidths` | boolean | Optional | Measure X/Y widths on an owned scratch system |
| `imageDeltaUm` | number | Optional | Image step for widths, um; 0 automatic |
| `field` | integer | Optional · `1` | One-based field |
| `imageSampling` | integer | Optional · `3` | Image sampling |
| `pupilSampling` | integer | Optional · `3` | Pupil sampling |
| `wavelength` | integer | Optional · `0` | 0 for polychromatic |

**Example arguments**

```json
{"field": 2, "wavelength": 1, "pupilSampling": 3, "imageSampling": 3}
```

### zemax_image_simulation

**Export.** Simulate an installed BMP as a new PNG. Temporary Zemax Images write; owned standalone, images extra, focal mm angle system, field 1 and waves 1-3.

Use an owned standalone non-project sequential lens with focal imaging, millimeter units, angular fields and at least three wavelengths, plus the images extra. Choose an installed RGB BMP by basename and explicitly permit one temporary PNG in Zemax Images; the final PNG must be new and outside that directory. The simulation uses field 1, wavelengths 1–3 and a 5 by 5 diffraction PSF grid without relative illumination. Check the returned pixel pitch in millimeters, RGB extrema and temporary_image_removed flag.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `confirmTemporaryImage` | boolean | **Required** | Allow one temporary PNG in Zemax Images, removed after use |
| `filePath` | string | **Required** | New absolute PNG outside the Images folder |
| `fieldHeight` | number | Optional · `20.0` | Full source height in degrees; > 0; ≤ 90 |
| `inputFile` | string | Optional · `"RGB_CIRCLES.BMP"` | Trusted RGB BMP basename already in Zemax Images |
| `pixelSize` | number | Optional · `0.4` | Square pixel pitch in mm; ≥ 0.0001; ≤ 10 |
| `xPixels` | integer | Optional · `120` | ≥ 16; ≤ 1024 |
| `yPixels` | integer | Optional · `100` | ≥ 16; ≤ 1024 |

**Example arguments**

```json
{
  "inputFile": "RGB_CIRCLES.BMP",
  "fieldHeight": 20,
  "pixelSize": 0.32,
  "xPixels": 160,
  "yPixels": 128,
  "confirmTemporaryImage": true,
  "filePath": "C:\\Optics\\Trial\\rgb-projection-01.png"
}
```

### zemax_line_edge_spread

**Analysis.** Incoherent FFT X line or edge response versus Y position in micrometers.

For one field and wavelength in a focal millimeter system, select line to measure response width or edge to measure the 10–90% transition. The X-oriented feature is sampled across Y in micrometers using an incoherent, unpolarized 64 by 64 FFT calculation. The edge response corresponds to the normalized integral of the line response, not a central cut through the PSF.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `field` | integer | Optional · `1` | ≥ 1 |
| `spread` | string | Optional · `"line"` | `line`, `edge` |
| `wavelength` | integer | Optional · `1` | ≥ 1 |

**Example arguments**

```json
{"field": 1, "wavelength": 2, "spread": "edge"}
```

### zemax_mtf_map

**Analysis.** FFT average MTF over a 7 by 5 angular field centered at field 1; cycles/mm.

Use a focal millimeter system with angular fields, at most 64 field rows and MTF units of cycles/mm. Width and height are full angular spans in degrees about field 1, which need not be on axis. The 64 by 64 FFT calculation returns average modulation in five Y rows and seven X columns; exclude null cells using valid_mask rather than treating them as zero contrast.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `frequency` | number | **Required** | ≥ 0.01; ≤ 1000 |
| `height` | number | Optional · `6` | See usage above |
| `wavelength` | integer | Optional · `1` | ≥ 1 |
| `width` | number | Optional · `10` | See usage above |

**Example arguments**

```json
{"frequency": 20, "width": 10, "height": 6, "wavelength": 2}
```

### zemax_pop

**Analysis.** Run Physical Optics Propagation (POP).

Choose a nondecreasing surface range and one field and wavelength to inspect the propagated beam at the end surface. Specify actual X and Y sample counts, each a power of two from 32 to 1024, rather than sampling levels. The first two beam parameters depend on the selected beam model; check the irradiance grid for clipping and verify convergence before interpreting beam width or phase.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `endSurface` | integer | **Required** | End surface |
| `startSurface` | integer | **Required** | Start surface |
| `beamParameter1` | number | Optional | Beam parameter 1 |
| `beamParameter2` | number | Optional | Beam parameter 2 |
| `beamType` | string | Optional · `"GaussianWaist"` | Beam type |
| `dataType` | string | Optional · `"Irradiance"` | Irradiance, phase, etc |
| `field` | integer | Optional · `1` | One-based field |
| `samplingX` | integer | Optional · `128` | X sampling |
| `samplingY` | integer | Optional · `128` | Y sampling |
| `wavelength` | integer | Optional · `1` | One-based wavelength |

**Example arguments**

```json
{
  "startSurface": 1,
  "endSurface": 3,
  "field": 1,
  "wavelength": 1,
  "beamType": "GaussianWaist",
  "samplingX": 128,
  "samplingY": 128,
  "dataType": "Irradiance"
}
```

### zemax_psf_cross_section

**Analysis.** Normalized FFT PSF central X section in micrometers.

Use a focal millimeter system and select one field and wavelength for a linear X cut through the FFT point image. The fixed 64 by 64 unpolarized calculation returns normalized intensity versus position in micrometers. Use the half-maximum crossings to estimate core width, not total energy or absolute irradiance.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `field` | integer | Optional · `1` | ≥ 1 |
| `wavelength` | integer | Optional · `1` | ≥ 1 |

**Example arguments**

```json
{"field": 1, "wavelength": 2}
```

### zemax_rms_vs_field

**Analysis.** Centroid RMS spot radius in micrometers versus +Y field angle.

Use a focal millimeter system with angular fields and at most 64 field rows. For one configured wavelength, the positive Y scan removes vignetting factors and uses centroid-referenced Gaussian quadrature at density 3. Read spot radius in micrometers against field angle in degrees, not the normalized field coordinates used by `zemax_rms_spot`.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `wavelength` | integer | Optional · `1` | ≥ 1 |

**Example arguments**

```json
{"wavelength": 2}
```

### zemax_rms_vs_focus

**Analysis.** Centroid RMS spot radius in micrometers versus focus shift in mm.

Use a focal millimeter lens with angular fields and at most 64 field rows; set increasing focus bounds within ±10 mm. Each labeled field curve gives centroid RMS radius in micrometers against image-plane shift in millimeters at the selected wavelength. Compare the minima to choose a common focus and widen the scan if a minimum falls on a boundary; the analysis does not refocus the lens.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `maximumFocus` | number | Optional · `0.1` | See usage above |
| `minimumFocus` | number | Optional · `-0.1` | See usage above |
| `wavelength` | integer | Optional · `1` | ≥ 1 |

**Example arguments**

```json
{"wavelength": 1, "minimumFocus": -0.2, "maximumFocus": 0.2}
```

### zemax_run_analysis

**Analysis.** Run an allowlisted AnalysisIDM by name and extract sample results. See the [generic analysis list](#analysis-interfaces-covered-partial-and-missing).

Choose a supported native name such as RayFan or FftMtf; matching ignores case, but the full AnalysisIDM enumeration is not available. This uses native settings and returns available series, grids or report content rather than exposing analysis-specific controls. Check decimated and source_shape before quantitative use, and prefer a dedicated wrapper for specialized results such as Standard Spot radii.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `analysisType` | string | **Required** | ZOSAPI AnalysisIDM member |

**Example arguments**

```json
{"analysisType": "RayFan"}
```

### zemax_zernike_coefficients

**Analysis.** 37 Standard Zernike terms in waves at the image, full circular pupil.

For a focal millimeter lens, select one field and one wavelength for a 64 by 64 image-surface fit. The parser expects an English report with all 37 Standard terms in waves over a centered unit pupil, not Fringe or annular numbering. Inspect rms_fit_error before interpreting individual coefficients; it measures the residual of the fit, not total wavefront RMS.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `field` | integer | Optional · `1` | ≥ 1 |
| `wavelength` | integer | Optional · `1` | ≥ 1 |

**Example arguments**

```json
{"field": 1, "wavelength": 2}
```

### zemax_zernike_vs_field

**Analysis.** One Standard Zernike term in waves versus +Y field angle.

Use a focal millimeter lens with angular fields, at most 64 field rows and an English native report. The scan fits all 37 Standard terms at 11 positions along positive Y, then returns only the requested coefficient in waves against field angle in degrees. Track term 4 for defocus and compare the on-axis value with a single-field fit at the same wavelength.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `term` | integer | Optional · `4` | ≥ 1; ≤ 37 |
| `wavelength` | integer | Optional · `1` | ≥ 1 |

**Example arguments**

```json
{"term": 4, "wavelength": 2}
```

[Back to the index](#find-a-tool)

## Merit functions and operands

[add_operand](#zemax_add_operand) · [evaluate_operand](#zemax_evaluate_operand) · [forbes_merit_function](#zemax_forbes_merit_function) · [get_merit_function](#zemax_get_merit_function) · [load_merit_function_file](#zemax_load_merit_function_file) · [merit_value](#zemax_merit_value) · [merit_wizard](#zemax_merit_wizard) · [operand_help](#zemax_operand_help) · [optimization_wizard](#zemax_optimization_wizard) · [remove_operand](#zemax_remove_operand) · [save_merit_function_file](#zemax_save_merit_function_file) · [search_operands](#zemax_search_operands)

### zemax_add_operand

**Edit.** Add an optimization operand to the merit function.

Add an engineering target to the current MFE, such as a 50-lens-unit effective focal length at wavelength 1. Supply only parameters active for that mnemonic; the handler removes the new row if parameter assignment fails. Check the returned row and recalculate the merit before judging the target's effect.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `operandType` | string | **Required** | Operand mnemonic such as EFFL, MTFT, or RSCE |
| `data1` | number | Optional | Data parameter 1 |
| `data2` | number | Optional | Data parameter 2 |
| `data3` | number | Optional | Data parameter 3 |
| `data4` | number | Optional | Data parameter 4 |
| `data5` | number | Optional | Data parameter 5 |
| `data6` | number | Optional | Data parameter 6 |
| `insertAt` | integer | Optional · `0` | Row; 0 appends |
| `int1` | integer | Optional | Integer parameter 1 |
| `int2` | integer | Optional | Integer parameter 2 |
| `target` | number | Optional · `0` | Target value |
| `weight` | number | Optional · `1` | Weight |

**Example arguments**

```json
{"operandType": "EFFL", "int2": 1, "target": 50, "weight": 2}
```

### zemax_evaluate_operand

**Read.** Evaluate EFFL, CTVA or REAY without inserting a merit row.

Probe a sequential lens without adding a target or changing the merit row count. For REAY, supply a real surface number, normalized field coordinates and a pupil point inside the unit disk; the result gives the ray's Y intercept and resolved wavelength. EFFL needs no surface, whereas CTVA takes a physical thickness surface and no wavelength.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `operandType` | string | **Required** | Measurement; `EFFL`, `CTVA`, `REAY` |
| `data1` | number | Optional · `0` | REAY Hx |
| `data2` | number | Optional · `0` | REAY Hy |
| `data3` | number | Optional · `0` | REAY Px |
| `data4` | number | Optional · `0` | REAY Py |
| `data5` | number | Optional · `0` | Reserved: zero |
| `data6` | number | Optional · `0` | Reserved: zero |
| `int1` | integer | Optional · `0` | Surface for CTVA or REAY |
| `int2` | integer | Optional · `0` | Wave for EFFL or REAY; 0 uses primary |

**Example arguments**

```json
{
  "operandType": "REAY",
  "int1": 3,
  "int2": 0,
  "data1": 0,
  "data2": 0.7,
  "data3": 0,
  "data4": 0
}
```

### zemax_forbes_merit_function

**Edit.** Build explicit Forbes OPD samples. Replaces existing merit rows by default.

Use this NumPy-based sequential builder when you need explicit weighted pupil samples rather than a native wizard block. It replaces rows by default, normalizes positive field and wavelength weights within each case and gives selected configurations equal weight. Use an even arm count and disable symmetry for asymmetric optics; axial Radau sampling includes the pupil center. Check the OPD count and weight sum separately from CONF and comment rows; generation is capped at 50,000 new rows.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `addComments` | boolean | Optional · `true` | Add BLNK comments |
| `arms` | integer | Optional · `6` | Angular arms |
| `assumeSymmetry` | boolean | Optional · `true` | Use Y symmetry |
| `clearExisting` | boolean | Optional · `true` | Clear existing operands |
| `includeAllConfigurations` | boolean | Optional · `true` | Include all configurations |
| `includeAllWavelengths` | boolean | Optional · `true` | Include all wavelengths |
| `operandType` | string | Optional · `"OPDX"` | OPDX, OPDC, or OPDM |
| `rings` | integer | Optional · `3` | Radial rings |
| `useRadauForAxial` | boolean | Optional · `true` | Use Radau sampling for axial fields |
| `wavelength` | integer | Optional · `0` | Specific wavelength; 0 polychromatic |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{
  "operandType": "OPDC",
  "rings": 4,
  "arms": 8,
  "assumeSymmetry": false,
  "includeAllConfigurations": true,
  "includeAllWavelengths": true,
  "clearExisting": false
}
```

### zemax_get_merit_function

**Read.** Retrieve merit-function operands and optional calculated values.

Audit the Merit Function Editor (MFE) by comparing each row's parameters, target and weight with the intended specification. Call `zemax_merit_value` first if you need fresh values after a prescription change; this reader takes the values exposed by the editor. Disable values to inspect definitions alone, and use the full operand count to plan subsequent slices.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `endRow` | integer | Optional · `0` | Last row; 0 means all |
| `includeValues` | boolean | Optional · `true` | Calculate operand values |
| `startRow` | integer | Optional · `1` | First row |

**Example arguments**

```json
{"startRow": 1, "endRow": 0, "includeValues": false}
```

### zemax_load_merit_function_file

**Import.** Load a .MF merit-function file.

Load a previously exported native merit definition into the active MFE after saving any rows you want to keep. The load flag and resolved path confirm the file operation, not the validity of surface, field or wavelength references on this lens. Inspect the rows and recompute the score before optimizing.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | Absolute .MF file path |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\baseline-spot.MF"}
```

### zemax_merit_value

**Read.** Calculate the current merit-function value.

Evaluate the current objective to establish a baseline or check a candidate without moving variables. The scalar reflects the combined targets and weights, not necessarily a physical spot radius. Compare scores only for the same objective and inspect individual rows to identify residual errors.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_merit_wizard

**Edit.** Legacy sequential merit wizard; replaces existing merit rows.

This legacy shortcut replaces the sequential objective using centroid reference, three Gaussian rings, six arms and boundary constraints. It includes all fields and wavelengths; PTV selects peak-to-valley wavefront error. Review the generated row count or use `zemax_optimization_wizard` to preserve existing targets and control sampling.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `optimizationGoal` | string | Optional · `"RMS_Spot"` | RMS_Spot, RMS_Wavefront, RMS_Angular or PTV |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{"optimizationGoal": "RMS_Spot"}
```

### zemax_operand_help

**Read.** Look up an installed merit operand; detailed help available for curated terms.

Check the installed merit operand before mapping engineering quantities to integer and data slots. Curated entries include parameter meanings, an example and related installed codes; mnemonic-only entries do not establish a parameter layout. For example, use CTVA for a center-thickness measurement rather than the MCE control THIC.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `operandType` | string | **Required** | Operand mnemonic |

**Example arguments**

```json
{"operandType": "RSCE"}
```

### zemax_optimization_wizard

**Edit.** Run the native sequential merit wizard. Replaces existing rows by default.

Build a sequential objective before running an optimizer; set clearExisting to false to append to custom targets. The native wizard uses all wavelengths, and disabling all-field coverage selects field 1 only. Glass center and air edge limits generate merit constraints rather than hard variable bounds. Verify the returned sampling settings and added row count before evaluating the new objective.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `addBoundaryConstraints` | boolean | Optional · `true` | Add thickness constraints |
| `arms` | integer | Optional · `6` | Gaussian arms |
| `clearExisting` | boolean | Optional · `true` | Clear existing operands |
| `criterion` | string | Optional · `"RMSSpotRadius"` | RMSSpotRadius, RMSWavefront, PeakToValley, etc |
| `gridSize` | integer | Optional · `5` | Rectangular grid size |
| `includeAllFields` | boolean | Optional · `true` | Include every field |
| `maxCenterThickness` | number | Optional | Maximum glass center thickness |
| `minCenterThickness` | number | Optional | Minimum glass center thickness |
| `minEdgeThickness` | number | Optional | Minimum air edge thickness |
| `pupilIntegration` | string | Optional · `"GaussianQuadrature"` | GaussianQuadrature or RectangularArray |
| `reference` | string | Optional · `"Centroid"` | Centroid or ChiefRay |
| `rings` | integer | Optional · `3` | Gaussian rings |
| `wavelength` | integer | Optional · `0` | Native wizard: only 0 (all wavelengths) |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{
  "criterion": "RMSSpotRadius",
  "reference": "Centroid",
  "pupilIntegration": "GaussianQuadrature",
  "rings": 4,
  "arms": 8,
  "addBoundaryConstraints": true,
  "minCenterThickness": 1,
  "maxCenterThickness": 8,
  "minEdgeThickness": 0.2,
  "clearExisting": false
}
```

### zemax_remove_operand

**Edit.** Remove a merit-function operand.

Read the MFE immediately before deleting a row, especially when removing temporary constraints from a wizard-generated block. The result confirms the index and remaining row count. Recheck downstream row references and recalculate the objective before restarting optimization.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `row` | integer | **Required** | One-based row |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{"row": 2}
```

### zemax_save_merit_function_file

**Export.** Save the merit function to a .MF file.

Checkpoint a custom objective before rebuilding the MFE or trying a different weighting scheme. Choose an unused filename in an existing folder because this wrapper does not guard against overwriting. The resolved path and save flag refer to the merit definition, not a copy of the lens or its variable solves.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | Absolute .MF file path |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\baseline-spot.MF"}
```

### zemax_search_operands

**Read.** Search operand names and descriptions.

Search installed merit mnemonics and curated descriptions case-insensitively, or end the query with an asterisk for a mnemonic prefix search. Exact codes and prefixes rank first; compare the returned count with total matches to detect truncation. An undocumented code may be discoverable only by name.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `query` | string | **Required** | Search query |
| `category` | string | Optional | Optional category filter |
| `maxResults` | integer | Optional · `20` | Maximum results |

**Example arguments**

```json
{"query": "opd*", "category": "wavefront", "maxResults": 10}
```

[Back to the index](#find-a-tool)

## Optimization

[optimization_trial](#zemax_optimization_trial) · [compare_designs](#zemax_compare_designs)

### zemax_optimization_trial

**Checkpoint export.** Requires private workspace, owned Standard sequential system, variables and suitable existing merit function. Start snapshots the baseline. Repeat with action step and returned runId only: one local native cycle, one core, separate checkpoint, fresh reload, verification and audit. Status and cancel are cooperative between calls, not interrupts. Wall time includes waiting between calls; native work can overrun. History is session-local. Every candidate consumes a checkpoint slot. No automatic promotion. Stop on trial failure and inspect status.

| Argument | Meaning |
| --- | --- |
| `action` | Required: start, step, status or cancel |
| `runId` | Required after start |
| `spec` | Inline verify_spec contract, required on start |
| `budget` | Start only: maxCycles 5, maxCandidates 5, maxSeconds 180, stagnation 2, algorithm DLS or Orthogonal |

```json
{"action":"start","spec":{"requirements":[{"id":"f","metric":"efl","min":38,"max":46}]},"budget":{"maxCycles":1}}
```

### zemax_compare_designs

**Read on scratch copies.** Reopen local lens checkpoints, no change to source. Raw deltas are candidate minus baseline in sample order. Only comparable mandatory PASS designs with no new/worse findings or lost audit coverage qualify. Shared unsupported checks remain unverified. Maximize the smallest signed margin divided by the maximum absolute bound (floor 1e-12), earliest wins ties. No eligible result returns null bestId. Use actual IDs instead of placeholders.

| Argument | Meaning |
| --- | --- |
| `baselineId` | Required checkpoint ID |
| `candidateIds` | One to six distinct checkpoint IDs |
| `spec` | Required shared inline specification |

```json
{"baselineId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "candidateIds": ["bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"], "spec": {"requirements": [{"id": "f", "metric": "efl", "min": 38, "max": 46}]}}
```

[constrained_optimize](#zemax_constrained_optimize) · [find_best_asphere](#zemax_find_best_asphere) · [get_variables](#zemax_get_variables) · [global_search](#zemax_global_search) · [hammer](#zemax_hammer) · [multistart_optimize](#zemax_multistart_optimize) · [multistart_status](#zemax_multistart_status) · [multistart_stop](#zemax_multistart_stop) · [optimize](#zemax_optimize) · [quick_adjust](#zemax_quick_adjust) · [quick_focus](#zemax_quick_focus) · [set_variable_constraints](#zemax_set_variable_constraints)

### zemax_constrained_optimize

**Edit.** Run projected LM on continuous sequential LDE variables; edits the in-memory design.

Use projected Levenberg-Marquardt with finite continuous sequential LDE variables and at least one positive-weight merit row; negative weights are unsupported. The initial merit is evaluated after clipping the starting point to session bounds, so check whether the start was projected. The solver retains the accepted values in memory and attempts to restore the original variables on failure or a worse native score.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `delta` | number | Optional · `1e-07` | Finite-difference step |
| `initialMu` | number | Optional · `0.001` | Initial damping |
| `maxIterations` | integer | Optional · `200` | Maximum iterations |
| `maxRestarts` | integer | Optional · `2` | Fresh-Jacobian restarts |
| `useBroydenUpdate` | boolean | Optional · `true` | Use rank-1 Jacobian updates |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{
  "maxIterations": 50,
  "initialMu": 0.001,
  "delta": 1e-07,
  "useBroydenUpdate": true,
  "maxRestarts": 2
}
```

### zemax_find_best_asphere

**Preview.** Compare variable-radius air/glass surfaces on a copy using the current spot merit.

Use an owned standalone, non-project sequential focal lens in millimeters with angle fields, no multi-configuration control and a positive supported RMS spot merit. Select 2 to 16 physical surfaces containing at least two Standard air/glass interfaces with variable radii and fixed zero conics. The search accepts only a reproducible merit improvement and reports eligible surfaces, the winner and both scores. A new .zos destination retains the verified copy without changing the active lens.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `firstSurface` | integer | **Required** | One-based physical surface; ≥ 1 |
| `lastSurface` | integer | **Required** | One-based physical surface; ≥ 1 |
| `asphereType` | string | Optional · `"Conic"` | `Conic`, `Polynomial_4thOrder` |
| `filePath` | string | Optional | New absolute .zos path, or omit to preview without saving |

**Example arguments**

```json
{
  "firstSurface": 1,
  "lastSurface": 2,
  "asphereType": "Conic",
  "filePath": "C:\\Optics\\Trial\\conic-candidate.zos"
}
```

### zemax_get_variables

**Read.** Scan the system for optimization variables and constraint states.

Scan active sequential Lens Data Editor (LDE) cells with variable solves before assigning bounds. The one-based variable number is distinct from the surface number; check the column and value, especially because Radius is not curvature. A changed variable layout clears stale session bounds and may require a second scan before reapplying them.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_global_search

**Edit.** Run native global optimization with optional glass substitution.

Checkpoint the lens and define variables, merit targets and any material substitution solves before exploring alternative designs. Give this open-ended native search a positive timeout of at most 300 seconds; zero waits without a limit. At the limit the handler requests cancellation and waits for the native best result. Read the stop and running flags alongside the system count and retained merit scores, which are not file paths.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `algorithm` | string | Optional · `"DLS"` | DLS or Orthogonal |
| `cores` | integer | Optional · `0` | 0 uses all cores |
| `solutionsToSave` | integer | Optional · `20` | 10, 20, 50, or 100 |
| `timeoutSeconds` | number | Optional · `0` | 0 means no time limit |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{"algorithm": "DLS", "cores": 2, "solutionsToSave": 10, "timeoutSeconds": 60}
```

### zemax_hammer

**Edit.** Run native Hammer optimization.

Use Hammer to search around a locally refined prescription with the current variables and merit function. The automatic runtime target is in minutes, while the separate hard timeout is in seconds and cannot exceed 300. Compare the initial and final scores with the number of systems explored; a timed-out run is cancelled during cleanup, so recheck the active merit before saving.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `algorithm` | string | Optional · `"DLS"` | DLS or Orthogonal |
| `automatic` | boolean | Optional · `true` | Use automatic mode |
| `cores` | integer | Optional · `0` | 0 uses all cores |
| `targetRuntimeMinutes` | number | Optional · `1` | Automatic target runtime |
| `timeoutSeconds` | number | Optional · `120` | Hard timeout |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{
  "algorithm": "DLS",
  "automatic": true,
  "targetRuntimeMinutes": 1,
  "timeoutSeconds": 90,
  "cores": 2
}
```

### zemax_multistart_optimize

**Start.** Start standalone multistart LM. Poll status for completion or errors. Does not save.

Start a background search on an owned standalone sequential system with continuous variable solves and a positive-weight objective. The constrainedOnly option limits random perturbations, not which variables the local solver can move; set glass substitution probability to zero to keep materials fixed. The job blocks other optical operations and retains the best verified design in memory without saving. Resume only from a matching session checkpoint; maxTrials then counts additional trials.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `constrainedOnly` | boolean | Optional · `false` | Randomize only constrained variables |
| `delta` | number | Optional · `1e-07` | Finite-difference step |
| `glassSubstitutionProbability` | number | Optional · `0.5` | Per-trial probability |
| `initialLmIterations` | integer | Optional · `200` | Initial LM iterations |
| `initialMu` | number | Optional · `0.001` | Initial damping |
| `lmIterationsPerTrial` | integer | Optional · `50` | LM iterations per trial |
| `maxRestarts` | integer | Optional · `0` | Initial LM restarts |
| `maxTrials` | integer | Optional · `100` | Random trials |
| `progressInterval` | integer | Optional · `0` | Log every N trials |
| `randomizationPercent` | number | Optional · `5` | Percent of variable bound range |
| `resume` | boolean | Optional · `false` | Resume prior run |
| `useBroydenUpdate` | boolean | Optional · `true` | Use Broyden updates |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{
  "maxTrials": 20,
  "initialLmIterations": 30,
  "lmIterationsPerTrial": 15,
  "randomizationPercent": 10,
  "constrainedOnly": true,
  "glassSubstitutionProbability": 0
}
```

### zemax_multistart_status

**Read.** Poll multistart progress without blocking.

Poll the session job while the optical worker is busy; idle means no job has started. Compare the best merit with the initial score and distinguish trials completed in this run from the cumulative total after a resume. Wait for running to become false and check the terminal state or error before using the lens.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_multistart_stop

**Stop.** Request graceful stop of multistart optimization.

Request cancellation between evaluations rather than interrupting a native calculation. A stopping response is provisional: poll `zemax_multistart_status` until the worker finishes. On a clean stop the solver restores and checks the best candidate, not the original starting lens, and keeps a checkpoint for resumption.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_optimize

**Edit.** Run native local optimization.

Set variable solves and build a meaningful MFE before starting local refinement of the active design. Choose DLS or Orthogonal through algorithm and use automatic cycles or a fixed count of 1, 5, 10 or 50; global and Hammer searches require separate tools. Check the variable and target counts alongside the initial and final merit. Native optimization does not enforce Python session bounds.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `algorithm` | string | Optional · `"DLS"` | DLS or Orthogonal |
| `cores` | integer | Optional · `0` | Legacy CPU core count |
| `cycles` | integer | Optional · `0` | 0 for automatic |
| `method` | string | Optional | Legacy local, hammer, or global |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{"algorithm": "DLS", "cycles": 10, "cores": 2}
```

### zemax_quick_adjust

**Preview.** Adjust a fixed Standard thickness or radius for radial image spot size on a copy.

Use an owned standalone, non-project sequential lens in focal millimeter mode with angle fields and no multi-configuration control. Select a fixed Standard surface cell, not a variable or pickup, to test one change without altering the active prescription. Compare the before and after dimensions with the separate primary-wavelength on-axis RMS check, which is not the native radial spot objective. Supply a fresh .zos path only to retain a reopened and verified copy.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | **Required** | One-based physical surface; ≥ 1 |
| `filePath` | string | Optional | New absolute .zos path, or omit to preview without saving |
| `parameter` | string | Optional · `"Thickness"` | `Thickness`, `Radius` |

**Example arguments**

```json
{"surfaceNumber": 2, "parameter": "Thickness"}
```

### zemax_quick_focus

**Edit.** Run Quick Focus to adjust back focal distance.

Use this in-place focus pass to set the image distance before assessing image quality or freeing additional variables. Choose a radial or directional spot criterion for geometric focus, or RMSWavefront for wavefront focus. The response confirms the criterion and tool status, not the new distance; read the thickness immediately before the image and remeasure performance.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `criterion` | string | Optional · `"SpotSizeRadial"` | SpotSizeRadial, SpotSizeXOnly, SpotSizeYOnly, or RMSWavefront |
| `useCentroid` | boolean | Optional · `true` | Reference spot size to the centroid |

**Example arguments**

```json
{"criterion": "SpotSizeRadial", "useCentroid": true}
```

### zemax_set_variable_constraints

**Edit.** Set session LDE bounds for Python constrained and multistart optimization only.

Use the latest variable scan to bound a specific LDE value, such as a thickness between 2 and 7 lens units. Provide each variable number once and only the limits required by its constraint; Unconstrained removes that variable's bounds. The update preserves omitted bounds but invalidates the multistart checkpoint. These session limits apply to the Python solvers, not native optimization or the saved prescription.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `constraints` | array of object | **Required** | Variable constraints |
| `constraints[].constraint` | string | **Required** | Unconstrained, MinAndMax, MinOnly, or MaxOnly |
| `constraints[].variableNumber` | integer | **Required** | Variable number |
| `constraints[].max` | number | Optional | Maximum |
| `constraints[].min` | number | Optional | Minimum |

**Example arguments**

```json
{
  "constraints": [
    {
      "variableNumber": 1,
      "constraint": "MinAndMax",
      "min": 2,
      "max": 7
    }
  ]
}
```

[Back to the index](#find-a-tool)

## Tolerancing

[add_tolerance_operand](#zemax_add_tolerance_operand) · [load_tolerance_file](#zemax_load_tolerance_file) · [quick_sensitivity](#zemax_quick_sensitivity) · [read_tolerance_data](#zemax_read_tolerance_data) · [remove_tolerance_operand](#zemax_remove_tolerance_operand) · [run_tolerancing](#zemax_run_tolerancing) · [save_tolerance_file](#zemax_save_tolerance_file) · [set_tolerance_operand](#zemax_set_tolerance_operand) · [tde_summary](#zemax_tde_summary) · [tolerance_wizard](#zemax_tolerance_wizard)

### zemax_yield_study

Re-evaluate all inline rules on independent uniform thickness draws using Python Random seed. Single centered fixed-thickness mm system and matching temperature. Up to 8 rows, 8 rules, 100 runs, potentially expensive. Optional requireTdeMatch checks active symmetric TTHI order and bounds, no adjust surface. Optional travelLimitMm clips radial centroid focus and remeasures. Reports nominal feasibility, ranked one-at-a-time endpoint margin losses per rule, percentiles, saturation, attempted denominator, unresolved bounds and Wilson 95% interval for complete binary outcomes. Use run_tolerancing and read_tolerance_data separately for native criterion statistics; these are not full-spec yield.

| Argument | Meaning |
| --- | --- |
| `request` | Required versioned study |

```json
{"request": {"spec": {"requirements": [{"metric": "efl", "id": "f", "min": 40.34, "max": 40.36}]}, "temperatureC": 20, "seed": 47, "runs": 4, "minimumYield": 0.5, "table": [{"surface": 1, "halfWidthMm": 0.25}]}}
```

### zemax_compare_yield

Two private checkpoints, one shared study. Use distinct validationSeed, minimumDelta as fraction (negative for non-inferiority). Paired draws, conservative 95% Hoeffding difference bounds per round. Both rounds must pass with feasible nominals, candidate meeting the threshold and no unresolved builds. Not a hardware certification. Four full studies, start small.

| Argument | Meaning |
| --- | --- |
| `request` | Required versioned study |

```json
{"request": {"baselineId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "candidateId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "study": {"spec": {"requirements": [{"metric": "efl", "id": "f", "min": 40.34, "max": 40.36}]}, "temperatureC": 20, "seed": 47, "runs": 4, "minimumYield": 0.5, "table": [{"surface": 1, "halfWidthMm": 0.25}]}, "validationSeed": 54, "minimumDelta": 0}}
```

### zemax_add_tolerance_operand

**Edit.** Add a TTHI row on an owned sequential system.

On an owned standalone sequential lens, specify the physical thickness surface and either a different adjustment surface or zero for none. TTHI limits are signed deviations in lens units, not absolute thicknesses; the interval must include zero and have nonzero width. Check the returned row and flags after insertion, especially if subsequent edits depend on row numbers.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `maximum` | number | **Required** | Upper thickness deviation in lens units |
| `minimum` | number | **Required** | Lower thickness deviation in lens units |
| `operandType` | string | **Required** | Thickness tolerance; `TTHI` |
| `param1` | integer | **Required** | Physical surface number |
| `param2` | integer | **Required** | Adjust surface (0 for none) |
| `doNotAdjust` | boolean | Optional | Do not adjust during inverse tolerancing |
| `ignore` | boolean | Optional | Ignore during tolerancing |
| `insertAt` | integer | Optional · `0` | One-based row; 0 appends |

**Example arguments**

```json
{"operandType": "TTHI", "param1": 1, "param2": 0, "minimum": -0.03, "maximum": 0.03}
```

### zemax_load_tolerance_file

**Import.** Replace owned TDE inputs from trusted native TOL with a verified backup.

On an owned standalone sequential system, select a trusted native Unicode TOL and a distinct unused backup filename. The tool checks the source in a scratch system, saves and verifies the current inputs, then replaces the active table only with explicit confirmation. It attempts restoration on a readback mismatch; keep the backup and verify the new surface references against the lens.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `backupPath` | string | **Required** | New absolute .tol path for previous inputs |
| `confirmReplace` | boolean | **Required** | Explicitly confirm replacement |
| `filePath` | string | **Required** | Existing absolute trusted .tol path |

**Example arguments**

```json
{
  "filePath": "C:\\Optics\\Trial\\production-inputs.tol",
  "backupPath": "C:\\Optics\\Trial\\before-production-import.tol",
  "confirmReplace": true
}
```

### zemax_quick_sensitivity

**Run.** Rank RMS spot sensitivity with paraxial focus, sampling 3. No Monte Carlo.

Screen a saved, non-project millimeter lens with one configuration, valid compensators and up to 1,000 TDE rows in owned standalone sequential mode. The result compares RMS spot changes at both tolerance limits under paraxial focus compensation and ranks by the larger absolute change before truncation. The temporary ZTD is removed; these individual sensitivities are not a Monte Carlo yield estimate.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `maxOperands` | integer | Optional · `10` | Maximum ranked sensitivity rows; ≥ 1; ≤ 50 |
| `timeoutSeconds` | number | Optional · `30` | Positive wait up to 300 seconds |

**Example arguments**

```json
{"maxOperands": 8, "timeoutSeconds": 45}
```

### zemax_read_tolerance_data

**Read.** Read a specific native RMS ZTD with one thickness compensator, up to 100 trials.

Select the exact trusted ZTD beside the saved non-project lens in an owned standalone sequential session; this does not rerun tolerancing. The reader checks the English millimeter summary and trial metadata for one RMS criterion, sampling 2 or 3 and one DLS-optimized thickness compensator. Compare each trial's criterion and compensator with the nominal performance; spot values are in millimeters and wavefront errors in waves. The operand limit shortens the sensitivity ranking, not the trial list.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | Absolute trusted .ztd beside the saved lens |
| `maxOperands` | integer | Optional · `10` | Maximum ranked sensitivity rows; ≥ 1; ≤ 50 |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\spot-trials.ztd", "maxOperands": 8}
```

### zemax_remove_tolerance_operand

**Edit.** Remove a checked TTHI row, never the last TDE row.

Check the current TDE summary on the owned standalone sequential lens before removing an active TTHI row. The type check does not distinguish two thickness rows, so verify the surface parameters as well. The tool refuses to empty the table and verifies that all other rows survive in order; use the remaining count to refresh indices.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `expectedType` | string | **Required** | Thickness tolerance; `TTHI` |
| `row` | integer | **Required** | One-based TDE row |

**Example arguments**

```json
{"row": 2, "expectedType": "TTHI"}
```

### zemax_run_tolerancing

**Run.** Run bounded Monte Carlo tolerancing.

Review the TDE and compensators first: the native sensitivity setup uses user-defined fields and by default one DLS compensation cycle alongside the requested Monte Carlo trials. Check completion and success before using the result; the response summarizes the run rather than listing trial values. Reports require a saved local non-project lens, and retaining a new ZTD beside it additionally requires owned standalone sequential mode. Use a single thickness compensator on a millimeter lens if you plan to read the file with `zemax_read_tolerance_data`.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `compensation` | string | Optional | `OptimizeAll_DLS`, `ParaxialFocus`, `None`; non-default requires owned report without ZTD |
| `criterion` | string | Optional · `"RMSSpotRadius"` | Native tolerance criterion; `RMSSpotRadius`, `RMSWavefront`, `RMSSpotX`, `RMSSpotY` (directional: report only) |
| `criterionSampling` | integer | Optional · `3` | Native criterion sampling level; `2`, `3` |
| `monteCarloRuns` | integer | Optional · `20` | Number of Monte Carlo runs (1-100) |
| `saveReport` | boolean | Optional · `false` | Write a uniquely named report beside the saved lens |
| `saveTolDataFile` | boolean | Optional · `false` | Retain a new ZTD beside the saved, owned standalone lens |
| `timeoutSeconds` | number | Optional · `30` | Hard timeout in seconds (maximum 300) |
| `tolDataFile` | string | Optional | Optional new absolute .ztd beside lens; requires saveTolDataFile |

**Example arguments**

```json
{
  "monteCarloRuns": 30,
  "criterion": "RMSSpotRadius",
  "criterionSampling": 3,
  "timeoutSeconds": 120,
  "saveReport": true,
  "saveTolDataFile": true,
  "tolDataFile": "C:\\Optics\\Trial\\spot-trials.ztd"
}
```

### zemax_save_tolerance_file

**Export.** Save tolerance inputs and check a scratch reload, without overwriting.

Archive the TDE inputs of an owned standalone sequential lens before testing a different allocation; a TOL is not a Monte Carlo result file. Use a new local path in an existing folder without links or junctions. The tool checks up to 1,000 rows by reloading a staged file in an isolated system and returns the path, size and row count only after the inputs match.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | New absolute .tol path |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\production-inputs.tol"}
```

### zemax_set_tolerance_operand

**Edit.** Edit active TTHI cells or flags on an owned sequential system.

Confirm the indexed row is an active TTHI on an owned standalone sequential system, then supply only the cells or flags to change. The merged bounds must still include zero with the lower limit strictly below the upper limit. Use ignore to exclude the row from tolerancing, not doNotAdjust, which applies to inverse tolerancing. The returned row reflects the verified settings.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `expectedType` | string | **Required** | Thickness tolerance; `TTHI` |
| `row` | integer | **Required** | One-based TDE row |
| `doNotAdjust` | boolean | Optional | Do not adjust during inverse tolerancing |
| `ignore` | boolean | Optional | Ignore during tolerancing |
| `maximum` | number | Optional | Upper thickness deviation in lens units |
| `minimum` | number | Optional | Lower thickness deviation in lens units |
| `param1` | integer | Optional | Physical surface number |
| `param2` | integer | Optional | Adjust surface (0 for none) |

**Example arguments**

```json
{
  "row": 2,
  "expectedType": "TTHI",
  "minimum": -0.02,
  "maximum": 0.025,
  "ignore": false
}
```

### zemax_tde_summary

**Read.** Return tolerance operands and bounds.

Audit the Tolerance Data Editor (TDE) before changing a row or running a sensitivity study. Match the mnemonic and surface parameters to the prescription and check the ignore flag. Use the minimum, maximum and nominal usage flags to distinguish inactive cells from meaningful zero values.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_tolerance_wizard

**Edit.** Populate default sequential tolerances.

Save custom TDE inputs before applying the sequential wizard to the active table. Where supported, it sets radius, thickness and decenter entries to 0.1, tilt entries to 0.2 degrees and disables irregularity, index and Abbe variations. Review the returned defaults and generated rows against manufacturing limits before running tolerancing; this step produces no trial results.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `autoSnapshot` | boolean | Optional · `false` | Require verified workspace checkpoint before mutation (live automatic backup tested on remove_operand only). |

**Example arguments**

```json
{}
```

[Back to the index](#find-a-tool)

## Non-sequential optics

[convert_to_nsc_group](#zemax_convert_to_nsc_group) · [lightning_trace](#zemax_lightning_trace) · [nsc_add_object](#zemax_nsc_add_object) · [nsc_clear_detectors](#zemax_nsc_clear_detectors) · [nsc_convert_to_nonsequential](#zemax_nsc_convert_to_nonsequential) · [nsc_convert_to_sequential](#zemax_nsc_convert_to_sequential) · [nsc_detector_data](#zemax_nsc_detector_data) · [nsc_detector_pixel](#zemax_nsc_detector_pixel) · [nsc_detector_viewer](#zemax_nsc_detector_viewer) · [nsc_geometric_mtf](#zemax_nsc_geometric_mtf) · [nsc_get_face_properties](#zemax_nsc_get_face_properties) · [nsc_get_object](#zemax_nsc_get_object) · [nsc_get_object_parameter](#zemax_nsc_get_object_parameter) · [nsc_get_source_spectrum](#zemax_nsc_get_source_spectrum) · [nsc_insert_object](#zemax_nsc_insert_object) · [nsc_list_object_types](#zemax_nsc_list_object_types) · [nsc_load_detector](#zemax_nsc_load_detector) · [nsc_path_analysis](#zemax_nsc_path_analysis) · [nsc_polar_detector_data](#zemax_nsc_polar_detector_data) · [nsc_polar_detector_pixel](#zemax_nsc_polar_detector_pixel) · [nsc_ray_trace](#zemax_nsc_ray_trace) · [nsc_remove_object](#zemax_nsc_remove_object) · [nsc_save_detector](#zemax_nsc_save_detector) · [nsc_set_face_properties](#zemax_nsc_set_face_properties) · [nsc_set_object](#zemax_nsc_set_object) · [nsc_set_object_parameter](#zemax_nsc_set_object_parameter) · [nsc_set_source_spectrum](#zemax_nsc_set_source_spectrum) · [nsc_single_ray_trace](#zemax_nsc_single_ray_trace) · [nsc_summary](#zemax_nsc_summary) · [zrd_read](#zemax_zrd_read) · [zrd_summary](#zemax_zrd_summary)

### zemax_convert_to_nsc_group

**Export.** Export a mixed-mode copy: plane stop S1, uncoated biconvex N-BK7 singlet S2-3 to one NSC Standard Lens. Owned standalone, mm, one axial field, Real aiming.

Start with an owned, unconfigured, non-project sequential system in mm, one visible wavelength, Real aiming and one axial angle field at infinity. The only optics allowed are a plane stop at S1 and a centered, uncoated biconvex N-BK7 singlet at S2–3. The new .zos stays sequential with a Standard Lens embedded at S2; the active lens is unchanged. The tool reopens the copy and reports prescription data and maximum image-position and direction errors for five real rays, not a full-field equivalence test.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | New absolute .zos in a caller-owned local folder; no overwrite |

**Example arguments**

```json
{"filePath": "C:\\Optics\\Trial\\SingletMixed.zos"}
```

### zemax_lightning_trace

**Analysis on a copy.** Approximate incoherent flux on a copy: one SourcePoint facing one ABSORB DetectorRectangle (32-64 pixels/axis), fully captured cone. Owned standalone, mm, W.

Use an owned, unconfigured, non-project NSC system in mm and watts with one visible system wavelength and exactly two untilted objects: a SourcePoint and an absorbing DetectorRectangle. Set 1–100,000 analysis rays and a 5–30 degree cone that spans at least ten pixels across and fits inside an unsmoothed 32–64 pixel grid on each axis. Sampling sets both ray and edge multipliers; only the copy's detectors are cleared. Compare total watts and the local centroid with the source projection; the returned per-pixel flux runs fastest along +X.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `sampling` | integer | Optional · `16` | Native ray and edge sampling multiplier; `16`, `64` |

**Example arguments**

```json
{"sampling": 64}
```

### zemax_nsc_add_object

**Edit.** Append a non-sequential object.

In a pure NSC system, append a row using an installed object type such as DetectorRectangle. Use the returned object number to set placement, material and type-specific parameters; adding a detector alone does not place it in the beam. If type assignment fails, inspect the editor before retrying because the row is created first.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `comment` | string | Optional | Object comment |
| `objectType` | string | Optional | Optional Zemax object type |

**Example arguments**

```json
{"objectType": "DetectorRectangle", "comment": "Receiver"}
```

### zemax_nsc_clear_detectors

**Edit.** Clear all or one non-sequential detector.

Use a detector's one-based object number to discard its accumulated data, or zero to clear all detectors. The result confirms the clear operation, not a new trace. For a rectangular receiver, verify zero total incoherent flux at pixel 0 before starting an accumulation run.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | Optional · `0` | 0 clears all |

**Example arguments**

```json
{"objectNumber": 2}
```

### zemax_nsc_convert_to_nonsequential

**Edit.** Convert or make the current optical system non-sequential.

Save a separate copy before changing the active system to pure NSC mode. If the system is already non-sequential, the tool returns converted=false and already_in_mode=true rather than converting again. Inspect the resulting object list; use `zemax_convert_to_nsc_group` instead for a supported mixed-mode singlet export.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_nsc_convert_to_sequential

**Edit.** Convert an eligible NSC group to sequential mode.

Save a copy first because this changes the active pure NSC system in place. The editor must be nonempty and the selection must span every row; omit both bounds to select all objects. OpticStudio can still reject an ineligible layout, so check the returned mode and object range before using sequential tools.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `firstObject` | integer | Optional | First object |
| `lastObject` | integer | Optional | Last object |

**Example arguments**

```json
{"firstObject": 1, "lastObject": 2}
```

### zemax_nsc_detector_data

**Read.** Read full detector data and aggregate statistics.

After a trace or detector load, use quantity to select the physical component; it takes precedence over a valid legacy dataType. Shape and statistics cover the complete array even when maxValues limits the flattened prefix to 16,384 entries or zero for statistics only. Sum incoherent flux to check collected power, not irradiance; coherent phase is computed from the complex field in degrees and is unreliable near zero amplitude.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | Detector object number |
| `dataType` | integer | Optional · `1` | 1 incoherent flux, 2 coherent power, 3 coherent phase |
| `maxValues` | integer | Optional · `4096` | Maximum detector values returned; 0 returns statistics only |
| `quantity` | string | Optional | Optional exact detector quantity; `incoherentFlux`, `coherentReal`, `coherentImaginary`, `coherentAmplitude`, `coherentPower`, `coherentPhaseDegrees` |

**Example arguments**

```json
{"objectNumber": 2, "quantity": "incoherentFlux", "maxValues": 0}
```

### zemax_nsc_detector_pixel

**Read.** Read one detector pixel or aggregate index.

For a Detector Rectangle, pixel 0 with incoherentFlux gives the total collected power; individual pixels start at 1. Compare that total with the full-grid statistical sum, not a truncated list of samples. An explicit quantity selects the returned component, including coherent amplitude, power or phase in degrees.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | Detector object number |
| `pixel` | integer | **Required** | Pixel index; negative values may select totals |
| `dataType` | integer | Optional · `1` | 1 incoherent flux, 2 coherent power, 3 coherent phase |
| `quantity` | string | Optional | Optional exact detector quantity; `incoherentFlux`, `coherentReal`, `coherentImaginary`, `coherentAmplitude`, `coherentPower`, `coherentPhaseDegrees` |

**Example arguments**

```json
{"objectNumber": 2, "pixel": 0, "quantity": "incoherentFlux"}
```

### zemax_nsc_detector_viewer

**Analysis.** Run bounded Detector Viewer extraction for scalar or RGB data.

Run on a copy using current detector data or a paired ZRD basename beside a saved non-project lens. A filter requires that database: O1 selects rays originating at source 1, while H2 selects rays hitting object 2. The default grid is irradiance, not per-pixel flux. Scalar grids can return a truncated prefix, but an RGB grid must fit entirely within maxCells, which cannot exceed 20,000.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | Detector object number |
| `dataType` | string | Optional · `"IncoherentIrradiance"` | Detector Viewer data type |
| `filter` | string | Optional | Optional origin or hit filter `O<n>` or `H<n>`; requires zrdFile |
| `maxCells` | integer | Optional · `4096` | Maximum returned cells |
| `scale` | string | Optional · `"Linear"` | Detector Viewer scale |
| `showAs` | string | Optional · `"FalseColor"` | Detector Viewer display mode |
| `smoothing` | integer | Optional · `0` | Smoothing level |
| `zrdFile` | string | Optional | Paired .ZRD basename beside saved lens |

**Example arguments**

```json
{
  "objectNumber": 2,
  "zrdFile": "ReceiverRun.ZRD",
  "filter": "O1",
  "dataType": "IncoherentIrradiance",
  "maxCells": 4096
}
```

### zemax_nsc_geometric_mtf

**Analysis.** Native geometric MTF for Detector Rectangle in mm. Select its paired lens-directory ZRD.

Use an owned standalone pure NSC system with a Detector Rectangle, mm lens units and cycles/mm MTF units. Select a paired ZRD up to 256 MiB beside the saved non-project lens; an origin or hit filter can isolate one ray population. The returned tangential and sagittal geometric curves start at unity and extend to the requested frequency without decimation. An empty or unnormalized response is rejected rather than reported as zero contrast.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `maximumFrequency` | number | **Required** | Maximum spatial frequency in cycles/mm; > 0 |
| `objectNumber` | integer | **Required** | One-based NSC object number; ≥ 1 |
| `zrdFile` | string | **Required** | Existing paired .ZRD basename, up to 256 MiB |
| `filter` | string | Optional | Optional `O<n>` origin or `H<n>` hit filter |

**Example arguments**

```json
{
  "objectNumber": 2,
  "zrdFile": "ReceiverRun.ZRD",
  "maximumFrequency": 0.75,
  "filter": "O1"
}
```

### zemax_nsc_get_face_properties

**Read.** Read one NSC coating/scatter face, including editability.

In an owned standalone pure NSC system, use a one-based object number but a zero-based native face index. Check the face name, coating, scatter model and scatter-ray count before editing. The editable flag is true only for a writable custom face that is not a profile.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `faceNumber` | integer | **Required** | Zero-based native face number; ≥ 0 |
| `objectNumber` | integer | **Required** | One-based NSC object number; ≥ 1 |

**Example arguments**

```json
{"objectNumber": 4, "faceNumber": 1}
```

### zemax_nsc_get_object

**Read.** Get a non-sequential object and its common/type-specific data.

Check the row type, reference object and containment before interpreting position or tilt in a pure NSC model. The snapshot includes simple object properties and readable cells from the first 32 available parameters. If parameters_truncated is true, query additional columns individually by parameter number.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | One-based object number |

**Example arguments**

```json
{"objectNumber": 2}
```

### zemax_nsc_get_object_parameter

**Read.** Get a type-specific NSC object parameter.

Use a one-based Par number from 1 to 250, not the physical editor column. Read the header, data type, value, solve and active/read-only flags before writing because the same column has different meanings across object types. On a SourcePoint, Par2 is the analysis-ray count.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | One-based object number |
| `parameter` | integer | **Required** | One-based parameter column |

**Example arguments**

```json
{"objectNumber": 1, "parameter": 2}
```

### zemax_nsc_get_source_spectrum

**Read.** Get typed spectrum settings for an NSC source object.

Select a source row that exposes spectrum data, not a detector or passive optic. The returned mode identifies the active color model and settings contains its native scalar properties, not a sampled spectral power curve. Check IsValid and the mode-specific fields after changing temperature or spectral bounds.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | One-based source object number |

**Example arguments**

```json
{"objectNumber": 1}
```

### zemax_nsc_insert_object

**Edit.** Insert a non-sequential object.

Insert at a one-based row from 1 through the current count plus one; the last position appends. A NullObject can reserve a location before assigning an optical type. The returned snapshot describes the new row, so refresh downstream object numbers before reusing detector or source selections.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | One-based insertion row |
| `objectType` | string | Optional | Optional Zemax object type |

**Example arguments**

```json
{"objectNumber": 2, "objectType": "NullObject"}
```

### zemax_nsc_list_object_types

**Read.** List installed NSC display names; not parameter or placement guarantees.

Use an owned standalone pure NSC system to discover the installed source, detector and full object display-name lists. These are available types, not rows in the active model or proof that a particular placement is valid. Use the corresponding editor type identifier when creating a row, for example DetectorRectangle for Detector Rectangle.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_nsc_load_detector

**Import.** Load detector data from a type-compatible detector data file.

Load a saved detector file into a compatible existing row, matching the detector type and sampling geometry. The default replaces the current accumulation; appendData=true combines data, so do not append the same run twice. Check the returned append flag and read the total power afterward to verify the intended result.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | Existing detector data file |
| `objectNumber` | integer | **Required** | Detector object number |
| `appendData` | boolean | Optional · `false` | Append rather than replace |

**Example arguments**

```json
{
  "objectNumber": 2,
  "filePath": "C:\\Optics\\Trial\\ReceiverBaseline.ddr",
  "appendData": false
}
```

### zemax_nsc_path_analysis

**Analysis.** Premium NSC path sequences and flux. Paired ZRD, up to 10000 rays; no filter files.

Use Premium or Enterprise in an owned standalone pure NSC system with a paired ZRD beside the saved non-project lens. The analysis examines up to the first 10,000 rays and accepts at most 256 fully categorized paths of up to 64 object/face entries each. Compare each path's flux in native power units and branch count against total output flux and hits, not just launched rays. The analysis runs on a copy and generates no filter files.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `zrdFile` | string | **Required** | Paired .ZRD basename beside saved non-project lens |

**Example arguments**

```json
{"zrdFile": "ReceiverRun.ZRD"}
```

### zemax_nsc_polar_detector_data

**Read.** Read bounded full Detector Polar data.

Use a Detector Polar row after tracing and choose a native polar quantity such as Power. The shape, total sample count and statistics describe the full angular grid; maxValues returns only a flattened prefix of up to 16,384 values. For a power balance, use the full-grid sum even when truncated is true.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | Detector Polar object number |
| `quantity` | string | **Required** | Polar detector quantity |
| `maxValues` | integer | Optional · `4096` | Maximum values returned |

**Example arguments**

```json
{"objectNumber": 3, "quantity": "Power", "maxValues": 128}
```

### zemax_nsc_polar_detector_pixel

**Read.** Read one Detector Polar pixel or aggregate value.

For a Detector Polar, use pixel 0 with Power to check total received power without transferring the angular grid. Compare the scalar value with the polar grid's statistical sum for the same quantity. Use native polar pixel indices for individual bins, not Cartesian coordinates.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | Detector Polar object number |
| `pixel` | integer | **Required** | Pixel or documented aggregate index |
| `quantity` | string | **Required** | Polar detector quantity |

**Example arguments**

```json
{"objectNumber": 3, "pixel": 0, "quantity": "Power"}
```

### zemax_nsc_ray_trace

**Trace.** Run a non-sequential ray trace.

The rays budget of 1–1,000,000 is divided among sources with positive analysis-ray counts; it temporarily caps those counts without increasing smaller ones and restores them afterward. Detectors are cleared by default, so disable clearing only for intentional accumulation. To retain paths, save a non-project lens first and supply a new .ZRD basename with saveZrd=true. The result reports the limit, source count and saved path, not the number of rays that reached the receiver.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `clearDetectors` | boolean | Optional · `true` | Clear all detectors first |
| `ignoreErrors` | boolean | Optional · `true` | Ignore ray errors |
| `rays` | integer | Optional · `100000` | Compatibility ray count hint |
| `saveZrd` | boolean | Optional · `false` | Save ray database |
| `scatter` | boolean | Optional · `false` | Scatter rays |
| `split` | boolean | Optional · `true` | Split rays |
| `usePolarization` | boolean | Optional · `false` | Trace polarization |
| `zrdFile` | string | Optional | Optional lens-directory ZRD filename |
| `zrdFormat` | string | Optional · `"CompressedFullData"` | ZRD format; `UncompressedFullData`, `CompressedBasicData`, `CompressedFullData` |

**Example arguments**

```json
{
  "rays": 8192,
  "split": false,
  "scatter": false,
  "clearDetectors": true,
  "ignoreErrors": false,
  "saveZrd": true,
  "zrdFile": "ReceiverRun.ZRD",
  "zrdFormat": "CompressedFullData"
}
```

### zemax_nsc_remove_object

**Edit.** Remove a non-sequential object.

Confirm the target row's type and comment before deleting it from the active pure NSC editor. The result identifies the removed row, not the objects that shifted into new positions. Refresh the summary and check reference objects and detector indices before tracing again.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | One-based object number |

**Example arguments**

```json
{"objectNumber": 2}
```

### zemax_nsc_save_detector

**Export.** Save detector data to a type-compatible detector data file.

Save the accumulated detector data before clearing it or running a replacement trace. Match the extension to the detector: .ddr for Rectangle, .ddp for Polar, .ddc for Color or .ddv for Volume. Use a new filename in an existing folder; the returned path identifies a detector snapshot, not a ray database or lens prescription.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | Destination detector data file |
| `objectNumber` | integer | **Required** | Detector object number |
| `overwrite` | boolean | Optional · `false` | Overwrite existing file |

**Example arguments**

```json
{
  "objectNumber": 2,
  "filePath": "C:\\Optics\\Trial\\ReceiverBaseline.ddr",
  "overwrite": false
}
```

### zemax_nsc_set_face_properties

**Edit.** Set an available coating on one writable custom NSC face in an owned system.

In an owned standalone pure NSC system, verify that the zero-based face is editable and use an exact available coating name. The string None clears the coating; an empty string is rejected. The tool checks that other face properties are unchanged and attempts to restore the previous coating on failure. Retrace with polarization enabled to assess transmission.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `coating` | string | **Required** | Exact available coating name; None clears |
| `faceNumber` | integer | **Required** | Zero-based native face number; ≥ 0 |
| `objectNumber` | integer | **Required** | One-based NSC object number; ≥ 1 |

**Example arguments**

```json
{"objectNumber": 4, "faceNumber": 1, "coating": "AR"}
```

### zemax_nsc_set_object

**Edit.** Set common placement, material, comment, and reference properties of an NSC object.

Use this for common row properties such as the receiver's distance, material and reference object; use parameter cells for its dimensions and pixel counts. An object type change is applied first and can change the available parameters. Inspect the returned placement and reference frame before tracing; omitted common fields are not explicitly assigned.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | One-based object number |
| `comment` | string | Optional | Comment |
| `material` | string | Optional | Material |
| `objectType` | string | Optional | Object type |
| `refObject` | integer | Optional | Reference object |
| `tiltAboutX` | number | Optional | Tilt X |
| `tiltAboutY` | number | Optional | Tilt Y |
| `tiltAboutZ` | number | Optional | Tilt Z |
| `xPosition` | number | Optional | X position |
| `yPosition` | number | Optional | Y position |
| `zPosition` | number | Optional | Z position |

**Example arguments**

```json
{
  "objectNumber": 2,
  "refObject": 0,
  "zPosition": 10.0,
  "material": "ABSORB",
  "comment": "Receiver"
}
```

### zemax_nsc_set_object_parameter

**Edit.** Set a type-specific NSC object parameter.

Check the object's Par header and cell type before assigning a value; for example, Par2 on a SourcePoint sets its analysis-ray count, not its power. The handler rejects read-only cells and converts the input to the cell's integer, floating-point or text representation. Verify the returned typed value, especially for integer counts, before retracing.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `objectNumber` | integer | **Required** | One-based object number |
| `parameter` | integer | **Required** | One-based parameter column |
| `value` | value | **Required** | Numeric or string value |

**Example arguments**

```json
{"objectNumber": 1, "parameter": 2, "value": 8192}
```

### zemax_nsc_set_source_spectrum

**Edit.** Set typed spectrum settings for an NSC source object.

Select a source color mode and pass only its settings: BlackBodySpectrum accepts positive kelvin and 1–1,000 samples over increasing positive wavelength bounds in micrometers. Use an empty settings object for SystemWavelengths or an installed filename, not a path, for SpectrumFile. The tool checks validity and readback and attempts to restore the previous mode and settings on failure. Retrace to update detector data.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `mode` | string | **Required** | Source color mode |
| `objectNumber` | integer | **Required** | One-based source object number |
| `settings` | object | **Required** | See usage above |
| `settings.blue` | number | Optional | blue |
| `settings.chromaticityX` | number | Optional | chromaticityX |
| `settings.chromaticityY` | number | Optional | chromaticityY |
| `settings.green` | number | Optional | green |
| `settings.red` | number | Optional | red |
| `settings.spectrumCount` | integer | Optional | Number of spectral samples |
| `settings.spectrumFile` | string | Optional | Installed spectrum filename |
| `settings.temperatureK` | number | Optional | Black body temperature in kelvin |
| `settings.uPrime` | number | Optional | uPrime |
| `settings.vPrime` | number | Optional | vPrime |
| `settings.wavelengthFrom` | number | Optional | Lower wavelength in um |
| `settings.wavelengthTo` | number | Optional | Upper wavelength in um |
| `settings.x` | number | Optional | x |
| `settings.y` | number | Optional | y |
| `settings.z` | number | Optional | z |

**Example arguments**

```json
{
  "objectNumber": 1,
  "mode": "BlackBodySpectrum",
  "settings": {
    "temperatureK": 5000.0,
    "spectrumCount": 20,
    "wavelengthFrom": 0.4,
    "wavelengthTo": 0.7
  }
}
```

### zemax_nsc_single_ray_trace

**Trace.** Trace one global NSC ray without splitting, scattering, polarization or saved rays.

Probe alignment in an owned standalone pure NSC model with a finite global launch point, unit direction cosines and a one-based configured wavelength. Segment 0 is the launch, not a hit; subsequent records identify object, face, position, direction, intensity and path length. The copy must produce 2–1,024 segments ending in termination; no ray database is written and splitting, scattering and polarization are disabled.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `l` | number | Optional · `0.0` | Direction cosine |
| `m` | number | Optional · `0.0` | Direction cosine |
| `n` | number | Optional · `1.0` | Direction cosine |
| `wavelength` | integer | Optional · `1` | One-based wavelength; ≥ 1 |
| `x` | number | Optional · `0.0` | Global coordinate in lens units |
| `y` | number | Optional · `0.0` | Global coordinate in lens units |
| `z` | number | Optional · `0.0` | Global coordinate in lens units |

**Example arguments**

```json
{"x": 0.125, "y": 0.0, "z": 0.0, "l": 0.0, "m": 0.0, "n": 1.0, "wavelength": 1}
```

### zemax_nsc_summary

**Read.** List non-sequential objects and common properties.

Use this after changing editor rows to map one-based object numbers to types, comments, reference frames and placements. It requires pure NSC mode and rejects systems above 1,000 objects rather than returning a partial list. Each snapshot considers only the first 32 available parameters; query other cells separately.

No arguments. Pass an empty JSON object.

**Example arguments**

```json
{}
```

### zemax_zrd_read

**Read.** Read a bounded nested ray and segment sample from a ZRD.

Pass the full path of an existing .ZRD and optionally a native single-line ray filter to inspect a small sample without retracing. Each ray carries its wavelength and nested segments with parent links, hits, directions, intensity, path length and phase fields. The segment budget is shared across all rays and can cut off the last path; check segments_truncated and the declared count before interpreting its endpoint.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | Existing absolute .ZRD file path |
| `filter` | string | Optional | Optional OpticStudio NSC filter expression |
| `maxRays` | integer | Optional · `100` | Maximum returned rays |
| `maxSegments` | integer | Optional · `4096` | Maximum total returned segments |

**Example arguments**

```json
{
  "filePath": "C:\\Optics\\Trial\\ReceiverRun.ZRD",
  "filter": "H2",
  "maxRays": 12,
  "maxSegments": 128
}
```

### zemax_zrd_summary

**Read.** Stream an existing ZRD and return bounded aggregate metadata.

Use the full database path and an optional native ray filter to scan wavelengths, object-hit counts and segment statuses without returning individual records. Counts describe segments, including launch records, not unique rays or collected power. The scan stops at the ray or segment budget; reaching the ray cap sets truncated even if it happens to equal the file's ray count.

| Argument | Type | Use · default | Meaning / limits |
| --- | --- | --- | --- |
| `filePath` | string | **Required** | Existing absolute .ZRD file path |
| `filter` | string | Optional | Optional OpticStudio NSC filter expression |
| `maxRaysToScan` | integer | Optional · `100000` | Maximum rays to scan |
| `maxSegmentsToScan` | integer | Optional · `1000000` | Maximum segments to scan |

**Example arguments**

```json
{
  "filePath": "C:\\Optics\\Trial\\ReceiverRun.ZRD",
  "maxRaysToScan": 10000,
  "maxSegmentsToScan": 100000
}
```

[Back to the index](#find-a-tool)

## Camera, authoring and engineering additions

Owned standalone only. See [validation and scope](releases/v0.5.0.md). For authoring, use a private workspace, preview first, then repeat the exact request with apply=true and its single-use confirmation within 300 seconds. The new candidateId is not promoted. Fold export instead accepts an optional new request.filePath (.zos), never a checkpoint.

### zemax_add_fold_mirror

Preview a 90 degree air-path fold or export a new ZOS copy. Plane test trains only.

| Argument | Type | Meaning |
| --- | --- | --- |
| `request` | object | See example and versioned input schema. |

```json
{
  "request": {
    "axis": "Y",
    "surfaceNumber": 2
  }
}
```

### zemax_add_operands

Append ordered rows on a copy. Preview or checkpoint; explicit waves, target and weight.

| Argument | Type | Meaning |
| --- | --- | --- |
| `operands` | array | See example and versioned input schema. |
| `apply` | boolean | Publish a new checkpoint only, never promote. |
| `confirmation` | string | Single-use preview token; repeat the same request with apply=true. |

```json
{
  "operands": [
    {
      "operandType": "EFFL",
      "int2": 1,
      "weight": 1,
      "target": 50
    },
    {
      "operandType": "CTVA",
      "int1": 1,
      "weight": 0,
      "target": 0
    }
  ]
}
```

### zemax_add_scan_mirror

Preview or export a right-angle fold with PRAM steering in degrees. Air only.

| Argument | Type | Meaning |
| --- | --- | --- |
| `request` | object | See example and versioned input schema. |

```json
{
  "request": {
    "axis": "X",
    "surfaceNumber": 2,
    "scanAnglesDeg": [
      -1,
      0,
      1
    ]
  }
}
```

### zemax_apply_prescription

Preview or checkpoint a fresh centered Standard prescription (owned sequential, mm).

| Argument | Type | Meaning |
| --- | --- | --- |
| `prescription` | object | See example and versioned input schema. |
| `apply` | boolean | Publish a new checkpoint only, never promote. |
| `confirmation` | string | Single-use preview token; repeat the same request with apply=true. |

```json
{
  "prescription": {
    "lensUnits": "Millimeters",
    "objectDistance": "Infinity",
    "imageRadius": 1e+20,
    "catalog": "SCHOTT",
    "apertureType": "EPD",
    "apertureValue": 6.0,
    "rayAiming": "Real",
    "surfaces": [
      {
        "schemaVersion": "1.0",
        "radius": 52.0,
        "thickness": 5.0,
        "material": "N-BK7"
      },
      {
        "schemaVersion": "1.0",
        "radius": -52.0,
        "thickness": 49.0,
        "material": ""
      }
    ],
    "stopSurface": 1,
    "fieldType": "Angle",
    "fields": [
      {
        "schemaVersion": "1.0",
        "x": 0.0,
        "y": 0.0,
        "weight": 1.0
      },
      {
        "schemaVersion": "1.0",
        "x": 0.0,
        "y": 3.0,
        "weight": 1.0
      }
    ],
    "wavelengths": [
      {
        "schemaVersion": "1.0",
        "wavelength": 0.48613,
        "weight": 1.0
      },
      {
        "schemaVersion": "1.0",
        "wavelength": 0.58756,
        "weight": 2.0
      },
      {
        "schemaVersion": "1.0",
        "wavelength": 0.65627,
        "weight": 1.0
      }
    ],
    "primaryWavelength": 2
  }
}
```

### zemax_export_cad_prescription

Write a new local JSON/CSV optical prescription, not a manufacturing drawing or STEP.

| Argument | Type | Meaning |
| --- | --- | --- |
| `request` | object | See example and versioned input schema. |

```json
{
  "request": {
    "filePath": "C:/Private/new-lens.json"
  }
}
```

### zemax_load_template

Preview or checkpoint an original, unoptimized SCHOTT teaching seed on a fresh copy.

| Argument | Type | Meaning |
| --- | --- | --- |
| `template` | object | See example and versioned input schema. |
| `apply` | boolean | Publish a new checkpoint only, never promote. |
| `confirmation` | string | Single-use preview token; repeat the same request with apply=true. |

```json
{
  "template": {
    "name": "triplet",
    "rayAiming": "Real"
  }
}
```

### zemax_optical_envelope

Sample centered Standard optical surfaces in global mm, first to last interface.

| Argument | Type | Meaning |
| --- | --- | --- |
| `request` | object | See example and versioned input schema. |

```json
{}
```

### zemax_optomech_spacing

Sample centered element and gap thicknesses; optional user OD and bore in mm.

| Argument | Type | Meaning |
| --- | --- | --- |
| `request` | object | See example and versioned input schema. |

```json
{
  "request": {
    "mounts": [
      {
        "frontSurface": 1,
        "odMm": 12,
        "boreMm": 12.05,
        "glassPpmPerK": 7,
        "housingPpmPerK": 23
      }
    ],
    "referenceC": 20,
    "temperatureC": 60
  }
}
```

### zemax_reflection_screen

Rank inward interface power fractions at 0.15 degree grid angles, not ghost power.

| Argument | Type | Meaning |
| --- | --- | --- |
| `request` | object | See example and versioned input schema. |

```json
{
  "request": {
    "anglesDeg": [
      0,
      30
    ],
    "surfaces": [
      1,
      2
    ]
  }
}
```

### zemax_scan_pupil_check

Trace axial chief and differential pupil rays across configurations on an owned copy.

| Argument | Type | Meaning |
| --- | --- | --- |
| `request` | object | See example and versioned input schema. |

```json
{
  "request": {
    "scanSurface": 1,
    "pupilSurface": 5
  }
}
```

### zemax_design_report

**Private optical design review.** Generate one local static HTML file from the active configuration at existing focus. No network, scripts, automatic saving of the lens or overwriting. The file includes sensitive prescription and optical data. Owned standalone, non-project focal sequential mm system, cycles/mm, 1–6 active nonnegative Y-angle fields, ≤16 waves and ≤64 surfaces. All plots use inline SVG. Click to enlarge in current Edge/Chrome/Firefox, choose 1x, 2x, 4x or 8x; scroll to pan, Esc to close. The equal-scale global Z/Y view uses native sampled sag and primary-wave real rays, not a native bitmap. Unsupported or out-of-plane geometry may be unavailable.

| Argument | Type | Meaning |
| --- | --- | --- |
| `request` | object | Required: new absolute `filePath` ending in .html. Options: `label`, `pixelPitchUm`, `frequency` (explicit override in cycles/mm), `halfFocusMm` (0.05), `spec`, `policy`, `baselineId`, `thermal`, `tolerance`. |

```json
{"request":{"filePath":"C:/Private/design-review.html","label":"Camera prototype","pixelPitchUm":2,"spec":{"requirements":[{"id":"EFL","metric":"efl","min":15.8,"max":16.2}]}}}
```

Spot circles use the nominal first dark radius 1.22 λ times real working F/#, centered on the centroid. The MTF plot ends at the later first downward S/T crossing of 0.2; if either is absent it shows the native range. The field and focus charts default to 250 / pixelPitchUm cycles/mm (also accepts spec.camera.pixelPitchUm). Without pitch, use the first 0.5 crossing of the equally weighted mean of all S/T and field curves on their shared domain. No extrapolation. Omit the legacy frequency override for automatic selection.

The primary wavelength plots are diagnostics. MTF vs field samples configured field positions; focus uses 11 planes. Spot diagrams use a geometric pupil grid, not a reconstruction from RMS. Results without a spec are UNKNOWN. Set `baselineId` to a private compatible checkpoint for margin comparison. Set `thermal` to the thermal-study request and/or `tolerance` to the thickness-yield request; repeat the identical `spec` inside each. Studies are opt-in and can take minutes. If absent they are labeled not requested. Unsupported requested studies or invalid baseline abort publication. Inspect `unavailable` for missing diagnostic panels. Nominal verdict covers only the supplied specification, never manufacturing approval.

## 2026 Enterprise additions

These read-only operations need an active optical system. Use owned standalone mode. Camera analyses run on a sequential copy in focal mm mode. The ray tools use the configured normalization and require active fields with zero explicit vignetting factors. See [validation notes](os26.md) and the exact server schema for bounds. The runtime health check, STAR status and material lookup read metadata or catalog values without editing the system.

### zemax_chief_ray_angles

Trace real central pupil rays to a flat sensor. Local incidence and signed X/Y slopes in degrees, image coordinates in mm. Owned standalone.

Field indices are one-based. Uses real normalized (Px,Py)=(0,0) and a flat Standard sensor. Incidence is atan2(hypot(L,M),abs(N)); X/Y slopes use atan(L/N), atan(M/N). Signed slopes reference local +Z, not global coordinates. Rays that fail or vignette have no reported angle. Use Real ray aiming where the physical stop center matters.

| Argument | Type | Use / default | Meaning or limits |
| --- | --- | --- | --- |
| `fields` | array | Optional | Configured field rows; omit for all (limit 12).; minimum 1; maxItems 12; minItems 1 |
| `wavelength` | integer | Optional | Configured wavelength number. Omit for the primary.; minimum 1 |

**Example arguments**

```json
{}
```

### zemax_design_metrics

Read 1-12 native DesignParameterId values with units on a copy. Supply extraValue for frequency or energy radius, in native units. Not field-specific.

Each metrics item has an id (38 choices in tools/list). Add extraValue for spatial frequency or radius only. Units and extraUnits come from the native requirements editor. Empty units denote no reported unit. A missing or nonfinite value is null with its own status, not a pass. Do not substitute X/Y for S/T or assume a particular field weighting.

| Argument | Type | Use / default | Meaning or limits |
| --- | --- | --- | --- |
| `metrics` | array | Required | maxItems 12; minItems 1 |

**Example arguments**

```json
{"metrics":[{"id":"effective_focal_length"},{"id":"F_number"},{"id":"mtfx_at_spatial_frequency","extraValue":10},{"id":"diffraction_encircled_energy_at_radius","extraValue":10},{"id":"psf_fwhm_x"}]}
```

### zemax_focus_spectrum

Compare native chromatic focal shift at 1-5 normalized pupil zones. Includes extrema in mm per zone. At least two distinct wavelengths.

FocalShiftDiagram reset for each pupil zone, including paraxial zone 0. Uses the signed native series in lens mm against wavelength in micrometers; peak-to-valley is the span of sampled shifts. This is not best polychromatic focus. Requires two distinct wavelengths and English analysis labels.

| Argument | Type | Use / default | Meaning or limits |
| --- | --- | --- | --- |
| `zones` | array | `[0,0.7]` | minimum 0; maximum 1; maxItems 5; minItems 1 |

**Example arguments**

```json
{"zones":[0,0.7]}
```

### zemax_geometric_mtf_map

Native geometric average MTF over a 7 by 5 angular field, no diffraction. Field 1 must be on axis. Specify full widths in degrees and cycles/mm.

Rows are increasing Y, columns increasing X. Wavelength is monochromatic. Average tangent/sagittal, native sample size 64, RemoveVignetting enabled, no polarization or scatter. Full extent in degrees. Check valid_mask before using a cell; no extrapolation or diffraction correction.

| Argument | Type | Use / default | Meaning or limits |
| --- | --- | --- | --- |
| `frequency` | number | Required | minimum 0.01; maximum 1000 |
| `height` | number | Required | maximum 120; exclusiveMinimum 0 |
| `wavelength` | integer | Optional | Configured wavelength number. Omit for the primary.; minimum 1 |
| `width` | number | Required | maximum 120; exclusiveMinimum 0 |

**Example arguments**

```json
{"width":4,"height":3,"frequency":20}
```

### zemax_rms_spectrum

Native RMS spot radius in um vs wavelength at the selected field. Centroid, Gauss quadrature. Existing focus, focal mm system.

RMSLambdaDiagram, centroid RMS spot radius in micrometers at existing focus. Gauss quadrature, no polarization or diffraction-limit curve. Native wavelength samples in micrometers, not the configured wavelength row indices. Requires two distinct wavelengths and English analysis labels.

| Argument | Type | Use / default | Meaning or limits |
| --- | --- | --- | --- |
| `field` | integer | `1` | minimum 1 |

**Example arguments**

```json
{"field":2}
```

### zemax_runtime_health

Read OpticStudio version, API license/STAR flags, dependency versions and system state. No serial, paths or model text.

Reads IZOSAPI_Application and IOpticalSystem, including IsSTARModuleEnabled. Counts include other systems owned by the application. Package versions describe installed distributions, not a full dependency self-test. No serial or file path. Requires an open system.

**Example arguments**

```json
{}
```

### zemax_sensor_mtf

Native optical FFT S/T MTF at half Nyquist and Nyquist plus first MTF50/10 crossings. No extrapolation or detector MTF.

FFT 128 x 128, existing focus, cycles/mm. Square pixels: Nyquist = 500/pixelPitchUm. First downward crossing and linear interpolation on native frequency samples; no extrapolation. Values above the native frequency domain are null. Optical MTF only, not detector, Bayer, ISP or measured camera SFR.

| Argument | Type | Use / default | Meaning or limits |
| --- | --- | --- | --- |
| `fields` | array | Optional | Configured field rows; omit for all (limit 12).; minimum 1; maxItems 12; minItems 1 |
| `pixelPitchUm` | number | Required | minimum 0.25; maximum 100 |
| `wavelength` | integer | `0` | 0 = polychromatic or a configured wavelength.; minimum 0 |

**Example arguments**

```json
{"pixelPitchUm":5}
```

### zemax_star_material

Get STAR relative-to-air index and dn/dT per degree C; fixed environmental air at 20 C, both pressures 1 atm. Not a whole-lens thermal simulation.

Temperatures refer to the material. GetDNDT uses deltaT=1 C; the ambient temperature stays at 20 C. Use installed names and check vendor validity ranges. A zero returned for an unknown material is rejected. No new FEA state is created.

| Argument | Type | Use / default | Meaning or limits |
| --- | --- | --- | --- |
| `catalog` | string | `"SCHOTT"` |  |
| `material` | string | Required |  |
| `temperaturesC` | array | `[20]` | minimum -80; maximum 120; maxItems 16; minItems 1 |
| `wavelengthUm` | number | `0.5875618` | minimum 0.4; maximum 0.7 |

**Example arguments**

```json
{"material":"N-BK7","temperaturesC":[19,20,21,50]}
```

### zemax_star_status

Inspect STAR FEA import, application and point counts by surface. No paths or changes. Requires enabled STAR and a sequential lens.

Physical surfaces exclude object and image. Checks deformation, temperature, stress and direct-index metadata on the active lens without imports, fit updates or filename disclosure. Requires the STAR flag. The live fixture had no FEA payload.

| Argument | Type | Use / default | Meaning or limits |
| --- | --- | --- | --- |
| `surfaceNumber` | integer | Optional | Physical LDE surface; omit for all (up to 64).; minimum 1 |

**Example arguments**

```json
{}
```

### zemax_surface_footprint

Sample a disk in normalized pupil coordinates to one LDE surface. XY bounds and ray failures by field. Not a full clearance test.

The sampled disk is a square grid of step 1/rings clipped to unit radius. Discard ray errors and vignettes, reporting counts separately by code. Up to 1024 requested points with includePoints. XY coordinates are local to the target, not global or a mechanical aperture margin. No estimate of absolute irradiance.

| Argument | Type | Use / default | Meaning or limits |
| --- | --- | --- | --- |
| `fields` | array | Optional | Configured field rows; omit for all (limit 12).; minimum 1; maxItems 12; minItems 1 |
| `includePoints` | boolean | `false` |  |
| `rings` | integer | `5` | minimum 1; maximum 12 |
| `surfaceNumber` | integer | Required | Physical surface or image.; minimum 1 |
| `wavelength` | integer | Optional | Configured wavelength number. Omit for the primary.; minimum 1 |

**Example arguments**

```json
{"surfaceNumber":3,"rings":5,"includePoints":true}
```

## Native API coverage and future work

The coverage survey below is the upstream 2025 baseline. The 2026 additions above now address sampled footprints, flat-sensor chief rays, RMSLambdaDiagram and GeometricMtfMap, not the full families.

### What the counts mean

The installed 2025 R1.01 interfaces surveyed for this project included **163 `AnalysisIDM` identifiers and 37 direct `IOpticalSystemTools.Open*` methods**. Those are two different native interfaces, not a list of 200 MCP features. The coincidence with 200 executable MCP names has no coverage significance. Several native analyses share a wrapper, several wrappers use one editor, and some functions (for example projected optimization) are Python algorithms. Editing an LDE row does not require opening a native tool. Conversely, opening a native tool or finding a .NET enum does not demonstrate usable data, licensing, safety or numerical validity.

The original expansion plan is historical. The 48 proposed MCP names now have recorded scenarios, but not all the native options originally considered under those names were implemented. The subsequent eight additions include **seven executing operations and one inventory check**. Compare the following assessment with the [tagged manifest](https://github.com/YonggangG/Zemax_MCP_Server/blob/v0.5.0/tool-coverage.json) rather than treating the old proposal counts as current status.

### Direct optical-system tools: all 37 surveyed entry points

`Open` names below are native methods, not names to send to an MCP client. The first five rows cover 26 methods with executing paths. The next row accounts for one inspection-only method. The final four rows identify ten methods without a direct public execution path in this release.

| Status | Native methods | Public scope or decision |
| --- | --- | --- |
| Executed · tracing | `OpenBatchRayTrace`, `OpenNSCRayTrace`, `OpenRayDatabaseReader`, `OpenLightningTrace`, `OpenCriticalRaysetGenerator` | Batch normalized/direct rays, ordinary NSC traces, bounded ZRD reading, restricted flux geometry for LightningTrace and a chief/marginal CRS export. Generating a CRS does not trace a pre-existing critical rayset. |
| Executed · design | `OpenQuickFocus`, `OpenQuickAdjust`, `OpenLocalOptimization`, `OpenGlobalOptimization`, `OpenHammerOptimization`, `OpenFindBestAsphere`, `OpenConvertAsphereTypes`, `OpenRayAimingWizard` | Distinguish native optimization of the active system from preview tools. The latter use isolated copies; the Python constraint table cannot limit native optimizers. |
| Executed · tolerancing | `OpenTolerancing`, `OpenQuickSensitivity`, `OpenToleranceDataViewer` | Bounded trials, sensitivity and ZTD extraction; not all criterion types, compensators or statistical views. |
| Executed · design data | `OpenScale`, `OpenDesignLockdown`, `OpenMaterialsCatalog`, `OpenLensCatalogs`, `OpenConvertToNSCGroup` | Scaling and lockdown change the working model. Native materials lookup and stock-lens search do not edit installed catalogs. The group converter exports only the verified singlet topology. |
| Executed · exchange | `OpenCreateZAR`, `OpenRestoreZAR`, `OpenCreateProject`, `OpenRestoreProject`, `OpenExportCAD` | ZAR, constrained ZPRJ workflows and STEP solids. The cross-section PNG export uses a separate visualization interface outside this 37-method list. |
| Inspection only | `OpenProjectToFileConverter` | `zemax_project_conversion_preflight` inspects dependencies without calling `Run()`. No-overwrite still permits creating files in shared folders. Require private destinations for every dependency and a verified filesystem comparison before considering conversion. |
| Similar answers already available | `OpenMeritFunctionCalculator`, `OpenRMSSpotRadiusCalculator` | Existing MFE calculations and spot tools cover common queries through different calls. Add separate tools only for a demonstrated performance, batching or precision benefit. Compare against the same fields, pupil integration and reference. |
| Candidate · visualization | `OpenShadedModelVisualizationExport` | Export a rendered model rather than a 2D section or STEP solid. Check headless graphics support, view orientation, nonblank pixels, file containment and resource cleanup. |
| Candidate · external data | `OpenFileManager`, `OpenExportToSpeosLensSystem`, `OpenExportToSpeosWhitebox` | Explore read-only dependency inventory first. For SPEOS, confirm entitlement, isolated destinations, geometry, radiometry and downstream import. Avoid unintended disclosure of prescription data. |
| Deferred · compute | `OpenNSCRayTrace_HPC`, `OpenTolerancing_HPC`, `OpenGlobalOptimization_HPC`, `OpenHammerOptimization_HPC` | Local operations are not HPC jobs. Require explicit compute authorization, license checks, job ownership, progress and cancellation, output provenance and comparison with a local baseline. |

### Analysis interfaces: covered, partial and missing

The generic analysis allowlist below has 21 identifiers. Use the exact spelling shown for `analysisType`. These names permit dispatch; they do **not** guarantee that every output is available as a series, bitmap or grid. Prefer dedicated wrappers for specialized settings and results.

`CardinalPoints`, `DiffractionEncircledEnergy`, `FftMtf`, `FftMtfvsField`, `FftPsf`, `FieldCurvatureAndDistortion`, `FocalShiftDiagram`, `GeometricEncircledEnergy`, `GeometricImageAnalysis`, `GeometricMtf`, `GeometricMtfvsField`, `HuygensPsf`, `LateralColor`, `LongitudinalAberration`, `OpticalPathFan`, `PhysicalOpticsPropagation`, `PupilAberrationFan`, `RayFan`, `RelativeIllumination`, `SeidelCoefficients`, `StandardSpot`

Specialized handlers also reach analyses outside that list. Examples include Huygens MTF, Detector Viewer, through-focus MTF, grid distortion, Field/RMS sweeps, wavefront maps, Path Analysis and Image Simulation. A specialized tool is not permission to pass its native ID to a generic runner. Some IDs describe viewers or templates, not useful numerical operations. The priorities below select engineering gaps rather than relabeling every unused enum as a missing tool.

| Priority | Native API or analysis ID | What is missing and how to verify it |
| --- | --- | --- |
| **1 · ray diagnostics** | `RayTrace`, `FootprintSettings`, `VignettingDiagramSettings`, `IncidentAnglevsImageHeight` | Add a per-surface ray history with intercept, direction, incidence, aperture status and frame. Compare selected surfaces to batch traces and transformed global coordinates. A footprint and vignetting curve could then distinguish clipped pupils from aberration losses; test a known stop and a deliberately undersized aperture. |
| **1 · camera field quality** | `RMSFieldMap`, `RMSLambdaDiagram`, `ThroughFocusSpot`, `FullFieldSpot`, `GeometricMtfMap` | Current one-dimensional RMS scans and FFT MTF map do not cover these plots. Verify central and corner samples against direct RMS/MTF at matched wavelengths, fields, focus and reference. Include decentered systems so symmetry assumptions cannot hide errors. |
| **1 · wavefront and PSF** | `ZernikeFringeCoefficients`, `ZernikeAnnularCoefficients`, `HuygensPsfCrossSection`, `GeometricLineEdgeSpread` | The 37-term Standard fit is not a Fringe or annular fit. Return basis, obscuration, normalization and residual explicitly. Cross-check profiles against a matching PSF grid, accounting for orientation, pitch, energy normalization and centering. |
| **1 · tolerancing** | `QuickYield`, `ToleranceYield`, `ToleranceHistogram`, TDE operand families beyond `TTHI` | Expand editor support one type at a time, with readback and rollback. Compare histogram counts, failures and empirical pass fractions with retained trial values; expose criterion units, sampling, compensator and sample size. |
| **2 · coating and polarization** | `ReflectionvsWavelength`, `TransmissionvsWavelength`, `DiattenuationvsAngle`, `RetardancevsAngle`, `PolarizationPupilMap` | Current S/P response is an angle sweep at one wavelength; polarized ray traces are not pupil maps. Test a bare interface against Fresnel theory, then a coated sample. Specify phase conventions, direction, absorption and total internal reflection. |
| **2 · optical propagation** | `FiberCouplingSettings`, `ParaxialGaussianBeam`, `SkewGaussianBeam`, `PartiallyCoherentImageAnalysis`, `ExtendedDiffractionImageAnalysis` | POP and the RGB image workflow are not general coupling or partial-coherence solvers. Start with Gaussian waist propagation and a matched mode, then vary tilt, offset, clipping and spatial sampling. Verify convergence before comparing efficiencies. |
| **2 · design and conversion** | `OpenFindBestAsphere`, `OpenConvertAsphereTypes`, `OpenQuickAdjust`, `OpenConvertToNSCGroup` | Extend to higher-order fits, Q-Type forms, X/Y or angular criteria, and compound lens groups separately. Check dense sag and slope, solves, off-axis and spectral ray equivalence, material boundaries, frames, stop mapping and independent save/reopen. Never silently replace the active system. |
| **2 · illumination** | `CriticalRayTracer`, `FluxvsWavelength`, `SourceIlluminationMap`, `NSC3DLayout`, `OpenLightningTrace` | Trace exported bundles, compare binned power to matching detector/ZRD totals, and validate geometry in layouts. Broaden LightningTrace only after measuring grid, centroid and flux errors against conventional ray tracing for each additional topology. |
| **3 · specialized systems** | `STARAlignCheck`, `STARPerfChange`, `STARIndexVsTemp`, `STARInspectFEA` | Thermal pickups do not model imported finite-element deformation. Use licensed, redistributable synthetic fixtures with known displacement and temperature fields. Verify units, transforms, zero-load baseline and independent optical changes. |

**Recommended next increment:** start with per-surface ray history, pupil footprints and field-quality maps. They answer common camera questions using existing ray and RMS checks without requiring shared-file writes. A candidate should enter the public registry only after controlled native execution, numerical or structural comparison, failure handling, unchanged-source checks where applicable, and independent MCP replay. `UserDefinedCOM`, template IDs and unrestricted evaluation are not roadmap targets.
