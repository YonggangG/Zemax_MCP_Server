# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases are intended to follow semantic versioning.

## [Unreleased]

## [0.6.1+os26] - 2026-12-29 (GitHub v0.6.1)

- Removed the nonfunctional `zemax_eval` placeholder. All 235 remaining tool contracts are unchanged.

## [0.6.0+os26] - 2026-12-29 (local Enterprise build)

- Added ten [2026 diagnostics and analyses](docs/os26.md), including STAR material properties and camera sampling.
- Added bounded, structured errors and strict predispatch validation against existing advertised schemas.
- Discover version-suffixed Program Files installations. Include Pillow by default.
- Corrected false cemented-element rejection in uniform thermal studies. Tests accept both ZOS and ZMX Double Gauss samples.

## [0.5.0] - 2026-12-21

Includes `zemax_design_report`: 16 sections, scaled vector layout, inline SVG and optional studies.

[Windows upgrade and limits](docs/releases/v0.5.0.md) · 226 tools, 225 executable, 5 prompts, 5 resources.

Adds camera review and DFM policies, Huygens width measurements, verified prescription and merit candidates, centered optomechanics, CAD tables, reflection screening, plane fold and scan operations, and directional tolerance reports.

## [0.4.0] - 2026-12-18

[Windows upgrade guide](docs/releases/v0.4.0.md) · 215 tools, 214 executable, 5 prompts, 3 resources.

- Adds license-field redaction, isolated optical reviews, inline specifications, sampled audits, lens checkpoints, controlled trials, catalog substitutions, thermal screening and paired thickness yield studies.
- Adds opt-in local history, offline report rendering, two original demonstration systems and engineering prompts. See [workflows](docs/engineering-workflows.md). Existing checkpoint guards are optional. No version promotion.

## [0.3.0] - 2026-12-16

[Windows release and upgrade guide](docs/releases/v0.3.0.md) · [Tool reference and native API roadmap](docs/tool-reference.md)

This release adds 56 names since v0.2.0. All 200 executable handlers have recorded live scenarios. The 201st name, `zemax_eval`, is disabled. The wheel and source distribution both include the reference and its JSON examples.

### Documentation

- Keep current documentation English-only; remove the Chinese installation guide and its README/release-note links. Published version tags and package artifacts remain unchanged.

### Changes by development milestone

- `0.3.0.dev14`: add [eight native API wrappers](docs/native-tools.md), including four copy-only design trials, critical raysets, LightningTrace, mixed-mode singlet conversion and a read-only project conversion preflight. Project dependency relocation remains disabled.

- `0.3.0.dev13`: add `zemax_image_simulation` with native PNG output, explicit temporary-file consent, no-overwrite export, and live scale/orientation checks. All 48 expansion names now have live scenarios.

- `0.3.0.dev12`: add native `zemax_nsc_path_analysis` with Premium verification and a guarded standalone ZRD reader. Image Simulation was still deferred in dev12.

- Batches 6–11 (`0.3.0.dev11`): 38 [new tools and verified extensions](docs/expansion-guide.md). Includes image-quality diagnostics, geometry, tolerancing, coatings, thermal and alignment tools, NSC, STEP, PNG and isolated projects. Path Analysis and Image Simulation were deferred in dev11.
- Correct `zemax_rms_spot` normalized field and chief-ray evaluation. The `field` response is now null because Hx/Hy need not be a configured row. Field responses now include vignetting. Filtered NSC Detector Viewer requires a paired ZRD. Native material queries and ZTD retention are opt-in.

- Batch 5 (`0.3.0.dev5`): add [eight read-only camera diagnostics](docs/camera-diagnostics.md), with separate live checks for sequential and NSC measurements, three through-focus MTF methods, pupil wavefront and grid distortion. Preserve the original analysis allowlist.

## [0.2.0] - 2026-12-16

[Release notes and Windows upgrade instructions](docs/releases/v0.2.0.md)

### Documentation

- Add README version comparisons and fixed-tag installation/upgrade instructions, plus a Chinese download, checksum, client migration and rollback guide. Remove the obsolete workstation screenshot from the current source tree; historical commits remain unchanged.

### CI

- Match mypy’s Python target to each Windows matrix environment so Python 3.12 NumPy type declarations are parsed correctly.

### Packaging

- Emit Core Metadata 2.4 for both distributions for compatibility with Twine 6.2. Omit the workstation screenshot and future expansion proposals from the source archive.

### Live verification

- Added opt-in MCP stdio checks and per-tool observations for the remaining 97 handlers. The catalog now records 144 tools exercised in live scenarios and one deliberately unsupported tool.
- Fixed analysis settings applied to the base Python.NET proxy, UTF-16 text extraction, even-asphere coefficient orders, legacy wavelength default precedence, MCE row handling, and NSC source, trace and detector handling.
- Global Search reports bounded stop state separately from convergence. `zemax_run_tolerancing` accepts `saveReport: true` to retain a uniquely named report beside a saved lens.

### Added

- Implemented the 11 remaining scaffolded tools: session information, operand lookup, native merit wizards, Forbes OPD generation, session-local variable bounds, projected LM and nonblocking multistart with progress, cancellation and resume. NumPy is now a runtime dependency, loaded on demand. See [usage and limits](docs/optimization.md).
- `zemax_create_zar` and `zemax_restore_zar` for native ZAR creation and standalone restoration to an isolated lens project. Tested with generated ZOS and ZMX designs through MCP stdio on OpticStudio 2025 R1.01.

## [0.1.0] - 2026-09-13

### Added

- Windows Python package scaffold for an MCP stdio server over OpticStudio ZOS-API.
- Offline-safe runtime configuration, discovery, worker/executor, backend protocol, lifecycle state, and fake-test boundaries.
- Tool catalog and source-derived capability/evidence manifest with 143 cataloged tools across 13 categories, 131 production handlers, 34 live-verified tools, 97 offline-implemented tools, 11 scaffolded entries, one intentionally unsupported tool, 3 resources, and 3 prompts.
- CLI entry points for serving stdio, environment diagnostics, version reporting, and manifest inspection.
- GitHub-ready documentation for installation, client configuration, architecture, testing, troubleshooting, security, licensing, and roadmap.
- Windows-only offline CI matrix for CPython 3.11 and 3.12.

### Changed

- Implemented the project as a Python package with stable MCP contracts and explicit coverage statuses.
- Constrained the build backend to versions that emit metadata accepted by the release validation toolchain.

### Security

- Proprietary Ansys/Zemax assemblies and optical data are excluded from source, distributions, CI, and examples.
- Live OpticStudio tests are opt-in and excluded from public CI.

[Unreleased]: https://github.com/YonggangG/Zemax_MCP_Server/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/YonggangG/Zemax_MCP_Server/releases/tag/v0.4.0
[0.3.0]: https://github.com/YonggangG/Zemax_MCP_Server/releases/tag/v0.3.0
[0.2.0]: https://github.com/YonggangG/Zemax_MCP_Server/releases/tag/v0.2.0
[0.1.0]: https://github.com/YonggangG/Zemax_MCP_Server/releases/tag/v0.1.0
