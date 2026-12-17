# Live OpticStudio Test Report

Updated: 2026-12-16

## Current rollup

The catalog advertises **145 tools, 3 resources, and 3 prompts**. The manifest records 144 live-verified handlers, 0 offline-only and 0 scaffolded. `zemax_eval` is intentionally unsupported. The latest run covered the 97 formerly offline-only tools, not the previous 47. These results apply to the cases tested, not all options, releases or connection modes.

## Remaining 97 tools — 2026-12-16

Licensed OpticStudio 2025 R1.01 (250115), Windows 11 x64, Python 3.11.3, MCP stdio. Five standalone subprocess sessions used generated systems and temporary Double Gauss copies. Real ray aiming was selected for optical analysis and optimization. Each test checks the MCP registration, requires the actual call to succeed, checks the returned data or an independent readback, disconnects and removes temporary files before writing evidence. No proprietary designs or glass records are included here.

| Group | Tools | Observations |
| --- | ---: | --- |
| [Settings, sequential LDE and XDAT](docs/live-inventory/settings.json) | 29 | 12 mm EPD and 6 mm stop radius; primary wavelength 2; variable to fixed solve, Data surface round trip and independent Par2/alpha2 readback. |
| [Configuration, merit and glass](docs/live-inventory/editors.json) | 20 | Three THIC and CRVT configurations, CTVA merit 6 after `.MF` reload, 71 catalogs and eight matching SCHOTT records checked against temporary AGF output. Glass tools read the installed AGF files rather than calling native catalog search. |
| [Optical analyses](docs/live-inventory/analysis.json) | 26 | 99.500679 mm focal length, ray agreement, spot and aberration data, MTF at a requested endpoint of 50, JSON export, 32×32 PSF and POP grids and 100×100 false-color geometric image. |
| [Non-sequential](docs/live-inventory/nsc.json) | 14 | Both mode transitions, object and parameter edits, 256-ray limit, original source count restored, 1.25 W in the 8×8 detector and aggregate pixel, zero after clearing. |
| [Native optimization and tolerancing](docs/live-inventory/native.json) | 8 | Nine variables, local and Hammer merit improvement, bounded Global Search, 78 tolerance operands and two actual Monte Carlo criterion rows in a completed native report. |

Global Search is an open-ended tool. The bounded test reached its five-second limit (`TimedOut`), explicitly cancelled, confirmed it was no longer running and checked 10 nonempty solution files after 8,845 systems. Reopening a solution and recalculating merit returned 0.005508431, unchanged from the initial design. This verifies search, stopping and saved results, **not convergence or improvement**. The optional `saveReport: true` on `zemax_run_tolerancing` retains a unique text report next to the saved lens. Two trials test execution, not manufacturing yield.

The full five-group replay passed in 121.38 seconds, including cleanup in every group. In this separate Global Search run the engine evaluated 4,426 systems, stopped at the same time limit and produced 10 solutions. The reopened solution had merit 0.0053552984. Randomized searches and Monte Carlo results vary between runs.

To repeat on a configured licensed workstation with the installed Double Gauss sample, use PowerShell:

```powershell
$env:ZEMAX_MCP_LIVE = '1'
$env:ZEMAX_INVENTORY_EVIDENCE = "live-output/recheck-$([guid]::NewGuid())"
uv run pytest -q -s tests/test_live_inventory.py
```

Run serially. The [frozen checklist](tests/live_checklist.json) is independent of later status promotions. Existing evidence is never overwritten by this command. The intermittent native `FRU__delta_init()` startup diagnostic did not prevent the observed checks.

## Optimization and operand tools — 2026-12-16

`tests/test_optimization_live.py` exercised the 11 former scaffolds via a dedicated MCP stdio subprocess and licensed OpticStudio 2025 R1.01 (250115), standalone, Windows 11 x64, Python 3.11.3. [Sanitized results](docs/optimization-live-results.json) were written after disconnect and temporary file cleanup. Generated systems only; no GUI designs or files saved.

- Verified session metadata, EFFL help and a category-filtered search for focal length.
- On a two-field singlet, the RMS spot wizard generated 41 rows including TRCX/TRCY. The modern wavefront wizard appended 13 rows without replacing existing operand types. Forbes generated 24 OPDC samples across two configurations. Readback verified normalized weights and mean squared pupil radius 0.5; native merit was 18.72832.
- A separate CTVA test set thickness to 4 mm, target 10 mm, bounds 2–7 mm. Projected LM reached 7 mm and reduced native merit from 6 to 3. Independently read back the surface and merit. Observed a running multistart job, requested and confirmed a stop, resumed for two forced SCHOTT substitution trials and verified the original glass survived rejected trials. Confirmed resume failed after an MFE change.
- Additional direct backend check on the singlet: varying the image gap within 40–54 mm reduced spot-wizard merit from 0.089197 to 0.007429 at 46.92974 mm. With a different objective, OPDC merit went from 1.63645 to 0.95847 at 47.16850 mm in ten iterations (iteration limit, not a convergence claim). Different merit functions are not comparable.

## ZAR archive round trips — 2026-12-16

