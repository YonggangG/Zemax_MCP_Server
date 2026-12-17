# Tool coverage

## Source of truth

Tool coverage is generated at runtime from the normalized registry; there is no hand-maintained manifest file. Inspect the complete union with:

```powershell
uv run zemax-mcp manifest
```

The manifest is intended to include:

- package name and version;
- protocol/compatibility metadata;
- `toolCount`;
- category summaries;
- the complete `tools` array.

Each tool entry includes its name, description, category, backend operation, input schema, source provenance, and `implementationStatus`.

The [v0.3.0 reference with examples](tool-reference.md) covers the catalog, which reports **201 tools**: advanced (1), advanced-analysis (20), analysis (25), configuration (11), glass (8), lifecycle (14), merit (12), non-sequential (31), optimization (12), sequential (29), settings (26), tolerancing (10), xdat (2). The dispatcher and session expose 200 public handlers. [Native tool additions](native-tools.md) cover seven operations on copies and a project inventory preflight. See [Batches 6–11](expansion-guide.md) for the 40 new tools and existing tool changes. See the [optimization and lookup results](optimization-live-results.json) for the previous 11 implementations. MCP also advertises 3 resources and 3 prompts. The two new lifecycle tools, `zemax_create_zar` and `zemax_restore_zar`, have [standalone round-trip results](zar-live-results.json). See `live-test-report.md` and `tool-coverage.json` for the complete inventory. Run `uv run zemax-mcp report --check` to prevent report drift.

## Status model

| Status | Meaning | Evidence required |
| --- | --- | --- |
| `scaffolded` | The tool name, schema, category, and provenance are cataloged, but the implementation is incomplete. | Deterministic manifest generation. |
| `offline-implemented` | The MCP wrapper and service/backend behavior are implemented and tested with fakes or other offline facilities. | Offline contract/unit/stdio tests. |
| `live-verified` | The tool has succeeded against a recorded licensed OpticStudio environment. | An opt-in live test record with version, mode, license assumptions, input fixture, and expected result. |
| `unsupported` | The project intentionally cannot support the tool in its present design/environment. | A stable reason, such as unavailable ZOS-API capability, unsafe semantics, platform limitation, or missing legal redistribution right. |

Status is per tool, not per category or package version. A tool can be registered in MCP while still `scaffolded`, and an `offline-implemented` wrapper can still fail on a particular OpticStudio release or license.

## What offline implementation proves

Offline coverage can verify:

- MCP name and schema registration;
- argument validation and defaulting;
- operation dispatch and normalized JSON output;
- error mapping and unsupported behavior;
- lifecycle and ownership behavior using a fake backend;
- deterministic category and provenance metadata.

It does not verify ZOS-API member names, COM/.NET behavior, optical correctness, license availability, performance, or application UI state.

## Live-verification record

A future live-verification record should include at least:

- tool and package version;
- Windows version and architecture;
- Python version and pythonnet/.NET runtime;
- OpticStudio version/build;
- standalone or extension mode and extension instance ID when applicable;
- relevant license/API entitlement;
- non-proprietary or redistributable fixture description;
- expected assertions and observed result;
- cleanup behavior and whether files/application state were modified.

Do not include proprietary lens files, assemblies, activation data, or customer designs in the repository.

## Union policy

The catalog targets the complete public tool union of the two pinned upstream commits documented in [migration.md](migration.md). Overlaps are deduplicated without dropping provenance. Divergent operations remain visible. Newly discovered tools enter as `scaffolded`; they are never silently omitted because implementation work is incomplete.

## Release reporting

A release should report counts by status from the generated manifest, for example:

```text
scaffolded: <generated>
offline-implemented: <generated>
live-verified: <generated>
unsupported: <generated>
```

The current source-derived counts are `live-verified: 200`, `offline-implemented: 0`, `scaffolded: 0`, and `unsupported: 1`. The [eight camera diagnostics](camera-diagnostics.md) have two separate standalone checklists within `tests/batch5_checklist.json`. The [97-tool standalone run](../live-test-report.md) adds five [sanitized result files](live-inventory/) to the earlier 47 records by tool. Verification covers the specific scenarios in each record, not all modes or parameter combinations. Global Search was verified for a bounded run, cancellation and reopening a saved solution, not convergence.
