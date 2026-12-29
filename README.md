# zemax-mcp

A Windows-only [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server for automating Ansys Zemax OpticStudio through ZOS-API.

`zemax-mcp` exposes sequential, non-sequential, analysis, optimization, glass, tolerancing, configuration, and lifecycle operations to MCP clients such as Claude Desktop, Cherry Studio, Claude Code, and other clients that can launch a local stdio server.

> **[Download v0.6.1](https://github.com/YonggangG/Zemax_MCP_Server/releases/tag/v0.6.1)** · **[Uninstall and upgrade](#uninstall-and-upgrade)** · **[235 tools](docs/tool-reference.md)**
>
> Developed with **Ansys Zemax OpticStudio 2026 R1.04 Enterprise** on Windows x64. The package and CLI report **0.6.1+os26**. Feature availability depends on your installation and license.

> **Python 3.15 (including 3.15.3) is not supported.** Use 64-bit Python 3.11 (recommended) or 3.12. [Keep your default Python and use 3.11 for Zemax MCP](#python-compatibility).

## Contents

- [What changed in v0.6.1](#what-changed-in-v061)
- [Uninstall and upgrade](#uninstall-and-upgrade)
- [Tool reference and examples](docs/tool-reference.md)
- [Current MCP surface](#current-mcp-surface)
- [Prerequisites](#prerequisites)
  - [Python compatibility](#python-compatibility)
  - [Pillow installation and verification](#pillow-installation-and-verification)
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

## What changed in v0.6.1

Developed with **Ansys Zemax OpticStudio 2026 R1.04 Enterprise**. GitHub tag: **v0.6.1**. Python package: **0.6.1+os26**.

- Ten new tools cover runtime health, design metrics, STAR material properties and other engineering workflows.
- The disabled `zemax_eval` placeholder was removed. Clients now discover **235 tools**, up from 226 in v0.5.0.
- Improved discovery of versioned OpticStudio installations and error reporting. Pillow is now installed by default.

See [2026 validation and license requirements](docs/os26.md). Evidence for older tools spans multiple OpticStudio releases.

## Current MCP surface

The source-derived catalog currently contains:

| Surface or status | Count |
| --- | ---: |
| Registered tools | **235** |
| MCP resources | **5** |
| MCP prompts | **5** |
| Production handlers | **235** |
| Live-verified tools (across recorded releases) | **235** |
| Offline-implemented tools | **0** |
| Scaffolded tools | **0** |
| Unsupported tools | **0** |

The manifest tracks evidence per tool, not per option or file type. All registered tools have a backend or lifecycle handler. Arbitrary code evaluation is not available.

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

- `zemax_engineering` — [recipes, history and demos](docs/engineering-workflows.md)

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

### Controlled optimization in Claude Desktop

> Start with a disposable standalone model with variables and an explicit objective. Verify the baseline with my inline spec. Start zemax_optimization_trial with the same spec. Record its baseline checkpoint and runId. Request one step at a time while running; cancel to stop. Use zemax_compare_designs to reload the baseline and retained IDs under the identical spec. Reject worse audits and failed or incomplete mandatory results. If no eligible design exists, stop. Keep the winner as a separate checkpoint. Never apply it automatically. Only after approval preview a restore, obtain separate confirmation, then reload and verify before any export.

### Private checkpoints (targeted standalone verification)

Set `ZEMAX_MCP_WORKSPACE` before starting the server to an existing dedicated local directory outside source, shared and synced folders. Use disposable standalone systems. Native saves can normalize editor defaults; checkpoint creation refuses a mismatched reload. `zemax_snapshot` returns a lens-only ID. Use `zemax_diff` against the current state or another ID. Preview `zemax_restore` before explicit confirmation; restored designs use a new working file. `zemax_snapshot_cleanup` lists IDs or previews removal. See SECURITY.md and the handbook. `autoSnapshot` is optional on selected mutating tools and defaults to false.

### Local review

Use `zemax_review` or paste this Claude Desktop recipe with the inline specification from [verify_spec](docs/tool-reference.md#zemax_verify_spec):

> Confirm an owned standalone disposable sequential copy; otherwise stop. Run zemax_performance_summary for the requested fields and wavelengths, zemax_design_audit for each configuration, then zemax_verify_spec with my inline spec. List worst margins, missing samples and NOT_EVALUATED checks. Do not save, refocus, optimize or upload files. Plots are advisory and cannot override measured verdicts.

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

### Python compatibility

The v0.6.1 wheel and source project both require Python `>=3.11,<3.13`. In an earlier Linux check, the v0.5.0 wheel printed its version on Python 3.15.3, but `uv sync` rejected that interpreter. The version command does not exercise Python.NET or ZOS-API.

If Python 3.15 is your default, **keep it installed**. For a source installation, open PowerShell in the downloaded project folder and select Python 3.11 for this project only:

```powershell
uv python install 3.11
uv sync --frozen --no-dev --python 3.11
.\.venv\Scripts\python.exe --version
```

The last command should print `Python 3.11.x`, even if `python --version` still shows 3.15. For a [wheel installation](#wheel-installation-alternative), use the Windows launcher with `py -3.11` after installing 64-bit Python 3.11.

### Live OpticStudio use

Live operations additionally require:

- A locally installed, ZOS-API-capable version of Ansys Zemax OpticStudio.
- A valid OpticStudio/API license and an available license seat.
- Access to the ZOS-API assemblies installed with OpticStudio.
- For Interactive Extension mode, a running OpticStudio instance configured to accept the extension connection.
- Permission under your Ansys license and organizational policy to perform the requested automation.

This package does not include, grant, emulate, or bypass OpticStudio or ZOS-API licensing.

## Uninstall and upgrade

**First installation?** Skip to [Download from GitHub](#download-from-github). Otherwise, save your optical work, disconnect the session, disable the server in your MCP client and quit the client. Back up your client configuration, custom files and designs. **Do not uninstall OpticStudio.**

Use **only the method matching the old installation** in PowerShell:

- **Source checkout or ZIP with uv:** In the old project directory, run `uv pip uninstall --python .\.venv\Scripts\python.exe zemax-mcp`. Keep the old folder as a backup and install in a fresh directory. Do not launch the old `uv run` command again: it can reinstall the previous version.
- **pip or wheel:** Activate the old environment, check its location with `python -m pip show zemax-mcp`, then run `python -m pip uninstall zemax-mcp`. Deactivate that environment before creating a new one.
- **uv tool:** Check `uv tool list`, then run `uv tool uninstall zemax-mcp`.

After installing, update the existing MCP entry to point to the new folder or executable. Replace any old OpticStudio paths, restart the client and refresh its tools. Check for **235 tools**. After connecting, call `zemax_runtime_health` with `{}` to check the loaded OpticStudio version and license.

## Download from GitHub

### Source installation (recommended)

With Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) installed, open PowerShell in a fresh parent directory:

```powershell
git clone --branch v0.6.1 https://github.com/YonggangG/Zemax_MCP_Server.git
cd Zemax_MCP_Server
```

Alternatively, extract the [v0.6.1 source ZIP](https://github.com/YonggangG/Zemax_MCP_Server/archive/refs/tags/v0.6.1.zip) and open PowerShell in the directory containing `pyproject.toml`. Continue to [Install and validate](#install-and-validate).

### Wheel installation (alternative)

Download the wheel and SHA256SUMS.txt from [v0.6.1](https://github.com/YonggangG/Zemax_MCP_Server/releases/tag/v0.6.1). From the download directory, compare the first command’s hash with the wheel entry before continuing:

```powershell
Get-FileHash .\zemax_mcp-0.6.1+os26-py3-none-any.whl -Algorithm SHA256
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".\zemax_mcp-0.6.1+os26-py3-none-any.whl"
.\.venv\Scripts\zemax-mcp.exe version
.\.venv\Scripts\zemax-mcp.exe doctor
```

Expect `zemax-mcp 0.6.1+os26`. Skip the source setup below. In your [MCP client](#configure-mcp-clients), use the absolute path to `.venv\Scripts\zemax-mcp.exe` as the command and only `serve` as its argument.

## Install and validate

### Minimal runtime installation from a checkout

From the repository root:

```powershell
uv sync --frozen --no-dev --python 3.11
.\.venv\Scripts\python.exe -c "import PIL; print(PIL.__version__)"
uv run --frozen --no-dev zemax-mcp version
uv run zemax-mcp doctor
uv run zemax-mcp report --check
```

Start the default stdio server with:

```powershell
uv run zemax-mcp serve
```

The server waits for an MCP client on standard input/output. It may appear idle when started directly in a terminal; that is normal.

### Pillow installation and verification

Image Simulation and layout PNG export use **Pillow** (imported as `PIL`). Unlike earlier versions, v0.6.1 installs Pillow automatically with both the wheel and the standard source setup. No separate images extra is required.

Before starting the server, run this in the folder containing the server’s `.venv`:

```powershell
.\.venv\Scripts\python.exe -c "import PIL; print(PIL.__version__)"
```

If it prints a version in the range `>=11,<13`, no further installation is needed. If you see `No module named 'PIL'`, stop the server and run **one** of these commands in that same folder:

```powershell
# uv-managed installation
uv pip install --python .\.venv\Scripts\python.exe "Pillow>=11,<13"

# Alternatively, for a pip-managed installation
.\.venv\Scripts\python.exe -m pip install "Pillow>=11,<13"
```

Repeat the import check and restart the MCP client. Installing Pillow into your system Python will not fix a missing package in the server’s virtual environment.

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
| stdio | `uv run zemax-mcp serve` | Default and recommended for Claude Desktop, Cherry Studio, and Claude Code. |
| SSE | `uv run zemax-mcp serve --transport sse --host 127.0.0.1 --port 8000` | Local clients that specifically require the legacy SSE transport. |
| Streamable HTTP | `uv run zemax-mcp serve --transport streamable-http --host 127.0.0.1 --port 8000` | Local HTTP MCP clients. |

The checked-in client examples use stdio. SSE and Streamable HTTP are supported by CLI routing but are not the primary live-evidence transport. They do not add authentication or TLS; keep them bound to `127.0.0.1` unless a reviewed gateway supplies access control, encryption, and auditing.

## Configure MCP clients

The examples use [Claude Desktop](#claude-desktop) by default. The same prompts also work in [Cherry Studio](#cherry-studio).

Use absolute Windows paths. For stdio, MCP JSON-RPC owns standard input/output; diagnostics must not be inserted into stdout. Avoid wrapping the server in PowerShell, `cmd /c`, or a pipeline unless the client specifically requires a shell.

The JSON examples assume the project is in `C:\Zemax_MCP_Server`. Adjust the project and OpticStudio paths for your system and set `ZEMAX_MCP_WORKSPACE` to a writable folder.

Ready-to-edit templates are in [`examples/`](examples/):

- [`examples/claude-desktop.json`](examples/claude-desktop.json)
- [`examples/cherry-studio.json`](examples/cherry-studio.json)
- [`examples/claude-code.mcp.json`](examples/claude-code.mcp.json)
- [`examples/extension-env.json`](examples/extension-env.json)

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
        "C:\\Zemax_MCP_Server",
        "run",
        "zemax-mcp",
        "serve"
      ],
      "env": {
        "ZEMAX_MCP_CONNECTION_MODE": "standalone",
        "ZEMAX_MCP_INSTALL_DIR": "C:\\Program Files\\Ansys Zemax OpticStudio 2026 R1.04",
        "ZEMAX_MCP_ZOSAPI_PATH": "C:\\Program Files\\Ansys Zemax OpticStudio 2026 R1.04\\ZOSAPI.dll",
        "ZEMAX_MCP_WORKSPACE": "C:\\ZemaxWork\\MCP_Recovery",
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1"
      }
    }
  }
}
```

> **Verify the paths before saving:** `ZEMAX_MCP_INSTALL_DIR` and `ZEMAX_MCP_ZOSAPI_PATH` are examples for one workstation. Confirm the OpticStudio version, Windows user name, and DLL location on your computer, then replace these values as needed.

Alternatively, set `command` to the absolute `.venv\Scripts\zemax-mcp.exe` path and set `args` to `["serve"]`.

Restart Claude Desktop completely after changing the configuration. If `uv` works in PowerShell but not in Claude Desktop, use `where.exe uv` and place the returned absolute `uv.exe` path in `command`, or use the [direct executable](#optional-direct-executable) as `command` with `args` set to `["serve"]`.

### Cherry Studio

In **Settings → MCP Servers**, add a local command/stdio server:

- **Name:** `zemax`
- **Type/transport:** `stdio` or local command
- **Command:** `uv`
- **Arguments:** `--directory`, `C:\Zemax_MCP_Server`, `run`, `zemax-mcp`, `serve`
- **Environment:** at minimum, choose the intended connection mode

Equivalent JSON-shaped configuration:

```json
{
  "mcpServers": {
    "zemax": {
      "command": "uv",
      "args": [
        "--directory",
        "C:\\Zemax_MCP_Server",
        "run",
        "zemax-mcp",
        "serve"
      ],
      "env": {
        "ZEMAX_MCP_CONNECTION_MODE": "standalone",
        "ZEMAX_MCP_INSTALL_DIR": "C:\\Program Files\\Ansys Zemax OpticStudio 2026 R1.04",
        "ZEMAX_MCP_ZOSAPI_PATH": "C:\\Program Files\\Ansys Zemax OpticStudio 2026 R1.04\\ZOSAPI.dll",
        "ZEMAX_MCP_WORKSPACE": "C:\\ZemaxWork\\MCP_Recovery",
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1"
      }
    }
  }
}
```

If Cherry Studio cannot resolve `uv`, set `command` to the absolute `C:\\Zemax_MCP_Server\\.venv\\Scripts\\zemax-mcp.exe` path and set `args` to `["serve"]`.

> **Verify the paths before saving:** `ZEMAX_MCP_INSTALL_DIR` and `ZEMAX_MCP_ZOSAPI_PATH` are examples for one workstation. Confirm the OpticStudio version, Windows user name, and DLL location on your computer, then replace these values as needed.

Save and enable the entry. For v0.6.1 expect 235 tools including `zemax_runtime_health` after restart. A connected MCP client alone does not establish a licensed OpticStudio connection.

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
| `ZEMAX_MCP_WORKSPACE` | Existing, private, writable local folder for recovery checkpoints and optional history. Create it first, e.g. `C:\ZemaxWork\MCP_Recovery`. History requires `ZEMAX_MCP_HISTORY=1`. | unset |
| `PYTHONUTF8` | Set to `1` to enable Python UTF-8 mode so non-ASCII text does not depend on the Windows locale. | unset (Python decides) |
| `PYTHONUNBUFFERED` | Set to `1` to send Python’s stdout and stderr output immediately, without waiting for buffers to fill. | unset (standard buffering) |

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
