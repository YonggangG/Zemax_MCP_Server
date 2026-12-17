# zemax-mcp

A Windows-only [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server for automating Ansys Zemax OpticStudio through ZOS-API.

`zemax-mcp` exposes sequential, non-sequential, analysis, optimization, glass, tolerancing, configuration, and lifecycle operations to MCP clients such as Cherry Studio, Claude Desktop, Claude Code, and other clients that can launch a local stdio server.

> **[v0.3.0 · Windows release and upgrade guide](docs/releases/v0.3.0.md)** · **[Tool reference: examples for all 201 names](docs/tool-reference.md)**
>
> 200 executable tools have recorded live scenarios on OpticStudio 2025 R1.01. `zemax_eval` is disabled. Verification is per tool, not every option, release or connection mode. See [camera diagnostics](docs/camera-diagnostics.md), [expanded workflows](docs/expansion-guide.md) and [native utilities](docs/native-tools.md). Project-to-file conversion is inspection only.

## Contents

- [What changed in v0.3.0](#what-changed-in-v030)
- [Tool reference and examples](docs/tool-reference.md)
- [Current MCP surface](#current-mcp-surface)
- [Prerequisites](#prerequisites)
- [Download from GitHub](#download-from-github)
- [Install and validate](#install-and-validate)
- [Run the server](#run-the-server)
- [Configure MCP clients](#configure-mcp-clients)
- [Runtime configuration](#runtime-configuration)
- [Testing and development](#testing-and-development)
- [Security and proprietary files](#security-and-proprietary-files)

## What this project does

The package separates the public JSON/MCP surface from the proprietary .NET runtime. Source inspection, packaging, CI, catalog generation, and offline tests therefore remain redistributable and runnable without Ansys software. Live optical operations load Python.NET and the locally installed ZOS-API assemblies only when needed.

The public interface is maintained in the checked-in tool registry and capability manifest. Each tool has an explicit implementation and evidence status so users can distinguish live-verified behavior from offline-tested or scaffolded functionality.

## What changed in v0.3.0

| Capability | v0.1.0 | v0.2.0 | v0.3.0 |
| --- | ---: | ---: | ---: |
| Registered tools | 143 | 145 | 201 |
| Executable handlers | 131 | 144 | 200 |
| Tools with recorded live scenarios | 34 | 144 | 200 |
| Reserved / scaffolded tools | 11 | 0 | 0 |

The 56 additions include through-focus MTF, wavefront and surface maps, coating response, thermal configurations, tolerance files and results, ZPRJ archives, detector path analysis, image simulation, STEP export and design trials on optical copies. See the [native API assessment](docs/tool-reference.md#native-api-coverage-and-future-work) for remaining limitations. The [v0.2.0 history](docs/releases/v0.2.0.md) covers earlier ZAR, merit and optimizer changes.

**Upgrade safely.** Save designs, finish optimization and stop the old server. Keep the old installation and client settings for rollback. Install the verified release in a fresh directory or environment before switching clients. In particular, review the corrected normalized RMS calculation and paired ZRD requirement in the [upgrade guide](docs/releases/v0.3.0.md). Python bounds still do not constrain native optimizers.

### Important changes when upgrading from v0.2.0

- **Recompute RMS spot baselines:** `zemax_rms_spot` now evaluates normalized `hx`/`hy` directly with the corrected chief-ray reference; its result has `field: null`, not a configured field-row number.
- **Pair detector data with the design:** filtered NSC Detector Viewer calls require a matching ZRD in the lens directory. Native material lookup and retained ZTD results are opt-in.
- **Install image dependencies:** Image Simulation and layout PNG export need the `images` extra. Image Simulation also requires explicit consent for one temporary PNG in the Zemax Images directory.
- **Check ownership and licensing:** use owned standalone sessions for new design previews and restricted exports. Path Analysis and critical rayset generation require Premium or Enterprise. Project conversion preflight is inspection only, not conversion.
- **Retain a rollback installation:** stop the old server, install into a new environment, validate version `0.3.0` and 201 advertised tools, then update the client's executable path. See [wheel/source commands and rollback](docs/releases/v0.3.0.md#install-or-upgrade-on-windows).

## Current MCP surface

The source-derived catalog currently contains:

| Surface or status | Count |
| --- | ---: |
| Registered tools | **201** |
| MCP resources | **3** |
| MCP prompts | **3** |
| Production handlers | **200** |
| Live-verified tools | **200** |
| Offline-implemented tools | **0** |
| Scaffolded tools | **0** |
| Unsupported tools | **1** |

The manifest tracks evidence per tool, not per option or file type. The intentionally unsupported tool is `zemax_eval`.

Capability statuses mean:

- `live-verified`: exercised successfully against a documented OpticStudio/API environment.
- `offline-implemented`: implemented and tested with fakes or offline tests, but not proven against a live ZOS-API environment.
- `scaffolded`: its public name and contract are cataloged, but execution is not implemented.
- `unsupported`: intentionally unavailable, with the reason recorded in the catalog.

The server also provides these resources:

- `zemax://catalog/manifest`
- `zemax://catalog/capabilities`
- `zemax://session/status`

And these workflow prompts:

- `zemax_analyze_system`
- `zemax_optimize_system`
- `zemax_build_nsc_system`

Inspect the source-of-truth report with:

```powershell
uv run zemax-mcp manifest
uv run zemax-mcp report --check
```

See [Tool coverage](docs/tool-coverage.md), [`tool-coverage.json`](tool-coverage.json), and the curated [live test report](live-test-report.md).

### Native Image Simulation

`zemax_image_simulation` exports a new PNG using an installed RGB BMP. It requires the `images` extra and explicit consent to one temporary file in the configured Zemax Images directory. See [usage and safety limits](docs/expansion-guide.md#native-image-simulation).

### Merit functions and bounded optimization

See the [optimization guide](docs/optimization.md) for operand lookup, the native merit wizards, Forbes OPD generation and asynchronous multistart. **Python variable bounds do not apply to native local, global or Hammer optimization.** NumPy is installed with the base package. After upgrading a local checkout, stop the old server before running `uv sync --frozen` and restarting your client.

### Create and restore Zemax archives (.ZAR)

Connect first. For `zemax_create_zar`, save the current non-project lens and all changes before calling the tool. Use an absolute, unused filename in an existing folder. Compression defaults to `true`.

```json
{"filePath":"C:\\Optics\\backup.zar", "useDataCompression":true}
```

For `zemax_restore_zar`, connect in **standalone mode**. Use a trusted archive and a new or empty destination with an existing parent:

```json
{"filePath":"C:\\Optics\\backup.zar", "outputFolder":"C:\\Optics\\Restored"}
```

Restore uses a temporary system, disables overwrite and extracts dependencies into a lens project rather than shared Zemax folders. The current lens remains active. To switch designs, pass the desired returned `lens_paths` entry to `zemax_open_file` as `filePath` after saving your work. Lens projects use `.zprj` for subsequent archiving, using the separate [project tools](docs/expansion-guide.md).

Use only trusted archives: projects can contain DLLs, and project extraction is not a security sandbox. Restore rejects unsafe member names and archives over 10,000 entries. Both tools accept `timeoutSeconds` (default 60, greater than 0 and at most 300) for asynchronous native tools only. OpticStudio 2025 R1.01 uses blocking archive calls; a client timeout does not cancel them. Check for partial files before retrying a failed operation.

## Prerequisites

### Offline installation, development, and CI

- Windows 10 or Windows 11, 64-bit.
- CPython 3.11 or 3.12, 64-bit.
- [`uv`](https://docs.astral.sh/uv/).
- A compatible .NET runtime for Python.NET, normally the Windows .NET Framework runtime available on supported OpticStudio workstations.
- Git, if cloning the repository instead of downloading a ZIP archive.

Confirm that the commands are available:

```powershell
python --version
git --version
uv --version
```

### Live OpticStudio use

Live operations additionally require:

- A locally installed, ZOS-API-capable version of Ansys Zemax OpticStudio.
- A valid OpticStudio/API license and an available license seat.
- Access to the ZOS-API assemblies installed with OpticStudio.
- For Interactive Extension mode, a running OpticStudio instance configured to accept the extension connection.
- Permission under your Ansys license and organizational policy to perform the requested automation.

This package does not include, grant, emulate, or bypass OpticStudio or ZOS-API licensing.

## Download from GitHub

[YonggangG/Zemax_MCP_Server](https://github.com/YonggangG/Zemax_MCP_Server) · [Releases](https://github.com/YonggangG/Zemax_MCP_Server/releases) · [Report an issue](https://github.com/YonggangG/Zemax_MCP_Server/issues)

For the 201-tool version, use [v0.3.0](https://github.com/YonggangG/Zemax_MCP_Server/releases/tag/v0.3.0) rather than `main`, which can change after publication. The [tool reference](docs/tool-reference.md) is also installed as `zemax_mcp/tool-reference.md` by the wheel.

### Option 1: Clone with Git

Install Git and `uv` first, then verify that both commands are available:

```powershell
winget install --id Git.Git --exact --source winget
winget install --id astral-sh.uv --exact --source winget
git --version
uv --version
git clone --branch v0.3.0 https://github.com/YonggangG/Zemax_MCP_Server.git
cd Zemax_MCP_Server
```

If either command is still unavailable after installation, close and reopen PowerShell before continuing.

To move an existing clean clone to this fixed release, stop the server and back up your installation first. Preserve local edits before switching:

```powershell
git status --short
git fetch origin --tags
git switch --detach v0.3.0
uv sync --frozen --no-dev --extra images --python 3.11
```

A release checkout is detached intentionally; do not use `git pull` there. Developers following the moving `main` branch can use `git pull --ff-only` only on a clean, non-diverged `main`. For safer upgrades and rollback, use a separate installation as described above.

### Option 2: Download the source ZIP

Download the fixed v0.3.0 source tree from:

<https://github.com/YonggangG/Zemax_MCP_Server/archive/refs/tags/v0.3.0.zip>

Extract the ZIP, open PowerShell in the extracted directory, and follow the installation instructions below.

### Option 3: Use a GitHub Release

Use the [v0.3.0 release](https://github.com/YonggangG/Zemax_MCP_Server/releases/tag/v0.3.0). See the [Windows installation and upgrade guide](docs/releases/v0.3.0.md) for the wheel, locked source installation, checksum verification and rollback.

The repository source is the normal choice for development and for the checked-in MCP client examples. The `dist/` folder is generated build output and is **not** the GitHub source repository. Do not upload an old local `dist/` blindly; rebuild and inspect release artifacts before publishing them.

## Install and validate

### Minimal runtime installation from a checkout

From the repository root:

```powershell
uv sync --frozen --no-dev --python 3.11
uv run --frozen --no-dev zemax-mcp version
uv run zemax-mcp doctor
uv run zemax-mcp report --check
```

Start the default stdio server with:

```powershell
uv run zemax-mcp serve
```

The server waits for an MCP client on standard input/output. It may appear idle when started directly in a terminal; that is normal.

For Image Simulation and layout PNG export, install and retain the image extra:

```powershell
uv sync --frozen --no-dev --extra images --python 3.11
.\.venv\Scripts\zemax-mcp.exe version
.\.venv\Scripts\zemax-mcp.exe doctor
.\.venv\Scripts\zemax-mcp.exe serve
```

When launching through `uv run` instead of the direct executable, include `--frozen --no-dev --extra images` so the client uses the same runtime extras. See the [release guide](docs/releases/v0.3.0.md) for checksum verification and wheel installation.

### Development installation

Install all optional and development dependencies:

```powershell
uv sync --frozen --all-extras --dev
```

### Optional direct executable

After `uv sync`, the checkout contains a console executable at:

```text
C:\path\to\Zemax_MCP_Server\.venv\Scripts\zemax-mcp.exe
```

This absolute executable path is useful when a GUI client cannot find `uv` through its inherited `PATH`. Validate it with:

```powershell
.\.venv\Scripts\zemax-mcp.exe version
.\.venv\Scripts\zemax-mcp.exe doctor
```

### What `doctor` checks

`zemax-mcp doctor` checks the Python version, installed MCP SDK, expected MCP SDK API import, non-empty tool catalog, CLR-free session import, and host platform information.

It does **not** prove that:

- ZOS-API assemblies can be loaded;
- an OpticStudio license is available;
- standalone or Interactive Extension connection succeeds;
- a particular lens can be opened or modified;
- every registered tool works in the installed OpticStudio version.

For an actual live connectivity test, start the server from an MCP client and call `zemax_connect`.

## Run the server

### CLI commands

```powershell
uv run zemax-mcp version
uv run zemax-mcp doctor
uv run zemax-mcp doctor --json
uv run zemax-mcp manifest
uv run zemax-mcp manifest --compact
uv run zemax-mcp report
uv run zemax-mcp report --check
uv run zemax-mcp serve
```

Calling `zemax-mcp` without a subcommand also starts the stdio server.

### Transports

| Transport | Example | Intended use |
| --- | --- | --- |
| stdio | `uv run zemax-mcp serve` | Default and recommended for Cherry Studio, Claude Desktop, and Claude Code. |
| SSE | `uv run zemax-mcp serve --transport sse --host 127.0.0.1 --port 8000` | Local clients that specifically require the legacy SSE transport. |
| Streamable HTTP | `uv run zemax-mcp serve --transport streamable-http --host 127.0.0.1 --port 8000` | Local HTTP MCP clients. |

The checked-in client examples use stdio. SSE and Streamable HTTP are supported by CLI routing but are not the primary live-evidence transport. They do not add authentication or TLS; keep them bound to `127.0.0.1` unless a reviewed gateway supplies access control, encryption, and auditing.

## Configure MCP clients

Use absolute Windows paths. For stdio, MCP JSON-RPC owns standard input/output; diagnostics must not be inserted into stdout. Avoid wrapping the server in PowerShell, `cmd /c`, or a pipeline unless the client specifically requires a shell.

Ready-to-edit templates are in [`examples/`](examples/):

- [`examples/cherry-studio.json`](examples/cherry-studio.json)
- [`examples/claude-desktop.json`](examples/claude-desktop.json)
- [`examples/claude-code.mcp.json`](examples/claude-code.mcp.json)
- [`examples/extension-env.json`](examples/extension-env.json)

### Cherry Studio

In **Settings → MCP Servers**, add a local command/stdio server:

- **Name:** `zemax`
- **Type/transport:** `stdio` or local command
- **Command:** `uv`
- **Arguments:** `--directory`, `C:\path\to\Zemax_MCP_Server`, `run`, `zemax-mcp`, `serve`
- **Environment:** at minimum, choose the intended connection mode

Equivalent JSON-shaped configuration:

```json
{
  "mcpServers": {
    "zemax": {
      "command": "uv",
      "args": [
        "--directory",
        "C:\\path\\to\\Zemax_MCP_Server",
        "run",
        "zemax-mcp",
        "serve"
      ],
      "env": {
        "ZEMAX_MCP_CONNECTION_MODE": "standalone",
        "ZEMAX_MCP_INSTALL_DIR": "C:\\Program Files\\Ansys Zemax OpticStudio 2025 R1.01",
        "ZEMAX_MCP_ZOSAPI_PATH": "C:\\Program Files\\Ansys Zemax OpticStudio 2025 R1.01\\ZOSAPI.dll"
      }
    }
  }
}
```

If Cherry Studio cannot resolve `uv`, set `command` to the absolute `C:\\path\\to\\Zemax_MCP_Server\\.venv\\Scripts\\zemax-mcp.exe` path and set `args` to `["serve"]`.

> **Verify the paths before saving:** `ZEMAX_MCP_INSTALL_DIR` and `ZEMAX_MCP_ZOSAPI_PATH` are examples for one workstation. Confirm the OpticStudio version, Windows user name, and DLL location on your computer, then replace these values as needed.

Save and enable the entry. For v0.3.0, expect 201 tools after restart, including `zemax_quick_adjust` and `zemax_image_simulation`. A connected MCP client alone does not establish a licensed OpticStudio connection.

### Claude Desktop

On Windows, edit the per-user configuration file, normally:

```text
%APPDATA%\Claude\claude_desktop_config.json
```

Add the server under `mcpServers`:

```json
{
  "mcpServers": {
    "zemax": {
      "command": "uv",
      "args": [
        "--directory",
        "C:\\path\\to\\Zemax_MCP_Server",
        "run",
        "zemax-mcp",
        "serve"
      ],
      "env": {
        "ZEMAX_MCP_CONNECTION_MODE": "standalone",
        "ZEMAX_MCP_INSTALL_DIR": "C:\\Program Files\\Ansys Zemax OpticStudio 2025 R1.01",
        "ZEMAX_MCP_ZOSAPI_PATH": "C:\\Program Files\\Ansys Zemax OpticStudio 2025 R1.01\\ZOSAPI.dll"
      }
    }
  }
}
```

> **Verify the paths before saving:** `ZEMAX_MCP_INSTALL_DIR` and `ZEMAX_MCP_ZOSAPI_PATH` are examples for one workstation. Confirm the OpticStudio version, Windows user name, and DLL location on your computer, then replace these values as needed.

Alternatively, set `command` to the absolute `.venv\Scripts\zemax-mcp.exe` path and set `args` to `["serve"]`.

Restart Claude Desktop completely after changing the configuration. If `uv` works in PowerShell but not in Claude Desktop, use `where.exe uv` and place the returned absolute `uv.exe` path in `command`, or use the direct executable pattern above.

### Claude Code

Register the checkout as a local stdio server:

```powershell
claude mcp add --transport stdio zemax -- uv --directory C:\path\to\Zemax_MCP_Server run zemax-mcp serve
claude mcp list
```

Or register the direct executable:

```powershell
claude mcp add --transport stdio zemax -- C:\path\to\Zemax_MCP_Server\.venv\Scripts\zemax-mcp.exe serve
claude mcp list
```

For a project-shared `.mcp.json`, start with [`examples/claude-code.mcp.json`](examples/claude-code.mcp.json). Do not commit user-specific absolute paths, license information, customer paths, or secrets.

### Other stdio MCP clients

Use one of these equivalent launch patterns:

```text
uv --directory C:\path\to\Zemax_MCP_Server run zemax-mcp serve
```

or:

```text
C:\path\to\Zemax_MCP_Server\.venv\Scripts\zemax-mcp.exe serve
```

Map the command, argument list, and environment variables into the client’s local-process/stdio MCP configuration format.

## Runtime configuration

Environment variables are the stable way to configure desktop stdio clients:

| Variable | Meaning | Default |
| --- | --- | --- |
| `ZEMAX_MCP_INSTALL_DIR` | OpticStudio installation root | auto-discover |
| `ZEMAX_MCP_ZOSAPI_PATH` | ZOS-API directory or full path to `ZOSAPI.dll` | auto-discover |
| `ZEMAX_MCP_CONNECTION_MODE` | `standalone` or `extension` | `standalone` |
| `ZEMAX_MCP_INSTANCE_ID` | Interactive Extension instance ID | `0` |
| `ZEMAX_MCP_WORKER_NAME` | Internal serialized ZOS worker name | `zemax-zos-worker` |
| `ZEMAX_MCP_GLASSCAT_DIR` | Explicit Glasscat search root(s), separated by the Windows path separator | unset |
| `ZEMAX_MCP_ZEMAX_ROOT` | Zemax root whose `Glasscat` subdirectory should be searched | unset |
| `ZEMAX_MCP_ALLOW_DESTRUCTIVE` | Must be `1` in addition to explicit tool confirmation for destructive Design Lockdown | unset |

Discovery checks explicit configuration first, followed by common Windows registry entries and known Program Files locations. If discovery fails, set `ZEMAX_MCP_ZOSAPI_PATH` explicitly.

### Standalone versus Interactive Extension

| Mode | Behavior | Recommended use |
| --- | --- | --- |
| `standalone` | Starts and owns a headless OpticStudio application through ZOS-API. The server may close the application it created. | Reproducible automation jobs and isolated MCP sessions. |
| `extension` | Borrows a user-started OpticStudio application through Interactive Extension. The server must not close the borrowed application by default. | Inspecting or modifying a system already open in the OpticStudio UI. |

For extension mode, enable Interactive Extension in OpticStudio before the MCP server connects, then use:

```json
{
  "ZEMAX_MCP_CONNECTION_MODE": "extension",
  "ZEMAX_MCP_INSTANCE_ID": "0"
}
```

Instance IDs are installation/session specific. `0` selects the first or default available instance.

## Architecture

```text
MCP transport / CLI
        |
Tool registry + source-derived manifest
        |
Pydantic contracts and service layer
        |
Process-wide serialized ZOS executor
        |
ZOS backend protocol
     /       \
Fake backend   Python.NET + local ZOS-API assemblies
```

Key design rules:

- Public modules and catalog inspection remain importable without loading OpticStudio or initializing Python.NET.
- Proprietary assembly loading occurs only in the dedicated ZOS execution path.
- ZOS-API calls are serialized because automation objects are stateful and thread-sensitive.
- Standalone applications are owned; Interactive Extension applications are borrowed.
- Handles prevent raw .NET objects from leaking into JSON/MCP contracts.
- Fake backends support deterministic offline contract and lifecycle tests.

See [Architecture](docs/architecture.md).

## Testing and development

Run the public offline checks from the repository root:

```powershell
uv sync --frozen --all-extras --dev
uv run zemax-mcp report --check
uv run ruff format --check .
uv run ruff check .
uv run mypy src tests
uv run pytest -m "not live_zemax" --cov=zemax_mcp --cov-report=term-missing --cov-report=xml
uv build
uv run python scripts/verify_dist_contents.py dist
```

Live tests require both the marker and an explicit opt-in on a licensed workstation; they never run in public CI:

```powershell
$env:ZEMAX_MCP_LIVE = '1'
uv run pytest -m live_zemax
```

Review live tests before running them. They may launch OpticStudio, consume a license seat, create output, or modify the active disposable system. See [Testing](docs/testing.md).

## Security and proprietary files

This server can open, modify, optimize, and save optical systems. Treat MCP access as local automation authority over the connected OpticStudio environment. Do not enable the server for untrusted users or prompts without suitable process, filesystem, network, and client controls.

This repository and its Python distributions do **not** include or redistribute ZOS-API DLLs, OpticStudio executables, glass catalogs, sample lens files, license material, or other Ansys/Zemax assets. At runtime the package discovers assemblies from the user’s licensed local installation.

Do not copy proprietary files into the repository, wheels, source archives, CI artifacts, examples, or bug reports. See [SECURITY.md](SECURITY.md) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Troubleshooting

Start with:

```powershell
uv run zemax-mcp doctor
uv run zemax-mcp doctor --json
uv run zemax-mcp report --check
```

See [Troubleshooting](docs/troubleshooting.md) for `uv` path resolution, missing assemblies, Python/.NET bitness mismatches, unavailable licenses, Interactive Extension setup, stdio contamination, and stale client processes.

## Roadmap

See [Roadmap](docs/roadmap.md). Registration and offline implementation are not substitutes for expanding repeatable live-verification coverage across supported OpticStudio versions and connection modes.

## License

MIT. See [LICENSE](LICENSE).

Ansys, Zemax, OpticStudio, ZOS-API, Claude, and Cherry Studio are trademarks or products of their respective owners. This project is not endorsed by or affiliated with those vendors unless explicitly stated.
