# Using the optimization tools

Connect in standalone mode and work on a copy. Save a backup before changing the merit function. The solvers modify the connected system in memory; they do not save the lens or write bound sidecars. Results from the [standalone verification](optimization-live-results.json) cover specific examples, not every optical system or option.

## Look up operands

- `zemax_info {}` returns connection mode, ownership, version, system and sample paths, not license serials.
- `zemax_search_operands {"query":"focal length","category":"first_order","maxResults":5}` searches the installed MFE enum and curated descriptions. The limit is 1–100.
- `zemax_operand_help {"operandType":"EFFL"}` gives the wavelength parameter, example and related terms. On 2025 R1.01, 32 of 438 names have detailed entries. `mnemonic_only` means the name exists but the tool has no authored documentation for it.

## Build a sequential merit function

These tools replace rows by default. Use `clearExisting:false` on the modern wizard or Forbes builder to append. Back up a custom merit function separately. The builders also attempt to reload a temporary `.MF` backup on error.

| Tool | Example input | Behavior |
|---|---|---|
| `zemax_merit_wizard` | `{"optimizationGoal":"RMS_Spot"}` | Legacy goal alias. Replaces existing rows. |
| `zemax_optimization_wizard` | `{"criterion":"RMSWavefront","rings":3,"arms":6,"clearExisting":false}` | Native wizard. `wavelength` must be 0; `includeAllFields:false` selects field 1. Gaussian arms: 6, 8, 10 or 12. Check actual grid size for rectangular sampling. |
| `zemax_forbes_merit_function` | `{"operandType":"OPDC","rings":3,"arms":6,"wavelength":1}` | Explicit OPDC, OPDM or OPDX rows, normalized field and wave weights, optional CONF grouping and BLNK comments. 1–64 rings, even 2–128 arms, at most 50,000 new rows. |

Forbes sampling integrates in squared pupil radius. Axial Radau includes the origin. Set `assumeSymmetry:false` for designs without the assumed rotational/meridional symmetry. Avoid this circular-pupil rule for heavily clipped or non-circular pupils. Check `zemax_merit_value` and `zemax_get_merit_function` after construction.

## Set and verify hard bounds

1. Mark the desired sequential LDE cell variable using `zemax_set_surface_solve`, e.g. `{"surfaceNumber":2,"property":"thickness","solveType":"Variable"}`. Choose a valid surface for your design.
2. Call `zemax_get_variables {}`. Use its one-based **variable number**, not a surface number. Coordinates are LDE values (radius, not curvature). The custom solver varies continuous writable LDE cells only, not field coordinates, MCE variables or model-glass coefficients.
3. Use `zemax_set_variable_constraints`, for example if variable 1 is the desired image gap:

```json
{"constraints":[{"variableNumber":1,"constraint":"MinAndMax","min":40,"max":54}]}
```

`MinOnly`, `MaxOnly` and `Unconstrained` take just `min`, just `max`, or neither. Omitted variables keep their settings. Recheck bounds after changes to solves, geometry, units or system. Bounds are session-local. **Native `zemax_optimize`, `zemax_global_search` and `zemax_hammer` do not enforce them.**

4. Run `zemax_constrained_optimize {"maxIterations":20}`. The Python projected LM solver uses native merit evaluation and positive weighted residuals, with optional Broyden updates. Negative (Lagrange) weights are unsupported. The start is projected into the bounds, so `initial_merit` is the feasible starting merit. Check the termination message, final merit and actual lens values. A finite iteration limit does not guarantee convergence. Limits: 256 variables and 2 million Jacobian entries.

## Run background trials

`zemax_multistart_optimize` requires an owned standalone session. Example:

```json
{"maxTrials":5,"initialLmIterations":10,"lmIterationsPerTrial":8,"randomizationPercent":5,"constrainedOnly":true,"glassSubstitutionProbability":0}
```

- Start returns immediately. Poll `zemax_multistart_status {}`; initialization errors also appear there. The terminal states are `completed`, `stopped` and `failed`. Only one job can run; finish it before calling other optical tools.
- `zemax_multistart_stop {}` requests cooperative cancellation. Poll until `running:false`; an in-flight native calculation cannot be interrupted instantly. The accepted best design is restored on stop. Disconnect requests a stop before releasing the application.
- Use `resume:true` to skip initial LM and run `maxTrials` more trials on an unchanged design. The checkpoint is in memory, not a disk snapshot. Editing or replacing the system or merit function invalidates it. Resume is not a deterministic replay of a random sequence.
- `constrainedOnly` controls the random perturbations, not which coordinates LM can adjust. Two-sided perturbations use the bound span; otherwise they use the current magnitude or 1 at zero. A positive glass probability (default 0.5) only considers explicitly marked `MaterialSubstitute` surfaces with a single active catalog containing the current glass. Set it to 0 for fixed materials. `eligible_glasses` and `glass_trials` report what was possible and attempted.

## Reproduce verification

With an available licensed seat and a configured installation, set `ZEMAX_MCP_LIVE=1` and run `uv run pytest -q -s tests/test_optimization_live.py`. For sanitized evidence, set `ZEMAX_TEST_EVIDENCE` to a **new** JSON file path. No proprietary inputs are needed.
