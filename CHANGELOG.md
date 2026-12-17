# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases are intended to follow semantic versioning.

## [Unreleased]

### Documentation

- Keep current documentation English-only; remove the Chinese installation guide and its README/release-note links. Published version tags and package artifacts remain unchanged.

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

[Unreleased]: https://github.com/YonggangG/Zemax_MCP_Server/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/YonggangG/Zemax_MCP_Server/releases/tag/v0.2.0
[0.1.0]: https://github.com/YonggangG/Zemax_MCP_Server/releases/tag/v0.1.0