With OpticStudio 2025 R1.01 and a standalone MCP stdio subprocess, `tests/test_zar_live.py` generated two disposable sequential designs, saved them, called `zemax_create_zar` and `zemax_restore_zar`, and reopened the restored copies. Both cases passed: compressed ZOS and uncompressed ZMX. Each archive reported five entries. The original remained active and byte-identical before opening the restored copy, which retained the title, 42.5 radius and 6.25 thickness. Both sessions disconnected and removed temporary files. [Sanitized results](docs/zar-live-results.json).

The first timed call returned `FailedToStart` despite producing a readable archive. The final tests used `Run()` for synchronous tools. Native startup also logged `FRU__delta_init(): Attempt to start when running!` without preventing either completed round trip. No GUI session or customer files were used.

## Historical core-run environment

- Windows 11 Pro x64
- CPython 3.11.3 x64
- MCP Python SDK 2.2.0
- Ansys Zemax OpticStudio 2025 R1.01
- ZOS-API through Python.NET 3.1.0 and .NET Framework
- MCP transport: stdio
- Connection mode: standalone

## Historical core MCP surface

During the initial core run, the server advertised 122 tools, two resources, and three prompts. The following 13 tools completed successfully through a real MCP stdio subprocess and licensed OpticStudio instance:

- `zemax_status`
- `zemax_connect`
- `zemax_disconnect`
- `zemax_restart`
- `zemax_new_system`
- `zemax_open_file`
- `zemax_save_file`
- `zemax_get_system`
- `zemax_get_surface`
- `zemax_add_surface`
- `zemax_set_surface`
- `zemax_ray_trace`
- `zemax_rms_spot`

A disposable system was created and modified, saved to `live-output/mcp_live_test.zmx`, reopened, ray-traced, and evaluated for RMS spot. Standalone restart and ownership-aware disconnect succeeded. Detailed machine-readable results are in `live-output/mcp_stdio_core_results.json`.

## Defects found and fixed

1. `ZOSAPI_Initializer` was incorrectly instantiated; it is a static helper type.
2. `ZOSAPI_Interfaces.dll` does not always expose an importable Python namespace even though its assembly must be loaded.
3. Public MCP camelCase parameters were not translated to snake_case backend parameters.
4. Lifecycle tools were incorrectly sent through generic dispatch.
5. `CreateNewSystem` requires a `ZOSAPI.SystemType` argument.
6. RMS spot public inputs did not match the backend signature.
7. The resolved installation was not retained for status reporting.

Regression tests were added and the full offline suite passes.

## Historical core-run coverage

At the time of the initial core run, the source-derived capability model distinguished the 13 live-verified core tools from 52 additional production handlers with offline-only evidence, 56 scaffolded catalog entries, and the intentionally unsupported `zemax_eval`. That run did not validate the additional production handlers. Interactive Extension ownership had offline tests but was not live-tested in that pass. The current rollup above supersedes these historical counts.

## Runtime notice

OpticStudio emitted `FRU__delta_init(): Attempt to start when running!` on stderr during some repeated standalone starts. It did not corrupt MCP stdout or prevent operations, but it should be monitored during repeated restart/parallel-client testing.


## Interactive Extension verification

A user-prepared blank disposable GUI system was tested with a configured Interactive Extension instance and Auto Close on Disconnect disabled. The test verified:

- explicit attachment with `mode=extension` and an instance ID;
- borrowed ownership and matching GUI prescription;
- object, internal, and image surface reads;
- central batch ray trace;
- a full disposable surface write (radius, thickness, N-BK7, semi-diameter, comment);
- exact restoration to the pre-test surface state, including planar infinity;
- disconnect with no save and an explicitly released API connection;
- the original OpticStudio GUI process remained alive after disconnect;
- successful reconnection to the configured extension instance;
- extension restart preserving mode and the configured instance;
- final disconnect while the GUI remained alive.

Evidence: `live-output/extension_instance11_results.json`.


## Batch 1 certification

A standalone MCP stdio run on OpticStudio 2025 R1.01 advertised 131 tools and live-verified nine new Batch 1 tools: system units, title/notes/author, sequential polarization, current-system material catalog add/remove, and close-file. The disposable test restored changed settings, removed only its own added catalog, confirmed close-file left the application connected with no system, confirmed a system-dependent call failed without reconnecting, reopened via the application, verified the persisted title, created a new system without reconnecting, disconnected, and deleted temporary lens/auxiliary files. Evidence: `live-output/batch1/mcp_stdio_batch1_results.json`.


## Batch 2-4 certification

Batch 2 live stdio certification succeeded for `zemax_huygens_mtf`, `zemax_scale_lens`, and guarded `zemax_design_lockdown` on disposable sequential copies. Batch 3 succeeded for typed Black Body source spectrum get/set, Detector Polar full/pixel reads, detector DDP save/load, and scalar Detector Viewer after typed settings casting. Batch 4 succeeded for bounded streaming `zemax_zrd_summary` and `zemax_zrd_read` when the paired non-sequential lens was open; the small official ZRD produced one ray and ten segments. Evidence is retained under `live-output/batch2`, `live-output/batch3`, and `live-output/batch4`. The corrected NSC ZRD writer is production/offline implemented but was not promoted by the reader-only Batch 4 evidence.
