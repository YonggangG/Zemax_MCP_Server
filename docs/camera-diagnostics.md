# Batch 5 — Camera diagnostics (v0.3.0)

Connect to a licensed system first. Examples below use a sequential Double Gauss 28° full-field design in mm with primary wave 2. Substitute valid numbers for your system. The tools do not change ray aiming. Standalone is the tested mode on 2025 R1.01 (250115); extension is unverified.

| Tool | Example arguments | Interpretation |
|---|---|---|
| `zemax_get_first_order_data` | `{}` | Primary EFL and paraxial image height in lens units, magnification, paraxial and real **working** f-numbers. Focal only. |
| `zemax_get_pupil` | `{}` | Aperture setting, apodization and signed positions as in System Data, not absolute global origins. Pupil diameters and positions are in lens units. Non-finite results are rejected. |
| `zemax_get_global_matrix` | `{"surfaceNumber":2}` or `{"objectNumber":1}` | Exactly one selector. First physical surface is 1; image uses its positive number. NSC objects are one-based. Column vector convention: global = rotation × local + origin. |
| `zemax_get_refractive_indices` | `{"surfaceNumber":1}` | Same selectors. `indices` pairs with `wavelengths_um` in configured order. `catalog_nd` is a separate reference. Tested with air and N-BK7; mirrors, absorbers and unsupported signed indices are rejected. |
| `zemax_evaluate_operand` | `{"operandType":"REAY","int1":12,"int2":2,"data2":0.5}` | No MFE insertion. Only EFFL (wave), CTVA (surface), REAY (surface, wave, Hx, Hy, Px, Py). `int1` = surface; `int2` = wave (zero selects primary for EFFL/REAY). Unused inputs must be zero. |
| `zemax_through_focus_mtf` | `{"method":"fft","frequency":50,"deltaFocus":0.05,"numberOfSteps":11,"field":2,"wavelength":2,"sampling":3}` | Frequency in cycles/mm. Half-range in mm; 3–51 odd calculation planes. `wavelength:0` is polychromatic. `fft`, `huygens` and `geometric` use modulation without polarization. Geometric excludes the diffraction multiplier and scatter. |
| `zemax_wavefront_map` | `{"field":2,"wavelength":2,"sampling":1,"removeTilt":false,"referenceToPrimary":false}` | Exit pupil, image only (`surfaceNumber:-1`). One-based field and wave. Values in waves, increasing native Y rows and X columns. Invalid cells are null with `valid_mask:false`; zero is a valid measurement. `x`/`y` use native grid metadata, not a recentered chief-ray index. |
| `zemax_grid_distortion` | `{"fieldWidth":14,"gridNumber":5,"aspect":1,"method":0,"wavelength":2}` | Full width in degrees, not half-field; native aspect, methods 0/1. Native grid index 1–7 corresponds to 5–17 points per side. Read actual `shape` and point fields. Predicted and real coordinates are rounded native text in mm; distortion in percent. |

## Limits and verification

The three imaging tools require a focal sequential system in mm and recognized English report formats with decimal points. They need an available in-memory copy slot: on this build native analysis windows set `NeedsSave` even without a prescription edit. The tools run on `CopySystem()` and close only that copy. There is no fallback to opening an analysis on the original. No image thickness edit, refocus, save or preference change. Grid distortion requires angle fields; through-focus MTF requires cycles/mm.

Sampling levels 1, 2, 3 mean 32, 64, 128. Huygens requires 3 for both image and pupil: in a 10° field test, the default pitch at 64 produced an absolute zero-shift discrepancy of 0.109 versus the corresponding fixed-focus analysis. At 128 it fell below 0.003. This is not a general convergence guarantee. FFT returned 300 display points and the other methods 101 for 11 computed planes. Peaks are display-curve samples, not a best-focus solve. A boundary peak warrants a wider scan.

[Query results](live-inventory/queries.json) and [imaging results](live-inventory/imaging.json) record successful standalone MCP calls, not certification of every option. Real aiming was selected on disposable sequential fixtures only. The live tests reject invalid input, compare to independent calculations and native reports, verify original state, disconnect and remove temporary files. To replay on a licensed Windows workstation from the project root:

```powershell
$env:ZEMAX_MCP_LIVE = '1'
uv run pytest -m live_zemax tests/test_live_inventory.py -k 'queries or imaging'
Remove-Item Env:ZEMAX_MCP_LIVE
```

For new JSON evidence set `ZEMAX_INVENTORY_EVIDENCE` to a fresh directory under `live-output` before running. Files are created exclusively. The original 97-tool checklist is separate.
