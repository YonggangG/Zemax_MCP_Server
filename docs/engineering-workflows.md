# Local engineering workflows — v0.4.0

Use Windows x64 and an owned standalone disposable system, never an Extension. Set `ZEMAX_MCP_WORKSPACE` to an existing private fixed-drive directory outside your checkout before launching. Keep independent backups. Refresh Cherry Studio's tool list after restarting just this server. Use `zemax_engineering` with a workflow name or paste the recipes below. Supply the inline spec from the handbook, actual selectors, explicit budgets and your thresholds. Never infer compliance from plots or an incomplete measurement.

- **review** — Run `zemax_performance_summary`, `zemax_design_audit`, then `zemax_verify_spec`. Return the worst field/direction and margin, missing samples and unsupported checks. Stop on UNKNOWN.
- **optimization** — Start `zemax_optimization_trial`, record baseline ID, step one cycle per call and cancel on lost coverage. Use `zemax_compare_designs` to remeasure the retained IDs. Do not apply the result automatically.
- **comparison** — Run `zemax_diff` and `zemax_compare_designs` with the same inline rules. Show raw deltas, eligibility, audit regressions and failed requirements. Reject mismatched settings.
- **glass** — Call `zemax_filter_glasses` then `zemax_glass_trial` including the original material. Compare control vs no-op before comparing short-minus-long color, 60 cycles/mm S/T MTF, WFE, thickness and the supplied spec. Stop on missing material data. Availability status is not commercial stock.
- **thermal** — Inspect `zemax_get_environment`, then `zemax_thermal_study` with the current reference, gap overrides and travel limit. Compare fixed and compensated performance; subtract reference travel to estimate differential drift. Never treat out-of-range compensation as achievable.
- **tolerance** — Inspect `zemax_tde_summary`. Use `zemax_quick_sensitivity`, `zemax_run_tolerancing` and `zemax_read_tolerance_data` for separate native criterion evidence. For independent uniform thickness draws use `zemax_yield_study`; compare two ID-based designs with `zemax_compare_yield`, a common study, explicit minimum delta and new validation seed. Report unresolved builds and saturation; do not recommend on inconclusive results.

## History and offline rendering

Optional `ZEMAX_MCP_HISTORY=1` before start enables best-effort dispatch summaries in `<workspace>/.zemax-snapshots/<random>.jsonl` for owned sessions only. Default off. About 8 MiB per backend log; no automatic deletion. The log is not a complete audit trail: lifecycle calls outside dispatch are excluded. Records keep hashes, limited numeric metrics, candidate eligibility, flags and elapsed time, not arbitrary arguments, paths or errors. Metrics themselves can be sensitive. Keep private. Render locally with the installed environment (no license or network required):

```powershell
python -I -m zemax_mcp.history C:/Private/run.jsonl C:/Private/new-report.html
```

The output is static, escapes labels, skips broken records and refuses an existing destination. No external thumbnails are loaded. The viewer does not scan local folders or change designs.

## Reproducible simulations

Run from the checkout, with a new directory under a private existing parent, using the active editable environment:

```powershell
$env:ZEMAX_MCP_LIVE='1'
.venv/Scripts/python.exe -I examples/engineering_demos.py C:/Private/new-run
Remove-Item Env:ZEMAX_MCP_LIVE
```

The script contains the machine-readable brief and specification. It builds original native systems and saves private lens/ZRD files, SHA-256 checksums and results.json, never uploads them. Never distribute the output directory. Verified on Python 3.11.3 / OpticStudio 2025 R1.01 Premium build 250115. These are simulations, not hardware measurements.

A: infinity, nominal 16 mm f/2.8 singlet, 5.64 mm image circle, 0/5/10° F-d-C. S1 thickness allowance ±0.02 mm uniform (declared only); total track ≤22 mm, absolute distortion ≤2%, MTF ≥0.30 at 60 cycles/mm both directions. Baseline 15.3 mm image gap, radial quick-focus candidate, deliberately altered radius. Each lens reload must reproduce all worst actuals within 1e-6. Observed EFL 16.0101 mm, minimum MTF 0.00219 → 0.01370; both fail. The altered lens also fails focal length. No feasible design is implied.

B: 1 W point source, 8° half cone, movable absorbing rectangular detector used as baffle and 16×16 receiver. Three 2,000-ray traces per layout, no split/scatter/polarization, native seed not controlled. Clear detectors, reject trace errors, check corresponding ZRD count and energy closure within 1e-5 W. Ratio is receiver flux outside a four-pixel-radius circle divided by all receiver flux; zero denominator aborts. This is a spatial spill proxy, not a ghost-path classification. Clear/baffled received 1.000/0.8775 W, outer ratio 0.47253/0.41793. Repeats were effectively identical and not proven independent; scatter is not a confidence interval. File hashes change on regeneration.

Construction script SHA-256 (LF normalized): `bacc104f15f8f5ab528b0529ca63728331e7740c491c7a4d799ab29a3864f5b1`.
